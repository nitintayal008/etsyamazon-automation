"""
STEP 1 — Scrape Amazon products.

Reads Amazon URLs from links.csv, visits each one, pulls out the details
(title, price, images, colour, material, dimensions, "about this item", and
every other spec it can find), then saves everything into data/<ASIN>/:

    data/<ASIN>/product.json      <- all the structured details
    data/<ASIN>/description.txt   <- title + bullets, easy to read/copy
    data/<ASIN>/images/original/  <- the downloaded product photos

Run it with:   python scrape.py
"""
import csv
import json
import random
import re
import time

import requests
from playwright.sync_api import sync_playwright

import config
import db


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def read_urls():
    """Read the list of Amazon URLs from links.csv."""
    urls = []
    with open(config.LINKS_CSV, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            url = (row.get(config.URL_COLUMN) or "").strip()
            if url.startswith("http"):
                urls.append(url)
    return urls


def get_asin(url, page):
    """Figure out the product's ASIN (Amazon's unique product id)."""
    # Most Amazon URLs contain /dp/ASIN/ or /gp/product/ASIN/
    m = re.search(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})", url)
    if m:
        return m.group(1)
    # Fallback: hidden input on the page
    try:
        asin = page.locator("input#ASIN").first.get_attribute("value")
        if asin:
            return asin
    except Exception:
        pass
    # Last resort: a safe name from the URL
    return re.sub(r"[^A-Za-z0-9]", "_", url)[-20:]


def text_or_none(page, selector):
    """Return trimmed text of the first matching element, or None."""
    try:
        loc = page.locator(selector).first
        if loc.count() > 0:
            t = loc.inner_text(timeout=3000).strip()
            return t or None
    except Exception:
        pass
    return None


def first_text(page, selectors):
    """Try several selectors, return the first one that has text."""
    for sel in selectors:
        t = text_or_none(page, sel)
        if t:
            return t
    return None


# ---------------------------------------------------------------------------
# Extractors
# ---------------------------------------------------------------------------
def extract_bullets(page):
    """The 'About this item' bullet points."""
    bullets = []
    try:
        items = page.locator("#feature-bullets ul li span.a-list-item")
        for i in range(items.count()):
            t = items.nth(i).inner_text().strip()
            if t:
                bullets.append(t)
    except Exception:
        pass
    return bullets


def extract_details_tables(page):
    """
    Pull every label->value pair from Amazon's various spec tables and
    detail-bullet lists. This is where colour, material, dimensions, weight,
    brand, etc. usually live. We gather them all into one dict.
    """
    details = {}

    # 1) Two-column spec tables (Product information, Technical details, overview)
    table_selectors = [
        "#productOverview_feature_div table tr",
        "#productDetails_techSpec_section_1 tr",
        "#productDetails_techSpec_section_2 tr",
        "#productDetails_detailBullets_sections1 tr",
        "#prodDetails table tr",
    ]
    for sel in table_selectors:
        rows = page.locator(sel)
        for i in range(rows.count()):
            row = rows.nth(i)
            cells = row.locator("th, td")
            if cells.count() >= 2:
                key = cells.nth(0).inner_text().strip()
                val = cells.nth(1).inner_text().strip()
                key = re.sub(r"\s+", " ", key)
                val = re.sub(r"\s+", " ", val)
                if key and val and key not in details:
                    details[key] = val

    # 2) The "detail bullets" list format:  Label ‏ : ‎ Value
    bullets = page.locator("#detailBullets_feature_div li")
    for i in range(bullets.count()):
        raw = bullets.nth(i).inner_text().strip()
        # Amazon uses invisible unicode marks around the colon; normalise them
        clean = raw.replace("‎", "").replace("‏", "")
        if ":" in clean:
            key, val = clean.split(":", 1)
            key = re.sub(r"\s+", " ", key).strip()
            val = re.sub(r"\s+", " ", val).strip()
            if key and val and key not in details:
                details[key] = val

    return details


def extract_images(page):
    """
    Collect the high-resolution product photo URLs.

    Amazon embeds an image data blob in the page's inline scripts. Each photo
    appears as  "hiRes":"https://..."  (or "large":"..." as a fallback).
    Reading those straight from the HTML is far more reliable than clicking
    through the little thumbnail gallery.
    """
    html = page.content()

    def find(pattern):
        found = re.findall(pattern, html)
        # Amazon sometimes escapes the slashes as \/
        return [u.replace("\\/", "/") for u in found]

    urls = find(r'"hiRes":"(https:[^"]+?)"')
    if not urls:
        urls = find(r'"large":"(https:[^"]+?)"')

    # Fallback: the main landing image's dynamic-image attribute
    if not urls:
        try:
            attr = page.locator("#landingImage").first.get_attribute(
                "data-a-dynamic-image"
            )
            if attr:
                urls = list(json.loads(attr).keys())
        except Exception:
            pass

    # De-duplicate while keeping order, and drop obvious non-photos
    seen, clean = set(), []
    for u in urls:
        if u and u not in seen and u.startswith("http"):
            seen.add(u)
            clean.append(u)
    return clean


def download_images(urls, folder):
    """Download each image URL into folder as 01.jpg, 02.jpg, ..."""
    folder.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "Mozilla/5.0"}
    saved = []
    for idx, url in enumerate(urls, start=1):
        ext = ".jpg"
        m = re.search(r"\.(jpg|jpeg|png|webp)(?:\?|$)", url, re.I)
        if m:
            ext = "." + m.group(1).lower()
        dest = folder / f"{idx:02d}{ext}"
        try:
            r = requests.get(url, headers=headers, timeout=30)
            r.raise_for_status()
            dest.write_bytes(r.content)
            saved.append(str(dest))
            print(f"      saved photo {idx:02d}")
        except Exception as e:
            print(f"      ! failed photo {idx:02d}: {e}")
    return saved


# ---------------------------------------------------------------------------
# Scrape one product
# ---------------------------------------------------------------------------
def scrape_product(page, url):
    print(f"  opening: {url}")
    page.goto(url, timeout=config.PAGE_TIMEOUT, wait_until="domcontentloaded")

    # Give the page a moment; if a CAPTCHA/login shows, you can solve it in the
    # visible browser window and the script will keep going once #productTitle
    # appears.
    try:
        page.wait_for_selector("#productTitle", timeout=config.PAGE_TIMEOUT)
    except Exception:
        print("  ! Could not find product title (blocked, CAPTCHA, or bad URL).")
        print("    If you see a CAPTCHA in the window, solve it, then re-run.")

    asin = get_asin(url, page)
    print(f"  ASIN: {asin}")

    title = text_or_none(page, "#productTitle")
    price = first_text(
        page,
        [
            "#corePriceDisplay_desktop_feature_div .a-price .a-offscreen",
            "#corePrice_feature_div .a-price .a-offscreen",
            "#priceblock_ourprice",
            "#priceblock_dealprice",
            ".a-price .a-offscreen",
        ],
    )
    color = first_text(
        page,
        ["#variation_color_name .selection", "#inline-twister-expanded-dimension-text-color_name"],
    )

    details = extract_details_tables(page)
    bullets = extract_bullets(page)
    images = extract_images(page)

    # Convenience: surface a few common fields even if they were in the tables
    def detail_lookup(*names):
        for n in names:
            for k, v in details.items():
                if n.lower() in k.lower():
                    return v
        return None

    product = {
        "url": url,
        "asin": asin,
        "title": title,
        "price": price,
        "color": color or detail_lookup("colour", "color"),
        "material": detail_lookup("material"),
        "dimensions": detail_lookup("dimension", "size"),
        "weight": detail_lookup("weight"),
        "brand": detail_lookup("brand", "manufacturer"),
        "about_this_item": bullets,
        "all_details": details,
        "image_urls": images,
    }
    return product


# Words used to build a meaningful folder name, scanned anywhere in the title.
MATERIAL_WORDS = [
    "copper", "brass", "stainless", "steel", "wooden", "wood", "bamboo",
    "ceramic", "glass", "plastic", "silicone", "iron", "aluminium",
    "aluminum", "marble", "terracotta", "clay",
]
TYPE_WORDS = [
    "matka", "dispenser", "pitcher", "bottle", "tumbler", "kettle", "flask",
    "jug", "mug", "jar", "vase", "bowl", "plate", "tray", "thali", "lota",
    "bucket", "container", "canister", "pot", "cup", "set", "glass",
]


def folder_name(product):
    """
    Build a short, meaningful folder name like 'copper-water-pot' by picking
    the material + (water) + product-type words out of the title. Falls back to
    the first 3 title words if it can't find a material/type pair.
    """
    title = (product.get("title") or "")
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", title)]
    wordset = set(words)

    material = next((m for m in words if m in MATERIAL_WORDS), None)
    ptype = next((t for t in words if t in TYPE_WORDS), None)

    if material and ptype:
        parts = [material]
        if "water" in wordset:
            parts.append("water")
        parts.append(ptype)
        # de-dupe while keeping order (e.g. if type == material == 'glass')
        seen, ordered = set(), []
        for p in parts:
            if p not in seen:
                seen.add(p)
                ordered.append(p)
        return "-".join(ordered)

    # Fallback: first 3 words of the title.
    slug = "-".join(words[:3])
    return slug or product["asin"]


def save_product(product):
    """Write product.json, description.txt, and download the photos."""
    slug = folder_name(product)
    folder = config.DATA_DIR / slug
    # If that name is already used by a DIFFERENT product, keep them apart.
    if folder.exists():
        try:
            existing = json.loads((folder / "product.json").read_text(encoding="utf-8"))
            if existing.get("asin") != product["asin"]:
                folder = config.DATA_DIR / f"{slug}-{product['asin'][-4:]}"
        except Exception:
            pass
    folder.mkdir(parents=True, exist_ok=True)

    # product.json — the full structured record
    (folder / "product.json").write_text(
        json.dumps(product, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # description.txt — a human-friendly summary
    lines = [product.get("title") or "(no title)", ""]
    if product.get("price"):
        lines.append(f"Price: {product['price']}")
    for label in ("brand", "color", "material", "dimensions", "weight"):
        if product.get(label):
            lines.append(f"{label.capitalize()}: {product[label]}")
    lines.append("")
    lines.append("About this item:")
    for b in product.get("about_this_item", []):
        lines.append(f"  - {b}")
    (folder / "description.txt").write_text("\n".join(lines), encoding="utf-8")

    # Photos (limit to config.DOWNLOAD_LIMIT)
    urls = product["image_urls"][: config.DOWNLOAD_LIMIT]
    print(f"    downloading {len(urls)} photos...")
    download_images(urls, folder / "images" / "original")

    db.upsert(folder.name, url=product.get("url"), title=product.get("title"),
              price_amazon=product.get("price"), stage="scraped",
              batch=config.BATCH, error=None)
    print(f"  ✓ saved to {folder}")
    return folder


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    urls = read_urls()
    if not urls:
        print("No URLs found in links.csv. Add your Amazon links and try again.")
        return

    print(f"Found {len(urls)} product URL(s) to scrape.\n")

    with sync_playwright() as p:
        # Persistent context = your cookies/login survive between runs, which
        # makes Amazon much less likely to block you.
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(config.BROWSER_PROFILE),
            headless=config.HEADLESS,
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        for i, url in enumerate(urls, start=1):
            print(f"[{i}/{len(urls)}] ------------------------------------------")
            try:
                product = scrape_product(page, url)
                if product.get("title"):
                    save_product(product)
                else:
                    print("  ! Skipped saving (no title extracted).")
            except Exception as e:
                print(f"  ! Error on this product: {e}")

            # Polite random pause before the next product
            if i < len(urls):
                delay = random.uniform(config.MIN_DELAY, config.MAX_DELAY)
                print(f"  waiting {delay:.1f}s before next product...\n")
                time.sleep(delay)

        ctx.close()

    print("\nDone. Check the data/ folder.")


if __name__ == "__main__":
    main()
