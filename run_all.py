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
import automate_gemini
import generate_listing

CDP_PORT = 9222
CHROME_PROFILE = os.path.expandvars(r"%USERPROFILE%\chrome-gemini-profile")
CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
]


def chrome_is_up(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.5)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except Exception:
            return False


def ensure_chrome() -> bool:
    """If the debug Chrome isn't up, launch the chrome-gemini-profile on 9222."""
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

    print("\n========== STEP 2: RECREATE IMAGES (Gemini website) ==========")
    if not ensure_chrome():
        print("Sign into Gemini + Etsy in the Chrome window, then run again.")
        sys.exit(1)

    automate_gemini.run(CDP_PORT, 0)  # 0 = use config default (first 3 photos per product)

    print("\n========== STEP 3: GENERATE LISTINGS (Gemini website) ==========")
    generate_listing.run(CDP_PORT)

    print("\n========== STEP 4: CREATE ETSY DRAFTS (browser-harness) ==========")
    # etsy_listing.py needs the browser-harness runtime (its helpers), so we
    # pipe it into the browser-harness CLI instead of importing it.
    src = Path(__file__).with_name("etsy_listing.py").read_text(encoding="utf-8")
    # Strip any stray SLUG from the environment so step 4 always does the full
    # "all pending products" loop (a leftover SLUG would force one folder).
    child_env = {k: v for k, v in os.environ.items() if k != "SLUG"}
    try:
        subprocess.run("browser-harness", input=src, text=True, shell=True,
                       env=child_env, check=False)
    except FileNotFoundError:
        print("browser-harness CLI not found on PATH. Run step 4 manually:\n"
              "  Get-Content .\\etsy_listing.py -Raw | browser-harness")
