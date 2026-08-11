"""
STEP 2 (browser version) — Recreate product photos using the Gemini WEB UI.

Instead of the API, this drives your real, already-signed-in Chrome. For each
product it:
    1. starts ONE new Gemini chat,
    2. uploads every photo in data/<ASIN>/images/original/ at once,
    3. sends the prompts chatgpt_prompts.py wrote (gemini_prompts.json) one at
       a time — the photos stay in the chat, so they are never re-uploaded,
    4. waits for each AI image and downloads it to images/recreated/NN.png,
    5. retries a prompt in a fresh chat if Gemini errors instead of drawing.

HOW TO RUN
----------
1. Double-click start_chrome.bat  (opens a real Chrome on debug port 9223).
   First time only: sign into your Google account and open Gemini.
2. Leave that Chrome open, then run:
       venv\\Scripts\\python.exe automate_gemini.py --limit 1
   (--limit 1 does one prompt/image per product as a test; 0 or omit = all.)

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

import chatgpt_prompts
import config
import db
import human
import os_input
from browser_harness import resolve_cdp_endpoint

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
SEL_STOP = "Stop response"          # present only while Gemini is answering
# The thumbnails of the files attached to the composer, before sending.
SEL_ATTACHMENTS = ("uploader-file-preview img, uploader-file-preview-container img, "
                   "[class*=file-preview] img")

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
    endpoint = resolve_cdp_endpoint(cdp_port) or f"http://127.0.0.1:{cdp_port}"
    print(f"Connecting to Chrome at {endpoint}...")
    browser = p.chromium.connect_over_cdp(endpoint, timeout=30000)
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


def attachment_count(page) -> int:
    """How many file thumbnails are sitting in the composer right now."""
    try:
        return page.evaluate(
            "sel => document.querySelectorAll(sel).length", SEL_ATTACHMENTS) or 0
    except Exception:
        return 0


def upload_photo(page, photo, timeout_s: int = 90):  # noqa: C901
    """Attach one photo, or a list of photos, and CONFIRM they are attached.

    Sending the prompt before the thumbnails land makes Gemini answer with no
    reference photos at all — it then invents a product that is not yours.
    """
    photos = [photo] if isinstance(photo, (str, Path)) else list(photo)
    page.keyboard.press("Escape")
    human.pause(0.4, 1.1)
    human.move_and_click(page, page.get_by_role("button", name=SEL_UPLOAD_MENU).first)
    human.pause(0.6, 1.3)
    with page.expect_file_chooser() as fc_info:
        page.get_by_role("menuitem", name=SEL_UPLOAD_FILES).first.click()
    fc_info.value.set_files([str(p) for p in photos])

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        page.wait_for_timeout(1500)
        if attachment_count(page) >= len(photos):
            # Thumbnails are local; the server needs longer before it can
            # actually use the photos. See config.UPLOAD_SETTLE_SECONDS.
            settle = config.UPLOAD_SETTLE_SECONDS
            if settle:
                print(f"    letting {len(photos)} upload(s) settle for {settle}s...")
                page.wait_for_timeout(int(settle * 1000))
            return True
    raise RuntimeError(
        f"only {attachment_count(page)} of {len(photos)} photo(s) attached "
        f"after {timeout_s}s")


def send_prompt(page, prompt: str):
    """Enter the prompt and send it the way a person would.

    The old version called keyboard.insert_text(), which materialises the whole
    prompt with no key events at all, then clicked Send 500 ms later. That
    pattern is trivially detectable; see human.py.
    """
    composer = page.locator(SEL_COMPOSER).first
    composer.wait_for(state="visible", timeout=20000)
    send = page.get_by_role("button", name=SEL_SEND).first

    # Typing through the protocol is fine — Gemini only objects to the SEND
    # being dispatched by the protocol. Proven by test_attached.py: a prompt
    # inserted this way generated an image as soon as a real click sent it,
    # while both a protocol click and a protocol Enter were refused.
    _enter_prompt(page, composer, prompt)
    human.read_pause(len(prompt))

    if config.ASSISTED_SEND:
        return _wait_for_your_click(page)
    if config.USE_OS_SEND and os_input.AVAILABLE:
        os_input.click_send_verified(page, send, SEL_COMPOSER)
        return "os-click"
    human.move_and_click(page, send)
    return "cdp-click"


def composer_text_length(page) -> int:
    return page.evaluate(
        "sel => (document.querySelector(sel)?.innerText || '').trim().length",
        SEL_COMPOSER) or 0


def _enter_prompt(page, composer, prompt):
    """Put the prompt in the box and PROVE it is there.

    insert_text() goes to whatever currently has focus. If the click on the
    composer does not land — the upload menu overlay is still closing right
    after attaching photos — the text goes nowhere, and we used to click Send
    on an empty box. Gemini accepts that (photos with no text is a valid
    message), so it burned a generation and produced nothing useful.
    """
    want = max(20, min(len(prompt) // 4, 200))
    for attempt in (1, 2, 3):
        if attempt == 1:
            human.move_and_click(page, composer)
        else:
            # Focus directly rather than trusting another click.
            page.evaluate("sel => document.querySelector(sel)?.focus()", SEL_COMPOSER)
        human.pause(0.3, 0.9)

        focused = page.evaluate(
            "sel => document.activeElement === document.querySelector(sel)",
            SEL_COMPOSER)
        if not focused and attempt < 3:
            print(f"    . composer not focused (try {attempt}), retrying")
            continue

        page.keyboard.insert_text(prompt)
        page.wait_for_timeout(400)
        got = composer_text_length(page)
        if got >= want:
            return got
        print(f"    . prompt did not land in the box ({got} chars), retrying")
        # Gemini enforces Trusted Types, so innerHTML assignment throws.
        page.evaluate("""sel => { const el = document.querySelector(sel);
                                  if (el) el.replaceChildren(); }""", SEL_COMPOSER)
    raise RuntimeError("could not get the prompt into Gemini's composer — "
                       "refusing to send an empty message")


def _wait_for_your_click(page):
    """Hold until a human presses Send, then hand control back."""
    print("\n" + "=" * 62)
    print("  Prompt is ready in Gemini. CLICK SEND YOURSELF.")
    print(f"  Waiting up to {config.ASSISTED_WAIT_SECONDS}s...")
    print("=" * 62)
    deadline = time.time() + config.ASSISTED_WAIT_SECONDS
    while time.time() < deadline:
        page.wait_for_timeout(1000)
        if page.get_by_role("button", name=SEL_STOP).count() > 0:
            print("  Sent — taking over again.\n")
            return "your-click"
    raise RuntimeError("nobody clicked Send within "
                       f"{config.ASSISTED_WAIT_SECONDS}s")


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


ERROR_PHRASES = (
    "encountering an error",
    "something went wrong",
    "unable to generate",
    "can't create images",
    "cannot create images",
    "can't help with that",
    "hard time fulfilling",       # Gemini's soft refusal wording
    "can't fulfill",
    "cannot fulfill",
    "i'm not able to",
)


def last_reply_error(page):
    """Return Gemini's reply if it finished with an error/refusal, else None."""
    try:
        text = page.evaluate(
            """() => { const e = [...document.querySelectorAll('.model-response-text')];
                       return e.length ? e[e.length - 1].innerText : ''; }"""
        ) or ""
    except Exception:
        return None
    low = text.lower()
    if any(phrase in low for phrase in ERROR_PHRASES):
        return " ".join(text.split())[:120]
    return None


def count_ai_images(page) -> int:
    """How many finished AI images the current chat is showing."""
    try:
        return page.evaluate(
            """() => [...document.querySelectorAll('img')].filter(
                   im => im.naturalWidth > 300 &&
                         (im.alt || '').toLowerCase().includes('ai generated')).length"""
        ) or 0
    except Exception:
        return 0


def wait_and_download(page, dest: Path, timeout_s: int = 240, baseline: int = 0) -> bool:
    """Wait for the NEXT generated image, then save it.

    baseline is how many AI images the chat already had before this prompt was
    sent — needed because all three prompts share one chat, so the download
    button and the earlier images stay on screen the whole time.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    deadline = started + timeout_s
    ready = False
    grace_until = None      # set once Gemini's turn ends with no image yet
    error_since = None      # when Gemini first reported an error this turn
    while time.time() < deadline:
        page.wait_for_timeout(2000)
        # A new image plus its download button means generation is complete.
        if count_ai_images(page) > baseline and \
                page.get_by_role("button", name=SEL_DOWNLOAD).count() > baseline:
            ready = True
            break
        # "Stop response" exists only while Gemini is still answering.
        answering = page.get_by_role("button", name=SEL_STOP).count() > 0

        # Gemini often posts an error and then retries ITSELF a few seconds
        # later, sometimes several times before succeeding. Bailing on the
        # first error message throws those free retries away, so wait out a
        # patience window and only give up if it goes quiet still erroring.
        refusal = last_reply_error(page)
        if refusal and not answering:
            if error_since is None:
                error_since = time.time()
                print(f"      . Gemini reported an error, waiting to see if it "
                      f"retries itself: {refusal[:70]}")
            elif time.time() - error_since > config.ERROR_PATIENCE_SECONDS:
                print(f"      ! Gemini kept erroring for "
                      f"{config.ERROR_PATIENCE_SECONDS}s: {refusal}")
                return False
            continue
        if answering:
            error_since = None
        # Once the turn ends with no image, give it a short grace period for a
        # late render, then give up instead of burning the whole timeout.
        if answering:
            grace_until = None
        elif time.time() - started > 10:
            if grace_until is None:
                grace_until = time.time() + 20
            elif time.time() > grace_until:
                print("      ! Gemini finished its reply without producing an image")
                return False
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

    # Fallback: the on-screen download button, with one retry. Use the LAST one
    # — earlier images in this chat still have their own buttons.
    for attempt in (1, 2):
        try:
            with page.expect_download(timeout=40000) as di:
                page.get_by_role("button", name=SEL_DOWNLOAD).last.click()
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
    """One chat per product: upload every original photo once, then send the
    prompts ChatGPT wrote (step 2) one after another, downloading each image."""
    product_dirs = sorted(d for d in config.DATA_DIR.iterdir() if d.is_dir())
    if not product_dirs:
        print("No product folders in data/. Run scrape.py first.")
        return

    cap = limit_per_product if limit_per_product and limit_per_product > 0 \
        else config.MAX_IMAGES_PER_PRODUCT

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
            if not photos:
                continue

            prompts = chatgpt_prompts.load_prompts(pdir)[:cap]
            if not prompts:
                print(f"[{pdir.name}] no gemini_prompts.json — using the built-in prompt")
                prompts = chatgpt_prompts.fallback_prompts(cap)

            recreated_dir = pdir / "images" / "recreated"
            done = {f.stem for f in recreated_dir.glob("*.png")} \
                if recreated_dir.exists() else set()
            wanted = [f"{i:02d}" for i in range(1, len(prompts) + 1)]
            if done.issuperset(wanted):
                print(f"[{pdir.name}] all {len(wanted)} image(s) already done, skipping")
                continue

            print(f"[{pdir.name}] {len(photos)} original photo(s), "
                  f"{len(prompts)} prompt(s)")
            try:
                start_new_chat(page)
                # Upload every original ONCE — the rest of the prompts reuse
                # the same chat, so Gemini still has the photos in context.
                print(f"  uploading {len(photos)} photo(s)...")
                upload_photo(page, photos)
                print(f"  {attachment_count(page)} photo(s) attached")
            except Exception as e:
                print(f"  ! upload failed: {e}")
                continue

            broken = False

            for i, prompt in enumerate(prompts, start=1):
                dest = recreated_dir / f"{i:02d}.png"
                if dest.exists():
                    print(f"  - prompt {i}: image already saved, skipping")
                    continue
                print(f"  - prompt {i}/{len(prompts)}: {prompt[:70]}...")
                saved = False
                # Gemini's first attempt often errors even on a request it is
                # perfectly happy with — typing "try again" in the SAME chat
                # then produces the image, which is what a person does by hand.
                # So retry in place first, and only fall back to a fresh chat
                # (which costs a re-upload) if that also fails.
                # (text, fresh chat?, use real OS mouse+keyboard?)
                # Attempt 2 reproduces exactly what works by hand: click the
                # box, type "try again", click Send — all through the Windows
                # input stack, not the DevTools protocol.
                attempts = [(prompt, False, False),
                            ("try again", False, config.USE_OS_RETRY)]
                while len(attempts) < config.MAX_GENERATION_ATTEMPTS:
                    attempts.append((prompt, True, False))
                for attempt, (text, fresh_chat, os_click) in enumerate(attempts, start=1):
                    try:
                        if attempt > 1:
                            where = "a new chat" if fresh_chat else "the same chat"
                            backoff = config.RETRY_BACKOFF_SECONDS[
                                min(attempt - 2, len(config.RETRY_BACKOFF_SECONDS) - 1)]
                            print(f"    no image came back; waiting {backoff}s, "
                                  f"then retry {attempt}/{len(attempts)} in {where}...")
                            time.sleep(backoff)
                        if fresh_chat:
                            start_new_chat(page)
                            # If the photos do not attach, the prompt must NOT be
                            # sent: Gemini would invent a product from the text
                            # alone. upload_photo raises rather than let that happen.
                            upload_photo(page, photos)
                            print(f"    re-attached {attachment_count(page)} photo(s)")
                        baseline = count_ai_images(page)
                        if os_click and os_input.AVAILABLE:
                            print("    typing 'try again' with the real keyboard "
                                  "and clicking Send — don't touch the mouse")
                            os_input.retry_like_a_person(
                                page, SEL_COMPOSER,
                                page.get_by_role("button", name=SEL_SEND).first,
                                text)
                        else:
                            send_prompt(page, text)
                        print("    waiting for Gemini to generate...")
                        if wait_and_download(page, dest, baseline=baseline):
                            print(f"    ✓ saved {dest.name}")
                            total += 1
                            saved = True
                            break
                    except Exception as e:
                        print(f"    ! error: {e}")
                        if "attached" in str(e):
                            # The chat has no reference photos, so every later
                            # prompt in it would draw the wrong product too.
                            print("    ! stopping this product — its chat lost the photos")
                            broken = True
                            break
                    page.wait_for_timeout(2000)
                if not saved:
                    print("    ! no image saved for this prompt")
                if broken:
                    break
                # Space out consecutive generations.
                human.between_requests(*config.PROMPT_GAP_SECONDS)

            # Say plainly which slots are still empty, so a half-finished
            # product is not mistaken for a finished one.
            missing = [n for n in wanted
                       if not (recreated_dir / f"{n}.png").exists()]
            if missing:
                print(f"  ! {pdir.name}: still missing image(s) "
                      f"{', '.join(missing)} — re-run to try again")

            # mark imaged if this product now has at least one recreated image
            if recreated_dir.exists() and any(recreated_dir.glob("*.png")):
                db.set_stage(pdir.name, "imaged")

        # NEVER close the browser here — it is your real Chrome.
        print(f"\nDone. Recreated {total} image(s). Check data/<ASIN>/images/recreated/")


def parse_args():
    ap = argparse.ArgumentParser(description="Recreate product photos via the Gemini web UI.")
    ap.add_argument("--cdp-port", type=int, default=9223,
                    help="Debug port of the Chrome started by start_chrome.bat (default 9223)")
    ap.add_argument("--limit", type=int, default=0,
                    help="Prompts (= images) per product (0 = config default of 3). "
                         "Use 1 to test.")
    return ap.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run(args.cdp_port, args.limit)
