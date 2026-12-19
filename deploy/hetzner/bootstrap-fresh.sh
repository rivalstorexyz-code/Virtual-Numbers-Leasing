#!/usr/bin/env bash
# Bootstrap a BRAND-NEW Ramzon database/application on Hetzner.
# Does not migrate Neon and does not publish customer/admin ports to the Internet.
set -euo pipefail
cd /opt/ramzon
umask 077
test -f deploy/hetzner/compose.yml || { echo "Missing deploy files"; exit 1; }
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  echo "Docker and Docker Compose are required"; exit 1
fi
if [[ ! -f .env ]]; then
  cp deploy/hetzner/.env.example .env
fi
chmod 600 .env
python3 - <<'PY'
from pathlib import Path
import re,secrets
p=Path("/opt/ramzon/.env")
s=p.read_text()
pairs=dict(re.findall(r"^([A-Z_]+)=(.*)$",s,re.M))
def update(name,value):
 global s
 pattern=rf"(?m)^{name}=.*$"
 if re.search(pattern,s):
  s=re.sub(pattern,lambda m:f"{name}={value}",s)
 else:
  s+=f"\n{name}={value}"
password=pairs.get("POSTGRES_PASSWORD","")
if not password or password.startswith("REPLACE_"):
 password=secrets.token_hex(24)
 update("POSTGRES_PASSWORD",password)
if pairs.get("DATABASE_URL","").startswith("postgresql://") and "REPLACE_" not in pairs.get("DATABASE_URL",""):
 pass
else:
 update("DATABASE_URL",f"postgresql://ramzon:{password}@db:5432/ramzon")
for name,fn in (("SECRET_KEY",lambda:secrets.token_urlsafe(48)),("ADMIN_SECRET",lambda:secrets.token_urlsafe(32))):
 if not pairs.get(name) or pairs[name].startswith("REPLACE_"):
  update(name,fn())
if pairs.get("SIM5_API_KEY","").startswith("REPLACE_"):
 update("SIM5_API_KEY","")
p.write_text(s)
p.chmod(0o600)
print("Validated environment; local secrets stored in .env (not printed).")
PY
# Existing database data is PRESERVED. Never use down -v.
docker compose --env-file /opt/ramzon/.env -f deploy/hetzner/compose.yml config --quiet
docker compose --env-file /opt/ramzon/.env -f deploy/hetzner/compose.yml up -d db
docker compose --env-file /opt/ramzon/.env -f deploy/hetzner/compose.yml up -d --build customer admin
docker compose --env-file /opt/ramzon/.env -f deploy/hetzner/compose.yml ps
curl --fail --silent --show-error --max-time 15 http://127.0.0.1:18000/health
printf '\nRamzon customer/admin are bound to localhost only. Do not claim production cutover complete.\n'
