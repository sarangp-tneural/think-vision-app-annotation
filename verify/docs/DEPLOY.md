# Deploying Sakshi Verify (the Verify module of ThinkVision)

Sakshi Verify is part of the ThinkVision repository: the backend is in `verify/`, the screens are in `frontend/src/modules/verify/` and are built together with the rest of ThinkVision. There is no separate site, no separate login and no separate clone. People sign in to ThinkVision and open **Verify** in its top bar.

In this document `<CHECKOUT>` is the ThinkVision checkout on the server (for example `~/think-vision`), `<DATA_DIR>` is where Verify keeps its videos (see step 5).

## How it fits together

| Piece | What it does | Runs as |
|---|---|---|
| Postgres | Verify's users, projects, marks, results | Docker (`docker compose` in `verify/`, port 5442, 127.0.0.1 only) |
| Redis | Queue between API and workers | Docker (port 6390, 127.0.0.1 only; ThinkVision's own Redis on 6379 is separate) |
| mediamtx | RTSP relay | Docker (127.0.0.1 only) |
| Verify API (uvicorn, **:8100**, 127.0.0.1 only) | Backend under `/api/verify/` | systemd `sakshi-api` |
| Recorder / media / vision workers (Celery) | RTSP recording, ffmpeg playable copies, finding the person behind a mark | systemd `sakshi-worker`, `sakshi-media`, `sakshi-vision` |
| nginx | Serves the ThinkVision build, forwards `/api/verify/` to :8100 and the rest of `/api/` to ThinkVision (:8000) | system service (already there) |

**Signing in:** the browser sends ThinkVision's login token. The Verify API checks it with ThinkVision's `JWT_SECRET` (same value in both `.env` files) and, the first time a person opens Verify, asks the ThinkVision API (`/api/auth/me`) for their email to create their Verify user. Video and picture links use ThinkVision's short-lived media token (`?mt=`).

Videos are stored in `<DATA_DIR>`, twice per video (original + playable copy). Watch the disk, and check CPU/RAM: Verify's workers share the machine with ThinkVision's API and training jobs (about 4 vCPU / 8 GB extra).

---

## Part 1: First-time setup

### 1. Install software (once)
```bash
sudo apt update
sudo apt install -y ffmpeg docker.io docker-compose-v2
curl -LsSf https://astral.sh/uv/install.sh | sh && source ~/.bashrc
sudo usermod -aG docker $USER && newgrp docker      # then `docker ps` must print a table
```
nginx, git and Node are already on the ThinkVision server. Keep Postgres (5442) and Redis (6390) closed in the firewall; they listen on 127.0.0.1 anyway.

### 2. Get the code
Nothing to clone: `git pull` in `<CHECKOUT>` brings `verify/` with it.

### 3. Settings (`<CHECKOUT>/verify/.env`)
```bash
cp <CHECKOUT>/verify/.env.example <CHECKOUT>/verify/.env && nano <CHECKOUT>/verify/.env
```
```
THINKVISION_JWT_SECRET=<the JWT_SECRET from <CHECKOUT>/backend/.env, exactly>
THINKVISION_API_URL=http://127.0.0.1:8000
SECRET_KEY=<output of: openssl rand -hex 32>
DATA_DIR=/var/lib/thinkvision/verify          # on the big disk; create it and give it to the user that runs the services
DATABASE_URL=postgresql+psycopg://sakshi:<DB_PASSWORD>@localhost:5442/sakshi
POSTGRES_PASSWORD=<DB_PASSWORD>
```
- `SECRET_KEY` encrypts saved camera links. **Generate once, never change it.** It no longer signs logins.
- `<DB_PASSWORD>`: letters and digits only (`openssl rand -hex 16`); `@ / #` break the URL. Postgres only applies the password on its first start; if the `pgdata` volume already exists, `docker compose down -v` first (this **deletes the database**).
- `CORS_ORIGINS` is not needed: the browser reaches Verify through the same origin as ThinkVision.
- Do not edit `docker-compose.yml` on the server.

### 4. Start Postgres, Redis and the RTSP relay
```bash
cd <CHECKOUT>/verify && docker compose up -d --wait
```
mediamtx (ports 8554 and 9997, 127.0.0.1 only) is the RTSP relay: every recording and preview goes through it, because ffmpeg alone cannot do the login some cameras use. If recordings say "The RTSP relay is not running", run `docker compose up -d mediamtx`.

### 5. Backend: install and create tables
```bash
cd <CHECKOUT>/verify/backend
uv sync
uv run alembic upgrade head
```

### 6. Link the accounts that existed before the merge (only if there is an older standalone Verify database)
```bash
cd <CHECKOUT>/verify/backend
MONGO_URL=... DB_NAME=... uv run python ../scripts/link_thinkvision_users.py          # dry run
MONGO_URL=... DB_NAME=... uv run python ../scripts/link_thinkvision_users.py --apply
```
(`MONGO_URL` and `DB_NAME` are the ones in ThinkVision's `backend/.env`.) Each old Verify account whose email matches a ThinkVision user is linked, so that person finds their projects when they open Verify. Accounts with no match are listed and left alone; they never get linked by accident. A ThinkVision user whose email belongs to an unlinked old account gets "not linked yet" (409) until you run the script.

### 7. systemd services
The unit files are versioned in `verify/deploy/`. Fill in the three placeholders and install them:
```bash
cd <CHECKOUT>/verify/deploy
for u in sakshi-api sakshi-worker sakshi-media sakshi-vision; do
  sed -e "s|__CHECKOUT__|<CHECKOUT>|g" -e "s|__USER__|$(whoami)|g" -e "s|__UV__|$(which uv)|g" $u.service | sudo tee /etc/systemd/system/$u.service >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now sakshi-api sakshi-worker sakshi-media sakshi-vision
systemctl is-active sakshi-api sakshi-worker sakshi-media sakshi-vision      # all: active
curl -s http://127.0.0.1:8100/api/verify/health                              # {"ok":true}
```
**Media worker (required): makes the playable copies, one at a time.** Without it, videos stay on "processing" forever. **Recorder worker:** RTSP recording. **Vision worker:** only needed if a project uses "Identify people" (needs the model files, see below); `sakshi-vision` can be left disabled otherwise.

`Restart=always` brings them back after a crash or reboot. `KillMode=control-group` makes stopping a worker also stop its ffmpeg children.

**Vision worker (only if you use "Identify people"): finds the person behind each mark, one mark at a time.** It runs a small AI model (YOLO11 nano, about 10 MB, on the CPU) on a couple of seconds of video around each new mark, which takes about a second of 2 CPU cores per mark. It does nothing until a project turns "Identify people" on, and then only for new marks. Install it like this:
```bash
# 1. The model file (once). It is made with ultralytics, which the server does not need, so make it on your own computer:
#      python -m venv /tmp/yolo && /tmp/yolo/bin/pip install ultralytics onnx
#      /tmp/yolo/bin/python scripts/export_person_model.py          # writes data/models/yolo11n.onnx
#    then copy it to the server:
mkdir -p <DATA_DIR>/models
scp data/models/yolo11n.onnx sarang@SERVER:<DATA_DIR>/models/
#    and, to match OUT people with earlier IN people (optional; MIT licence, 0.9 MB, huggingface anriha/osnet_x0_25_msmt17):
scp data/models/osnet_x0_25_msmt17.onnx sarang@SERVER:<DATA_DIR>/models/
# 2. The worker: the sakshi-vision unit from step 7 (enable it if you skipped it)
sudo systemctl enable --now sakshi-vision
```
**People pictures are kept on purpose.** The pictures of the people behind marks are stored in `<DATA_DIR>/people/<project id>/`. They stay when a mark, a video file or a whole video is deleted, so this folder only grows (a few KB per picture). They are removed only by an explicit delete (one picture, or all of a video's pictures) or when the project is deleted. Include the folder in backups.

### 8. nginx
Add the block from `verify/deploy/nginx-verify.conf` inside the existing ThinkVision `server { }`, **above** the generic `location /api/ { ... }`, then:
```bash
sudo nginx -t && sudo systemctl reload nginx
```
The ThinkVision frontend build (`/var/www/thinkvision`) already contains the Verify screens, so there is nothing else to serve. HTTPS and the domain are ThinkVision's; Verify needs nothing extra.

### 9. Check it
```bash
sudo ss -tlnp | grep -E ':8100 '           # uvicorn on 127.0.0.1:8100 only
curl -s http://127.0.0.1:8100/api/verify/health
```
Then open ThinkVision, sign in as usual, click **Verify** in the top bar (no second login), create a project, upload a short video (status `processing` -> `ready`), open it, check playback and seeking.

### 14. RTSP cameras
The worker records **from the server**, so the server must reach the camera. For cameras on a private network/Tailscale, install Tailscale on the server (`curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up`) and check `tailscale status`.


---

## Part 2: Updating after code changes

Run on the server. **Stop any running recording first** (use Stop in the app): restarting the worker orphans a recording in progress.

```bash
cd <CHECKOUT> && git pull
cd verify && docker compose up -d                      # only matters when docker-compose.yml changed; your database is kept
cd backend && uv sync && uv run alembic upgrade head   # new packages + DB migrations (does nothing if there are none)
sudo systemctl restart sakshi-api sakshi-worker sakshi-media sakshi-vision
# frontend: the usual ThinkVision steps (yarn install, yarn build, copy to /var/www/thinkvision); the Verify screens are part of it
```

| What changed | What to run |
|---|---|
| Frontend only (`frontend/`) | ThinkVision frontend build and copy |
| `verify/backend` code only | `uv sync`, restart the four `sakshi-*` services |
| New Verify DB migration | `uv sync`, `alembic upgrade head`, restart the four |
| `verify/.env` | edit it, restart the four |
| `verify/docker-compose.yml` | `docker compose up -d` in `verify/` |
| `verify/deploy/*.service` | re-run the `sed ... | sudo tee` loop of step 7, `daemon-reload`, restart |
| nginx config | `sudo nginx -t && sudo systemctl reload nginx` |

### Adding the vision worker to a server that already runs
Symptom: `sudo systemctl restart ... sakshi-vision` says `Unit sakshi-vision.service not found`. The other services still restart fine; the vision worker was just never installed. Skip it in the restart command if you do not use "Identify people", or install it:

1. **On the server**, create the folder:
   ```bash
   mkdir -p <DATA_DIR>/models
   ```
2. **On your own computer**, in the project folder (check with `ls -lh data/models/` first; if `yolo11n.onnx` is missing, make it with the export steps in step 11):
   ```bash
   scp data/models/yolo11n.onnx USER@SERVER:<DATA_DIR>/models/
   scp data/models/osnet_x0_25_msmt17.onnx USER@SERVER:<DATA_DIR>/models/
   ```
   `yolo11n.onnx` is required. `osnet_x0_25_msmt17.onnx` is optional (it only matches OUT people with earlier IN people).
3. **On the server**, confirm the files arrived: `ls -lh <DATA_DIR>/models/`
4. **On the server**, create the `sakshi-vision.service` file from `verify/deploy/` (step 7), then:
   ```bash
   sudo systemctl daemon-reload && sudo systemctl enable --now sakshi-vision
   systemctl is-active sakshi-vision        # active
   journalctl -u sakshi-vision -n 20 --no-pager
   ```
5. In the app, turn on "Identify people" for a project and add a mark to test it.


### Maintenance scripts from the README (run only when a release says so)
```bash
uv run --project backend python scripts/backfill_video_details.py            # dry run; add --apply to write
uv run --project backend python scripts/reprocess_playback.py --all --dry-run
```


---

## Part 3: Troubleshooting

```bash
systemctl status sakshi-api sakshi-worker sakshi-media sakshi-vision --no-pager
journalctl -u sakshi-api -n 50 --no-pager          # API logs (add -f to follow)
journalctl -u sakshi-worker -n 50 --no-pager       # recorder logs
docker compose ps                                  # Postgres / Redis status
sudo tail -20 /var/log/nginx/error.log             # nginx errors
df -h <CHECKOUT>/verify                           # disk space (videos are large)
```

| Symptom | Likely cause / fix |
|---|---|
| `permission denied ... docker.sock` | User not in `docker` group (Step 1) |
| `Permission denied` writing to `/etc/...` | Use `sudo tee`, not `>` |
| Verify opens but every call says 401 | `THINKVISION_JWT_SECRET` in `verify/.env` is not ThinkVision's `JWT_SECRET`, or it is empty; fix it, restart `sakshi-api` |
| 503 "Cannot reach ThinkVision" the first time someone opens Verify | `THINKVISION_API_URL` is wrong or the ThinkVision API is down |
| 409 "not linked to ThinkVision yet" | an old Verify account has that email: run `scripts/link_thinkvision_users.py` (step 6) |
| Videos stop playing after about an hour | should recover by itself (the player takes a new media token); if not, hard refresh the page |
| `/api/verify/...` returns ThinkVision's 404 | the `location /api/verify/` block is missing or below `location /api/` (step 8) |
| nginx 502 | API not running: `systemctl status sakshi-api` |
| Upload fails on big files | `client_max_body_size` too small in the `/api/verify/` block, or disk full |
| Recording stuck on "waiting for the recorder" | Worker down: `systemctl status sakshi-worker`; see README "If a recording misbehaves" |
| Camera unreachable | Server cannot reach it; check Tailscale / firewall |
| Saved camera links unreadable | `SECRET_KEY` was changed; re-enter the links |

## Backups
The database lives in the Docker volume `pgdata`; videos in `DATA_DIR`. Back up both:
```bash
docker compose exec -T postgres pg_dump -U sakshi sakshi > ~/sakshi-$(date +%F).sql
```
Keep a copy of `verify/.env` (especially `SECRET_KEY`) somewhere safe.
