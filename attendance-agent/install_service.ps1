#Requires -RunAsAdministrator
param([switch]$SkipSecrets)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = "D:\AzmusCRM_server\backend\.venv\Scripts\python.exe"
$service = "VelcoreAttendanceAgent"

if (-not (Test-Path $python)) {
    throw "Python topilmadi: $python"
}

$envFile = Join-Path $here ".env"
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $here ".env.example") $envFile
}

& $python -m pip install --disable-pip-version-check pywin32
if ($LASTEXITCODE -ne 0) { throw "pywin32 o‘rnatilmadi" }

$existing = Get-Service -Name $service -ErrorAction SilentlyContinue
if (-not $existing) {
    $pythonw = "D:\AzmusCRM_server\backend\.venv\Scripts\pythonw.exe"
    $script = Join-Path $here "service.py"
    $binary = "`"$pythonw`" `"$script`""
    & sc.exe create $service binPath= $binary start= delayed-auto DisplayName= "Velcore Attendance Agent" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Xizmat o‘rnatilmadi" }
}

& sc.exe config $service start= delayed-auto | Out-Null
& sc.exe failure $service reset= 86400 actions= restart/60000/restart/60000/restart/60000 | Out-Null
& sc.exe failureflag $service 1 | Out-Null
& sc.exe description $service "Velcore davomat agent. Qurilmadan faqat o‘qiydi. Sinxronlash alohida yoqilmaguncha qurilmaga ulanmaydi." | Out-Null

$secretsSaved = $false
if (-not $SkipSecrets) {
    & (Join-Path $here "save_secrets.ps1") -Restart
    $secretsSaved = $true
}

$data = Join-Path $here "data"
New-Item -ItemType Directory -Force -Path $data | Out-Null
& icacls $data /grant "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" | Out-Null

if (-not $secretsSaved -and (Get-Service $service).Status -ne "Running") {
    Start-Service $service
}
Start-Sleep -Seconds 2
& (Join-Path $here "service_status.ps1") | Tee-Object -FilePath (Join-Path $data "install-log.txt")
