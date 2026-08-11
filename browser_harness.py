r"""
Local stand-in for the private `browser-harness` CLI the project was written
against.

It attaches to the already-signed-in debug Chrome (the one start_chrome.bat
opens), injects the helper functions that etsy_listing.py expects to already
exist, and executes the script it is given.

    python browser_harness.py etsy_listing.py
    Get-Content .\etsy_listing.py -Raw | python browser_harness.py

Helpers provided: js, wait, new_tab, goto, upload_file, fill_input, type_text,
press_key, click_at_xy, capture_screenshot.
"""
import argparse
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parent
DEFAULT_PORT = 9223

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass


USER_DATA_DIRS = [
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data"),
    os.path.expandvars(r"%USERPROFILE%\chrome-gemini-profile"),
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome Beta\User Data"),
]


def resolve_cdp_endpoint(port):
    """Return a URL Playwright can attach to.

    A Chrome started with --remote-debugging-port serves /json/version, so the
    plain http URL is enough. Chrome's newer 'Allow remote debugging for this
    browser instance' toggle (chrome://inspect) serves NO discovery endpoints —
    every /json path 404s and '/' rejects with 403. For that one the browser
    websocket path lives in the profile's DevToolsActivePort file.
    """
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
            json.loads(r.read().decode("utf-8"))
        return f"http://127.0.0.1:{port}"
    except Exception:
        pass

    dirs = [os.environ["CHROME_USER_DATA_DIR"]] if os.environ.get("CHROME_USER_DATA_DIR") \
        else USER_DATA_DIRS
    for d in dirs:
        f = Path(d) / "DevToolsActivePort"
        if not f.exists():
            continue
        lines = f.read_text(encoding="utf-8").splitlines()
        if len(lines) >= 2 and lines[0].strip() == str(port):
            return f"ws://127.0.0.1:{port}{lines[1].strip()}"
    return None


class Session:
    """Holds the page the helpers act on; new_tab() swaps it."""

    def __init__(self, context):
        self.context = context
        self.page = context.pages[0] if context.pages else context.new_page()


def build_helpers(sess):
    def js(expression):
        """Evaluate a JS expression in the page and return its value."""
        return sess.page.evaluate(expression)

    def wait(seconds):
        sess.page.wait_for_timeout(float(seconds) * 1000)

    def goto(url):
        sess.page.goto(url, wait_until="domcontentloaded")
        sess.page.bring_to_front()

    def new_tab(url=None):
        sess.page = sess.context.new_page()
        if url:
            sess.page.goto(url, wait_until="domcontentloaded")
        sess.page.bring_to_front()
        return sess.page

    def upload_file(selector, paths):
        if isinstance(paths, (str, Path)):
            paths = [paths]
        sess.page.set_input_files(selector, [str(p) for p in paths])

    def pick_files(paths, open_button="Upload & tools", menu_item="Upload files"):
        """Attach files through a menu that only creates its <input type=file>
        once opened — Gemini's uploader works that way, so upload_file() alone
        cannot find anything to set."""
        if isinstance(paths, (str, Path)):
            paths = [paths]
        sess.page.keyboard.press("Escape")
        sess.page.get_by_role("button", name=open_button).first.click()
        sess.page.wait_for_timeout(800)
        with sess.page.expect_file_chooser() as fc:
            sess.page.get_by_role("menuitem", name=menu_item).first.click()
        fc.value.set_files([str(p) for p in paths])
        return len(paths)

    def click_role(role, name):
        sess.page.get_by_role(role, name=name).first.click()

    def count_role(role, name):
        return sess.page.get_by_role(role, name=name).count()

    def expect_download(trigger_role, trigger_name, dest):
        """Click something that downloads, and save the file."""
        with sess.page.expect_download(timeout=60000) as di:
            sess.page.get_by_role(trigger_role, name=trigger_name).last.click()
        di.value.save_as(str(dest))
        return str(dest)

    def fill_input(selector, value):
        sess.page.fill(selector, str(value))

    def type_text(text, delay=30):
        sess.page.keyboard.type(str(text), delay=delay)

    def press_key(key):
        sess.page.keyboard.press(key)

    def click_at_xy(x, y):
        sess.page.mouse.click(float(x), float(y))

    def capture_screenshot(path=None):
        path = str(path or (ROOT / "harness_screenshot.png"))
        sess.page.screenshot(path=path)
        return path

    return {
        "js": js, "wait": wait, "goto": goto, "new_tab": new_tab,
        "upload_file": upload_file, "fill_input": fill_input,
        "type_text": type_text, "press_key": press_key,
        "click_at_xy": click_at_xy, "capture_screenshot": capture_screenshot,
        "pick_files": pick_files, "click_role": click_role,
        "count_role": count_role, "expect_download": expect_download,
        "page": sess.page,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script", nargs="?", help="script to run; omit to read stdin")
    ap.add_argument("--cdp-port", type=int,
                    default=int(os.environ.get("CDP_PORT", DEFAULT_PORT)))
    args = ap.parse_args()

    if args.script:
        src = Path(args.script).read_text(encoding="utf-8")
    else:
        # Read stdin as bytes: the console default (cp1252 on Windows) mangles
        # UTF-8 source into surrogates that compile() then rejects.
        src = sys.stdin.buffer.read().decode("utf-8")
    if not src.strip():
        print("browser_harness: nothing to run (empty script).")
        return 1

    # etsy_listing.py imports db and reads settings.json relative to ROOT.
    os.environ.setdefault("ETSY_ROOT", str(ROOT))

    endpoint = resolve_cdp_endpoint(args.cdp_port)
    if not endpoint:
        print(f"No debuggable Chrome found on port {args.cdp_port}.\n"
              "Either run start_chrome.bat, or in the Chrome you want to use open\n"
              "chrome://inspect/#remote-debugging and tick 'Allow remote debugging\n"
              "for this browser instance'.")
        return 1

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(endpoint, timeout=30000)
        except Exception as e:
            print(f"Could not attach to Chrome at {endpoint}: {e}")
            return 1
        print(f"Attached to Chrome at {endpoint}")

        context = browser.contexts[0] if browser.contexts else browser.new_context()
        sess = Session(context)
        env = {"__name__": "__main__", "__file__": args.script or "<stdin>"}
        env.update(build_helpers(sess))
        try:
            exec(compile(src, args.script or "<harness>", "exec"), env)
        finally:
            browser.close()   # detaches CDP; leaves the Chrome window open
    return 0


if __name__ == "__main__":
    sys.exit(main())
