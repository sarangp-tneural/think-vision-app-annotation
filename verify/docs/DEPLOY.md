# Deploying Sakshi Verify (the Verify module of ThinkVision)

Sakshi Verify is part of the ThinkVision repository. Its backend is `verify/`, and its screens are `frontend/src/modules/verify/`, built together with the rest of the ThinkVision frontend. There is no separate site, no separate login and no separate clone: people sign in to ThinkVision and open **Verify** in its top bar.

**Conventions used below.** Run the commands on the server that already runs ThinkVision.

```bash
export CHECKOUT=~/think-vision          # the ThinkVision checkout on the server (change to yours)
export DATA_DIR=/var/lib/thinkvision/verify   # where Verify keeps videos (see step 3)
```
`export` only lasts for the current shell, so repeat these two lines in a new terminal.

---

## How it fits together

| Piece | What it does | Runs as | Listens on |
|---|---|---|---|
| Postgres | Verify's users, projects, marks and results | Docker (`verify/docker-compose.yml`) | 127.0.0.1:5442 |
| Redis | Job queue between the API and the workers (separate from ThinkVision's Redis on 6379) | Docker | 127.0.0.1:6390 |
| mediamtx | RTSP relay for camera recording and previews | Docker | 127.0.0.1:8554, 9997 |
| Verify API (uvicorn) | The backend, under `/api/verify/` | systemd `sakshi-api` | 127.0.0.1:8100 |
| Media worker (Celery) | Makes the playable copy of each video, one at a time | systemd `sakshi-media` | - |
| Recorder worker (Celery) | RTSP recording | systemd `sakshi-worker` | - |
| Vision worker (Celery) | Finds the person behind a mark (optional, step 10) | systemd `sakshi-vision` | - |
| nginx (already there) | Serves the ThinkVision build, sends `/api/verify/` to :8100 and the rest of `/api/` to ThinkVision (:8000) | system service | 80 / 443 |

**How sign-in works.** The browser sends ThinkVision's login token. The Verify API checks it with ThinkVision's `JWT_SECRET` (the same value in both `.env` files). The first time a person opens Verify, the API asks the ThinkVision API (`/api/auth/me`) for their email and creates their Verify user. Video and picture links use ThinkVision's short-lived media token (`?mt=`). Projects are private to the user who made them.

**Capacity.** Verify's workers share the machine with ThinkVision's API and its training jobs. Plan for about 4 vCPU and 8 GB of RAM extra. Each video is stored twice in `DATA_DIR` (the original and a playable copy); the "no supported sources" row in Part 4 explains when the copy is converted to H.264. Watch the disk.

**Ports.** Keep 5442, 6390, 8100, 8554 and 9997 closed in the firewall. They all listen on 127.0.0.1 only, and the only public ports are nginx's 80 and 443.

---

## Part 1: First-time setup

### 1. Install the software (once)
```bash
sudo apt update
sudo apt install -y ffmpeg docker.io docker-compose-v2
curl -LsSf https://astral.sh/uv/install.sh | sh && source ~/.bashrc
sudo usermod -aG docker $USER && newgrp docker      # then `docker ps` must print a table, not "permission denied"
```
nginx, git and Node are already on the ThinkVision server.

### 2. Get the code
Nothing to clone: `cd $CHECKOUT && git pull` brings `verify/` with it.

### 3. Settings and the data folder
```bash
cp $CHECKOUT/verify/.env.example $CHECKOUT/verify/.env
nano $CHECKOUT/verify/.env
sudo mkdir -p $DATA_DIR && sudo chown -R $USER: $DATA_DIR
```
Set at least these values in `verify/.env`:
```
THINKVISION_JWT_SECRET=<the JWT_SECRET in ThinkVision's backend/.env, exactly the same>
THINKVISION_API_URL=http://127.0.0.1:8000
SECRET_KEY=<output of: openssl rand -hex 32>
DATA_DIR=/var/lib/thinkvision/verify
DATABASE_URL=postgresql+psycopg://sakshi:<DB_PASSWORD>@localhost:5442/sakshi
POSTGRES_PASSWORD=<DB_PASSWORD>
```
- **`THINKVISION_JWT_SECRET`** is what makes sign-in work. If it is empty or different, every call returns 401.
- **`SECRET_KEY`** encrypts the saved camera links. Generate it once and **never change it**, or saved links become unreadable. It no longer signs logins.
- **`<DB_PASSWORD>`**: letters and digits only (for example `openssl rand -hex 16`), because `@ / #` break the URL. Postgres applies the password only on its first start. If the `verify_pgdata` volume already exists from an earlier try, run `docker compose down -v` in `verify/` first. That **deletes the database**.
- **`CORS_ORIGINS`** is not needed here: the browser reaches Verify through the same address as ThinkVision.
- Do not edit `docker-compose.yml` on the server, so that `git pull` never conflicts.
- `verify/.env` is not in git. Keep a copy somewhere safe (see "Backups").

### 4. Start Postgres, Redis and the RTSP relay
```bash
cd $CHECKOUT/verify && docker compose up -d --wait
```
mediamtx is the RTSP relay. Every recording and preview goes through it, because ffmpeg alone cannot do the login some cameras use. If this command says a port (8554 or 9997) is "already allocated", an older Sakshi Verify container is still running: see "Troubleshooting".

### 5. Install the backend and create the tables
```bash
cd $CHECKOUT/verify/backend
uv sync
uv run alembic upgrade head
```

### 6. Link old accounts (only if an older standalone Verify database is being brought over)
Skip this on a new install. Restore the old data first (`pg_dump` on the old server, then load it into the new Postgres, and copy its `data/` folder into `$DATA_DIR`), run `alembic upgrade head` (step 5), then:
```bash
cd $CHECKOUT/verify/backend
export MONGO_URL=...  DB_NAME=...        # the same values as in ThinkVision's backend/.env
uv run python ../scripts/link_thinkvision_users.py            # dry run: only reports
uv run python ../scripts/link_thinkvision_users.py --apply
```
Each old Verify account whose email matches a ThinkVision user is linked, so that person finds their projects when they open Verify. Accounts with no match are listed and left alone. A ThinkVision user whose email belongs to a still-unlinked old account gets a 409 ("not linked yet") until the script has run.

### 7. Install the services (systemd)
The unit files are templates in `verify/deploy/`. This fills in the user, the checkout path and the path to `uv`, and installs them:
```bash
cd $CHECKOUT/verify/deploy
for u in sakshi-api sakshi-worker sakshi-media sakshi-vision; do
  sed -e "s|__CHECKOUT__|$CHECKOUT|g" -e "s|__USER__|$(whoami)|g" -e "s|__UV__|$(which uv)|g" $u.service \
    | sudo tee /etc/systemd/system/$u.service > /dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now sakshi-api sakshi-worker sakshi-media
systemctl is-active sakshi-api sakshi-worker sakshi-media        # all three must say: active
curl -s http://127.0.0.1:8100/api/verify/health                   # {"ok":true}
```
- **`sakshi-api`** and **`sakshi-media`** are required. Without the media worker, uploaded videos stay on "Processing" forever.
- **`sakshi-worker`** is needed for RTSP recording.
- **`sakshi-vision`** is installed by the loop but not enabled here. It is only for "Identify people": see step 10.
- The services read their settings from `verify/.env` themselves, so the unit files contain no secrets.
- `Restart=always` brings them back after a crash or a reboot, and `KillMode=control-group` makes stopping a worker also stop the ffmpeg processes it started.

### 8. nginx
Add the block from `verify/deploy/nginx-verify.conf` inside the existing ThinkVision `server { ... }`, next to the generic `location /api/ { ... }` (their order does not matter), then reload:
```bash
sudo nginx -t && sudo systemctl reload nginx
```
- It must be its own `location /api/verify/` block. nginx uses the longest matching prefix, so it wins over `/api/` wherever it sits in the file.
- It allows 5 GB uploads and turns request and response buffering off, so large uploads stream through and videos can be played and seeked.
- The ThinkVision frontend build in `/var/www/thinkvision` already contains the Verify screens, so there is nothing else to serve. The domain and HTTPS are ThinkVision's, and Verify needs nothing extra.
- File links carry the media token in the URL (`?mt=`). Keep it out of the access log: log `$uri`, not `$request` or `$request_uri`, for `/api/verify/` (the same rule as for `/api/files/` in the ThinkVision README).

### 9. Check it
```bash
sudo ss -tlnp | grep ':8100 '        # uvicorn on 127.0.0.1:8100 only
curl -s http://127.0.0.1:8100/api/verify/health
```
Then in the browser: sign in to ThinkVision as usual and click **Verify** in the top bar (there is no second login). Create a project and upload a short video. The status goes `processing` -> `ready`. Open it, play it, seek in it, and add a few marks.

### 10. Optional: "Identify people" (the vision worker)
This suggests the person behind each mark. It is off until a project turns **Identify people** on, and it only works on new marks. It runs an AI model on the CPU, one mark at a time.

1. **Get the model file(s)** into `$DATA_DIR/models/`. The default model is `yolo26s` (file `yolo26s-960.onnx`). A project can pick `yolo26m`, `yolo11n` or `yolo11s` in its Settings, and each needs its own file. The files are made with `ultralytics`, which the server does not need, so make them on your own computer:
   ```bash
   python -m venv /tmp/yolo && /tmp/yolo/bin/pip install ultralytics onnx
   /tmp/yolo/bin/python verify/scripts/export_person_model.py yolo26s      # writes verify/data/models/yolo26s-960.onnx
   ```
   The old standalone project's `data/models/` folder already has `yolo26s-960.onnx`, `yolo26m-960.onnx`, `yolo11s-960.onnx`, `yolo11n-960.onnx` and `osnet_x0_25_msmt17.onnx` if you still have it, so you can copy those instead.
2. **Copy them to the server.** This runs on your own computer, so write the folder out in full (use your `DATA_DIR` from step 3):
   ```bash
   ssh USER@SERVER "mkdir -p /var/lib/thinkvision/verify/models"
   scp verify/data/models/yolo26s-960.onnx USER@SERVER:/var/lib/thinkvision/verify/models/
   scp verify/data/models/osnet_x0_25_msmt17.onnx USER@SERVER:/var/lib/thinkvision/verify/models/    # optional: matches OUT people with earlier IN people
   ```
3. **Start the worker** on the server:
   ```bash
   sudo systemctl enable --now sakshi-vision
   systemctl is-active sakshi-vision && journalctl -u sakshi-vision -n 20 --no-pager
   ```
4. In the app, turn on **Identify people** in a project's Settings and add a mark to test it.

If an old server says `Unit sakshi-vision.service not found` when you restart all four services, the unit was never installed: run the loop of step 7 again, or leave `sakshi-vision` out of your restart command.

**People pictures are kept on purpose.** The pictures of the people behind marks are stored in `$DATA_DIR/people/<project id>/`. They stay when a mark, a video file or a whole video is deleted, so this folder only grows (a few KB per picture). They are removed only by an explicit delete (one picture, or all of a video's pictures) or when the project is deleted. Include the folder in backups.

### 11. Optional: RTSP cameras
The recorder works **from the server**, so the server must be able to reach the camera. For cameras on a private network or Tailscale, install Tailscale on the server (`curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up`) and check `tailscale status`. People paste the normal `rtsp://user:pass@host/...` link in the app. The password is stored encrypted with `SECRET_KEY` and is never shown again.

---

## Part 2: Updating after code changes

Run these on the server. **Stop any running recording first** (use Stop in the app): restarting the worker orphans a recording that is in progress.

```bash
cd $CHECKOUT && git pull
cd verify && docker compose up -d                       # only matters when docker-compose.yml changed; your database is kept
cd backend && uv sync && uv run alembic upgrade head     # new packages and database migrations (does nothing if there are none)
sudo systemctl restart sakshi-api sakshi-worker sakshi-media    # add sakshi-vision if you use it
# the frontend: the usual ThinkVision steps (yarn install, yarn build, copy to /var/www/thinkvision);
# the Verify screens are part of that build
```

| What changed | What to run |
|---|---|
| Frontend only (`frontend/`) | the ThinkVision frontend build and copy |
| `verify/backend` code only | restart **all** the `sakshi-*` services (the workers keep running old code until restarted) |
| A new Verify migration | `uv sync`, `alembic upgrade head`, then restart the services |
| `verify/.env` | edit it, then restart the services |
| `verify/docker-compose.yml` | `docker compose up -d` in `verify/` |
| `verify/deploy/*.service` | run the loop of step 7 again, then `sudo systemctl daemon-reload` and restart |
| nginx | `sudo nginx -t && sudo systemctl reload nginx` |

**`git pull` conflicts on `docker-compose.yml`:** this means it was edited on the server (step 3 says not to). Either `git stash && git pull && git stash pop`, or move the setting into `verify/.env`.

**Maintenance scripts** (run only when a release says so):
```bash
cd $CHECKOUT/verify
uv run --project backend python scripts/backfill_video_details.py          # dry run; add --apply to write
uv run --project backend python scripts/reprocess_playback.py --all --dry-run
```

---

## Part 3: Running it on your own computer (development)

The short version (the full version is in `verify/README.md`):
```bash
cd verify
cp .env.example .env     # set THINKVISION_JWT_SECRET and CORS_ORIGINS=["http://localhost:3000"]
./run.sh                 # Postgres, Redis, migrations, the API on :8100 and the three workers
```
and in `frontend/.env`: `REACT_APP_VERIFY_URL=http://localhost:8100`, then `yarn start` and sign in to ThinkVision at http://localhost:3000.

- **`CORS_ORIGINS` is needed locally**, because the page (port 3000) and the API (port 8100) are different origins. Without it the browser's preflight requests get `400 Bad Request` and every call fails. In production nginx makes them one origin, so it is not needed there.
- The data folder is created on first use, so there is nothing to make by hand.

---

## Part 4: Troubleshooting

```bash
systemctl status sakshi-api sakshi-worker sakshi-media --no-pager
journalctl -u sakshi-api -n 50 --no-pager            # API log (add -f to follow)
journalctl -u sakshi-media -n 50 --no-pager          # video conversion log
journalctl -u sakshi-worker -n 50 --no-pager         # recorder log
cd $CHECKOUT/verify && docker compose ps             # Postgres, Redis, mediamtx
sudo tail -20 /var/log/nginx/error.log               # nginx errors
df -h $DATA_DIR                                      # disk space (videos are large)
```

| Symptom | Likely cause and fix |
|---|---|
| Verify opens but every call returns 401 | `THINKVISION_JWT_SECRET` in `verify/.env` is empty or is not ThinkVision's `JWT_SECRET`. Fix it and restart `sakshi-api`. |
| 503 "Cannot reach ThinkVision" the first time someone opens Verify | `THINKVISION_API_URL` is wrong, or the ThinkVision API is down. |
| 409 "not linked to ThinkVision yet" | An older Verify account has that email. Run `scripts/link_thinkvision_users.py` (step 6). |
| In the browser console, `OPTIONS ... 400` on local development | `CORS_ORIGINS` does not include the address of the page (Part 3). |
| `/api/verify/...` returns ThinkVision's own 404 | The `location /api/verify/` block is missing (step 8). |
| nginx 502 | The API is not running: `systemctl status sakshi-api`. |
| Upload fails on a big file | `client_max_body_size` is too small in the `/api/verify/` block, or the disk is full. |
| Recording says `No such file or directory: 'ffmpeg'` | ffmpeg is not installed (step 1). `sudo apt install -y ffmpeg`, then restart `sakshi-worker sakshi-media sakshi-api`. |
| Recording says the camera did not connect | Test from the server: `ffprobe -rtsp_transport tcp -v error -show_streams "rtsp://<user>:<password>@<camera-ip>:<port>/<path>" \| head`. A timeout or refusal means the server cannot reach the camera (firewall, VPN, private network). |
| A video stays on "Processing" | The media worker is down: `systemctl status sakshi-media`. |
| The player shows "The element has no supported sources" | The playable copy is in a format this browser cannot decode. Cameras often record **HEVC (H.265)**, which Chrome on Linux cannot play. On the Videos tab choose **⋯ → Convert to H.264…** for that video. The original is not changed. New projects convert videos to H.264 automatically (the default). If the project has **Keep original format** switched on, turn it off in the project's Settings. |
| Videos stop playing after about an hour | The player replaces the expired media token by itself. If it does not, reload the page. |
| Recording stuck on "waiting for the recorder" | The recorder worker is down: `systemctl status sakshi-worker`. See "If a recording misbehaves" in `verify/README.md`. |
| "The RTSP relay is not running" | `cd $CHECKOUT/verify && docker compose up -d mediamtx`. |
| `docker compose up` fails with "port is already allocated" on 8554 or 9997 | An older Sakshi Verify container (`sakshi-verify-mediamtx-1`) already holds the relay's ports. Stop and remove it (`docker rm -f sakshi-verify-mediamtx-1`), then run `docker compose up -d --wait` again, only when no recording is running through it. |
| Camera unreachable | The server cannot reach it: check Tailscale and the firewall. |
| Saved camera links unreadable | `SECRET_KEY` was changed. Re-enter the links. |
| `permission denied ... docker.sock` | The user is not in the `docker` group (step 1). |

---

## Backups

Three things hold Verify's data, plus its settings:

| What | Where | How |
|---|---|---|
| Database | Docker volume `verify_pgdata` | `cd $CHECKOUT/verify && docker compose exec -T postgres pg_dump -U sakshi sakshi > ~/verify-$(date +%F).sql` |
| Videos and people pictures | `$DATA_DIR` (`videos/`, `people/`, `models/`) | copy or snapshot the folder (it can be large) |
| Settings | `$CHECKOUT/verify/.env` | keep a copy somewhere safe, especially `SECRET_KEY`: without it saved camera links cannot be decrypted |

Restore the database with `docker compose exec -T postgres psql -U sakshi sakshi < file.sql` into an empty database. A nightly job for the dump and for `$DATA_DIR`, next to ThinkVision's own backup of `/var/lib/thinkvision/storage`, is a good idea.
