r"""
Does the pyautogui click actually produce an image? Clean test — DO NOT TOUCH
THE MOUSE OR KEYBOARD while it runs.

Earlier runs were contaminated: the script sat waiting for an image while a
human sent the prompt by hand, so the download looked like an automated success
when it was not. This test proves who did what by never leaving room for a
manual rescue — if you do not intervene, whatever happens is the click's doing.

Run:  venv\Scripts\python.exe -u test_os_send.py
"""
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

import automate_gemini as ag
import config
import os_input

WATCH = 200


def main():
    if not os_input.AVAILABLE:
        print(f"pyautogui unavailable: {os_input.IMPORT_ERROR}")
        return 1

    product = next((d for d in sorted(config.DATA_DIR.iterdir())
                    if d.is_dir() and (d / "images" / "original").exists()), None)
    if not product:
        print("No scraped product in data/.")
        return 1
    photos = sorted(p for p in (product / "images" / "original").iterdir()
                    if p.suffix.lower() in ag.VALID_EXT)
    pf = product / "gemini_prompts.json"
    prompt = json.loads(pf.read_text(encoding="utf-8"))["prompts"][0] if pf.exists() \
        else "Recreate this product photo on a plain white background, 1000x1000."

    print(f"Product: {product.name} | {len(photos)} photo(s)")
    print("HANDS OFF the mouse and keyboard from here on.\n")

    with sync_playwright() as p:
        browser, page = ag.connect(p, 9223)
        ag.start_new_chat(page)
        ag.upload_photo(page, photos)          # includes the settle wait
        print(f"{ag.attachment_count(page)} attached")

        page.locator(ag.SEL_COMPOSER).first.click()
        page.keyboard.insert_text(prompt)
        baseline = ag.count_ai_images(page)

        print("Clicking Send with the REAL mouse...")
        try:
            os_input.click_send_verified(
                page, page.get_by_role("button", name=ag.SEL_SEND).first,
                ag.SEL_COMPOSER)
            print("The click registered — the message was sent by the automation.")
        except Exception as e:
            print(f"VERDICT: the click never sent the message: {e}")
            return 1

        t0 = time.time()
        while time.time() - t0 < WATCH:
            time.sleep(3)
            if ag.count_ai_images(page) > baseline:
                print(f"\nVERDICT: IMAGE GENERATED from the automated click "
                      f"({time.time() - t0:.0f}s).")
                print("The pyautogui click is a valid send — leave "
                      "USE_OS_SEND = True.")
                return 0
            err = ag.last_reply_error(page)
            if err:
                print(f"  {int(time.time() - t0):3d}s  Gemini: {err[:80]}")

        print("\nVERDICT: NO IMAGE from the automated click, though the message "
              "did send.")
        print("A real click by hand works and this one does not, so Windows-level"
              " injected input is being treated differently.")
        print("Set ASSISTED_SEND = True in config.py to click Send yourself, or "
              "move the image step to the Gemini API.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
