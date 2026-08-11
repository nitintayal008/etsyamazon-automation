r"""
STEP 2 — Ask ChatGPT to WRITE the Gemini image prompts, per product.

Instead of firing one hardcoded prompt at every product, this uploads all of a
product's original photos to chatgpt.com, asks for three Gemini prompts tailored
to that specific item, and saves them to:

    data/<slug>/gemini_prompts.json

Step 3 (automate_gemini.py) then replays those three prompts in ONE Gemini chat.

HOW TO RUN (Chrome open via start_chrome.bat, signed into ChatGPT):
    venv\Scripts\python.exe chatgpt_prompts.py
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

import config
import human
from browser_harness import resolve_cdp_endpoint

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

VALID_EXT = {".jpg", ".jpeg", ".png", ".webp"}
CHATGPT_URL = "https://chatgpt.com/"

# --- ChatGPT UI selectors --------------------------------------------------
SEL_COMPOSER = "#prompt-textarea"
SEL_SEND = 'button[data-testid="send-button"]'
SEL_STOP = 'button[data-testid="stop-button"]'
SEL_ASSISTANT = '[data-message-author-role="assistant"]'
SEL_FILE_INPUT = 'input[type="file"]'
SEL_PHOTO_INPUT = 'input[data-testid="upload-photos-input"]'
SEL_ATTACH = ('button[data-testid="composer-plus-btn"], '
              'button[aria-label*="Attach" i], button[aria-label*="Add photos" i]')


# ---------------------------------------------------------------------------
# Browser
# ---------------------------------------------------------------------------
def connect(p, cdp_port):
    """Attach to the signed-in Chrome and get a chatgpt.com tab."""
    endpoint = resolve_cdp_endpoint(cdp_port)
    if not endpoint:
        raise RuntimeError(
            f"No debuggable Chrome on port {cdp_port}. Run start_chrome.bat first.")
    print(f"Connecting to Chrome at {endpoint}...")
    browser = p.chromium.connect_over_cdp(endpoint, timeout=30000)
    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
    page = next((pg for pg in ctx.pages if "chatgpt.com" in (pg.url or "")
                 or "chat.openai.com" in (pg.url or "")), None)
    if page is None:
        page = ctx.new_page()
        page.goto(CHATGPT_URL, wait_until="domcontentloaded")
        page.wait_for_timeout(4000)
    page.bring_to_front()
    return browser, page


def start_new_chat(page):
    page.goto(CHATGPT_URL, wait_until="domcontentloaded")
    page.wait_for_timeout(3000)


def signed_in(page):
    try:
        page.wait_for_selector(SEL_COMPOSER, timeout=25000)
        return True
    except Exception:
        print("  ! ChatGPT composer not found. Sign into chatgpt.com in that "
              "Chrome window, then run again.")
        return False


def upload_photos(page, photos):
    """Attach every original photo to the current chat."""
    paths = [str(p) for p in photos]
    target = SEL_PHOTO_INPUT if page.locator(SEL_PHOTO_INPUT).count() else SEL_FILE_INPUT
    try:
        page.set_input_files(target, paths, timeout=8000)
    except Exception:
        # No usable input in the DOM — go through the attach menu instead.
        with page.expect_file_chooser(timeout=20000) as fc:
            page.locator(SEL_ATTACH).first.click()
        fc.value.set_files(paths)
    return _wait_for_uploads(page, len(paths))


def _wait_for_uploads(page, count, timeout_s=120):
    """Done when every thumbnail is in the composer and send has lit up.

    The send button does not exist at all while the composer is empty, so its
    absence is not an error — it appears as soon as an attachment lands.
    """
    deadline = time.time() + timeout_s
    page.wait_for_timeout(2000)
    while time.time() < deadline:
        state = page.evaluate(
            """() => ({
                send: (() => {
                    const b = document.querySelector('button[data-testid="send-button"]');
                    return b ? (b.disabled ? 'disabled' : 'ready') : 'missing';
                })(),
                thumbs: document.querySelectorAll('form img').length,
            })"""
        )
        if state["thumbs"] >= count and state["send"] == "ready":
            page.wait_for_timeout(1500)
            return True
        page.wait_for_timeout(2000)
    print(f"  ! only some of the {count} photo(s) finished uploading; continuing anyway")
    return False


def send_prompt(page, prompt):
    """Enter and send the prompt with human-like typing — see human.py."""
    composer = page.locator(SEL_COMPOSER).first
    composer.wait_for(state="visible", timeout=20000)
    human.move_and_click(page, composer)
    human.pause(0.3, 0.9)
    human.enter_text(page, prompt)
    human.read_pause(len(prompt))
    try:
        human.move_and_click(page, page.locator(SEL_SEND).first)
    except Exception:
        page.keyboard.press("Enter")


MIN_ANSWER_CHARS = 40
PLACEHOLDERS = ("thinking", "thought", "searching", "analyzing", "analysing",
                "working on it", "reasoning")


def _is_real_answer(text):
    """Filter out ChatGPT's transient status text.

    While it works, ChatGPT parks a short placeholder like "Thinking…" in the
    assistant bubble. That text does not change between polls and the stop
    button can flicker off, which used to look exactly like a finished answer —
    so we returned the placeholder and parsed zero prompts out of it.
    """
    t = (text or "").strip()
    if len(t) < MIN_ANSWER_CHARS:
        return False
    return not any(t.lower().startswith(p) for p in PLACEHOLDERS)


def wait_for_answer(page, timeout_s=240, want=0):
    """Return the last assistant message once it has finished arriving.

    The stop button is NOT a reliable finished signal — ChatGPT often leaves it
    on screen after the text is complete, which used to stall us here for the
    whole timeout. So the answer counts as done when the text stops changing,
    and immediately once all `want` prompts are parseable out of it.
    """
    deadline = time.time() + timeout_s
    # Let the reply start, so we don't read the previous message.
    page.wait_for_timeout(3000)
    last_text, stable = "", 0
    while time.time() < deadline:
        streaming = page.locator(SEL_STOP).count() > 0
        text = page.evaluate(
            """() => {
                const e = [...document.querySelectorAll('[data-message-author-role="assistant"]')];
                return e.length ? e[e.length - 1].innerText : '';
            }"""
        ) or ""
        stable = stable + 1 if (text and text == last_text) else 0
        last_text = text

        if _is_real_answer(text):
            # Everything we asked for is on screen and the text has settled.
            if want and stable >= 1 and len(parse_prompts(text, want)) >= want:
                return text
            # Finished streaming and settled.
            if not streaming and stable >= 1:
                return text
            # Unchanged for ~8s — treat a stuck stop button as finished.
            if stable >= 4:
                return text
        page.wait_for_timeout(2000)
    print("    ! ChatGPT answer did not settle in time; using what is on screen")
    return last_text


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
def parse_prompts(text, want=3):
    """Pull the three prompts out of ChatGPT's answer."""
    if not text:
        return []
    parts = re.split(r"=+\s*PROMPT\s*\d+\s*=+", text, flags=re.IGNORECASE)
    out = [p.strip() for p in parts[1:] if p.strip()]
    if len(out) < want:
        # Fallback: a numbered list ("1." / "1)" / "Prompt 1:") at line start.
        chunks = re.split(r"(?m)^\s*(?:prompt\s*)?\d+\s*[\.\):-]\s*", text,
                          flags=re.IGNORECASE)
        cand = [c.strip() for c in chunks[1:] if len(c.strip()) > 40]
        if len(cand) >= len(out):
            out = cand
    cleaned = []
    for p in out[:want]:
        p = re.sub(r"^[`\"'*\s]+|[`\"'*\s]+$", "", p)
        p = re.sub(r"\n{3,}", "\n\n", p)
        if p:
            cleaned.append(p)
    return cleaned


def fallback_prompts(want=3):
    base = config.IMAGE_PROMPT
    return [f"{base}\n\nSCENE FOR THIS IMAGE: {scene}"
            for scene in config.FALLBACK_SCENES[:want]]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def prompts_path(pdir: Path) -> Path:
    return pdir / "gemini_prompts.json"


def load_prompts(pdir: Path):
    f = prompts_path(pdir)
    if not f.exists():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return [p for p in (data.get("prompts") or []) if str(p).strip()]
    except Exception:
        return []


def run(cdp_port=9223, overwrite=False, want=0):
    want = want or config.MAX_IMAGES_PER_PRODUCT
    product_dirs = sorted(d for d in config.DATA_DIR.iterdir() if d.is_dir())
    if not product_dirs:
        print("No product folders in data/. Run scrape.py first.")
        return

    todo = []
    for pdir in product_dirs:
        original = pdir / "images" / "original"
        if not original.exists():
            continue
        if len(load_prompts(pdir)) >= want and not overwrite:
            print(f"[{pdir.name}] prompts already saved, skipping")
            continue
        photos = sorted(f for f in original.iterdir() if f.suffix.lower() in VALID_EXT)
        if photos:
            todo.append((pdir, photos))

    if not todo:
        print("Nothing to do — every product already has prompts.")
        return

    with sync_playwright() as p:
        browser, page = connect(p, cdp_port)
        if not signed_in(page):
            return

        for pdir, photos in todo:
            print(f"[{pdir.name}] asking ChatGPT for {want} prompt(s) "
                  f"from {len(photos)} photo(s)...")
            prompts = []
            try:
                start_new_chat(page)
                upload_photos(page, photos)
                send_prompt(page, config.CHATGPT_PROMPT_REQUEST)
                print(f"    waiting for ChatGPT ({want} prompt(s))...")
                started = time.time()
                answer = wait_for_answer(page, want=want)
                print(f"    answer received after {time.time() - started:.0f}s")
                prompts = parse_prompts(answer, want)
                if not prompts:
                    print("    ! could not parse any prompt from the answer")
            except Exception as e:
                print(f"    ! error: {e}")

            source = "chatgpt"
            if len(prompts) < want:
                filler = fallback_prompts(want)[len(prompts):want]
                if filler:
                    print(f"    using {len(filler)} built-in fallback prompt(s)")
                    source = "chatgpt+fallback" if prompts else "fallback"
                prompts = prompts + filler

            prompts_path(pdir).write_text(
                json.dumps({"source": source, "prompts": prompts[:want]},
                           indent=2, ensure_ascii=False),
                encoding="utf-8")
            print(f"    ✓ saved {len(prompts[:want])} prompt(s) -> gemini_prompts.json")
            page.wait_for_timeout(1500)

        # NEVER close the browser here — it is your real Chrome.
        print("\nDone writing prompts.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Ask ChatGPT for per-product Gemini prompts.")
    ap.add_argument("--cdp-port", type=int, default=9223)
    ap.add_argument("--overwrite", action="store_true",
                    help="Regenerate even if gemini_prompts.json already exists")
    ap.add_argument("--count", type=int, default=0,
                    help="How many prompts to ask for (0 = config default)")
    args = ap.parse_args()
    run(args.cdp_port, args.overwrite, args.count)
