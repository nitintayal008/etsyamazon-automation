<#
    Start / stop the Streamlit control panel.

    Usage (from this folder):
        .\app.ps1 start          # launch the UI on http://localhost:8501
        .\app.ps1 stop           # stop the UI
        .\app.ps1 restart
        .\app.ps1 status
        .\app.ps1 start -Port 8600
        .\app.ps1 stop  -WithChrome   # also close the debug Chrome (port 9223)

    If PowerShell refuses to run it:
        powershell -ExecutionPolicy Bypass -File .\app.ps1 start
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'stop', 'restart', 'status')]
    [string]$Action = 'start',

    [int]$Port = 8501,

    # stop/restart only: also kill the dedicated debug Chrome window.
    [switch]$WithChrome
)

$ErrorActionPreference = 'Stop'

$Root    = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py      = Join-Path $Root 'venv\Scripts\python.exe'
$PidFile = Join-Path $Root '.app.pid'
$LogFile = Join-Path $Root 'app.log'
$ChromeProfile = Join-Path $env:USERPROFILE 'chrome-gemini-profile'

function Get-AppProcess {
    # Prefer the recorded PID; fall back to whoever owns the port.
    if (Test-Path $PidFile) {
        $recorded = (Get-Content $PidFile -Raw).Trim()
        if ($recorded -match '^\d+$') {
            try {
                $p = Get-Process -Id ([int]$recorded) -ErrorAction Stop
                if ($p.ProcessName -like 'python*') { return $p }
            } catch { }
        }
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }
    try {
        $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop |
                Select-Object -First 1
        if ($conn) { return Get-Process -Id $conn.OwningProcess -ErrorAction Stop }
    } catch { }
    return $null
}

function Stop-Tree([int]$ProcessId) {
    # Streamlit spawns children; taskkill /T takes the whole tree down.
    & taskkill.exe /PID $ProcessId /T /F | Out-Null
}

function Start-App {
    $existing = Get-AppProcess
    if ($existing) {
        Write-Host "Already running (PID $($existing.Id)) at http://localhost:$Port"
        return
    }
    if (-not (Test-Path $Py)) {
        Write-Host "venv python not found at $Py"
        Write-Host "Create it first:  python -m venv venv ; venv\Scripts\pip install -r requirements.txt"
        exit 1
    }

    $env:PYTHONUNBUFFERED = '1'
    $env:PYTHONIOENCODING = 'utf-8'

    $runArgs = @('-u', '-m', 'streamlit', 'run', 'app.py',
                 '--server.port', "$Port",
                 '--server.headless', 'true',
                 '--browser.gatherUsageStats', 'false')

    $proc = Start-Process -FilePath $Py -ArgumentList $runArgs `
                          -WorkingDirectory $Root `
                          -RedirectStandardOutput $LogFile `
                          -RedirectStandardError "$LogFile.err" `
                          -WindowStyle Hidden -PassThru

    Set-Content -Path $PidFile -Value $proc.Id -Encoding ascii

    # Wait for the port to actually listen before claiming success.
    $up = $false
    foreach ($i in 1..30) {
        Start-Sleep -Milliseconds 500
        if ($proc.HasExited) { break }
        try {
            if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop) {
                $up = $true; break
            }
        } catch { }
    }

    if ($up) {
        Write-Host "Started (PID $($proc.Id)) -> http://localhost:$Port"
        Write-Host "Log: $LogFile"
        Start-Process "http://localhost:$Port"
    } else {
        Write-Host "Failed to start. Last log lines:"
        foreach ($f in @($LogFile, "$LogFile.err")) {
            if (Test-Path $f) { Get-Content $f -Tail 20 }
        }
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
        exit 1
    }
}

function Stop-App {
    $proc = Get-AppProcess
    if ($proc) {
        Stop-Tree $proc.Id
        Write-Host "Stopped (PID $($proc.Id))."
    } else {
        Write-Host "Not running."
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue

    if ($WithChrome) {
        $killed = 0
        Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" |
            Where-Object { $_.CommandLine -and $_.CommandLine -like "*$ChromeProfile*" } |
            ForEach-Object {
                & taskkill.exe /PID $_.ProcessId /T /F | Out-Null
                $killed++
            }
        Write-Host "Debug Chrome: closed $killed process(es)."
    }
}

function Get-Status {
    $proc = Get-AppProcess
    if ($proc) {
        Write-Host "RUNNING  PID $($proc.Id)  http://localhost:$Port"
    } else {
        Write-Host "STOPPED  (port $Port)"
    }
    $chrome = @(Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" |
                Where-Object { $_.CommandLine -and $_.CommandLine -like "*$ChromeProfile*" })
    Write-Host "Debug Chrome (gemini profile): $(if ($chrome.Count) { "up ($($chrome.Count) proc)" } else { 'down' })"
}

switch ($Action) {
    'start'   { Start-App }
    'stop'    { Stop-App }
    'restart' { Stop-App; Start-Sleep -Seconds 2; Start-App }
    'status'  { Get-Status }
}
