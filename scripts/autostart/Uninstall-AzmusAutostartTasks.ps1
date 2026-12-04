# Remove Azmus local autostart scheduled tasks. Does not stop running processes or the attendance service.

$ErrorActionPreference = "Continue"
. (Join-Path $PSScriptRoot "common.ps1")

foreach ($name in @("AzmusERP-LocalStack", "AzmusERP-EnsureAttendance")) {
    $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($task) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
        Write-AutostartLog "Removed scheduled task $name"
    } else {
        Write-AutostartLog "Task not found: $name" "WARN"
    }
}
