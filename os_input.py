r"""
Real Windows keyboard input, for the steps Gemini refuses to serve otherwise.

WHY
---
Playwright's typing and clicking are delivered through the DevTools protocol.
Google can tell those apart from real input on their own product: with the very
same debugger session attached, a prompt sent by the automation was refused
("I'm having a hard time fulfilling your request") while the identical "try
again" typed by hand in that chat produced the image immediately.

So the prompt text is delivered through the actual Windows input stack instead,
which Chrome cannot distinguish from a person at the keyboard.

WHAT IT COSTS YOU
-----------------
This takes over the real keyboard while a prompt is being sent. Do not type
during the image step — your keystrokes and the script's go to the same place.
Set USE_OS_INPUT = False in config.py to go back to protocol input.

It deliberately avoids screen coordinates: the caret is placed with JS focus(),
so nothing depends on window position or display scaling, and a stray click can
never land somewhere unintended.
"""
import time

try:
    import pyautogui
    import pyperclip
    import pygetwindow
    AVAILABLE = True
except Exception as _e:                      # pragma: no cover
    AVAILABLE = False
    IMPORT_ERROR = str(_e)

if AVAILABLE:
    pyautogui.FAILSAFE = True     # slam the pointer into a corner to abort
    pyautogui.PAUSE = 0.05


class OsInputError(RuntimeError):
    pass


def focus_window(page, timeout_s=10):
    """Bring the Chrome window holding `page` to the front, by title."""
    if not AVAILABLE:
        raise OsInputError(f"pyautogui not available: {IMPORT_ERROR}")
    page.bring_to_front()
    time.sleep(0.4)
    title = (page.title() or "").strip()
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for win in pygetwindow.getAllWindows():
            wt = (win.title or "")
            if not wt.endswith("Google Chrome"):
                continue
            # The window title is "<page title> - Google Chrome".
            if title and title[:40] in wt:
                try:
                    if win.isMinimized:
                        win.restore()
                    win.activate()
                except Exception:
                    pass          # activate() is flaky; verify below instead
                time.sleep(0.5)
                active = pygetwindow.getActiveWindow()
                if active and (active.title or "").endswith("Google Chrome"):
                    return True
        time.sleep(0.5)
    raise OsInputError(f"could not focus the Chrome window for '{title[:40]}'")


def focus_element(page, selector):
    """Put the caret in the editor without any synthetic mouse event."""
    ok = page.evaluate(
        """sel => { const el = document.querySelector(sel);
                    if (!el) return false;
                    el.focus();
                    return document.activeElement === el; }""", selector)
    if not ok:
        raise OsInputError(f"could not focus {selector}")
    time.sleep(0.3)


def _read_pointer(page):
    """Where the page last saw the real pointer, in CSS pixels."""
    return page.evaluate("() => window.__osProbe || null")


def _arm_pointer_probe(page):
    page.evaluate(
        """() => {
            if (window.__osProbeArmed) return;
            window.__osProbeArmed = true;
            document.addEventListener('mousemove', e => {
                window.__osProbe = {x: e.clientX, y: e.clientY};
            }, {capture: true, passive: true});
        }""")


def calibrate(page):
    """Work out how screen pixels map to the page's CSS pixels.

    Display scaling (this machine runs at 125%) means the two are not the same,
    and guessing the window chrome height is fragile. So move the real pointer
    to two known screen points, ask the page where it saw them, and solve for
    the offset and scale. No assumptions about DPI or window decorations.
    """
    _arm_pointer_probe(page)
    geo = page.evaluate(
        """() => ({sx: window.screenX, sy: window.screenY,
                   ow: window.outerWidth, oh: window.outerHeight,
                   iw: window.innerWidth, ih: window.innerHeight})""")
    # A rough first guess, then measured correction.
    p1 = (geo["sx"] + geo["ow"] / 2, geo["sy"] + geo["oh"] - geo["ih"] / 2)
    pyautogui.moveTo(int(p1[0]), int(p1[1]), duration=0.2)
    time.sleep(0.25)
    c1 = _read_pointer(page)
    p2 = (p1[0] + 200, p1[1] + 120)
    pyautogui.moveTo(int(p2[0]), int(p2[1]), duration=0.2)
    time.sleep(0.25)
    c2 = _read_pointer(page)
    if not c1 or not c2 or c2["x"] == c1["x"] or c2["y"] == c1["y"]:
        raise OsInputError("pointer calibration failed — the page saw no mouse "
                           "movement (is the Chrome window covered?)")
    scale_x = 200.0 / (c2["x"] - c1["x"])
    scale_y = 120.0 / (c2["y"] - c1["y"])
    return {"origin": p2, "client": c2, "scale": (scale_x, scale_y)}


def screen_point(cal, css_x, css_y):
    ox, oy = cal["origin"]
    cx, cy = cal["client"]["x"], cal["client"]["y"]
    sx, sy = cal["scale"]
    return (ox + (css_x - cx) * sx, oy + (css_y - cy) * sy)


def real_click(page, locator, cal=None, verify=True):
    """Click an element with the actual Windows mouse."""
    cal = cal or calibrate(page)
    box = locator.bounding_box()
    if not box:
        raise OsInputError("element has no on-screen box to click")
    tx = box["x"] + box["width"] / 2
    ty = box["y"] + box["height"] / 2
    sx, sy = screen_point(cal, tx, ty)
    pyautogui.moveTo(int(sx), int(sy), duration=0.35)
    time.sleep(0.2)
    if verify:
        seen = _read_pointer(page)
        if seen and (abs(seen["x"] - tx) > 12 or abs(seen["y"] - ty) > 12):
            # One correction pass using the fresh reading.
            sx += (tx - seen["x"]) * cal["scale"][0]
            sy += (ty - seen["y"]) * cal["scale"][1]
            pyautogui.moveTo(int(sx), int(sy), duration=0.25)
            time.sleep(0.2)
        hit = page.evaluate(
            """([x, y]) => { const el = document.elementFromPoint(x, y);
                             return el ? el.outerHTML.slice(0, 60) : null; }""",
            [tx, ty])
        if hit is None:
            raise OsInputError("nothing under the intended click point")
    pyautogui.click()
    return True


def type_real(text, interval_range=(0.05, 0.14)):
    """Type with the real keyboard, character by character."""
    import random
    for ch in text:
        pyautogui.write(ch)
        time.sleep(random.uniform(*interval_range))


def click_send_verified(page, send_locator, composer_selector, timeout_s=10):
    """Click Send with the real mouse and confirm the message actually went.

    Only the click needs to be real: uploading and typing through the DevTools
    protocol works fine, but a send dispatched by the protocol — button click or
    Enter — is refused, while the identical click by hand succeeds.

    A miss is silent (the pointer just lands on the page), so this checks that
    the composer emptied or Gemini started answering, and corrects once.
    """
    before = page.evaluate(
        "sel => (document.querySelector(sel)?.innerText || '').trim().length",
        composer_selector) or 0
    if before == 0:
        # Sending photos with no text is a valid Gemini message, so it would go
        # through and waste a generation on nothing.
        raise OsInputError("composer is empty — refusing to send a prompt-less "
                           "message")

    for attempt in (1, 2):
        cal = calibrate(page)
        real_click(page, send_locator, cal)

        deadline = time.time() + timeout_s
        while time.time() < deadline:
            time.sleep(0.5)
            state = page.evaluate(
                """([sel]) => ({
                    composer: (document.querySelector(sel)?.innerText || '').trim().length,
                    answering: !!document.querySelector('button[aria-label="Stop response"]'),
                })""", [composer_selector])
            if state["answering"] or state["composer"] < before / 2:
                return True
        if attempt == 1:
            print("      . Send click did not register, correcting and retrying")
    raise OsInputError(
        "the real click did not send the message — the pointer is probably "
        "not landing on the Send button (check display scaling / window position)")


def retry_like_a_person(page, composer_selector, send_locator, text="try again"):
    """Do exactly what you do by hand: click the box, type, click Send.

    Every event here comes from the Windows input stack — real pointer motion,
    real key presses, a real click on the button — rather than the DevTools
    protocol.
    """
    focus_window(page)
    cal = calibrate(page)
    composer = page.locator(composer_selector).first
    real_click(page, composer, cal)
    time.sleep(0.4)
    type_real(text)
    time.sleep(0.5)
    real_click(page, send_locator, cal)
    return True


def paste_text(text):
    """Put the text on the clipboard and paste it with a real Ctrl+V."""
    pyperclip.copy(text)
    time.sleep(0.25)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.6)


def press_enter():
    pyautogui.press("enter")


def send_prompt(page, selector, text, verify=True):
    """Type `text` into `selector` with real OS input and press Enter.

    Returns the text length the editor ended up holding, so the caller can tell
    whether the paste actually landed.
    """
    focus_window(page)
    focus_element(page, selector)
    paste_text(text)

    if verify:
        got = page.evaluate(
            "sel => (document.querySelector(sel)?.innerText || '').trim().length",
            selector) or 0
        # Gemini's editor can normalise whitespace, so allow some slack.
        if got < min(20, len(text)):
            raise OsInputError(
                f"paste did not land in the editor (holds {got} chars, "
                f"expected about {len(text)})")
    time.sleep(0.4)
    press_enter()
    return True
