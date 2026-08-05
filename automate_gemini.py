"""
STEP 2 (browser version) — Recreate product photos using the Gemini WEB UI.

Instead of the API, this drives your real, already-signed-in Chrome. For each
photo in data/<ASIN>/images/original/ it:
    1. starts a new Gemini chat,
    2. uploads the photo,
    3. sends your recreate/remove-logo/restyle prompt,
    4. waits for the AI image,
    5. downloads it to data/<ASIN>/images/recreated/.

HOW TO RUN
----------
1. Double-click start_chrome.bat  (opens a real Chrome on debug port 9222).
   First time only: sign into your Google account and open Gemini.
2. Leave that Chrome open, then run:
       venv\\Scripts\\python.exe automate_gemini.py --limit 1
   (--limit 1 does one photo per product as a test; use 0 or omit for all.)

The selectors below were verified against the live Gemini UI. If Google
redesigns the page, the SELECTORS block near the top is the only thing to tweak.
"""
import argparse
import base64
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright
from PIL import Image

import config
import db

# Windows terminals often use cp1252 and choke on emoji; force UTF-8 output.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

VALID_EXT = {".jpg", ".jpeg", ".png", ".webp"}

# --- Verified Gemini UI selectors (roles/aria-labels) ----------------------
SEL_NEW_CHAT = "New chat"
SEL_UPLOAD_MENU = "Upload & tools"      # the "+" button
SEL_UPLOAD_FILES = "Upload files"       # menu item that opens the file picker
SEL_COMPOSER = 'div.ql-editor[contenteditable="true"]'
SEL_SEND = "Send message"
SEL_DOWNLOAD = "Download full size image"

# Strong instruction appended to your config prompt.
BASE_PROMPT = (
    config.IMAGE_PROMPT
    + "\n\nStrict: keep the product itself exactly the same — shape, colour, "
    "texture, proportions, and features. Only remove logos/watermarks, restyle "
    "any text into a different modern font, improve lighting, use a clean "
    "background, and make it e-commerce ready. Output only the final image."
)


# ---------------------------------------------------------------------------
# Browser helpers (each uses the verified selectors above)
# ---------------------------------------------------------------------------
def connect(p, cdp_port):
    """Attach to the already-signed-in Chrome started by start_chrome.bat."""
    print(f"Connecting to Chrome on debug port {cdp_port}...")
    browser = p.chromium.connect_over_cdp(
        f"http://127.0.0.1:{cdp_port}", timeout=30000
    )
    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
    page = next(
        (pg for pg in ctx.pages if "gemini.google.com" in (pg.url or "")), None
    )
    if page is None:
        page = ctx.new_page()
        page.goto("https://gemini.google.com/app", wait_until="domcontentloaded")
        page.wait_for_timeout(4000)
    page.bring_to_front()
    return browser, page


def ensure_signed_in(page):
    """Make sure the Gemini composer is present (i.e. we're signed in)."""
    if "gemini.google.com" not in (page.url or ""):
        page.goto("https://gemini.google.com/app", wait_until="domcontentloaded")
        page.wait_for_timeout(4000)
    try:
        page.wait_for_selector(SEL_COMPOSER, timeout=20000)
        return True
    except Exception:
        print(
            "  ! Could not find the Gemini prompt box.\n"
            "    In the Chrome window, sign in and open gemini.google.com, then re-run."
        )
        return False


def start_new_chat(page):
    try:
        page.keyboard.press("Escape")
        page.get_by_role("button", name=SEL_NEW_CHAT).first.click()
        page.wait_for_timeout(1500)
    except Exception:
        # Fallback: reload the app
        page.goto("https://gemini.google.com/app", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)


def upload_photo(page, photo: Path):
    page.keyboard.press("Escape")
    page.get_by_role("button", name=SEL_UPLOAD_MENU).first.click()
    page.wait_for_timeout(800)
    with page.expect_file_chooser() as fc_info:
        page.get_by_role("menuitem", name=SEL_UPLOAD_FILES).first.click()
    fc_info.value.set_files(str(photo))
    # Wait for the upload preview thumbnail to appear before typing
    page.wait_for_timeout(5000)


def send_prompt(page, prompt: str):
    composer = page.locator(SEL_COMPOSER).first
    composer.wait_for(state="visible", timeout=20000)
    composer.click()
    page.wait_for_timeout(300)
    # insert_text pastes the whole prompt at once — far more reliable than
    # per-character typing on Gemini's Quill editor (which can hang).
    page.keyboard.insert_text(prompt)
    page.wait_for_timeout(500)
    page.get_by_role("button", name=SEL_SEND).first.click()


def make_square(path: Path, size: int):
    """Center-crop to a square, then resize to exactly size x size pixels."""
    im = Image.open(path)
    w, h = im.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    im = im.crop((left, top, left + side, top + side))
    im = im.resize((size, size), Image.LANCZOS)
    im.save(path)


def _grab_image_dataurl(page):
    """
    Draw the most recent AI-generated image onto a canvas and export it as a
    PNG data URL. This avoids network fetches (blocked by Gemini's CSP) and
    works because blob-URL images are same-origin (canvas isn't tainted).
    Returns a data URL string, or None, or "ERROR:<msg>".
    """
    return page.evaluate(
        r"""
        () => {
          const imgs = [...document.querySelectorAll('img')].filter(
            im => im.naturalWidth > 300 &&
                  (im.alt || '').toLowerCase().includes('ai generated'));
          if (!imgs.length) return null;
          const img = imgs[imgs.length - 1];
          try {
            const c = document.createElement('canvas');
            c.width = img.naturalWidth;
            c.height = img.naturalHeight;
            c.getContext('2d').drawImage(img, 0, 0);
            return c.toDataURL('image/png');
          } catch (e) {
            return 'ERROR:' + e.message;
          }
        }
        """
    )


def wait_and_download(page, dest: Path, timeout_s: int = 180) -> bool:
    """Wait for the generated image, then save it (canvas grab, button fallback)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + timeout_s
    ready = False
    while time.time() < deadline:
        page.wait_for_timeout(2000)
        # The download button appearing means generation is fully complete.
        if page.get_by_role("button", name=SEL_DOWNLOAD).count() > 0:
            ready = True
            break
    if not ready:
        print("      ! timed out waiting for the generated image")
        return False

    page.wait_for_timeout(500)

    # Primary: read the image off a canvas (reliable, no network / no OS dialog).
    try:
        data_url = _grab_image_dataurl(page)
        if data_url and data_url.startswith("data:image"):
            dest.write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
            make_square(dest, config.OUTPUT_SIZE)
            return True
        if data_url and data_url.startswith("ERROR:"):
            print(f"      (canvas grab failed: {data_url[6:]}; trying download button)")
    except Exception as e:
        print(f"      (canvas grab error: {e}; trying download button)")

    # Fallback: the on-screen download button, with one retry.
    for attempt in (1, 2):
        try:
            with page.expect_download(timeout=40000) as di:
                page.get_by_role("button", name=SEL_DOWNLOAD).first.click()
            di.value.save_as(str(dest))
            make_square(dest, config.OUTPUT_SIZE)
            return True
        except Exception as e:
            print(f"      ! download attempt {attempt} failed: {e}")
            page.wait_for_timeout(1500)
    return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def run(cdp_port: int, limit_per_product: int):
    product_dirs = sorted(d for d in config.DATA_DIR.iterdir() if d.is_dir())
    if not product_dirs:
        print("No product folders in data/. Run scrape.py first.")
        return

    with sync_playwright() as p:
        browser, page = connect(p, cdp_port)
        if not ensure_signed_in(page):
            return

        total = 0
        for pdir in product_dirs:
            original = pdir / "images" / "original"
            if not original.exists():
                continue
            photos = sorted(
                f for f in original.iterdir() if f.suffix.lower() in VALID_EXT
            )
            # Cap to the first N photos. --limit overrides; otherwise use the
            # config default (MAX_IMAGES_PER_PRODUCT). If a product has fewer
            # than the cap, all of its photos are used.
            cap = limit_per_product if limit_per_product and limit_per_product > 0 \
                else config.MAX_IMAGES_PER_PRODUCT
            photos = photos[:cap]
            if not photos:
                continue

            print(f"[{pdir.name}] {len(photos)} photo(s)")
            recreated_dir = pdir / "images" / "recreated"

            for photo in photos:
                dest = recreated_dir / (photo.stem + ".png")
                if dest.exists():
                    print(f"  - {photo.name}: already done, skipping")
                    continue
                print(f"  - {photo.name}: uploading...")
                try:
                    start_new_chat(page)
                    upload_photo(page, photo)
                    send_prompt(page, BASE_PROMPT)
                    print("    waiting for Gemini to generate...")
                    if wait_and_download(page, dest):
                        print(f"    ✓ saved {dest.name}")
                        total += 1
                    else:
                        print("    ! no image saved for this photo")
                except Exception as e:
                    print(f"    ! error: {e}")
                # small pause between photos
                page.wait_for_timeout(2000)

            # mark imaged if this product now has at least one recreated image
            if recreated_dir.exists() and any(recreated_dir.glob("*.png")):
                db.set_stage(pdir.name, "imaged")

        # NEVER close the browser here — it is your real Chrome.
        print(f"\nDone. Recreated {total} image(s). Check data/<ASIN>/images/recreated/")


def parse_args():
    ap = argparse.ArgumentParser(description="Recreate product photos via the Gemini web UI.")
    ap.add_argument("--cdp-port", type=int, default=9222,
                    help="Debug port of the Chrome started by start_chrome.bat (default 9222)")
    ap.add_argument("--limit", type=int, default=0,
                    help="Photos per product (0 = use config default of 3). Use 1 to test.")
    return ap.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run(args.cdp_port, args.limit)
