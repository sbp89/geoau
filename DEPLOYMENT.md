# Guía de Despliegue en Producción — GeoAu

La plataforma **GeoAu** opera en producción en **`https://geoau.app`** con la siguiente arquitectura:

- **Backend y Frontend (FastAPI + uvicorn):** alojado en VPS **Ubuntu 24.04 + CloudPanel** (`Reverse Proxy` hacia `http://127.0.0.1:8000`) detrás de **Cloudflare** (`Proxied`, SSL `Full (Strict)`, `Always Use HTTPS`).
- **Entorno Python aislado sin root:** **`uv`** instalado en espacio de usuario (`~/.local/bin/uv` del usuario SSH `geo-au`), gestionando `.venv` sobre `/usr/bin/python3.12` (el servidor no incluye `pip`/`ensurepip` global).
- **Gestión del proceso y resiliencia:** [`scripts/geoau-service.sh`](scripts/geoau-service.sh) (`start`, `stop`, `restart`, `status`, `ensure`) con `flock`, rotación de logs (>20 MB) y watchdog en `crontab` (`@reboot` y cada 2 minutos).
- **Base de datos y persistencia:** **Supabase Cloud** (proyecto `srigpcynpkybntclrume`; las tablas físicas `geoauv2_*` se conservan intactas).
- **Sincronización catastral diaria:** tarea `crontab` (`0 6 * * *`) ejecutando [`scripts/cron-sync-mining.sh`](scripts/cron-sync-mining.sh) contra `/api/cron/sync-mining`.
- **Control de cambios y CI/CD:** **GitHub** (`sbp89/geoau`, rama `main`) + **GitHub Actions** ([`.github/workflows/deploy-vps.yml`](.github/workflows/deploy-vps.yml)).

---

## Despliegue automático (CI/CD — Recomendado)

Cada `git push` a la rama `main` ejecuta automáticamente el workflow **`.github/workflows/deploy-vps.yml`**:

1. Se conecta por SSH (puerto `5009`) al VPS usando los secrets configurados en GitHub.
2. Ejecuta `bash scripts/deploy-vps.sh` en `/home/geoau/htdocs/www.geoau.app`: actualiza `main` (`git pull --ff-only`), instala dependencias con `uv pip install -r requirements.txt` en `.venv`, reinicia `uvicorn` (`--workers 1`) y verifica `/api/health`.
3. Ejecuta smoke tests públicos contra `https://geoau.app/api/health` (`"status":"online"`, `"system":"GeoAu"`) y `https://geoau.app/`.

También puedes dispararlo manualmente desde **GitHub → Actions → Deploy to VPS → Run workflow**.

---

## Despliegue manual desde tu máquina

- **Windows (PowerShell):**
  ```powershell
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\deploy-vps.ps1
  ```
- **En el VPS (Linux / SSH usuario `geo-au`):**
  ```bash
  cd /home/geoau/htdocs/www.geoau.app
  bash scripts/deploy-vps.sh
  ```

---

## Operación y diagnóstico rápido en el VPS

```bash
# Estado del proceso y respuesta de /api/health
bash /home/geoau/htdocs/www.geoau.app/scripts/geoau-service.sh status

# Reinicio controlado
bash /home/geoau/htdocs/www.geoau.app/scripts/geoau-service.sh restart

# Logs de la aplicación y tareas programadas
tail -n 60 ~/logs/geoau-app.log
tail -n 30 ~/logs/service-watchdog.log
tail -n 30 ~/logs/cron-sync-mining.log
```

---

## Referencia de infraestructura

- **Configuración completa VPS + CloudPanel + Cloudflare + Supabase + Crontab + CI/CD:** [docs/vps-cloudpanel-setup.md](docs/vps-cloudpanel-setup.md)
- **Nginx Vhost de producción:** [docs/nginx-vhost-geoau.conf](docs/nginx-vhost-geoau.conf)
- **Plantilla de variables de entorno:** [`.env.example`](.env.example)

---

## Desarrollo local

Crea `.env.local` en la raíz del proyecto (nunca lo subas a Git; está excluido en `.gitignore`):

```env
SUPABASE_URL=https://srigpcynpkybntclrume.supabase.co
SUPABASE_KEY=sb_publishable_your_key_here
GEOAU_ACCESS_PIN=7777
GEOAU_AUTH_SECRET=
CRON_SECRET=
HOST=127.0.0.1
PORT=8000
```

Luego instala dependencias y levanta el servidor:

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```
