r"""
Human-like interaction helpers.

Gemini stopped generating images for the automation while the same account
worked fine by hand, and the browser fingerprint was clean (navigator.webdriver
false, no automation properties, normal UA). What was left was behaviour:

    page.keyboard.insert_text(prompt)   # 900 chars, ZERO key events
    click Send 500 ms later             # no mouse movement, machine timing

Real people generate key events, move the mouse before clicking, pause at
irregular intervals, and paste long text instead of materialising it. These
helpers do that. They cost a few seconds per prompt — worth it against being
silently refused.
"""
import random
import time

# Typing speed per character, seconds. Real typing is uneven.
FAST_KEY = (0.02, 0.07)
SLOW_KEY = (0.08, 0.22)      # occasional hesitation
# Text longer than this is pasted rather than typed out in full.
PASTE_OVER = 220
# How much of a long prompt to actually type before pasting the rest.
TYPE_LEAD_IN = (12, 30)


def pause(low=0.4, high=1.4):
    """Sleep for an irregular, human-ish interval."""
    time.sleep(random.uniform(low, high))


def move_and_click(page, locator, settle=True):
    """Move the pointer across the page, then click — not a teleport-click."""
    try:
        box = locator.bounding_box()
    except Exception:
        box = None
    if not box:
        locator.click()
        return
    tx = box["x"] + box["width"] * random.uniform(0.35, 0.65)
    ty = box["y"] + box["height"] * random.uniform(0.35, 0.65)
    # A couple of waypoints on the way there.
    for i in range(random.randint(2, 4)):
        page.mouse.move(tx + random.uniform(-140, 140),
                        ty + random.uniform(-90, 90),
                        steps=random.randint(4, 12))
        time.sleep(random.uniform(0.03, 0.12))
    page.mouse.move(tx, ty, steps=random.randint(8, 20))
    if settle:
        pause(0.15, 0.5)
    page.mouse.click(tx, ty)


def type_text(page, text):
    """Type with uneven rhythm and the odd hesitation."""
    for ch in text:
        page.keyboard.type(ch)
        low, high = SLOW_KEY if random.random() < 0.06 else FAST_KEY
        time.sleep(random.uniform(low, high))


def set_clipboard(page, text):
    """Put text on the clipboard from inside the page."""
    try:
        page.evaluate("t => navigator.clipboard.writeText(t)", text)
        return True
    except Exception:
        return False


def enter_text(page, text):
    """Put `text` into the focused editor the way a person would.

    Short text is typed. Long text is pasted — which is what a human does with
    a paragraph-long prompt — after typing a few characters first, so the field
    still sees real key events.
    """
    if len(text) <= PASTE_OVER:
        type_text(page, text)
        return "typed"

    lead = text[:random.randint(*TYPE_LEAD_IN)]
    rest = text[len(lead):]
    type_text(page, lead)
    pause(0.2, 0.6)

    if set_clipboard(page, rest):
        pause(0.2, 0.5)
        page.keyboard.press("Control+V")
        pause(0.4, 1.0)
        return "typed+pasted"

    # Clipboard blocked — fall back to real keystrokes, in bursts with breaks.
    for i in range(0, len(rest), 90):
        type_text(page, rest[i:i + 90])
        pause(0.15, 0.5)
    return "typed (clipboard unavailable)"


def read_pause(text_len):
    """A person glances over what they pasted before sending."""
    pause(0.8, 1.6 + min(3.0, text_len / 600))


def between_requests(low=8.0, high=20.0):
    """Idle gap between two generations, so requests are not machine-cadenced."""
    time.sleep(random.uniform(low, high))
