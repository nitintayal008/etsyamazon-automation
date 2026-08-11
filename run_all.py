"""
Runs the whole pipeline with ONE command:
    1. scrape every Amazon link in links.csv
    2. recreate all photos through the Gemini website
    3. generate title/description/tags
    4. create Etsy drafts (via browser-harness)

BEFORE running this, start Chrome once:
    - Double-click start_chrome.bat
    - (First time) sign into your Google account / Gemini in that window
    - Leave the window open

Then run:
    venv\\Scripts\\python.exe run_all.py
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import scrape
import chatgpt_prompts
import automate_gemini
import generate_listing

CDP_PORT = 9223        # Gemini steps: the dedicated chrome-gemini-profile window
# Etsy step: defaults to your everyday Chrome (chrome://inspect toggle, port
# 9222) so the draft is created in the browser you are already signed into.
ETSY_CDP_PORT = int(os.environ.get("ETSY_CDP_PORT", "9222"))
CHROME_PROFILE = os.path.expandvars(r"%USERPROFILE%\chrome-gemini-profile")
CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
]


def chrome_is_up(port: int) -> bool:
    """True only if a real DevTools endpoint answers — a bare open socket is not
    enough, since a stray process can hold the port and reply 404."""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
            return "webSocketDebuggerUrl" in json.loads(r.read().decode("utf-8"))
    except Exception:
        return False


def ensure_chrome() -> bool:
    """If the debug Chrome isn't up, launch the chrome-gemini-profile on CDP_PORT."""
    if chrome_is_up(CDP_PORT):
        return True
    exe = next((p for p in CHROME_CANDIDATES if os.path.exists(p)), None)
    if not exe:
        print("Could not find chrome.exe. Install Chrome or start it manually via start_chrome.bat.")
        return False
    print("Debug Chrome not running — starting it on port 9222...")
    subprocess.Popen(
        [exe, f"--remote-debugging-port={CDP_PORT}",
         f"--user-data-dir={CHROME_PROFILE}",
         "--disable-extensions", "--no-first-run", "--no-default-browser-check",
         "https://gemini.google.com/app"],
        creationflags=0x00000008,  # DETACHED_PROCESS — survives after this script
    )
    for _ in range(25):
        if chrome_is_up(CDP_PORT):
            print("Chrome is up.")
            time.sleep(2)  # let the page settle
            return True
        time.sleep(1)
    print("Chrome did not open a debug port in time.")
    return False


if __name__ == "__main__":
    print("========== STEP 1: SCRAPE ==========")
    scrape.main()

    print("\n========== STEP 2: WRITE IMAGE PROMPTS (ChatGPT website) ==========")
    if not ensure_chrome():
        print("Sign into ChatGPT + Gemini in the Chrome window, then run again.")
        sys.exit(1)

    chatgpt_prompts.run(CDP_PORT)

    print("\n========== STEP 3: RECREATE IMAGES (Gemini website) ==========")
    automate_gemini.run(CDP_PORT, 0)  # 0 = use config default (3 prompts per product)

    print("\n========== STEP 4: GENERATE LISTINGS (Gemini website) ==========")
    generate_listing.run(CDP_PORT)

    print("\n========== STEP 5: CREATE ETSY DRAFTS (browser harness) ==========")
    # etsy_listing.py needs the browser-harness runtime (its helpers), so we
    # pipe it into the browser-harness CLI instead of importing it.
    src = Path(__file__).with_name("etsy_listing.py").read_text(encoding="utf-8")
    # Strip any stray SLUG from the environment so step 4 always does the full
    # "all pending products" loop (a leftover SLUG would force one folder).
    child_env = {k: v for k, v in os.environ.items() if k != "SLUG"}
    child_env["ETSY_ROOT"] = str(Path(__file__).parent)
    child_env["CDP_PORT"] = str(ETSY_CDP_PORT)
    child_env["PYTHONIOENCODING"] = "utf-8"
    harness = Path(__file__).with_name("browser_harness.py")
    subprocess.run([sys.executable, "-u", str(harness)], input=src, text=True,
                   encoding="utf-8", errors="replace", env=child_env, check=False)
