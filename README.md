# ThinkVision

A Roboflow-style computer vision platform: upload images and video, annotate datasets as a team, auto-label with Gemini or a self-trained YOLOv8 model, version and export datasets, and train models.

## Features

- **Annotation**: bounding boxes (including rotated), polygons, polylines, points and ellipses, with zoom/pan, undo and auto-save. Training is detection-only: polygons and ellipses are reduced to their bounding box, polylines and points are not used. Exports keep the full shapes
- **Auto-labeling**: Gemini 2.5 Flash, or your own trained YOLO model, with confidence thresholds and a Gemini fallback
- **Training**: real YOLOv8 (n/s/m/l) training on approved annotations, plus an active-learning queue that surfaces uncertain images
- **Video**: upload a video and extract frames by frame count or by seconds
- **Teams**: roles (owner, admin, member, reviewer, annotator), assignments, a review workflow, threaded comments, an activity log and notifications
- **Export**: YOLO, YOLO OBB, YOLO-seg, COCO and Pascal VOC as zip files
- **Verify** (Sakshi Verify): count footfall in videos by hand and compare with Sakshi's numbers; see [Verify module](#verify-module)

## Tech stack

| Layer    | Stack                                                        |
| -------- | ------------------------------------------------------------ |
| Frontend | React 19, React Router 7, Tailwind, shadcn/ui, Recharts, CRACO |
| Backend  | FastAPI, Motor (MongoDB), PyJWT, bcrypt                      |
| ML       | Ultralytics YOLOv8 (CPU PyTorch), OpenCV                     |
| Services | MongoDB, Redis + Celery (job queue), Emergent LLM + object storage, Resend (email) |

## Project structure

```
backend/
  server.py          FastAPI app, shared helpers and models
  routers/           auth, teams, projects, images, collaboration, training, active_learning
  tests/             pytest suites
frontend/            React app (the Verify screens are in src/modules/verify, TypeScript)
verify/              Sakshi Verify backend: its own FastAPI + Postgres service, served under /api/verify (see "Verify module")
tests/               end-to-end smoke scripts
```

## Prerequisites

- Python 3.12
- Node.js 20 and Yarn 1.x
- A running MongoDB instance
- An `EMERGENT_LLM_KEY` (used for Gemini auto-labeling and image storage)

## MongoDB setup

The backend needs MongoDB at `MONGO_URL`. The easiest way to run it locally is Docker:

```bash
docker run -d --name thinkvision-mongo -p 27017:27017 -v thinkvision-mongo:/data/db mongo:7
```

The `thinkvision-mongo` volume keeps your data if the container is restarted or removed. After a reboot, start it again with `docker start thinkvision-mongo`.

If MongoDB isn't running, the backend still starts, but every request that touches the database (including sign-up and sign-in) hangs for about 30 seconds and then fails.

## Backend setup

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt \
  --extra-index-url https://d33sy5i8bnduwe.cloudfront.net/simple/ \
  --extra-index-url https://download.pytorch.org/whl/cpu
```

Both extra indexes are required:

- `emergentintegrations` is served from Emergent's private index, not PyPI.
- `torch==…+cpu` and `torchvision==…+cpu` are CPU-only builds from the PyTorch index.

Create `backend/.env`:

```env
MONGO_URL=mongodb://localhost:27017
DB_NAME=thinkvision
JWT_SECRET=change-me
EMERGENT_LLM_KEY=your-emergent-key
CORS_ORIGINS=https://your-domain.example   # comma-separated list of every frontend origin; never "*" in production. Unset = localhost:3000 only
APP_ENV=production                        # optional: refuses to start if CORS_ORIGINS contains "*"

# Optional
BRAND_NAME=ThinkVision
APP_NAME=visionforge          # storage path prefix; keep as-is to preserve existing image URLs
ALLOWED_EMAIL_DOMAIN=         # e.g. tneuralai.com; leave empty for open registration (managers still require tneuralai.com)
RESEND_API_KEY=               # team invite emails are skipped if empty
SENDER_EMAIL=onboarding@resend.dev
APP_URL=http://localhost:3000 # used for links in invite emails
REDIS_URL=redis://localhost:6379/0  # job queue broker (default shown)
JOB_STALE_SECONDS=300         # a running job with no heartbeat for this long is treated as orphaned and re-queued
```

Start the server:

```bash
uvicorn server:app --reload --host 0.0.0.0 --port 8000
```

The API is served under `/api`, and interactive docs are at http://localhost:8000/docs.

### Security notes

- **CORS:** set `CORS_ORIGINS` to the exact frontend origin(s) before restarting the API. Unset means `localhost:3000` only, and `*` is refused when `APP_ENV=production`.
- **File URLs:** images, avatars and pipeline test videos load with a short-lived `?mt=` media token (1 hour, files only), not the login token. `?auth=` is no longer accepted. For one release after deploying you can set `ALLOW_LEGACY_AUTH_QUERY=1` so tabs opened before the deploy keep working, then remove it.
- **Logs:** in nginx, use a `log_format` without `$args` (or `$request_uri`) for `/api/files/` so URLs with tokens are not written to access logs.
- **Credentials:** never commit passwords. Rotate any account whose credentials were ever in the repo or its git history.

### Job workers (Redis + Celery)

Local YOLO training, video frame extraction and batch auto-label run on a Celery worker, not inside the API process, so a running job survives an API restart. Remote (SSH) training, the deploy pipeline and dataset import still run inside the API.

```bash
docker run -d --name thinkvision-redis -p 6379:6379 -v thinkvision-redis:/data redis:7 redis-server --appendonly yes
cd backend && scripts/run_worker.sh        # both workers; or: scripts/run_worker.sh gpu | media
```

- `gpu` queue (concurrency 1): training and batch auto-label, so two jobs never share the GPU.
- `media` queue (concurrency 2): video extraction. Run `-B` (celery beat) on this worker only, exactly as `run_worker.sh` does. It runs the reconciler every 60 s.
- Keep Redis persistence on (`--appendonly yes` above). Without it a Redis restart loses queued jobs. The reconciler re-queues orphaned jobs that were already running or that never reached the queue, but not jobs still waiting in a lost queue.
- If the worker dies mid-job (`kill -9`, OOM, reboot), the reconciler notices the missing heartbeat after `JOB_STALE_SECONDS` and re-queues the job, up to 3 times, then marks it `failed` ("Worker lost"). Training restarts from epoch 0. Video extraction and batch auto-label continue where they stopped.
- If Redis is down when you start a job, the API returns 503 and the job is marked `failed`.
- For production, run each worker as its own systemd unit next to `thinkvision.service`, with `ExecStart=/path/to/backend/scripts/run_worker.sh gpu` (and `media`), the same `WorkingDirectory` and `EnvironmentFile` as the API, and `Restart=always`.
- Each worker process keeps its own loaded-model cache. Deleting a model in the API frees nothing in a running worker until it restarts. Harmless, but it holds some memory.

## Verify module

Sakshi Verify (manual footfall counting vs Sakshi, with RTSP recording) lives in `verify/` and `frontend/src/modules/verify/`. Open it from **Verify** in the top bar: people are signed in as their ThinkVision account and their Verify projects are private to them. Its backend is a separate service (FastAPI + Postgres + Celery + ffmpeg) because it has its own database; everything about it is in [verify/README.md](verify/README.md), and the server setup is in [verify/docs/DEPLOY.md](verify/docs/DEPLOY.md).

- **How sign-in works:** the Verify API accepts ThinkVision's login token (it needs ThinkVision's `JWT_SECRET` as `THINKVISION_JWT_SECRET` in `verify/.env`) and creates the person's Verify user the first time they open it. Video and picture links use ThinkVision's `?mt=` media token. Changing a ThinkVision password does not sign out a Verify tab until the token expires (7 days).
- **Frontend:** TypeScript is enabled for `.ts`/`.tsx` files (JavaScript files are unchanged and not type-checked). The Verify code is loaded on demand, so it is not in the main bundle. In development set `REACT_APP_VERIFY_URL=http://localhost:8100` in `frontend/.env`.
- **Deploy it with ThinkVision** (after the usual `git pull`):

```bash
cd verify && docker compose up -d --wait               # Postgres, Redis (6390) and the RTSP relay
cd backend && uv sync && uv run alembic upgrade head
sudo systemctl restart sakshi-api sakshi-worker sakshi-media sakshi-vision   # units: verify/deploy/*.service
# nginx: the /api/verify/ block from verify/deploy/nginx-verify.conf must sit above `location /api/`
```
  The first time only: install the units, create `verify/.env`, add the nginx block and, if there was an older standalone Verify database, run `verify/scripts/link_thinkvision_users.py`. All of it is in `verify/docs/DEPLOY.md`. The frontend deploy is unchanged: `yarn build` includes Verify.

## Manager dashboard

A read-only, company-wide dashboard for managers: work by person and by project, with a date-range filter and CSV export. Managers are a separate global role and are not members of any team.

**Create a manager account** (from `backend/`, with the venv active and MongoDB running):

```bash
python scripts/create_manager.py --email you@tneuralai.com --name "Your Name"
```

- The email must be on the company domain: `ALLOWED_EMAIL_DOMAIN` from `.env`, or `tneuralai.com` if that is empty. Any other domain is rejected, both by the script and at login.
- The script prompts for the password (minimum 8 characters). It is never passed on the command line.
- Run it again with the same email to reset that manager's password.

**Sign in:** open `/auth` and click "Company manager? Sign in here". You land on `/manager`, which has Overview, People, Projects and Work log pages. Managers cannot edit anything, and the API enforces the role on every `/manager/*` call.

**Where the numbers come from**

- *Automatic:* every annotation save records who saved it and when. This only covers saves made after the dashboard shipped.
- *Work log:* members add daily rows at `/work-log` (the **Work log** link in the top bar), or import the team spreadsheet as `.xlsx` or `.csv`. The header row needs `Date`, `Project`, `Task` and `Number of Frames Annotated Today`. `Product`, `Verified by` and `Notes (if any)` are optional. Dates can be `YYYY-MM-DD` or day-first (`18/9/2026`). Re-importing a file does not create duplicates.
- If the app tracked a person's frames for a project on a given day, that number is used and the logged row for the same day and project is ignored, so frames are never counted twice.

Tests: `pytest backend/tests/test_manager_dashboard.py -n 0` runs against a throwaway database and does not need a running backend.

## Annotation and review workflow

The server enforces these rules (the UI mirrors them):

| Role | Can do |
|---|---|
| Annotator, member | Annotate only images assigned to them, while the image is `assigned` or `rejected`, then submit. Start local training of an annotation-assist model and activate their own. |
| Reviewer | Approve or reject submitted images (a note is required to reject). Cannot edit annotations, upload, auto-label or delete. |
| Owner, admin | Assign work, upload, delete, manage models, and run the Deploy Pipeline. They can annotate unassigned images (the image is assigned to them on save) but cannot review their own work unless nobody else could (solo workspace). |

An image moves `unassigned -> assigned -> submitted -> approved`. A rejected image goes back to its annotator, who re-annotates and resubmits. Submitted and approved images are locked.

An image counts as **annotated** only once it is **approved**. Project counts, dashboards, dataset versions, exports, training and the Deploy Pipeline all use approved images only.

Annotators train an *assist* model that only drives auto-label. Production deploys go through the Deploy Pipeline, which only owners and admins can run.

**Four-eyes approval:** a pipeline run must be approved by an owner or admin who did not work on it (did not create it or start any of its stages). If nobody else can approve (a team with a single owner/admin), the team owner can approve with a written reason, which is recorded as an override in the activity log. Rollback is not gated. Runs created before this rule recorded nobody, so they are approved as "unverified".

To see how many existing images stop counting until reviewed: `python scripts/backfill_review_status.py` (dry run).

## Frontend setup

```bash
cd frontend
corepack enable            # provides the Yarn version pinned in package.json
yarn install --frozen-lockfile
```

Use Yarn, not npm. `npm install` fails with an `ERESOLVE` peer-dependency error (`react-day-picker@8` vs `date-fns@4`) because npm enforces peer dependencies strictly and ignores `yarn.lock`.

Create `frontend/.env`:

```env
REACT_APP_BACKEND_URL=http://localhost:8000
```

Start the dev server:

```bash
yarn start
```

The app runs at http://localhost:3000.

## Tests

```bash
cd backend
pytest          # runs with 2 xdist workers (see pytest.ini)
pytest -n 0     # run serially
```

The scripts in `tests/` are smoke tests that run against a live backend.

## Where data is stored

| Data | Location |
| ---- | -------- |
| Users (`id`, `email`, `name`, bcrypt-hashed `password`, `created_at`) | MongoDB, `users` collection |
| Teams, memberships and pending invites | MongoDB, `teams` and `team_members` collections |
| Projects, image metadata, annotations, versions, models, comments, notifications | Other collections in the same MongoDB database |
| Image files and trained `best.pt` weights | Emergent object storage (cloud), not MongoDB |
| Login token and current user | Browser `localStorage` (`vf_token`, `vf_user`) |

The database name comes from `DB_NAME` in `backend/.env`. The server doesn't store tokens. It checks the JWT's signature on each request, and tokens expire after 7 days.

A fresh local database is empty, so accounts from any other deployment (such as the Emergent-hosted one) don't exist locally. Sign up again. If `ALLOWED_EMAIL_DOMAIN` is set, only emails at that domain can register or sign in.

To inspect saved users (with password hashes hidden):

```bash
docker exec -it thinkvision-mongo mongosh <DB_NAME> --eval 'db.users.find({}, {password: 0})'
```

## External dependencies

The backend calls Emergent's hosted services in two places, both authenticated with `EMERGENT_LLM_KEY`:

- **Gemini auto-labeling** via `emergentintegrations.llm.chat.LlmChat`
- **Image and model storage** via `https://integrations.emergentagent.com/objstore`

Both stop working if the key expires or runs out of credit. To run fully self-hosted, replace them with the `google-genai` SDK and local or S3 storage.



For future branch changes
You can use this simple sequence:

cd ~/Desktop/think-vision

git checkout <branch-name>
git pull

cd frontend
yarn install
yarn build

sudo rm -rf /var/www/thinkvision/*
sudo cp -r build/* /var/www/thinkvision/
sudo chown -R www-data:www-data /var/www/thinkvision

sudo nginx -t
sudo systemctl reload nginx