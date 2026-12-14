# ThinkVision: deployment guide

How to install, run, update, back up and troubleshoot the whole ThinkVision project on one Linux server: the web app, the API, the job workers, MongoDB, Redis, nginx, and the **Verify** module (Sakshi Verify).

Never put real secrets (JWT secret, API keys, passwords) in this file or in git. Every `<...>` below is a value you fill in.

Related files: [README.md](README.md) (what the product is), [SETUP.md](SETUP.md) (local development), [verify/docs/DEPLOY.md](verify/docs/DEPLOY.md) (Verify in more detail).

---

## 1. What runs where

One server, one domain. nginx serves the React build and forwards `/api/` to the right backend. Everything except nginx listens on `127.0.0.1` only.

| Part | What it is | Port | Run by |
|---|---|---|---|
| nginx | HTTPS, React build, reverse proxy | 80 / 443 | system |
| ThinkVision API | FastAPI (`backend/server.py`) | 8000 | `thinkvision-api.service` |
| GPU worker | Celery queue `gpu` (YOLO training, batch auto-label), concurrency 1 | none | `thinkvision-worker-gpu.service` |
| Media worker + beat | Celery queue `media` (video frame extraction) plus the stale-job reconciler | none | `thinkvision-worker-media.service` |
| MongoDB 7 | All ThinkVision data | 27017 | system |
| Redis 7 | ThinkVision job queue | 6379 | system |
| Verify API | FastAPI (`verify/backend`), reached at `/api/verify/*` | 8100 | `sakshi-api.service` |
| Verify workers | Celery: `sakshi-media` (video processing), `sakshi-worker` (RTSP recording), `sakshi-vision` (optional, "Identify people") | none | `sakshi-*.service` |
| Verify containers | Postgres, its own Redis, mediamtx (RTSP relay) | 5442, 6390, 8554, 9997 | Docker Compose in `verify/` |

Files live in:

| What | Where |
|---|---|
| Code | `/opt/thinkvision` (a git checkout) |
| ThinkVision uploads, models, exports | `/var/lib/thinkvision/storage` (`STORAGE_DIR`) |
| Dataset import scratch space | `/var/lib/thinkvision/import-tmp` (`IMPORT_TMP_DIR`) |
| Celery beat schedule | `/var/lib/thinkvision/celerybeat` |
| Verify videos and models | `/var/lib/thinkvision/verify` (`DATA_DIR`) |
| React build served by nginx | `/var/www/thinkvision` |

Sign-in is shared. Verify does not have its own login: it accepts the ThinkVision token and creates a matching user on first visit.

## 2. Before you start

**Server.** Ubuntu 22.04 or 24.04, root or sudo. Sizing:

- ThinkVision alone: 4 vCPU, 16 GB RAM.
- With Verify on the same server: add about 4 vCPU and 8 GB.
- Training needs an NVIDIA GPU with a working driver (`nvidia-smi` must work). Without a GPU, training and auto-label still run, but slowly on the CPU.
- Disk: put `/var/lib/thinkvision` on a large disk. Datasets, models and Verify videos are the big items. Verify keeps each video twice (original plus a browser-playable copy), so plan for that.

**Things you need from the owner:**

- The domain name and a DNS record pointing at the server.
- `EMERGENT_LLM_KEY` (the API will not start without it, even if nobody uses Gemini auto-label).
- Optional: `RESEND_API_KEY` for invite emails.

**Decide once and never change on a live install:** `APP_NAME` (default `visionforge`). It is part of the storage paths, so changing it orphans every stored file.

## 3. First install

### 3.1 System packages

```bash
sudo apt update
sudo apt install -y git nginx redis-server ffmpeg python3.11 python3.11-venv python3-pip curl \
                    ca-certificates gnupg certbot python3-certbot-nginx
# Node 20 and yarn (for the frontend build; can be on another machine)
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash - && sudo apt install -y nodejs
sudo npm i -g yarn
# MongoDB 7: follow https://www.mongodb.com/docs/manual/tutorial/install-mongodb-on-ubuntu/
sudo systemctl enable --now mongod redis-server
```

If Python 3.11 is not in your Ubuntu release, use 3.12 or the deadsnakes PPA. ffmpeg is used by the video features; the pipeline falls back to a bundled one if it is missing, but install it anyway.

Redis must keep its data across restarts, or queued jobs are lost on a reboot. In `/etc/redis/redis.conf` set `appendonly yes`, then `sudo systemctl restart redis-server`.

Both databases must stay on `127.0.0.1` (the default). Do not open 27017 or 6379 in the firewall.

### 3.2 User, folders and code

```bash
sudo useradd --system --create-home --shell /bin/bash appuser
sudo mkdir -p /opt/thinkvision /var/lib/thinkvision/{storage,import-tmp,verify} /var/www/thinkvision
sudo chown -R appuser:appuser /opt/thinkvision /var/lib/thinkvision
sudo -u appuser git clone <repository-url> /opt/thinkvision
cd /opt/thinkvision && sudo -u appuser git checkout main
```

### 3.3 Backend environment

```bash
cd /opt/thinkvision/backend
sudo -u appuser python3.11 -m venv .venv
sudo -u appuser .venv/bin/pip install --upgrade pip
sudo -u appuser .venv/bin/pip install -r requirements.txt \
    --extra-index-url https://d33sy5i8bnduwe.cloudfront.net/simple/ \
    --extra-index-url https://download.pytorch.org/whl/cu130
```

> **Torch index.** `requirements.txt` pins `torch==2.13.0+cu130` and `torchvision==0.28.0+cu130`, so the **cu130** index above is the one that works. The README mentions the CPU index (`whl/cpu`), but the `+cu130` pins do not exist there, so the install fails on that index. On a server **without a GPU**, edit the two pins to the plain CPU build first (`torch==2.13.0`, `torchvision==0.28.0`) and use `https://download.pytorch.org/whl/cpu` as the extra index. Do not commit that edit.

Create `backend/.env`. Placeholders only; fill them in on the server.

```bash
sudo -u appuser tee /opt/thinkvision/backend/.env >/dev/null <<'EOF'
# ---- Required ----
MONGO_URL=mongodb://127.0.0.1:27017
DB_NAME=thinkvision
JWT_SECRET=<run: python3 -c "import secrets;print(secrets.token_urlsafe(64))">
EMERGENT_LLM_KEY=<emergent-llm-key>

# ---- Production ----
APP_ENV=production
CORS_ORIGINS=https://<your-domain>
APP_URL=https://<your-domain>
STORAGE_DIR=/var/lib/thinkvision/storage
IMPORT_TMP_DIR=/var/lib/thinkvision/import-tmp
REDIS_URL=redis://127.0.0.1:6379/0

# ---- Optional ----
BRAND_NAME=ThinkVision
ALLOWED_EMAIL_DOMAIN=
RESEND_API_KEY=
SENDER_EMAIL=onboarding@resend.dev
EOF
sudo chmod 600 /opt/thinkvision/backend/.env
```

All settings:

| Variable | Default | Notes |
|---|---|---|
| `MONGO_URL`, `DB_NAME` | none | **Required.** |
| `JWT_SECRET` | none | **Required.** Signs login and media tokens. Verify must be given the same value. Changing it signs everyone out. |
| `EMERGENT_LLM_KEY` | none | **Required** at startup. |
| `APP_ENV` | unset | Set `production`. The API then refuses to start if `CORS_ORIGINS` contains `*`. |
| `CORS_ORIGINS` | `http://localhost:3000` only | Comma-separated origins. With nginx serving both the app and the API on one domain it is only needed for safety, but set it. |
| `APP_URL` | none | Used in invite email links. |
| `APP_NAME` | `visionforge` | Storage path prefix. Never change on an existing install. |
| `BRAND_NAME` | `ThinkVision` | Display name. |
| `ALLOWED_EMAIL_DOMAIN` | empty | Empty means open registration. |
| `RESEND_API_KEY`, `SENDER_EMAIL` | empty | Invites are skipped when empty. |
| `STORAGE_DIR` | `/var/lib/thinkvision/storage` | Must be writable by `appuser`. |
| `IMPORT_TMP_DIR` | OS temp dir | Point it at the big disk. Zip imports can be 20 GiB. |
| `REDIS_URL` | local Redis | Used by the API and both workers. |
| `CELERY_EAGER` / `JOB_MODE=inline` | off | Run jobs inside the API process. Development only. |
| `JOB_STALE_SECONDS` | 300 | When the reconciler treats a job as dead. |
| `MAX_ZIP_EXPORT_IMAGES` | 20000 | Export size cap. |
| `IMPORT_MAX_ZIP_BYTES` | 20 GiB | Keep the nginx `client_max_body_size` above this. |
| `IMPORT_MAX_IMAGE_BYTES` | 50 MiB | |
| `IMPORT_MAX_FILES` | 200000 | |
| `IMPORT_MAX_TOTAL_BYTES` | 40 GiB | |
| `ALLOW_LEGACY_AUTH_QUERY` | unset | Leave unset. |

Fixed limits in the code: image uploads 10 MB, video uploads 200 MB.

### 3.4 Accounts

Anyone can register on the sign-in page unless you set `ALLOWED_EMAIL_DOMAIN`. There is no built-in admin: the global **manager** role is a read-only company dashboard. Create one from the command line (the password is prompted, never passed as an argument):

```bash
cd /opt/thinkvision/backend
sudo -u appuser .venv/bin/python scripts/create_manager.py --email <you>@tneuralai.com --name "Company Manager"
```

The email must be on the company domain (`ALLOWED_EMAIL_DOMAIN`, default `tneuralai.com`). Re-running for the same email resets that manager's password.

### 3.5 systemd units for ThinkVision

Three units. They run as `appuser`, read `backend/.env`, and can only write under `/var/lib/thinkvision`.

`/etc/systemd/system/thinkvision-api.service`

```ini
[Unit]
Description=ThinkVision API (uvicorn)
After=network-online.target mongod.service redis-server.service
Wants=network-online.target

[Service]
Type=simple
User=appuser
Group=appuser
WorkingDirectory=/opt/thinkvision/backend
EnvironmentFile=/opt/thinkvision/backend/.env
# ONE uvicorn process, never --reload. Dataset import and pipeline stages run in-process,
# and startup marks in-flight imports as interrupted.
ExecStart=/opt/thinkvision/backend/.venv/bin/uvicorn server:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=always
RestartSec=3
TimeoutStopSec=30
LimitNOFILE=65536
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/thinkvision

[Install]
WantedBy=multi-user.target
Alias=thinkvision.service
```

`/etc/systemd/system/thinkvision-worker-gpu.service`

```ini
[Unit]
Description=ThinkVision GPU worker (celery, queue gpu)
After=network-online.target mongod.service redis-server.service
Wants=network-online.target

[Service]
Type=simple
User=appuser
Group=appuser
WorkingDirectory=/opt/thinkvision/backend
EnvironmentFile=/opt/thinkvision/backend/.env
Environment=PATH=/opt/thinkvision/backend/.venv/bin:/usr/local/bin:/usr/bin:/bin
Environment=LOGLEVEL=info
ExecStart=/opt/thinkvision/backend/scripts/run_worker.sh gpu
Restart=always
RestartSec=5
TimeoutStopSec=120
KillMode=mixed
LimitNOFILE=65536
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/thinkvision
# GPU hosts: give the service user access to /dev/nvidia*
SupplementaryGroups=video render

[Install]
WantedBy=multi-user.target
```

`/etc/systemd/system/thinkvision-worker-media.service`

```ini
[Unit]
Description=ThinkVision media worker + beat (celery, queue media)
After=network-online.target mongod.service redis-server.service
Wants=network-online.target

[Service]
Type=simple
User=appuser
Group=appuser
WorkingDirectory=/opt/thinkvision/backend
EnvironmentFile=/opt/thinkvision/backend/.env
Environment=PATH=/opt/thinkvision/backend/.venv/bin:/usr/local/bin:/usr/bin:/bin
Environment=LOGLEVEL=info
Environment=CELERY_BEAT_DB=/var/lib/thinkvision/celerybeat
ExecStart=/opt/thinkvision/backend/scripts/run_worker.sh media
Restart=always
RestartSec=5
TimeoutStopSec=60
KillMode=mixed
LimitNOFILE=65536
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/thinkvision

[Install]
WantedBy=multi-user.target
```

Rules to keep:

- Exactly **one** media worker. It carries celery beat (`-B`); two of them would run the reconciler twice.
- The GPU worker runs one job at a time (`-c 1`). Do not raise it.
- Remove the `SupplementaryGroups` line on a server without a GPU.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now thinkvision-api thinkvision-worker-gpu thinkvision-worker-media
systemctl is-active thinkvision-api thinkvision-worker-gpu thinkvision-worker-media    # three times: active
curl -s http://127.0.0.1:8000/api/                                                     # a small JSON reply
```

### 3.6 Frontend build

Build on the server (or any machine) and copy the result to `/var/www/thinkvision`.

```bash
cd /opt/thinkvision/frontend
echo 'REACT_APP_BACKEND_URL=https://<your-domain>' | sudo -u appuser tee .env >/dev/null
sudo -u appuser yarn install --frozen-lockfile
sudo -u appuser yarn build
sudo rsync -a --delete build/ /var/www/thinkvision/
```

- `REACT_APP_BACKEND_URL` is the **origin only**. The app adds `/api` itself.
- **Do not set `REACT_APP_VERIFY_URL` for a production build.** It exists only so a developer can point the Verify screens at a different port. If it is in `frontend/.env` when you build, it is baked into the files and Verify breaks in production. Check with `grep VERIFY frontend/.env` (it should print nothing).

### 3.7 nginx and HTTPS

`/etc/nginx/sites-available/thinkvision` (replace `<your-domain>`), then:

```bash
sudo ln -s /etc/nginx/sites-available/thinkvision /etc/nginx/sites-enabled/
sudo certbot certonly --nginx -d <your-domain>        # or any certificate you already have
sudo nginx -t && sudo systemctl reload nginx
```

```nginx
# Access log format WITHOUT query strings. File URLs carry ?mt=<media token>, which must not be written to disk.
# (This goes at http level: put it in a file under /etc/nginx/conf.d/ if it is not in nginx.conf.)
log_format thinkvision_noargs '$remote_addr - $remote_user [$time_local] "$request_method $uri $server_protocol" '
                              '$status $body_bytes_sent "$http_user_agent" rt=$request_time';
map $http_upgrade $connection_upgrade { default upgrade; '' close; }

server {
    listen 80;
    listen [::]:80;
    server_name <your-domain>;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name <your-domain>;

    ssl_certificate     /etc/letsencrypt/live/<your-domain>/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/<your-domain>/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;

    access_log /var/log/nginx/thinkvision.access.log thinkvision_noargs;
    error_log  /var/log/nginx/thinkvision.error.log error;   # keep at "error": it can print ?mt= URLs

    add_header X-Content-Type-Options nosniff always;
    add_header X-Frame-Options DENY always;
    add_header Referrer-Policy same-origin always;
    add_header Strict-Transport-Security "max-age=31536000" always;

    # Must be larger than IMPORT_MAX_ZIP_BYTES (20 GiB default).
    client_max_body_size 21g;
    client_body_timeout 3600s;

    root /var/www/thinkvision;
    index index.html;

    # ---- React app ----
    location / { try_files $uri /index.html; }
    location = /index.html { add_header Cache-Control "no-cache"; }
    location /static/ { expires 1y; add_header Cache-Control "public, immutable"; }

    # ---- ThinkVision API ----
    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_request_buffering off;          # stream big zip imports
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
    }
    location /api/files/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Range $http_range;
        proxy_set_header If-Range $http_if_range;
        proxy_max_temp_file_size 0;
        access_log /var/log/nginx/thinkvision.files.log thinkvision_noargs;
    }
    location /api/pipeline/runs/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Range $http_range;
        proxy_set_header If-Range $http_if_range;
        proxy_read_timeout 3600s;
    }

    # ---- Verify API (own location; the longest matching prefix wins, so the order of the /api/ blocks does not matter) ----
    location /api/verify/ {
        proxy_pass http://127.0.0.1:8100;
        client_max_body_size 5g;
        proxy_request_buffering off;          # stream the 4 GB upload
        proxy_buffering off;                  # stream video back, so seeking works
        proxy_read_timeout 600s;
        proxy_send_timeout 600s;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        access_log /var/log/nginx/thinkvision.verify.log thinkvision_noargs;
    }
}
```

Leave the `/api/verify/` block in even if you are not installing Verify yet; it is harmless (it answers 502 until section 4 is done).

### 3.8 Firewall

Open only 22, 80 and 443 (`sudo ufw allow OpenSSH && sudo ufw allow 'Nginx Full' && sudo ufw enable`). Every other port in section 1 must stay on `127.0.0.1`.

### 3.9 Smoke test

1. `https://<your-domain>/` shows the sign-in page.
2. Register or sign in with the manager account.
3. Create a project, upload a few images, draw a box. The image appears again after a page refresh (this proves storage and the media token).
4. Upload a short video to a project: frames appear (proves Redis and the media worker).
5. `sudo journalctl -u thinkvision-api -u thinkvision-worker-media --since "10 min ago"` shows no tracebacks.
6. Training needs a GPU. Start a small one and watch `journalctl -fu thinkvision-worker-gpu`.

Remote training and the deploy pipeline use SSH to other machines (paramiko). Those credentials are entered in the app, per run; nothing for the server's own `.env`. The server must be able to reach the target machines over SSH.

---

## 4. Verify module (Sakshi Verify)

Verify is a separate backend living in `verify/` of the same checkout. It runs beside ThinkVision on port 8100. Its screens are already part of the frontend build from section 3.6. Full detail and troubleshooting: [verify/docs/DEPLOY.md](verify/docs/DEPLOY.md). Short version:

```bash
# 1. tools: Docker and uv, for appuser
sudo apt install -y ffmpeg docker.io docker-compose-v2      # ffmpeg is required: recording and video processing fail without it
sudo usermod -aG docker appuser
sudo -u appuser sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh'

# 2. settings
cd /opt/thinkvision/verify
sudo -u appuser cp .env.example .env
sudo -u appuser nano .env
sudo chmod 600 .env
```

Set in `verify/.env`:

| Variable | Value |
|---|---|
| `THINKVISION_JWT_SECRET` | The **same** value as `JWT_SECRET` in `backend/.env`. If they differ, every Verify request is a 401. |
| `THINKVISION_API_URL` | `http://127.0.0.1:8000` |
| `SECRET_KEY` | A new random value, made once. |
| `POSTGRES_PASSWORD`, `DATABASE_URL` | A new password, the same in both. |
| `DATA_DIR` | `/var/lib/thinkvision/verify` |
| `CORS_ORIGINS` | `["https://<your-domain>"]` (a JSON list) |

```bash
# 3. containers (Postgres, Redis, mediamtx)
cd /opt/thinkvision/verify && sudo -u appuser docker compose up -d --wait

# 4. backend and database
cd /opt/thinkvision/verify/backend
sudo -u appuser sh -c 'uv sync && uv run alembic upgrade head'

# 5. services
cd /opt/thinkvision/verify/deploy
for u in sakshi-api sakshi-worker sakshi-media sakshi-vision; do
  sed -e "s|__CHECKOUT__|/opt/thinkvision|g" -e "s|__USER__|appuser|g" -e "s|__UV__|/home/appuser/.local/bin/uv|g" $u.service \
    | sudo tee /etc/systemd/system/$u.service > /dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now sakshi-api sakshi-worker sakshi-media
curl -s http://127.0.0.1:8100/api/verify/health        # {"ok":true}
```

- `sakshi-api` and `sakshi-media` are required (without the media worker videos stay on "Processing"). `sakshi-worker` is for RTSP recording. `sakshi-vision` is optional ("Identify people"; needs ONNX model files in `$DATA_DIR/models/`).
- The `/api/verify/` nginx block is already in section 3.7. The Verify units do not use hardening beyond `Restart=always`; they read `verify/.env` themselves.
- **Moving from an old standalone Sakshi Verify:** restore its database dump and `rsync` its data folder, run `alembic upgrade head`, then link accounts by email: `cd verify/backend && uv run python ../scripts/link_thinkvision_users.py` (dry run; add `--apply` to write). It needs `MONGO_URL` and `DB_NAME` in the environment. Unmatched accounts are reported, not deleted.
- **Check:** sign in to ThinkVision, click **Verify** in the top bar (no second login), create a project, upload a video, play and seek it, add marks.

> **H.264 and HEVC.** Chrome on Linux often cannot play HEVC (H.265) videos. If a video shows "The element has no supported sources", open the video's **⋯ menu → Convert to H.264…**, or make sure "Keep original format" is off in the project's Settings (new projects convert to H.264 by default).

---

## 5. Updating

> **Server layouts differ.** This guide uses separate units (`thinkvision-api`, `thinkvision-worker-gpu`, `thinkvision-worker-media`) and `/opt/thinkvision` with the user `appuser`. A simpler existing install may have only **`thinkvision.service`** (the README's name), a checkout in a home folder such as `~/think-vision-app-annotation`, and `JOB_MODE=inline` in `backend/.env`. In that layout jobs run inside the API process, there are no ThinkVision workers, and you restart ThinkVision with `sudo systemctl restart thinkvision`. That restart interrupts a running training, auto-label or dataset import. Check what you have with `systemctl list-unit-files | grep -i thinkvision` and `grep JOB_MODE backend/.env`. Replace the paths and user in the commands below with your own. The Verify units (`sakshi-*`) are the same on both layouts.

### Which command after which change

Always start with `git pull --ff-only` in the checkout. Then:

| What changed | Run |
|---|---|
| ThinkVision backend code (`backend/`) | restart the ThinkVision unit(s) |
| ThinkVision `backend/requirements.txt` | `pip install -r requirements.txt` in the backend venv, then restart |
| A ThinkVision data migration script | dry run, then `--apply` (below), then restart |
| Anything in `frontend/` (including the Verify screens) | the frontend build and copy below, then hard-refresh the browser (Ctrl+Shift+R) |
| Verify backend code (`verify/backend/app/`) | `sudo systemctl restart sakshi-api sakshi-worker sakshi-media` (**all three**: the workers keep running old code until restarted) |
| Verify dependencies (`pyproject.toml`, `uv.lock`) | `cd verify/backend && uv sync`, then restart the three |
| A new Verify migration (`verify/backend/alembic/versions/`) | Postgres dump first, then `uv run alembic upgrade head`, then restart the three |
| `verify/.env` (not in git) | edit it, then restart the three |
| `verify/deploy/sakshi-*.service` | redo the install loop in section 4 and `sudo systemctl daemon-reload`, then restart |
| `verify/docker-compose.yml` or `mediamtx.yml` | `cd verify && docker compose up -d` |
| nginx config | `sudo nginx -t && sudo systemctl reload nginx` |

Restarting `sakshi-worker` stops a recording in progress, so stop recordings in the app first. After any update check `systemctl is-active` for each unit, `curl -s https://<your-domain>/api/verify/health`, and `journalctl -u sakshi-api -n 30` for errors.

### Full update sequence

Take a backup first for anything with a migration (section 6).

```bash
cd /opt/thinkvision && sudo -u appuser git pull --ff-only

# Backend: dependencies (only if requirements.txt changed)
cd backend && sudo -u appuser .venv/bin/pip install -r requirements.txt \
    --extra-index-url https://d33sy5i8bnduwe.cloudfront.net/simple/ --extra-index-url https://download.pytorch.org/whl/cu130

# Data migrations (only when the release notes or `git log -- backend/scripts` show a new one).
# Always dry-run first; --apply writes.
sudo -u appuser .venv/bin/python scripts/<migration>.py
sudo -u appuser .venv/bin/python scripts/<migration>.py --apply

sudo systemctl restart thinkvision-api thinkvision-worker-gpu thinkvision-worker-media

# Frontend
cd ../frontend && grep VERIFY .env          # must print nothing
sudo -u appuser yarn install --frozen-lockfile && sudo -u appuser yarn build
sudo rsync -a --delete build/ /var/www/thinkvision/

# Verify (only if verify/ changed)
cd ../verify/backend && sudo -u appuser sh -c 'uv sync && uv run alembic upgrade head'
sudo systemctl restart sakshi-api sakshi-worker sakshi-media
```

Migration scripts in `backend/scripts/`: `migrate_class_lock.py`, `migrate_import_schema.py`, `migrate_merge_indexes.py`, `backfill_content_hash.py`, `backfill_review_status.py`. They are safe to re-run. `cleanup_test_data.py` is for test databases, never production.

Restarting the API marks any in-flight dataset import as interrupted. Restarting the GPU worker mid-training is allowed (warm shutdown up to 120 s, then the job is re-queued by the reconciler). Pick a quiet moment.

**Rolling back:** `git log --oneline`, `sudo -u appuser git checkout <previous-commit>`, redo the backend restart and frontend build. If a release changed the database format, restore from the backup instead. For Verify, `uv run alembic downgrade -1` steps one migration back (take a Postgres dump first).

---

## 6. Backups

Back up **in this order**, because the database points at files:

| What | How |
|---|---|
| MongoDB (do this first) | `mongodump --uri="$MONGO_URL" --db=thinkvision --gzip --archive=/backup/mongo-$(date +%F).gz` |
| `/var/lib/thinkvision/storage` | `rsync -a /var/lib/thinkvision/storage/ /backup/storage/` (or filesystem snapshot) |
| `backend/.env` | Copy to a safe, access-controlled place. Losing `JWT_SECRET` only signs people out; losing `APP_NAME` or the storage folder loses data. |
| Verify Postgres | `docker exec <postgres-container> pg_dump -U <user> <db> > /backup/verify-$(date +%F).sql` (find the container name with `docker ps`) |
| Verify files | `rsync -a /var/lib/thinkvision/verify/ /backup/verify/` |
| `verify/.env` | Keep a copy. The database password in it is needed to reuse the Postgres volume. |

Restore: `mongorestore --gzip --archive=<file> --drop`, put the storage folder back, start the services. Test a restore on a spare machine at least once.

## 7. Monitoring and logs

```bash
systemctl status thinkvision-api thinkvision-worker-gpu thinkvision-worker-media sakshi-api sakshi-media
sudo journalctl -fu thinkvision-api               # follow API logs
sudo journalctl -u thinkvision-worker-gpu --since today
df -h /var/lib/thinkvision                        # disk
nvidia-smi                                        # GPU
redis-cli llen gpu; redis-cli llen media          # queued jobs
```

- Version and build info: `GET /api/system/versions` (needs a login).
- Alert on: any unit not `active`, disk above 80 percent, the `gpu` queue growing while the GPU worker is idle, and 5xx in `/var/log/nginx/thinkvision.error.log`.
- Rotate nginx logs (the Ubuntu package does this already); keep the error log readable only by root, since it may contain media-token URLs.

## 8. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| API will not start: missing variable | `MONGO_URL`, `DB_NAME`, `JWT_SECRET` and `EMERGENT_LLM_KEY` are all required. |
| API refuses to start: CORS | `APP_ENV=production` with `*` in `CORS_ORIGINS`. Use the real origin. |
| Browser shows CORS or "blocked" errors | `CORS_ORIGINS` does not list the exact origin (scheme plus host, no trailing slash). |
| `413 Request Entity Too Large` | nginx `client_max_body_size` is smaller than the upload. Images are capped at 10 MB and videos at 200 MB by the API anyway; zips need the 21g setting. |
| Zip import stalls or ends "interrupted" | The API restarted during the import. Run it again. Check `IMPORT_TMP_DIR` has space. |
| Uploaded video never gets frames | Media worker not running or Redis down: `systemctl status thinkvision-worker-media`, `redis-cli ping`. |
| Training never starts | GPU worker down, or driver missing (`nvidia-smi`). Jobs sit in the `gpu` queue until it runs. |
| Same job reconciled twice | Two media workers (two beats). Run exactly one. |
| `pip install` fails on `torch+cu130` | Wrong index. See the torch note in section 3.3. |
| Images 401 after a while | Media tokens last 1 hour; the app renews them. If it persists, the server clock is wrong (`timedatectl`). |
| Verify: every call 401 | `THINKVISION_JWT_SECRET` differs from `JWT_SECRET`. Fix and restart `sakshi-api`. |
| Verify: 502 on `/api/verify/` | `sakshi-api` is down: `journalctl -u sakshi-api`. |
| Verify: blank page or wrong server | `REACT_APP_VERIFY_URL` was set during the frontend build. Remove it and rebuild. |
| Verify: videos stay "Processing" | `sakshi-media` not running, or the containers are down (`docker compose ps` in `verify/`). |
| Verify: "The element has no supported sources" | HEVC video. Convert it to H.264 (section 4). |
| Verify: recording says `No such file or directory: 'ffmpeg'`, or uploads never finish | ffmpeg is not installed. `sudo apt install -y ffmpeg`, then `sudo systemctl restart sakshi-worker sakshi-media sakshi-api`. |
| Verify: recording says the camera did not connect | Check the camera from the server itself: `ffprobe -rtsp_transport tcp -v error -show_streams "rtsp://<user>:<password>@<camera-ip>:<port>/<path>" \| head`. If that times out or is refused, the server cannot reach the camera (firewall, VPN, private network). It is not a Verify fault. |
| Verify: Storage page error | `DATA_DIR` missing or not writable by `appuser`. |
| Verify containers fail with "port is already allocated" | An old container (for example from the standalone project) holds 8554 or 9997. `docker ps`, then `docker rm -f <name>`. |

## 9. Security checklist

- [ ] `backend/.env` and `verify/.env` are `chmod 600`, owned by `appuser`, and not in git.
- [ ] `JWT_SECRET` is long and random (64+ characters), and the same value is in `THINKVISION_JWT_SECRET`.
- [ ] `APP_ENV=production` and `CORS_ORIGINS` lists only your domain.
- [ ] HTTPS only; HTTP redirects; certificate renewal works (`sudo certbot renew --dry-run`).
- [ ] MongoDB, Redis, Postgres, uvicorn ports are on `127.0.0.1`; the firewall allows only 22, 80, 443.
- [ ] MongoDB has authentication enabled if anything other than this server can reach it.
- [ ] nginx access logs use `thinkvision_noargs` (no query strings); the error log stays at `error`.
- [ ] `ALLOW_LEGACY_AUTH_QUERY` is unset.
- [ ] Services run as `appuser`, not root.
- [ ] Backups exist and one restore has been tested.
- [ ] The default registration policy (`ALLOWED_EMAIL_DOMAIN`) is a deliberate choice.

## 10. Local development (short)

Full version in [SETUP.md](SETUP.md). In short: MongoDB in Docker (`thinkvision-mongo`), backend in a venv with `uvicorn server:app --reload --host 0.0.0.0 --port 8000` from `backend/`, frontend with `yarn start` (SETUP.md uses `PORT=4321` because 3000 is used by another project on that machine). Set `CELERY_EAGER=1` to run jobs in the API process without Redis and workers. For Verify: `verify/run.sh` (API on 8100), `docker compose up -d --wait` in `verify/`, and add `CORS_ORIGINS=["http://localhost:3000"]` (your frontend origin) to `verify/.env`; `REACT_APP_VERIFY_URL=http://localhost:8100` in `frontend/.env` points the UI at it. Never use `--reload` or `--host 0.0.0.0` on a server.
