# Read-only status for local Azmus ERP autostart stack.

. (Join-Path $PSScriptRoot "common.ps1")

Write-Host "=== Azmus local stack status ==="
Write-Host "DB: $($script:DbPath) exists=$(Test-Path -LiteralPath $script:DbPath)"

$backendListen = Test-PortListening -Port $script:BackendPort
$frontendListen = Test-PortListening -Port $script:FrontendPort
Write-Host "Backend :$($script:BackendPort) listening=$backendListen pid=$(Get-PortOwnerPid -Port $script:BackendPort)"
Write-Host "Frontend :$($script:FrontendPort) listening=$frontendListen pid=$(Get-PortOwnerPid -Port $script:FrontendPort)"

if ($backendListen) {
    Write-Host "Backend health $($script:BackendHealthUrl) => $(Test-HttpOk -Url $script:BackendHealthUrl)"
    try {
        $r = Invoke-WebRequest -Uri $script:AttendanceApiProbe -UseBasicParsing -TimeoutSec 5
        Write-Host "Attendance API $($script:AttendanceApiProbe) => HTTP $($r.StatusCode)"
    } catch {
        if ($_.Exception.Response) {
            Write-Host "Attendance API $($script:AttendanceApiProbe) => HTTP $([int]$_.Exception.Response.StatusCode) (app up)"
        } else {
            Write-Host "Attendance API probe failed: $($_.Exception.Message)"
        }
    }
}

$svc = Get-Service -Name $script:AttendanceService -ErrorAction SilentlyContinue
if ($svc) {
    Write-Host "Service $($svc.Name): Status=$($svc.Status) StartType=$($svc.StartType)"
    sc.exe qc $script:AttendanceService | Select-String "DELAYED|START_TYPE|BINARY_PATH"
} else {
    Write-Host "Service $($script:AttendanceService): NOT INSTALLED"
}

Write-Host "Scheduled tasks:"
Get-ScheduledTask -TaskName "AzmusERP-LocalStack", "AzmusERP-EnsureAttendance" -ErrorAction SilentlyContinue |
    Format-Table TaskName, State -AutoSize

# Duplicate process heuristics
$uvicorn = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match 'uvicorn main:app' }
Write-Host "uvicorn main:app process count: $(($uvicorn | Measure-Object).Count)"
$agentDup = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match 'attendance-agent\\agent\.py' -and $_.CommandLine -notmatch 'service\.py' }
Write-Host "standalone agent.py count (should be 0; service uses service.py): $(($agentDup | Measure-Object).Count)"

Write-Host "Logs: $($script:LogRoot)"
