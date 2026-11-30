#Requires -RunAsAdministrator
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = "D:\AzmusCRM_server\backend\.venv\Scripts\python.exe"
$service = "VelcoreAttendanceAgent"
$existing = Get-Service -Name $service -ErrorAction SilentlyContinue
if ($existing) {
    if ($existing.Status -eq "Running") { Stop-Service $service -Force }
    & $python (Join-Path $here "service.py") remove
}
Write-Host "VelcoreAttendanceAgent olib tashlandi. data papkasi saqlanadi."
