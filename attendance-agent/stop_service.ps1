#Requires -RunAsAdministrator
Stop-Service VelcoreAttendanceAgent
& (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "service_status.ps1")
