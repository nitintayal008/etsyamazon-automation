@echo off
REM ============================================================
REM  Opens a CLEAN, dedicated Chrome that the automation attaches to.
REM  - Separate profile (chrome-gemini-profile): does NOT touch your
REM    normal Chrome or your everyday browsing.
REM  - --disable-extensions: no extension background workers, which keeps
REM    the automation connection fast and reliable.
REM  - Debug port 9223 so automate_gemini.py can control THIS window.
REM
REM  FIRST TIME: sign into your Google account and open Gemini in the
REM  window that appears. It stays signed in for next time.
REM
REM  IMPORTANT: only run this ONCE. If a debug Chrome is already open,
REM  just use it. Two of them fight over the port.
REM ============================================================

REM  Find chrome.exe (64-bit, 32-bit, or per-user install).
set "CHROME=C:\Program Files\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" (
  echo Chrome not found. Install Chrome or edit CHROME in this file.
  pause
  exit /b 1
)

start "" "%CHROME%" ^
  --remote-debugging-port=9223 ^
  --user-data-dir="%USERPROFILE%\chrome-gemini-profile" ^
  --disable-extensions ^
  --no-first-run ^
  --no-default-browser-check ^
  --disable-features=Translate ^
  "https://gemini.google.com/app"
