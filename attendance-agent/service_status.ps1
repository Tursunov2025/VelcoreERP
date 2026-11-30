$service = Get-Service -Name VelcoreAttendanceAgent -ErrorAction SilentlyContinue
if (-not $service) {
    Write-Host "Xizmat o‘rnatilmagan: VelcoreAttendanceAgent"
    exit 1
}
$cfg = sc.exe qc VelcoreAttendanceAgent
$recovery = sc.exe qfailure VelcoreAttendanceAgent
Write-Host "Xizmat: $($service.Name)"
Write-Host "Holat: $($service.Status)"
Write-Host "Ishga tushish: $($service.StartType)"
$cfg | Select-String "DELAYED|START_TYPE|BINARY_PATH_NAME"
$recovery | Select-String "RESET|RESTART|COMMAND"
$status = "D:\AzmusCRM_server\attendance-agent\data\status.json"
if (Test-Path $status) {
    Write-Host "Agent holati:"
    Get-Content $status -Raw
} else {
    Write-Host "status.json hali yo‘q. Xizmat birinchi aylanishni tugatmagan."
}
