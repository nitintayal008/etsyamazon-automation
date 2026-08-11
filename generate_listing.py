"""
STEP 3 — Generate a marketplace listing for each product using Gemini (web UI).

For every product in data/<slug>/ it reads product.json (+ description.txt),
asks Gemini for a Title, Description, and Tags, enforces the length rules, and
saves:
    data/<slug>/listing.json   (structured: title, description, tags[])
    data/<slug>/listing.txt    (readable, copy-paste ready)

Rules enforced:
    - Title: up to 135 characters, SEO-friendly, no brand name.
    - Description: catchy, concise, bullet points, no brand name.
    - Tags: 13 tags, each up to 20 characters, comma-separated, SEO-friendly.

HOW TO RUN (Chrome must be open via start_chrome.bat, signed into Gemini):
    venv\\Scripts\\python.exe generate_listing.py
"""
import json
import re
import time

from playwright.sync_api import sync_playwright

import config
import db
import automate_gemini as ag

TITLE_MAX = 135
TAG_MAX = 20
TAG_COUNT = 13


# ---------------------------------------------------------------------------
# Build the prompt from the scraped data
# ---------------------------------------------------------------------------
def product_summary(product):
    """A compact block of the product facts for Gemini to work from."""
    lines = []
    if product.get("title"):
        lines.append(f"Original title: {product['title']}")
    for label in ("color", "material", "dimensions", "weight", "price"):
        if product.get(label):
            lines.append(f"{label.capitalize()}: {product[label]}")
    bullets = product.get("about_this_item") or []
    if bullets:
        lines.append("About this item:")
        for b in bullets[:8]:
            lines.append(f"- {b}")
    # a few extra spec pairs that may be useful
    details = product.get("all_details") or {}
    for k, v in list(details.items())[:10]:
        lines.append(f"{k}: {v}")
    return "\n".join(lines)


def build_prompt(product):
    return f"""You are an expert Amazon/Etsy listing copywriter. Using ONLY the
product facts below, write a marketplace listing.

PRODUCT FACTS:
{product_summary(product)}

Return your answer as a SINGLE fenced ```json code block and NOTHING else,
with exactly these keys:
{{
  "title": "SEO-friendly product title, MAXIMUM 135 characters, keyword-rich, describing material, type, capacity and main use. Do NOT include any brand, company, or manufacturer name. Do NOT use the characters &, %, or : more than once.",
  "description": "A catchy but concise description. Do NOT include any brand name. Start with one short hook sentence, then a blank line, then 4-6 bullet points (each line starting with '- ') covering the most important, necessary information (material, capacity/size, key features, uses, care). Use \\n for new lines.",
  "tags": ["exactly 13 SEO keyword tags", "each 20 characters or fewer", "based on the title and description", "no brand names", "no duplicates"],
  "category": "The single best-matching Etsy listing category for this product, written exactly as Etsy names it in its category picker (for example 'Home Accents', 'Wall Decor', 'Candle Holders', 'Serving Trays', 'Jewellery Boxes'). Two or three words, no path, no slashes."
}}

Rules: title <= 135 chars; exactly 13 tags; each tag <= 20 chars. Output only the json block."""


# ---------------------------------------------------------------------------
# Read Gemini's JSON answer back out of the page
# ---------------------------------------------------------------------------
def read_json_response(page, timeout_s=120):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        page.wait_for_timeout(2000)
        blocks = page.evaluate(
            "() => [...document.querySelectorAll('code')].map(c => c.innerText)"
        )
        # Try the code blocks (newest first) for a complete JSON object.
        for raw in reversed(blocks or []):
            data = _try_parse(raw)
            if data:
                return data
        # Fallback: scan the whole response text for a {...} block.
        text = page.evaluate(
            "() => { const e=[...document.querySelectorAll('.model-response-text')];"
            " return e.length ? e[e.length-1].innerText : ''; }"
        )
        data = _try_parse(text)
        if data:
            return data
    return None


def _try_parse(raw):
    if not raw or "{" not in raw:
        return None
    snippet = raw[raw.find("{"): raw.rfind("}") + 1]
    try:
        data = json.loads(snippet)
    except Exception:
        return None
    if isinstance(data, dict) and "title" in data and "tags" in data:
        return data
    return None


# ---------------------------------------------------------------------------
# Enforce the rules
# ---------------------------------------------------------------------------
def _limit_specials(text):
    """Etsy allows %, &, : at most ONCE each. Keep the first, replace the rest."""
    for ch, repl in (("&", " and "), ("%", " percent "), (":", " -")):
        first = text.find(ch)
        if first != -1:
            text = text[:first + 1] + text[first + 1:].replace(ch, repl)
    return text


def clean_title(title, brand):
    title = _strip_brand(str(title or "").strip(), brand)
    title = _limit_specials(title)
    title = re.sub(r"\s+", " ", title).strip()
    if len(title) > TITLE_MAX:
        cut = title[:TITLE_MAX]
        # trim back to the last whole word so we don't cut mid-word
        if " " in cut:
            cut = cut[: cut.rfind(" ")]
        title = cut.strip()
    return title


def clean_tags(tags, brand):
    out, seen = [], set()
    for t in tags or []:
        t = _strip_brand(str(t).strip().strip(",").strip(), brand)
        t = re.sub(r"\s+", " ", t)
        if not t:
            continue
        t = t[:TAG_MAX].strip()
        key = t.lower()
        if key not in seen:
            seen.add(key)
            out.append(t)
        if len(out) >= TAG_COUNT:
            break
    return out


def clean_description(desc, brand):
    return _strip_brand(str(desc or "").strip(), brand)


def _strip_brand(text, brand):
    if brand:
        for token in re.split(r"\s+", brand.strip()):
            if len(token) >= 3:
                text = re.sub(re.escape(token), "", text, flags=re.IGNORECASE)
    # Tidy spacing WITHOUT destroying line breaks (bullets rely on newlines).
    text = re.sub(r"[ \t]{2,}", " ", text)   # collapse runs of spaces/tabs only
    text = re.sub(r" *\n *", "\n", text)      # trim spaces around newlines
    text = re.sub(r"\n{3,}", "\n\n", text)    # at most one blank line
    return text.strip()


# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------
def clean_category(category):
    """Gemini sometimes answers with a path or a sentence; keep the leaf name."""
    text = str(category or "").strip().strip(".")
    text = text.split(">")[-1].split("/")[-1].strip()
    text = re.sub(r"^(category|etsy category)\s*[:-]\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip(' "\'')
    return text[:60]


def save_listing(folder, title, description, tags, category=""):
    (folder / "listing.json").write_text(
        json.dumps(
            {"title": title, "description": description, "tags": tags,
             "category": category},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    txt = (
        f"TITLE ({len(title)} chars):\n{title}\n\n"
        f"DESCRIPTION:\n{description}\n\n"
        f"TAGS ({len(tags)}):\n{', '.join(tags)}\n\n"
        f"CATEGORY:\n{category or '(not suggested)'}\n"
    )
    (folder / "listing.txt").write_text(txt, encoding="utf-8")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def run(cdp_port=9223, overwrite=False):
    product_dirs = sorted(d for d in config.DATA_DIR.iterdir() if d.is_dir())
    if not product_dirs:
        print("No product folders in data/. Run scrape.py first.")
        return

    with sync_playwright() as p:
        browser, page = ag.connect(p, cdp_port)
        if not ag.ensure_signed_in(page):
            return

        total = 0
        for pdir in product_dirs:
            pj = pdir / "product.json"
            if not pj.exists():
                continue
            if (pdir / "listing.json").exists() and not overwrite:
                print(f"[{pdir.name}] listing exists, skipping")
                continue

            product = json.loads(pj.read_text(encoding="utf-8"))
            brand = product.get("brand") or ""
            print(f"[{pdir.name}] generating listing...")
            try:
                ag.start_new_chat(page)
                ag.send_prompt(page, build_prompt(product))
                data = read_json_response(page)
                if not data:
                    print("    ! no valid JSON response; skipping")
                    continue
                title = clean_title(data.get("title"), brand)
                description = clean_description(data.get("description"), brand)
                tags = clean_tags(data.get("tags"), brand)
                category = clean_category(data.get("category"))
                save_listing(pdir, title, description, tags, category)
                db.set_stage(pdir.name, "listed")
                print(f"    ✓ title {len(title)} chars, {len(tags)} tags, "
                      f"category '{category or '-'}' -> listing.txt / .json")
                total += 1
            except Exception as e:
                print(f"    ! error: {e}")
            page.wait_for_timeout(1500)

        print(f"\nDone. Wrote {total} listing(s).")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--cdp-port", type=int, default=9223)
    ap.add_argument("--overwrite", action="store_true",
                    help="Regenerate even if listing.json already exists")
    args = ap.parse_args()
    run(args.cdp_port, args.overwrite)
