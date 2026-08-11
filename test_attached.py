r"""
Is it the automation, or is it the debugger connection?

Every manual success so far happened after the test script had exited — that is,
with no DevTools client attached. Every failure happened while Playwright was
attached. Input method made no difference (protocol input, humanised typing and
real Windows keystrokes all failed), which points at the connection rather than
the typing.

This isolates it. The script prepares the chat and types the prompt, then leaves
the debugger ATTACHED and asks you to press Send yourself.

    Send clicked by hand, debugger attached -> FAILS  => the connection is the trigger
    Send clicked by hand, debugger attached -> WORKS  => the connection is fine

Run:  venv\Scripts\python.exe -u test_attached.py
"""
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

import automate_gemini as ag
import config

WAIT_FOR_CLICK = 90     # seconds you get to press Send
WATCH_AFTER = 150       # seconds to watch for the image afterwards


def main():
    product = next((d for d in sorted(config.DATA_DIR.iterdir())
                    if d.is_dir() and (d / "images" / "original").exists()), None)
    if not product:
        print("No scraped product in data/. Run the scrape step first.")
        return 1
    photos = sorted(p for p in (product / "images" / "original").iterdir()
                    if p.suffix.lower() in ag.VALID_EXT)
    pf = product / "gemini_prompts.json"
    prompt = json.loads(pf.read_text(encoding="utf-8"))["prompts"][0] \
        if pf.exists() else "Recreate this product photo on a plain white background, 1000x1000 pixels."

    with sync_playwright() as p:
        browser, page = ag.connect(p, 9223)
        ag.start_new_chat(page)
        print(f"Uploading {len(photos)} photo(s)...")
        ag.upload_photo(page, photos)
        print(f"{ag.attachment_count(page)} attached.")

        # Put the prompt in the box but DO NOT send it.
        composer = page.locator(ag.SEL_COMPOSER).first
        composer.click()
        page.keyboard.insert_text(prompt)
        baseline = ag.count_ai_images(page)

        print("\n" + "=" * 68)
        print("  The prompt is in the box. The debugger is STILL ATTACHED.")
        print(f"  Now click Send YOURSELF. You have {WAIT_FOR_CLICK} seconds.")
        print("=" * 68 + "\n")

        sent_at = None
        deadline = time.time() + WAIT_FOR_CLICK
        while time.time() < deadline:
            time.sleep(2)
            if page.get_by_role("button", name=ag.SEL_STOP).count() > 0:
                sent_at = time.time()
                print("Sent — watching for the image...")
                break
            left = int(deadline - time.time())
            if left % 10 < 2:
                print(f"  waiting for your click... {left}s left")

        if not sent_at:
            print("You did not click Send in time; nothing to measure.")
            return 1

        end = sent_at + WATCH_AFTER
        while time.time() < end:
            time.sleep(2)
            imgs = ag.count_ai_images(page)
            if imgs > baseline:
                print("\nRESULT: IMAGE GENERATED with the debugger attached.")
                print("So the connection is NOT the trigger — the difference is")
                print("something about how the automation sends, not the attach.")
                return 0
            err = ag.last_reply_error(page)
            if err:
                print(f"  Gemini: {err[:90]}")
        print("\nRESULT: NO IMAGE, even though YOU clicked Send.")
        print("The only difference from your working manual runs is that the")
        print("debugger was attached — that is the trigger, and the fix is to")
        print("detach while Gemini generates.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
