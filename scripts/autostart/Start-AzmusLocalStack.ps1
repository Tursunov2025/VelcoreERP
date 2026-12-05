# Start local Azmus ERP stack after Windows boot/logon.
# Order: wait SQLite -> backend :8000 -> ensure attendance service -> frontend :5173
# Skips steps that are already healthy. Never writes secrets. Never touches production DB remotely.
# Does not start a second attendance python process (Windows service only).

param(
    [switch]$SkipFrontend,
    [switch]$SkipBackend,
    [switch]$SkipAttendance
)

. (Join-Path $PSScriptRoot "common.ps1")
Ensure-AutostartLogDir
Write-AutostartLog "=== Azmus local stack start begin ==="

if (-not (Test-Path -LiteralPath $script:VenvPython)) {
    Write-AutostartLog "Missing venv python: $($script:VenvPython)" "ERROR"
    exit 1
}

# --- DB wait (local SQLite; do not start/stop PostgreSQL) ---
if (-not (Wait-ForSqliteReady -TimeoutSeconds 120)) {
    Write-AutostartLog "Aborting: database file not ready" "ERROR"
    exit 1
}

# --- Backend ---
if (-not $SkipBackend) {
    $backendHealthy = (Test-PortListening -Port $script:BackendPort) -and (Test-HttpOk -Url $script:BackendHealthUrl)
    if ($backendHealthy) {
        Write-AutostartLog "Backend already healthy on :$($script:BackendPort) — skip start"
    } elseif (Test-PortListening -Port $script:BackendPort) {
        $pidOnPort = Get-PortOwnerPid -Port $script:BackendPort
        Write-AutostartLog "Port $($script:BackendPort) in use by PID=$pidOnPort but health check failed — not killing; skip start" "WARN"
    } else {
        $envFile = Get-BackendEnvFile
        $outLog = Join-Path $script:LogRoot "backend.out.log"
        $errLog = Join-Path $script:LogRoot "backend.err.log"

        $parts = @(
            "cd /d `"$($script:BackendDir)`""
        )
        if ($envFile) {
            Write-AutostartLog "Using AZMUS_ENV_FILE=$envFile (secrets stay in file)"
            $parts += "set `"AZMUS_ENV_FILE=$envFile`""
        } else {
            Write-AutostartLog "No backend .env found — server may start but login can fail without JWT_SECRET_KEY" "WARN"
        }
        $parts += "`"$($script:VenvPython)`" -m uvicorn main:app --host $($script:BackendHost) --port $($script:BackendPort) >> `"$outLog`" 2>> `"$errLog`""
        $cmd = $parts -join " && "

        Write-AutostartLog "Starting backend: $($script:BackendHost):$($script:BackendPort)"
        Start-Process -FilePath "cmd.exe" -ArgumentList @("/c", $cmd) -WindowStyle Hidden | Out-Null

        $ready = $false
        for ($i = 0; $i -lt 60; $i++) {
            Start-Sleep -Seconds 2
            if ((Test-PortListening -Port $script:BackendPort) -and (Test-HttpOk -Url $script:BackendHealthUrl)) {
                $ready = $true
                break
            }
        }
        if ($ready) {
            Write-AutostartLog "Backend health OK"
        } else {
            Write-AutostartLog "Backend did not become healthy within timeout — see $errLog" "ERROR"
        }
    }
}

# --- Attendance Windows service (no duplicate agent.py) ---
if (-not $SkipAttendance) {
    $ensure = Join-Path $PSScriptRoot "Ensure-VelcoreAttendanceAgent.ps1"
    try {
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $ensure
        $code = $LASTEXITCODE
        if ($code -eq 0) {
            Write-AutostartLog "Attendance ensure OK"
        } elseif ($code -eq 3) {
            Write-AutostartLog "Attendance ensure needs Admin elevation to Start-Service" "WARN"
        } else {
            Write-AutostartLog "Attendance ensure exit code=$code" "WARN"
        }
    } catch {
        Write-AutostartLog "Attendance ensure exception: $($_.Exception.Message)" "WARN"
    }
}

# --- Frontend (existing local method: vite dev on 5173) ---
if (-not $SkipFrontend) {
    if (Test-PortListening -Port $script:FrontendPort) {
        Write-AutostartLog "Frontend port $($script:FrontendPort) already listening — skip start"
    } else {
        if (-not (Test-Path -LiteralPath (Join-Path $script:NodeDir "npm.cmd"))) {
            Write-AutostartLog "npm not found at $($script:NodeDir)" "ERROR"
        } else {
            $outLog = Join-Path $script:LogRoot "frontend.out.log"
            $errLog = Join-Path $script:LogRoot "frontend.err.log"
            # Override only for this process: local API on :8000 (do not edit .env files).
            $cmd = @(
                "cd /d `"$($script:FrontendDir)`"",
                "&& set `"PATH=$($script:NodeDir);%PATH%`"",
                "&& set `"VITE_API_URL=http://127.0.0.1:$($script:BackendPort)`"",
                "&& set `"VITE_RUNTIME_API_CONFIG=false`"",
                "&& call `"$($script:NodeDir)\npm.cmd`" run dev",
                ">> `"$outLog`" 2>> `"$errLog`""
            ) -join " "

            Write-AutostartLog "Starting frontend vite dev on $($script:FrontendHost):$($script:FrontendPort)"
            Start-Process -FilePath "cmd.exe" -ArgumentList @("/c", $cmd) -WindowStyle Hidden | Out-Null

            $ready = $false
            for ($i = 0; $i -lt 60; $i++) {
                Start-Sleep -Seconds 2
                if (Test-PortListening -Port $script:FrontendPort) {
                    $ready = $true
                    break
                }
            }
            if ($ready) {
                Write-AutostartLog "Frontend listening on :$($script:FrontendPort)"
            } else {
                Write-AutostartLog "Frontend did not open :$($script:FrontendPort) — see $errLog" "ERROR"
            }
        }
    }
}

Write-AutostartLog "=== Azmus local stack start end ==="
