@echo off
REM ============================================================
REM  Opens a CLEAN, dedicated Chrome that the automation attaches to.
REM  - Separate profile (chrome-gemini-profile): does NOT touch your
REM    normal Chrome or your everyday browsing.
REM  - --disable-extensions: no extension background workers, which keeps
REM    the automation connection fast and reliable.
REM  - Debug port 9222 so automate_gemini.py can control THIS window.
REM
REM  FIRST TIME: sign into your Google account and open Gemini in the
REM  window that appears. It stays signed in for next time.
REM
REM  IMPORTANT: only run this ONCE. If a debug Chrome is already open,
REM  just use it. Two of them fight over the port.
REM ============================================================

start "" "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe" ^
  --remote-debugging-port=9222 ^
  --user-data-dir="%USERPROFILE%\chrome-gemini-profile" ^
  --disable-extensions ^
  --no-first-run ^
  --no-default-browser-check ^
  --disable-features=Translate ^
  "https://gemini.google.com/app"
