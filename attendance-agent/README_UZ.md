# Velcore davomat agent

Xizmat nomi: `VelcoreAttendanceAgent`.

Kompyuter yoqilganda xizmat o‘zi ishga tushadi. Windows foydalanuvchisi tizimga kirmasa ham ishlaydi. Oddiy Startup papkasi ishlatilmaydi.

Hozir `HIKVISION_SYNC_ENABLED=false` va `ATTENDANCE_PHOTO_PERSIST_ENABLED=false`. Agent ishlaydi, lekin 192.168.1.201 va 192.168.1.202 ga so‘rov yubormaydi. 1C sozlamalari o‘zgarmaydi.

## O‘rnatish

PowerShell ni administrator sifatida oching:

```powershell
cd D:\AzmusCRM_server\attendance-agent
.\install_service.ps1
```

Parol va token ekranga chiqmaydi. Har bir sir alohida faylda, machine-scope DPAPI bilan saqlanadi:

- `data\secrets\entry-201.bin` — 192.168.1.201
- `data\secrets\exit-202.bin` — 192.168.1.202
- `data\secrets\agent-token.bin` — ERP agent tokeni

Fayllarni faqat SYSTEM va administratorlar o‘qiydi. LocalSystem shu machine-scope blobni ocha oladi.

API token ERP Davomat sahifasida, davomatni boshqarish huquqi bor foydalanuvchi tomonidan yaratiladi. Serverda faqat SHA-256 xesh saqlanadi. Token yaratish javobida bir marta ko‘rinadi. Shu qiymatni `save_secrets.ps1` orqali DPAPI fayliga kiriting. U logga va `status.json` ga yozilmaydi. Server muhitidagi eski `ATTENDANCE_AGENT_TOKEN` ham qabul qilinadi, lekin uning qiymati o‘qilmaydi va ko‘rsatilmaydi.

Mavjud xizmat o‘rnatish paytida o‘chirilmaydi. Sir saqlangandan keyin faqat `VelcoreAttendanceAgent` qayta ishga tushadi.

Sirlar allaqachon saqlangan bo‘lsa yoki hozircha kiritilmasa:

```powershell
.\install_service.ps1 -SkipSecrets
.\save_secrets.ps1 -Restart
```

## Tekshirish

```powershell
.\service_status.ps1
Get-Service VelcoreAttendanceAgent
sc.exe qc VelcoreAttendanceAgent
sc.exe qfailure VelcoreAttendanceAgent
```

Kutilgan sozlama: `DELAYED_AUTO_START` va xato bo‘lsa 60 soniyadan keyin qayta ishga tushirish.

Qurilmasiz bir marta tekshirish:

```powershell
D:\AzmusCRM_server\backend\.venv\Scripts\python.exe D:\AzmusCRM_server\attendance-agent\agent.py --once
```

Natija: `Hikvision sync is off. Neither device was contacted.`

`data\status.json` ichida `entry-201` va `exit-202` alohida ko‘rinadi. `device_contacted` false bo‘ladi.

Qayta yoqilishni tekshirish: kompyuterni qayta ishga tushiring, tizimga kirmasdan turib boshqa kompyuterdan yoki keyin login qilib `Get-Service VelcoreAttendanceAgent` ni ko‘ring. Holat `Running` bo‘lishi kerak.

## ERP

Agent token va `ATTENDANCE_API_URL` saqlangan bo‘lsa, Davomat sahifasidagi Agent bo‘limida xizmat, kirish va chiqish qurilmalari, navbat va oxirgi xato ko‘rinadi. Token yo‘q bo‘lsa, holat faqat shu kompyuterdagi `status.json` da qoladi.

Sinxronlashni yoqish alohida qaror. `.env` da `HIKVISION_SYNC_ENABLED=true` qilinib, xizmat qayta ishga tushiriladi. Surat saqlash hozircha agent ichida majburan o‘chiq.

## To‘xtatish va olib tashlash

```powershell
.\stop_service.ps1
.\start_service.ps1
.\uninstall_service.ps1
```

`uninstall_service.ps1` lokal navbatni o‘chirmaydi.
