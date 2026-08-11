r"""
Check that the real mouse lands on Gemini's Send button — WITHOUT clicking.

The send has to come from a real click (see config.USE_OS_SEND), and a miss is
silent: the pointer just lands on the page and nothing sends. This moves the
pointer to where the code thinks Send is, then asks the page what is actually
under it. Nothing is clicked, so it is safe to run at any time.

Run:  venv\Scripts\python.exe -u test_os_click.py
"""
from playwright.sync_api import sync_playwright

import automate_gemini as ag
import os_input


def main():
    if not os_input.AVAILABLE:
        print(f"pyautogui unavailable: {os_input.IMPORT_ERROR}")
        return 1

    with sync_playwright() as p:
        browser, page = ag.connect(p, 9223)
        os_input.focus_window(page)

        cal = os_input.calibrate(page)
        print(f"scale  : x={cal['scale'][0]:.3f}  y={cal['scale'][1]:.3f} "
              f"(1.000 means screen pixels match CSS pixels)")

        send = page.get_by_role("button", name=ag.SEL_SEND).first
        if send.count() == 0:
            print("No Send button on screen — type something into Gemini's box "
                  "first (it only appears when there is text or an attachment).")
            return 1

        box = send.bounding_box()
        tx = box["x"] + box["width"] / 2
        ty = box["y"] + box["height"] / 2
        sx, sy = os_input.screen_point(cal, tx, ty)
        print(f"Send button at CSS ({tx:.0f}, {ty:.0f}) -> screen ({sx:.0f}, {sy:.0f})")

        os_input.pyautogui.moveTo(int(sx), int(sy), duration=0.4)
        os_input.time.sleep(0.4)

        seen = os_input._read_pointer(page)
        under = page.evaluate(
            """([x, y]) => { const el = document.elementFromPoint(x, y);
                             if (!el) return 'nothing';
                             const b = el.closest('button');
                             return (b ? 'BUTTON ' + (b.getAttribute('aria-label') || '?')
                                       : el.tagName + '.' + (el.className || '').slice(0, 30)); }""",
            [tx, ty])
        print(f"page saw pointer at: {seen}")
        print(f"element under it   : {under}")

        if seen and abs(seen["x"] - tx) <= 12 and abs(seen["y"] - ty) <= 12:
            print("\nOK — the real pointer lands where the code aims. "
                  "Real-click sending will work.")
        else:
            print("\nMISMATCH — the pointer is not landing on target, so the "
                  "click would miss and nothing would send.\n"
                  "Send me the three lines above and I will fix the mapping.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
