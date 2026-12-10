# Shared helpers for Azmus local Windows autostart.
# No secrets. Does not modify DB or attendance records.

$ErrorActionPreference = "Stop"

$script:AzmusRoot = "D:\AzmusCRM_server"
$script:BackendDir = Join-Path $script:AzmusRoot "backend"
$script:FrontendDir = Join-Path $script:AzmusRoot "frontend"
$script:VenvPython = Join-Path $script:BackendDir ".venv\Scripts\python.exe"
$script:VenvUvicorn = Join-Path $script:BackendDir ".venv\Scripts\uvicorn.exe"
$script:NodeDir = "C:\Tools\node-v24.19.0-win-x64"
$script:DbPath = "D:\AzmusERP\Data\database\azmus.db"
$script:LogRoot = "D:\AzmusERP\Data\logs\autostart"
$script:BackendPort = 8000
$script:FrontendPort = 5173
$script:BackendHost = "127.0.0.1"
$script:FrontendHost = "127.0.0.1"
$script:AttendanceService = "VelcoreAttendanceAgent"
$script:BackendHealthUrl = "http://127.0.0.1:8000/"
$script:FrontendUrl = "http://127.0.0.1:5173/"
$script:AttendanceApiProbe = "http://127.0.0.1:8000/attendance/status"

function Ensure-AutostartLogDir {
    if (-not (Test-Path -LiteralPath $script:LogRoot)) {
        New-Item -ItemType Directory -Force -Path $script:LogRoot | Out-Null
    }
}

function Write-AutostartLog {
    param(
        [Parameter(Mandatory = $true)][string]$Message,
        [ValidateSet("INFO", "WARN", "ERROR")][string]$Level = "INFO"
    )
    Ensure-AutostartLogDir
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$stamp] [$Level] $Message"
    $logFile = Join-Path $script:LogRoot ("stack-" + (Get-Date -Format "yyyyMMdd") + ".log")
    Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
    Write-Host $line
}

function Test-PortListening {
    param([Parameter(Mandatory = $true)][int]$Port)
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    return [bool]$conn
}

function Get-PortOwnerPid {
    param([Parameter(Mandatory = $true)][int]$Port)
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($conn) { return [int]$conn.OwningProcess }
    return $null
}

function Wait-ForSqliteReady {
    param([int]$TimeoutSeconds = 120)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Path -LiteralPath $script:DbPath) {
            try {
                $fs = [System.IO.File]::Open(
                    $script:DbPath,
                    [System.IO.FileMode]::Open,
                    [System.IO.FileAccess]::Read,
                    [System.IO.FileShare]::ReadWrite
                )
                $fs.Close()
                Write-AutostartLog "SQLite ready: $($script:DbPath)"
                return $true
            } catch {
                Write-AutostartLog "SQLite present but not readable yet: $($_.Exception.Message)" "WARN"
            }
        } else {
            Write-AutostartLog "Waiting for SQLite file: $($script:DbPath)" "WARN"
        }
        Start-Sleep -Seconds 2
    }
    Write-AutostartLog "SQLite not ready within ${TimeoutSeconds}s" "ERROR"
    return $false
}

function Test-HttpOk {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [int]$TimeoutSec = 5
    )
    try {
        $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSec -ErrorAction Stop
        return ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 500)
    } catch {
        # 401/403 still means the app is up
        if ($_.Exception.Response -and $_.Exception.Response.StatusCode) {
            $code = [int]$_.Exception.Response.StatusCode
            return ($code -ge 200 -and $code -lt 500)
        }
        return $false
    }
}

function Get-BackendEnvFile {
    $candidates = @(
        (Join-Path $script:BackendDir ".env"),
        (Join-Path $script:AzmusRoot ".env"),
        "D:\AzmusERP\Application\backend\.env",
        "D:\AzmusERP\Application\.env",
        "D:\AzmusERP\.env"
    )
    foreach ($p in $candidates) {
        if (Test-Path -LiteralPath $p) { return $p }
    }
    return $null
}
