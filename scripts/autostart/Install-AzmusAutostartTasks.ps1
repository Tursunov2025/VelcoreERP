# Register Task Scheduler jobs for local Azmus ERP + attendance ensure.
# Default: current-user AtLogOn (no Admin required).
# Optional -AtStartup requires Admin (SYSTEM) — ask before using.

param(
    [switch]$AtStartup,
    [switch]$StartNow
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Ensure-AutostartLogDir

$startScript = Join-Path $PSScriptRoot "Start-AzmusLocalStack.ps1"
$ensureScript = Join-Path $PSScriptRoot "Ensure-VelcoreAttendanceAgent.ps1"
if (-not (Test-Path -LiteralPath $startScript)) { throw "Missing $startScript" }

$stackTask = "AzmusERP-LocalStack"
$attendTask = "AzmusERP-EnsureAttendance"

function Register-UserLogonTask {
    param(
        [string]$TaskName,
        [string]$ScriptPath,
        [string]$Description
    )
    $arg = "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`""
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg
    $userId = "$env:USERDOMAIN\$env:USERNAME"
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $userId
    $principal = New-ScheduledTaskPrincipal -UserId $userId -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -MultipleInstances IgnoreNew
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger $trigger `
        -Principal $principal `
        -Settings $settings `
        -Description $Description `
        -Force | Out-Null
    Write-AutostartLog "Registered task $TaskName (AtLogOn / $userId)"
}

function Register-StartupSystemTask {
    param(
        [string]$TaskName,
        [string]$ScriptPath,
        [string]$Description
    )
    $arg = "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`""
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -MultipleInstances IgnoreNew
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger $trigger `
        -Principal $principal `
        -Settings $settings `
        -Description $Description `
        -Force | Out-Null
    Write-AutostartLog "Registered task $TaskName (AtStartup / SYSTEM)"
}

if ($AtStartup) {
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator
    )
    if (-not $isAdmin) {
        Write-AutostartLog "AtStartup registration requires Administrator elevation. Re-run elevated." "ERROR"
        Write-Host "ADMIN_REQUIRED: open elevated PowerShell and run:"
        Write-Host "  powershell -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -AtStartup"
        exit 3
    }
    Register-StartupSystemTask -TaskName $stackTask -ScriptPath $startScript `
        -Description "Azmus local ERP stack (backend+frontend) at Windows startup"
    Register-StartupSystemTask -TaskName $attendTask -ScriptPath $ensureScript `
        -Description "Ensure VelcoreAttendanceAgent is running at Windows startup"
} else {
    Register-UserLogonTask -TaskName $stackTask -ScriptPath $startScript `
        -Description "Azmus local ERP stack (backend+frontend) at user logon"
    Register-UserLogonTask -TaskName $attendTask -ScriptPath $ensureScript `
        -Description "Ensure VelcoreAttendanceAgent delayed-auto service is running at logon"
}

Write-Host ""
Write-Host "Tasks:"
Get-ScheduledTask -TaskName $stackTask, $attendTask | Format-Table TaskName, State, TaskPath -AutoSize
Write-Host "Logs: $($script:LogRoot)"
Write-Host "Note: VelcoreAttendanceAgent is already a Windows service (delayed-auto)."
Write-Host "Frontend .env.development.local may say :8001; autostart overrides VITE_API_URL to :8000 for the started process only."

if ($StartNow) {
    Write-AutostartLog "Starting tasks now..."
    Start-ScheduledTask -TaskName $attendTask
    Start-ScheduledTask -TaskName $stackTask
}
