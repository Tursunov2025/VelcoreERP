# Windows avtomatik start (lokal ERP + davomat)

Bu skriptlar **shu mashina** uchun: `D:\AzmusCRM_server`. Production VPS / `api.velcore.uz` ga tegmaydi. DB yozuvlarini o‘zgartirmaydi. Parollarni skriptga yozmaydi.

## Nima ishga tushadi

| Komponent | Usul | Port |
|-----------|------|------|
| Backend | `backend\.venv` + `uvicorn main:app` | `127.0.0.1:8000` |
| Frontend | `npm run dev` (Vite) | `127.0.0.1:5173` |
| Davomat | Windows service `VelcoreAttendanceAgent` (delayed-auto) | (service; ERP API orqali) |

Loglar: `D:\AzmusERP\Data\logs\autostart\`

## O‘rnatish (Admin shart emas — logon)

```powershell
cd D:\AzmusCRM_server\scripts\autostart
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-AzmusAutostartTasks.ps1 -StartNow
```

Task Scheduler:

- `AzmusERP-LocalStack` — logonda backend + frontend
- `AzmusERP-EnsureAttendance` — logonda xizmat Running ekanini tekshiradi / startga urinadi

## Boot (login oldin) — Admin kerak

```powershell
# Elevated PowerShell
.\Install-AzmusAutostartTasks.ps1 -AtStartup
```

## Tekshirish

```powershell
.\Status-AzmusLocalStack.ps1
Get-ScheduledTask -TaskName AzmusERP-LocalStack, AzmusERP-EnsureAttendance
Invoke-WebRequest http://127.0.0.1:8000/ -UseBasicParsing
```

## Olib tashlash

```powershell
.\Uninstall-AzmusAutostartTasks.ps1
```

Jarayonlar va `VelcoreAttendanceAgent` o‘zi to‘xtamaydi.

## Xavfsizlik

- Secrets faqat mavjud `.env` / DPAPI orqali (`AZMUS_ENV_FILE`)
- PostgreSQL xizmatiga tegilmaydi (lokal SQLite: `D:\AzmusERP\Data\database\azmus.db`)
- Duplicate: port band va sog‘lom bo‘lsa qayta start qilinmaydi; attendance uchun alohida `agent.py` ochilmaydi
