#Requires -RunAsAdministrator
param([switch]$Restart)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = "D:\AzmusCRM_server\backend\.venv\Scripts\python.exe"
$service = "VelcoreAttendanceAgent"

Write-Host "Qiymatlar ekranga chiqmaydi. Bo‘sh qoldirilgan maydon saqlangan sirni o‘zgartirmaydi."
Write-Host "API token ERP serveridagi ATTENDANCE_AGENT_TOKEN bilan bir xil bo‘lishi kerak."

function Convert-Secure([Security.SecureString]$Value) {
    if ($null -eq $Value) { return "" }
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Value)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringUni($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

$entryUser = Read-Host "192.168.1.201 foydalanuvchi"
$entryPass = Convert-Secure (Read-Host "192.168.1.201 parol" -AsSecureString)
$exitUser = Read-Host "192.168.1.202 foydalanuvchi"
$exitPass = Convert-Secure (Read-Host "192.168.1.202 parol" -AsSecureString)
$token = Convert-Secure (Read-Host "ATTENDANCE_AGENT_TOKEN" -AsSecureString)

if (-not ($entryUser -or $entryPass -or $exitUser -or $exitPass -or $token)) {
    Write-Host "Yangi sir kiritilmadi. Fayllar o‘zgarmadi."
    return
}

$payload = @{
    entry_username = $entryUser
    entry_password = $entryPass
    exit_username = $exitUser
    exit_password = $exitPass
    agent_token = $token
} | ConvertTo-Json -Compress

$entryPass = $null
$exitPass = $null
$token = $null

$flags = $payload | & $python (Join-Path $here "credentials.py") save (Join-Path $here "data\secrets")
$payload = $null
if ($LASTEXITCODE -ne 0) { throw "Sirlar saqlanmadi" }
Write-Host $flags

if ($Restart) {
    Restart-Service -Name $service -Force
    Write-Host "Qayta ishga tushirildi: $service"
}
