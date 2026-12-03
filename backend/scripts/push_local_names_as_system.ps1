# Requires elevation / LocalSystem. Pushes names from local queue to ERP ingest.
# Does not print tokens. Does not delete events/profiles.
$ErrorActionPreference = "Stop"
$root = "D:\AzmusCRM_server"
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
$script = @'
from pathlib import Path
import json, os, sys, urllib.request
ROOT = Path(r"D:\AzmusCRM_server")
sys.path.insert(0, str(ROOT / "attendance-agent"))
from credentials import load_credentials

def load_env():
    env = {}
    for line in (ROOT / "attendance-agent" / ".env").read_text(encoding="utf-8").splitlines():
        line=line.strip()
        if not line or line.startswith("#") or "=" not in line: continue
        k,v=line.split("=",1); env[k.strip()]=v.strip().strip("\"'")
    return env

env = load_env()
token = ""
for path, key in [
    (ROOT / "attendance-agent" / "data" / "secrets" / "agent-token.bin", "token"),
    (ROOT / "attendance-agent" / "data" / "secrets.bin", "agent_token"),
]:
    if path.exists():
        payload = load_credentials(path)
        token = str(payload.get(key) or payload.get("token") or "")
        if token:
            break
token = token or env.get("ATTENDANCE_AGENT_TOKEN") or ""
base = (env.get("ATTENDANCE_API_URL") or "https://api.velcore.uz").rstrip("/")
if not token:
    raise SystemExit("agent token missing")

import sqlite3
conn = sqlite3.connect(ROOT / "attendance-agent" / "data" / "queue.sqlite")
profiles = {}
device_key = "entry-201"
host = "192.168.1.201"
for employee_no, payload in conn.execute(
    "SELECT employee_no, payload FROM events WHERE employee_no IS NOT NULL AND TRIM(employee_no) != '' ORDER BY created_at DESC"
):
    if employee_no in profiles:
        continue
    data = json.loads(payload or "{}")
    name = str(data.get("name") or "").strip()
    if not name:
        continue
    profiles[str(employee_no)] = {
        "employeeNo": str(employee_no),
        "name": name,
        "userType": str(data.get("userType") or ""),
    }
    device_key = str(data.get("source_device_id") or device_key)
    host = str(data.get("device_ip") or host)
conn.close()
body = {
    "device_key": device_key,
    "host": host,
    "role": "entry",
    "profiles": list(profiles.values()),
    "events": [],
}
req = urllib.request.Request(
    base + "/attendance/agent/ingest",
    data=json.dumps(body).encode("utf-8"),
    headers={"Content-Type": "application/json", "X-Attendance-Agent-Token": token},
    method="POST",
)
with urllib.request.urlopen(req, timeout=60) as resp:
    print(json.dumps({"status": resp.status, "profiles_sent": len(profiles), "body": json.loads(resp.read().decode("utf-8"))}, ensure_ascii=False))
'@
$tmp = Join-Path $env:TEMP "velcore_push_names.py"
Set-Content -LiteralPath $tmp -Value $script -Encoding UTF8
& $py $tmp
