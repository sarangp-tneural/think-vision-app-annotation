# Roadmap: identifying the person behind an IN/OUT mark

Step-by-step plan for the feature described in [PERSON_IDENTIFICATION.md](PERSON_IDENTIFICATION.md). Read that first for the why and the design; this file is the order of work.

**How to use it:** do the steps in order. Each step has a *done when* line. Steps marked **GATE** are decisions: stop there and decide before spending more time.

| Stage | Goal | Rough effort | Ships to users? |
|---|---|---|---|
| 0. Decisions | Settle licence, hardware, privacy | Done | No |
| 1. Quick spike | Check YOLO + line on real footage by eye (no labelling) | 1-2 days | No |
| 2. Lines know "IN" | Direction on a line | 1 day | Yes (small) |
| 3. Backend | Detect, track, store | 4-5 days | No (API only) |
| 4. Boxes on the video | Auto box, click-to-select, crops on the timeline | 4-5 days | Yes |
| 5. Hardening | Export/import, batch, deploy | 2-3 days | Yes |

Total: about 2.5-3 working weeks for one developer, most of it in stages 3 and 4.

---

## Stage 0: Decisions (before any code)

1. **Licence.** Ultralytics YOLO is AGPL-3.0. Decide: (a) buy a commercial licence, (b) accept AGPL, or (c) use an Apache-2.0 detector (YOLOX, RT-DETR) exported to ONNX.
   **DECIDED (2026-11-23):** any option is acceptable. Default: Ultralytics YOLO for the R&D, exported to ONNX for the server. (The licence concerns publishing source code, not CPU or GPU. Revisit only if the tool is ever sold or hosted for outside customers.)
   *Done when:* the choice is written down in the doc's open questions. (Done.)
2. **Server hardware. DONE (checked 2026-11-23).** The production server is **CPU-only**: 4 vCPU AMD EPYC 9555 (AVX2 and AVX-512), 11 GB RAM (about 10 GB free, no swap), 70 GB disk (35 GB free), no GPU (only a basic Cirrus VGA adapter, no `nvidia-smi`), load about 0.15. So: small detector (YOLO11n/s) exported to ONNX, run with `onnxruntime` on CPU, no torch on the server, one `nice`d worker at a time.
   *Done when:* "CPU-only" or "GPU" is confirmed. (Confirmed: CPU-only.)
3. **Privacy of crops. DECIDED (2026-11-23).** Crops are **kept even when the video is deleted**, are **visible on the timeline**, and are deleted **only separately, on purpose** (per crop, per video, per project). Visible to the project owner only, as for all data today. A notice for stored images of people is **not needed** (confirmed by the product owner). The retention paragraph in the deploy doc is enough as described; it is written in Stage 5.
   *Done when:* decided. (Done.)
4. **Who labels the marks. DECIDED (2026-11-23): nobody, for now.** The labelled test set is dropped. Accuracy is checked by eye in Stage 1 and then measured from real use in the app (every time a reviewer corrects the computer, that is a free label; see Stage 5).
   *Done when:* decided. (Done.)

---

## Stage 1: Quick spike (no labelling)

**Status (2026-11-23): done for one video; recommendation is GO with the picker-first design. Results are in [PERSON_IDENTIFICATION.md](PERSON_IDENTIFICATION.md#9-stage-1-spike-results-2026-11-23).** More marked videos would firm up the numbers, but are not required to start Stage 2.

Goal: before building, see with your own eyes that YOLO plus the virtual line finds the right person on your real videos. Nothing here touches the app.

### 1.1 Environment
1. Create a separate environment (not the app's) with `ultralytics`, `opencv-python-headless`, `numpy`. The dev machine's GPU can be used for speed.
2. Get a small person-capable model (YOLO11n and YOLO11s).

*Done when:* the detector runs on one frame and draws boxes.

### 1.2 Spike script
Write `scripts/spike_person.py` (offline only, not imported by the app; it reads `data/rnd/spike/input_<id>.json`, which holds the playable-copy path, size, fps, lines and marks of a video):
1. Take 3-5 existing videos that already have marks and a virtual line (include a far-away camera and a crowded one).
2. For each mark, extract frames for `[t - 1.5 s, t + 0.5 s]` with ffmpeg, run detection and tracking, then apply the pick logic from the design doc: the person whose feet cross the line in the mark's direction. Take the IN side from a small hand-written config per video (stands in for the Stage 2 field).
3. Write one image per mark into `data/rnd/spike/` with all boxes drawn, the chosen box highlighted, the line drawn, and a label "confident" or "unsure (n people)".
4. Print per video: how many marks were confident, unsure, or had no person, and seconds per mark.

*Done when:* about 50 marks have a picture to look at.

### 1.3 Look at the pictures
1. Flip through the images. For each, ask: is the highlighted box the right person? Roughly count right, wrong and unsure (a quick tally, no formal labelling).
2. Note the failure patterns (far away, crowd, wrong direction, reaction lag) and tune the window offset (try -2.0 to +1.0 s) and frame rate (4, 8, 12 fps).
3. Measure seconds per mark on the **server CPU** (4 cores), not just the dev machine, with detector sizes n and s at 640 px.

*Done when:* you have a rough right/wrong/unsure tally and a CPU time per mark.

### 1.4 GATE: go or no-go
- **Go:** most confident cases look right, and the unsure cases show the right person among the boxes. Continue with stages 2-5 as written.
- **Picker only:** the auto choice is often wrong, but the right person is usually among the boxes. Build the click-to-select flow without auto-choice (Stage 2 becomes optional).
- **Stop:** people are often not detected at all (likely cause: footage resolution). Write up why and what footage would be needed.

*Done when:* the decision and the chosen model and settings are added to `PERSON_IDENTIFICATION.md`.

---

## Stage 2: Lines know which side is IN

**Status (2026-11-23): built.** `in_side` (`"left"` or `"right"` of the arrow p1→p2 as seen on screen, y down; `"right"` = where `(x2-x1)*(py-y1) - (y2-y1)*(px-x1) > 0`) is saved on camera lines and video lines, copied from camera to video, and exported/imported with the markings file. An arrow with "IN" is drawn on the line, and the lines panel has a "Set IN side" / "⇄ IN side" button. Lines without it work as before. Helpers: `inNormal`, `swapSide`, `inSideOf` in `frontend/src/lib/lines.ts`.

Small, useful on its own, and a prerequisite for direction checking.

1. **Backend schema.** Add optional `in_side: "left" | "right"` to `VirtualLine` in `backend/app/schemas.py`. Absent means "unknown" (old lines keep working).
2. **Frontend type.** Add the same optional field to `VirtualLine` in `frontend/src/lib/lines.ts`.
3. **Geometry helper.** In `lib/lines.ts` add `sideOf(line, point, frameSize)`: sign of the cross product in **pixel space**. Unit tests: points on each side, a point on the line, a non-square frame.
4. **Editor.** In the lines panel (`components/lines/`), show a small arrow on the selected line toward its IN side, and a "Swap IN side" button.
5. **Camera lines.** Lines copied from a camera carry the field automatically; check the copy path keeps it.
6. **Tests.** Backend: a line with and without `in_side` is accepted and returned; an invalid value gives 422.

*Done when:* a user can set the IN side on a line, it survives reload, and old lines still load.

---

## Stage 3: Backend, detect and store

**Status (2026-11-23): built, with no screen yet (Stage 4).** Per-project switch `identify_people` (off by default; turn it on with `PATCH /api/projects/{id}` `{"identify_people": true}` until Stage 4 adds the toggle). New marks are matched in the background by a `vision` worker (`run.sh` starts it; `docs/DEPLOY.md` has the systemd unit and the model export). `app/vision/` holds the pure logic (geometry, IoU tracker, ranking), the ONNX detector, the ffmpeg frame reader and the pipeline; `app/person_store.py` the files and rows; `app/routers/people.py` the API; table `person_crops` (migration `0015`) keeps chosen pictures when the mark, video file or video is deleted. Real-model check on the 6 pinned marks of "entance3": the person under the pin is among the top 3 candidates in 5 of 6 (the sixth is a corrupted stretch of the recording), the one confident answer is right, about 0.8 s per mark on 4 threads. Endpoints: `POST/GET/PUT/DELETE /marks/{id}/person`, `.../person/detect`, `.../person/candidates/{rank}.jpg`, `GET /person-crops/{id}/image`, `GET /projects/{id}/person-crops`, `DELETE /person-crops/{id}`, `DELETE /videos/{id}/person-crops`; `MarkOut.person_crop_id`.

Build only the method chosen in Stage 1. Keep the model behind one function so it can be swapped.

1. **Dependencies.** Add the chosen runtime to a new optional dependency group in `backend/pyproject.toml` (for example `vision`), so the base install stays small. Production target: ONNX + `onnxruntime` + `opencv-python-headless`.
2. **Model file.** Decide where the model lives (for example `data/models/`), add a download/verify step, and a config setting for its path (`config.py`). Fail with a clear message if missing.
3. **Frame extractor.** New `backend/app/vision/frames.py`: extract frames for a time window from `playback.mp4` as BGR arrays (ffmpeg, `nice`d, same style as `stills.py`). Unit-test with a short generated clip.
4. **Detector and tracker.** New `vision/detect.py` (person boxes) and `vision/track.py`. The detector is injectable so tests use a stub that returns fixed boxes.
5. **Candidate selection.** New `vision/pick.py`: foot point, pixel-space distance to the line, segment-crossing test between consecutive frames, direction from `in_side`, confidence rule (exactly one crossing track = confident). This is pure code: test it thoroughly with synthetic tracks (one person crossing, two crossing, none, wrong direction, line with no `in_side`).
6. **Task and queue.** Add `detect_person` to `worker.py` on a new `vision` queue, and a third worker line in `run.sh` (`-c 1 -Q vision`). Use a Redis flag like `control.stills_*` for state and Cancel.
7. **Storage.** Add table `person_crops` with Alembic migration `0015` (`project_id`, `video_id` and `mark_id` set to NULL when those are deleted, plus a copy of video name, time, direction and marking label, the box track, source, `overridden` (the reviewer picked someone other than the computer's choice) and file path). Write crop images to `data/people/{project_id}/{crop_id}.jpg` atomically, outside the video folder. Write the temporary candidate list to `data/videos/{id}/people/{mark_id}.json`. Add the `person_crops` table to the test `TRUNCATE` list in `tests/conftest.py`.
8a. **Automatic run.** When a mark is created (`create_mark`) and the project's new "Identify people" switch is on (off by default, like Still moments), enqueue `detect_person` on the `vision` queue. A manual run stays available.
8. **API** (`routers/marks.py` or a new `routers/people.py`):
   - `POST /marks/{id}/person/detect` returns 202.
   - `GET /marks/{id}/person` returns state and candidates.
   - `PUT /marks/{id}/person` saves the reviewer's choice (validate the candidate index or box).
   - `DELETE /marks/{id}/person` clears it.
   - Crop image endpoint with the same auth as the stream (works with `?token=`).
   - Add `person` to `MarkOut` and the frontend `Mark` type.
9. **Retention.** Deleting a mark, a video file or a video must **not** delete its crops. Only these do: the delete endpoints below, and deleting the project (which also removes the files). Test each case.
   - Add `DELETE /person-crops/{id}`, `DELETE /videos/{id}/person-crops` and a project list `GET /projects/{id}/person-crops` (includes crops whose video is gone).
10. **Tests.** API tests with the stub detector: ownership (another user gets 404), removed video file gives 410, state transitions, save and clear.

*Done when:* with the stub detector the whole API works under pytest, and with the real model one mark returns sensible candidates and a crop on a real video.

---

## Stage 4: Reviewer UI

**Status (2026-11-23): built and checked in the real app (headless Chrome against the running stack, with a throwaway user and project that were deleted afterwards).** Settings has an "Identify people" Off/On switch. With it on, each new mark gets its person in the background: a sure match shows a green "✓" box that follows the person while the video plays near that mark, a small picture on the mark's row and a thumbnail beside the mark on the timeline. When the computer is unsure the mark gets an amber "?" and the header shows "N to review"; stepping through them (or the 👤 button on a mark row) pauses the video at the mark and draws 2-3 numbered boxes to click ("None of these" dismisses them, Esc cancels). A "People" button lists every saved picture of the project, including ones whose video was deleted, with delete per picture or per video; counting keys are ignored while it is open. Nothing opens or pauses by itself. Added on the backend: `GET /videos/{id}/people` (crops, marks needing a choice, marks being looked at, in one request) and `DELETE /marks/{id}/person/candidates` (None of these). Pure helpers and tests: `frontend/src/lib/person.ts`. **Review session (2026-11-25):** "👤 N to review" now starts a session that moves to the next unsure mark by itself after each choice, "None of these" or Skip, with "Mark 2 of 5" in the banner and a summary toast at the end. While a review is open: `1`-`3` choose that numbered person, `0` or `N` none of these, `S` skip, `Esc` stop (they win over the counting and speed keys, and are ignored while typing in a field). Opening a single mark from its row's 👤 stays a single review. **People timeline (2026-12-07):** a section at the bottom of the counting page shows the saved photos of this video in time order, IN on the top row and OUT on the bottom row (an Other row only if there are marks with no direction), each with its time, marking name and how it was chosen; clicking a photo jumps the video to that moment and selects the mark; a line with a Review button appears when marks are waiting for a choice; a "↓ Photos" link in the header jumps to it.

1. **API client.** Add the calls to `frontend/src/api.ts`; poll state like the still-moments flow.
2. **"Who?" button** next to 📍 in `MarksList.tsx`. Rows are fixed height, so it opens a dialog and does not grow the row.
3. **Boxes on the video.** New SVG overlay (modelled on `lines/LinesOverlay.tsx`, same `overlayRect`) drawing the chosen person's box on the video while the playhead is within about 2 s of the mark. If the computer is unsure, draw 2-3 numbered boxes and let the reviewer **click one to select it** (reuse the pick-mode click path in `VideoViewport.tsx`). Add a **None of these** button.
3a. **Crop on the timeline.** In `Timeline.tsx`, show each person crop as a small thumbnail at its mark; hover or click shows it larger with a Delete button. Crops of videos that no longer exist appear in a project-level "Saved people" list with delete.
4. **States.** Not run yet (Find button), running (spinner, Cancel), failed (Retry), no people found (clear message).
5. **Marks list.** Show a small fixed-size crop thumbnail on the mark row, and a "Who?" button beside 📍 to run or redo identification. Add the project setting "Identify people" (off by default) next to Still moments.
6. **Keyboard and focus.** The dialog uses the shared `Modal`, so Escape and focus handling work. Make sure the counting keys do nothing while it is open, and focus returns to the video after closing.
7. **Pure helpers + tests.** Box hit-testing (click to box number), mapping boxes to the displayed image. Put these in `lib/` with Vitest tests.

*Done when:* a reviewer can open a mark, see the candidates, confirm or correct, and the choice is still there after reload.

---

## Stage 5: Hardening and release

**Status (2026-11-23): items 1-3 built and checked in the real app; the server rollout and the pilot are still to do.** (1) The markings file now carries the person: each mark with a saved picture gets a `person` block (box, track, source, and the JPEG embedded as base64), and importing restores the pictures (about 10 KB each; the file grows accordingly). A bad picture is skipped without losing the mark; older files still import. (2) People dialog > "Identify the other N marks" looks for the person behind every mark of the video that has none yet, one at a time on the vision worker, with progress and Cancel (`POST /videos/{id}/people/detect-all` and `/people/cancel`). Marks already saved, waiting for a choice, or searched with nobody found are not queued again. (3) The same dialog says how often the computer's first pick was right ("4 of 5 saved pictures (80%): 0 saved by itself, 4 confirmed, 1 corrected"), from `GET /projects/{id}/people-stats`; marks where you chose "None of these" are not counted. Not done: the model and `sakshi-vision` service on the E2E server (steps are in `docs/DEPLOY.md`), measuring the server's CPU speed, and the one-week pilot.

1. **Export/import.** Add the optional `person` block to the markings file (`routers/export.py`, `MarkingsFileMark` in `schemas.py`, `lib/markingsFile.ts`). Import keeps the choice but not the crop image, which is regenerated on demand.
2. **Batch (optional).** "Identify all marks" for a video with progress and Cancel, modelled on Find still moments. Only if single-mark speed from Stage 1.5 makes it practical.
3. **Reports.** Confirm crops never appear in CSV/XLSX exports.
4. **Deploy docs.** Update `docs/DEPLOY.md`: the new `vision` worker and systemd unit, installing the vision dependencies, the model file, disk use for crops, the privacy note from Stage 0, and the licence note.
5. **Accuracy from real use.** Show a small stat (for example in the project settings or the People list): how many identifications were confident, how many the reviewer accepted, and how many were corrected (`overridden`). This replaces the labelled test set: every correction is a free label.
6. **Pilot.** Turn it on for one project, collect reviewer feedback for a week, fix the top three annoyances.

*Done when:* the feature works on the server with the deploy doc followed from scratch, and the pilot feedback is addressed.

---

## Risks to watch at each stage

| Stage | Watch for | If it happens |
|---|---|---|
| 1 | Accuracy low on far-away people | Test on the original video instead of the playable copy; consider picker-only |
| 1 | Spike videos too easy | Include a crowded and a far-away camera on purpose |
| 2 | Lines already drawn on many videos | Missing `in_side` must degrade to distance-only, never block |
| 3 | CPU load slows recording | Keep the single `vision` worker, `nice`, and do not run it while a recording is being finalised |
| 3 | Model download or licence surprises | Settled in Stage 0, re-check before adding the dependency |
| 4 | Dialog slows down counting | It is a review step only; never auto-open it while counting |
| 5 | Crops piling up (they now outlive videos) | Per-crop, per-video and per-project delete; disk-use note in the deploy doc; project delete removes files |

## Stage 6: Re-identification (which earlier IN person is this OUT person?)

**Status (2026-12-07): built and checked in the real app; accuracy on real pairs is NOT measured yet.** The computer **suggests, a person always confirms** (nothing is matched by itself). In this project people leave seen from behind, so faces are not used: a small pedestrian re-ID model (OSNet x0.25 trained on MSMT17, MIT licence, 0.9 MB, ONNX on the CPU, about 5 ms per photo) turns each photo into an appearance vector from clothes, build and bags, and clothing-colour histograms (steady front-to-back) are blended in (`reid_colour_weight`, 0.3 until measured). Only IN people of the **same video seen before the OUT** are candidates; an IN already matched to another OUT is shown lower ("already matched to OUT 00:30"), never hidden. Other projects may look different (front views, uniforms), so the check is always manual and the "first suggestion right" rate is kept (`GET /projects/{id}/people-stats`: `matched`, `match_first_right`).

- **Screen:** People timeline > **Match OUT to IN (n)** opens a card at the bottom: the OUT photo on the left, up to 3 IN suggestions on the right with % alike. Keys: **1-3** same person, **0** or **N** nobody, **S** or Space skip, **Backspace** undo, **V** show the video at that moment, **Esc** close. It moves to the next OUT by itself and shows each OUT's moment in the video. Matched photos show a link badge ("= IN 00:10"); click it to outline both photos.
- **Backend:** `app/vision/reid.py` (model, colour, blend, ranking), `person_store` (vectors are computed when first needed and kept in `person_crops.embedding`), migration `0016` (`matched_crop_id`, `match_source` reviewer|none, `match_rank`), `GET /person-crops/{id}/suggestions`, `PUT/DELETE /person-crops/{id}/match`. The pair travels in the markings file (named by the IN mark's time). Deleting the IN photo makes its OUT "not checked" again.
- **Model file:** `data/models/osnet_x0_25_msmt17.onnx` (from huggingface `anriha/osnet_x0_25_msmt17`; copy it next to `yolo11n.onnx` on the server). Without it the button is hidden and the API says `available: false`.
- **To do:** measure on real pairs with `scripts/spike_reid.py --pairs pairs.json` (same-person OUT/IN ids) and tune `reid_colour_weight`; try a bigger OSNet if the top-3 rate is low. A video with three IN and one OUT, as the first test video had, is too small to measure.

## Definition of done for the whole feature
- A reviewer can open any mark and see who it was, or pick the right person in two clicks.
- The computer marks the person itself and draws the box on the video; when unsure, the reviewer clicks one of two or three boxes.
- The correction rate in real use (Stage 5 stat) is low enough that reviewers trust the auto choice.
- Crops are removed with their video, and never leave the server except through the owner's session.
- The deploy doc is enough for someone else to set up the vision worker.
