# Guía de despliegue VPS — GeoAu (Ubuntu 24.04 + CloudPanel + Cloudflare)

Guía completa para desplegar y operar **`geoau.app`** como sitio **Reverse Proxy** en **Ubuntu 24.04 + CloudPanel**, ejecutando **FastAPI + uvicorn** en espacio de usuario mediante **`uv`**, protegido por **Cloudflare** y conectado a **Supabase Cloud**.

- **Dominio de producción:** `https://geoau.app` (con redirección `301` desde `www.geoau.app`)
- **Panel CloudPanel:** `https://vps-6319160-x.dattaweb.com:8443`
- **IPv4 del VPS:** `168.197.50.71`
- **Puerto SSH del VPS:** `5009` *(el puerto `22` está bloqueado externamente)*
- **Usuario del sitio / SSH:** `geoau` (sitio) / `geo-au` (SSH vinculado al grupo `geoau` con symlinks `htdocs`, `logs`, `backups`) → `/home/geoau/htdocs/www.geoau.app`
- **Reverse Proxy interno:** `http://127.0.0.1:8000`
- **Repositorio GitHub:** `sbp89/geoau` (rama `main`)
- **Persistencia Cloud:** Supabase Cloud (`srigpcynpkybntclrume`, tablas físicas `geoauv2_*` intactas)

> **Por qué `uv` en espacio de usuario + 1 worker de `uvicorn`:**
> El VPS es compartido (`2 vCPU`, `1.9 GiB` RAM + `2 GiB` swap) y `/usr/bin/python3.12` no dispone de `pip`/`ensurepip` global ni se requiere acceso `root`. Instalar `uv` en `~/.local/bin/uv` (del usuario SSH `geo-au`) permite crear `.venv` reproducible y rápido, mientras `--workers 1` acota el consumo de memoria para convivir sin fricción con los demás servicios del servidor.

---

## 1. DNS y SSL en Cloudflare

En el panel de **Cloudflare** para la zona `geoau.app`:

1. **DNS → Records:** crea dos registros `A` apuntando a `168.197.50.71`:
   - Tipo `A` | Nombre `@` | Contenido `168.197.50.71`
   - Tipo `A` | Nombre `www` | Contenido `168.197.50.71`
   > **Emisión inicial de SSL:** créalos inicialmente en modo **DNS only** (nube gris) para emitir Let's Encrypt sin interferencias en CloudPanel (Paso 2.4). Luego actívalos en **Proxied** (nube naranja).
2. **SSL/TLS → Overview:** selecciona **`Full (Strict)`** una vez emitido el certificado.
3. **SSL/TLS → Edge Certificates:** habilita **`Always Use HTTPS`** y **`Automatic HTTPS Rewrites`**.
4. **Rules → Transform Rules → Managed Transforms:** si tu plan lo permite, activa **`Add visitor location headers`** para que FastAPI reciba `cf-iplatitude`, `cf-iplongitude`, `cf-ipcity` y `cf-ipcountry` en `/api/client-location`.

---

## 2. Configuración del sitio en CloudPanel

### 2.1 Crear sitio Reverse Proxy
En **CloudPanel (`https://vps-6319160-x.dattaweb.com:8443`) → Sites → Add Site → Create a Reverse Proxy**:
- **Domain Name:** `geoau.app`
- **Reverse Proxy Url:** `http://127.0.0.1:8000`
- **Site User:** `geoau`
- **Ruta real creada por CloudPanel:** `/home/geoau/htdocs/www.geoau.app` *(preserva `.well-known` de Let's Encrypt)*

> **Usuario SSH en CloudPanel:** si `geoau` ya existe como usuario del sitio, CloudPanel permite crear el usuario SSH `geo-au` vinculado al grupo `geoau` (con symlinks a `htdocs`, `logs` y `backups`). Usa `geo-au` para SSH, `crontab` y los secrets de GitHub Actions.

### 2.2 Generar y autorizar la llave SSH dedicada
En Windows PowerShell (si aún no existe):
```powershell
ssh-keygen -t ed25519 -C "geoau-vps-deploy" -f "$env:USERPROFILE\.ssh\id_ed25519_geoau" -N '""'
Get-Content "$env:USERPROFILE\.ssh\id_ed25519_geoau.pub"
```

1. En CloudPanel, entra al sitio `geoau.app` → **SSH/FTP**.
2. Habilita acceso SSH para el usuario `geo-au` (vinculado al grupo `geoau`) y agrega el contenido exacto de `id_ed25519_geoau.pub` en **SSH Keys** (`/home/geo-au/.ssh/authorized_keys`).
3. Verifica la conexión por el puerto **`5009`**:
   ```powershell
   ssh -i "$env:USERPROFILE\.ssh\id_ed25519_geoau" -p 5009 geo-au@168.197.50.71 "whoami; ls -la ~/htdocs"
   ```

### 2.3 Configurar el Vhost de Nginx
1. En CloudPanel → sitio `geoau.app` → pestaña **Vhost**.
2. Reemplaza el contenido con la plantilla [`docs/nginx-vhost-geoau.conf`](nginx-vhost-geoau.conf), conservando los placeholders `{{...}}` de CloudPanel.
3. Pulsa **Save** (CloudPanel valida la sintaxis antes de recargar Nginx).

Aspectos clave del Vhost:
- Redirección `301` canónica `www.geoau.app → https://geoau.app`.
- Redirección HTTP → HTTPS preservando `/.well-known/` para renovaciones ACME/Let's Encrypt.
- `client_max_body_size 25m;` y timeouts extendidos (`proxy_read_timeout 180s;`, `proxy_send_timeout 120s;`, `proxy_connect_timeout 30s;`, `proxy_buffering off;`) para análisis multisensor y sincronizaciones.
- Reenvío de cabeceras reales de cliente (`Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto`, `CF-Connecting-IP`).
- Cabeceras de seguridad (`HSTS`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` con `geolocation=(self)`).
- Bloque `location ~* ^/(css|js)/` con `Cache-Control: no-cache, must-revalidate` y las mismas cabeceras de seguridad re-declaradas (Nginx no hereda `add_header` dentro de un `location` con `add_header` propios).

### 2.4 Emitir certificado SSL Let's Encrypt
Con `geoau.app` y `www.geoau.app` resolviendo a `168.197.50.71`:
1. En CloudPanel → sitio `geoau.app` → **SSL/TLS**.
2. **Actions → New Let's Encrypt Certificate**, incluyendo **`geoau.app`** y **`www.geoau.app`**.
3. Activa la nube naranja (**Proxied**) y el modo **`Full (Strict)`** en Cloudflare.

---

## 3. Despliegue inicial en el VPS

Conéctate como `geo-au` (`ssh -i ... -p 5009 geo-au@168.197.50.71`):

```bash
mkdir -p ~/logs ~/tmp
cd /home/geoau/htdocs/www.geoau.app

# Respaldar contenido placeholder de CloudPanel preservando .well-known de Let's Encrypt
git clone https://github.com/sbp89/geoau.git .
```

*(Si el directorio ya contiene archivos por defecto de CloudPanel, muévelos primero a un respaldo fuera de `htdocs` conservando `.well-known` si existe.)*

### 3.1 Crear `.env` en producción (`chmod 600`)
Nunca subas `.env` ni `.env.local` a Git. Crea `/home/geoau/htdocs/www.geoau.app/.env`:

```bash
cat > /home/geoau/htdocs/www.geoau.app/.env <<EOF
SUPABASE_URL=https://srigpcynpkybntclrume.supabase.co
SUPABASE_KEY=sb_publishable_your_key_here
GEOAU_ACCESS_PIN=7777
GEOAU_AUTH_SECRET=$(openssl rand -hex 32)
CRON_SECRET=$(openssl rand -hex 24)
HOST=127.0.0.1
PORT=8000
EOF
chmod 600 /home/geoau/htdocs/www.geoau.app/.env
```

Reemplaza `SUPABASE_KEY` y `GEOAU_ACCESS_PIN` por los valores reales de producción.

> **Nota de compatibilidad Supabase:** aunque la aplicación y la interfaz usan el nombre **GeoAu**, las tablas físicas en Supabase (`geoauv2_*`) se mantienen sin cambios para preservar intactos los datos históricos.

### 3.2 Instalar `uv`, crear `.venv` y arrancar el servicio
Ejecuta el script idempotente:

```bash
bash /home/geoau/htdocs/www.geoau.app/scripts/deploy-vps.sh
```

Este script:
1. Instala `uv` en `~/.local/bin` si no está presente.
2. Ejecuta `git pull --ff-only origin main`.
3. Crea `.venv` con `/usr/bin/python3.12` (si no existe) e instala `requirements.txt`.
4. Asigna permisos ejecutables a `scripts/*.sh`.
5. Reinicia `uvicorn` mediante `scripts/geoau-service.sh restart`.
6. Valida localmente `http://127.0.0.1:8000/api/health` (`"status":"online"`, `"system":"GeoAu"`).

---

## 4. Watchdog y Cron diario (`crontab`)

Como el sitio corre sin `root` (sin `systemd` de sistema), la persistencia ante reinicios y el sync diario de catastro minero se gestionan con el `crontab` del usuario `geo-au` (`crontab -e`):

```cron
@reboot /home/geoau/htdocs/www.geoau.app/scripts/geoau-service.sh ensure >> /home/geoau/logs/service-watchdog.log 2>&1
*/2 * * * * /home/geoau/htdocs/www.geoau.app/scripts/geoau-service.sh ensure >> /home/geoau/logs/service-watchdog.log 2>&1
0 6 * * * /home/geoau/htdocs/www.geoau.app/scripts/cron-sync-mining.sh >> /home/geoau/logs/cron-sync-mining.log 2>&1
```

- `geoau-service.sh ensure` usa `flock` para evitar condiciones de carrera: si el PID está vivo y `/api/health` responde en `<5s`, sale en silencio con código `0`; de lo contrario, reinicia el servicio y verifica salud.
- `cron-sync-mining.sh` lee `.env` y ejecuta `GET http://127.0.0.1:8000/api/cron/sync-mining` con `Authorization: Bearer ${CRON_SECRET}` y timeout de `180s`.

---

## 5. Auto-despliegue con GitHub Actions

El repositorio incluye el workflow [`.github/workflows/deploy-vps.yml`](../.github/workflows/deploy-vps.yml). Configura los siguientes secrets en **GitHub → `sbp89/geoau` → Settings → Secrets and variables → Actions**:

| Secret | Valor |
| --- | --- |
| `VPS_HOST` | `168.197.50.71` |
| `VPS_PORT` | `5009` |
| `VPS_USER` | `geo-au` |
| `VPS_APP_DIR` | `/home/geoau/htdocs/www.geoau.app` |
| `VPS_SSH_KEY` | Contenido completo de `%USERPROFILE%\.ssh\id_ed25519_geoau` |
| `SITE_URL` | *(Opcional)* `https://geoau.app` |

Cada push a `main` (o ejecución manual `workflow_dispatch`) ejecuta `scripts/deploy-vps.sh` en el VPS y corre smoke tests públicos contra `https://geoau.app/api/health` y `https://geoau.app/`.

### Despliegue manual desde Windows
```powershell
.\scripts\deploy-vps.ps1
```

---

## 6. Checklist de verificación post-despliegue

- [ ] **HTTPS y redirecciones:**
  - `http://geoau.app` → `301` a `https://geoau.app/`
  - `https://www.geoau.app` → `301` a `https://geoau.app/`
  - `https://geoau.app/` → `HTTP 200` sin errores SSL (`525`/`526`).
- [ ] **Health check y marca:**
  - `curl -sS https://geoau.app/api/health` devuelve `"status":"online"` y `"system":"GeoAu"`.
  - La página principal `/` carga correctamente y muestra `GeoAu`.
- [ ] **Cabeceras de seguridad y estáticos:**
  - `curl -I https://geoau.app/` incluye `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy`, `Permissions-Policy`.
  - `curl -I https://geoau.app/css/styles.css` incluye `Cache-Control: no-cache, must-revalidate` y las cabeceras de seguridad.
- [ ] **Cron y watchdog:**
  - `crontab -l` lista las tres entradas activas (`@reboot`, `*/2 * * * *`, `0 6 * * *`).
  - Ejecutar manualmente `bash scripts/cron-sync-mining.sh` devuelve JSON `"status":"ok"`.
- [ ] **Recursos compartidos del VPS:**
  - `free -h` confirma RAM y swap saludables y que los demás sitios del VPS siguen operativos.
