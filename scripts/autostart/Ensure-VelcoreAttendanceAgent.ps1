# Ensure VelcoreAttendanceAgent Windows service is Automatic (delayed) and running.
# Does not install secrets, does not start a duplicate python agent process.
# Starting a stopped service may require Administrator elevation.

. (Join-Path $PSScriptRoot "common.ps1")
Ensure-AutostartLogDir

$svc = Get-Service -Name $script:AttendanceService -ErrorAction SilentlyContinue
if (-not $svc) {
    Write-AutostartLog "Service not installed: $($script:AttendanceService). Run attendance-agent\install_service.ps1 as Admin." "ERROR"
    exit 2
}

# Prefer delayed-auto; do not change other services.
try {
    & sc.exe config $script:AttendanceService start= delayed-auto | Out-Null
    & sc.exe failure $script:AttendanceService reset= 86400 actions= restart/60000/restart/60000/restart/60000 | Out-Null
    & sc.exe failureflag $script:AttendanceService 1 | Out-Null
    Write-AutostartLog "Service start type ensured: delayed-auto + failure restart"
} catch {
    Write-AutostartLog "Could not update service config (may need Admin): $($_.Exception.Message)" "WARN"
}

$svc.Refresh()
if ($svc.Status -eq "Running") {
    Write-AutostartLog "Attendance service already Running"
    exit 0
}

Write-AutostartLog "Attendance service status=$($svc.Status); attempting Start-Service"
try {
    Start-Service -Name $script:AttendanceService -ErrorAction Stop
    Start-Sleep -Seconds 2
    $svc.Refresh()
    Write-AutostartLog "Attendance service now $($svc.Status)"
    if ($svc.Status -ne "Running") { exit 1 }
    exit 0
} catch {
    Write-AutostartLog "Start-Service failed (Admin elevation may be required): $($_.Exception.Message)" "ERROR"
    exit 3
}
