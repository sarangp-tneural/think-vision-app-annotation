# Identifying the person behind an IN/OUT mark

## 1. Short answer
**Yes, it is possible, and it fits this tool well.** Two things we already have do half the work: virtual lines (normalised 0..1 geometry) and the per-mark position (`Mark.x`, `Mark.y`), which a reviewer can already click on the picture. What is missing is (a) a person detector and tracker, (b) a notion of which side of a line is "IN", and (c) a place to keep the chosen person. None is hard. The real risks are footage quality and CPU cost, covered in section 5.

Recommended path: a quick look-and-see spike on real videos (section 6), then build it. No labelled test set is needed: accuracy is measured from reviewer corrections in real use.

## 2. What the tool has today
| Need | What exists | Where |
|---|---|---|
| Door line | Per-video lines `{id,name,x1,y1,x2,y2,color}`, normalised 0..1, top-left origin, up to 20 | `Video.lines` (`models.py`), `VirtualLine` (`schemas.py`), `frontend/src/lib/lines.ts` |
| Which person | Optional point per mark, normalised 0..1, set by 📍 in the marks list | `Mark.x/y`, `PUT /marks/{id}/point`, `Count.tsx` `placePoint` |
| Free-form storage on a mark | `Mark.extra` JSON column, unused, comment says "person crop / box" | `models.py` (not in `MarkOut` yet) |
| Background analysis | Celery task + Redis flag + file result + start/cancel/poll endpoints (still moments) | `worker.py:analyze_stills`, `stills.py`, `control.py`, `routers/videos.py` keyframes routes |
| Frame reading | ffmpeg piped raw frames, `nice`d, ROI crop | `stills.py` (64x64 grey only) |
| Overlay on video / on a still | SVG and canvas overlays, normalised-to-pixel helpers; image + lines component | `VideoViewport.tsx`, `lines/LinesOverlay.tsx`, `lines/ImageWithLines.tsx`, `lib/contentRect.ts` |
| Ground truth export | Markings JSON export/import | `routers/export.py`, `routers/marks.py` |

**Not there:** any ML (no OpenCV, torch, ultralytics, onnxruntime), any backend geometry, any single-frame extraction, any per-mark accuracy evaluation (the current Evaluation page compares totals only), and **any IN/OUT meaning for a line**. A line has no side; direction lives only on the marking type.

## 3. Proposed design
### 3.1 Pipeline (per mark, automatic)
1. **Window.** Take frames from `t - 1.5 s` to `t + 0.5 s` of `playback.mp4`. The mark is made after the reviewer reacts, so bias the window earlier (the user setting `reaction_delay_s` already models this). Extract with `ffmpeg -ss <start> -i playback.mp4 -t <len> -vf fps=8 -f rawvideo -pix_fmt bgr24 -`; the playable copy has a keyframe about every second, so seeking is cheap.
2. **Detect + track.** YOLO "person" class with a built-in tracker (ByteTrack) over the window. Output: tracks, each a list of `(t, box)`.
3. **Pick the candidate.** For each track compute, in **pixel space** (never raw normalised, the frame is not square): distance from the box's foot point (bottom-centre) to the line segment, and whether the foot path **crosses** the line. Candidate = track that crosses the line in the direction matching the mark (IN or OUT). Tie-break by smallest distance at the crossing time.
4. **Confidence.**
   - *Confident:* exactly one track crosses in the right direction.
   - *Uncertain:* none, or two or more. Show numbered boxes and let the reviewer pick.
5. **Show on the video itself.** The chosen person gets a bounding box drawn over the video (following them through the window, like the existing point/line overlays), and a crop is kept. When the computer is not sure, two or three numbered boxes are drawn on the video and the reviewer **clicks the right box**.
6. **Save.** The chosen person (box track + crop) is stored with the mark.

**It runs by itself.** As the counter places a mark, the computer identifies the person in the background (a per-project switch, "Identify people", off by default, like Still moments). A manual "Who?" button also exists for marks made earlier.

If the reviewer already placed a point with 📍, use it as a strong hint: the detection nearest to that point wins, and it also becomes the free ground-truth label for the R&D.

### 3.2 The missing piece: what "IN" means for a line
Add an optional field to a line, `in_side: "left" | "right"` (side of the arrow p1→p2 that counts as inside, **as seen on screen with y down**; `"right"` is where `(x2-x1)*(py-y1) - (y2-y1)*(px-x1) > 0`). **Built (2026-11-23).** Direction check = sign of the cross product of the foot position before and after the crossing. The lines editor gets a small arrow / "Swap IN side" toggle. Old lines without the field simply skip the direction check (distance-only mode). Needs a backend schema change in `VirtualLine` and the matching type in `lib/lines.ts`; no migration (it is a JSON column).

### 3.3 Storage
**Decision (2026-11-23): crop images stay even when the video is deleted; they are deleted only on purpose, separately.** So crops must not live in the video's folder (that folder is removed with the video) and must not hang off the mark row (marks are deleted with the video).
- **New table `person_crops`** (Alembic migration `0015`): `id`, `project_id` (FK, delete with the project), `video_id` (FK, `SET NULL` when the video is deleted), `mark_id` (FK, `SET NULL`), plus a copy of what is needed to understand the crop without the video: `video_name`, `time_s`, `direction`, `marking_label`, `box`, `track` (box per frame time), `source` (`auto` | `reviewer`), `created_at`, `file` (path).
- **Crop files** in their own folder: `data/people/{project_id}/{crop_id}.jpg`, written atomically. Not touched by "Delete video file" or "Delete video".
- **Candidates** (the 2-3 boxes shown when uncertain) are temporary: `data/videos/{id}/people/{mark_id}.json`, removed with the video. Only the chosen person becomes a `person_crops` row.
- **The mark points at its crop** through the crop's `mark_id`; `Mark.extra` is not needed. Expose the person (crop id, box track) in `MarkOut` / `api.ts` `Mark`.
- **Deleting on purpose:** a Delete button per crop (in the timeline popover and the marks list), a "Delete all people crops for this video" action, and a project-level list of saved crops (including ones whose video is gone) with delete. Deleting a project deletes its crops and files.
- Markings export/import: add the optional `person` block so a labelled set can be moved between instances (bump the file `version` only if the format breaks).

### 3.4 Backend surface (mirrors still moments)
- `POST /marks/{id}/person/detect` starts a Celery task on a **new `vision` queue** (one worker, so detection never fights recording or conversion; same pattern as the `media` queue in `worker.py` / `run.sh`).
- `GET /marks/{id}/person` returns state (`none|running|failed|ready`) and candidates.
- `PUT /marks/{id}/person` saves the reviewer's choice; `DELETE` clears it.
- Optional later: "Identify all marks" batch for a video with Cancel, like Find still moments.

### 3.5 Frontend
- **Boxes on the video.** A new SVG overlay (like `lines/LinesOverlay.tsx`, positioned with the same `overlayRect`) draws the chosen person's box over the video while the playhead is within about 2 s of the mark. When the computer is unsure, 2-3 numbered boxes are drawn and a click on one selects it (reuse the existing pick-mode click handling in `VideoViewport.tsx`). A small "None of these" button covers the no-match case.
- **Crop on the timeline.** Marks that have a person show their crop as a small thumbnail on the timeline (`Timeline.tsx`, where marks with a point already show as a diamond); hover or click enlarges it, with a Delete button.
- **Marks list.** A small crop thumbnail and state on each mark row (`MarksList.tsx`; rows are fixed height, so use a tiny fixed-size thumbnail), and a "Who?" button beside 📍 to run or redo identification.
- Keep keyboard flow intact: this is an after-the-fact review step, not part of live counting.

## 4. Model and library choices
- **Detector:** YOLO11n or YOLO11s, class `person` only. Export to **ONNX** and run with `onnxruntime` on CPU in production (small install, no torch). Use `ultralytics` + torch only in the R&D environment (the dev machine has an RTX 3050 6 GB; the server is assumed CPU-only, see `docs/DEPLOY.md`).
- **Tracker:** ByteTrack (in ultralytics for R&D; port to a small standalone implementation, or `supervision`/`boxmot`, for production if we avoid torch).
- **Image ops:** `opencv-python-headless` for crops and JPEG encode (or Pillow).
- **Licence check before shipping:** ultralytics YOLO is AGPL-3.0 (commercial licence otherwise). Decide this before adopting it in a deployed product; alternatives are YOLOX / RT-DETR (Apache-2.0) exported to ONNX.
- All new dependencies go in the backend group only; frontend gets none.

## 5. Risks and honest limits
| Risk | Why it matters here | Mitigation |
|---|---|---|
| **Low resolution** | Sample videos are 480x360 and 640x360 (playable copy is capped at 1280 px wide). People far from the camera are a few dozen pixels tall. | Run on the playable copy first; measure; if poor, detect on the original (still capped by the source) and crop from it. Report accuracy per distance band. |
| **Low / uneven frame rate** | RTSP snapshot-built videos can be ~4 fps, so a person may cross between two frames. | Treat crossing as "foot path segment intersects line segment" between consecutive frames, not "a frame lands on the line". |
| **Reaction lag** | The mark is placed after the event. | Window biased earlier; tune the best offset in the spike (Stage 1). |
| **Crowds / occlusion at the door** | Two people cross together, one hides the other. | The "uncertain" path and the reviewer picker exist for exactly this. Expect a real uncertain share; measure it. |
| **CPU cost** | ~16 frames per mark at 8 fps. YOLO11n on a CPU is roughly tens of ms per frame at 640 px, so a few seconds per mark. | On-demand per mark, own queue and worker, `nice`d. Batch mode only with Cancel. |
| **Direction ambiguity** | Lines have no IN side today. | Section 3.2. |
| **Privacy** | Crops of faces/bodies are personal data stored on disk, and by decision they outlive the video. | Separate delete controls (per crop, per video, per project), crops removed when the project is deleted, project owner only, kept out of CSV/XLSX reports, retention note in the deploy docs. Check whether your site needs a notice for stored images of people. |

## 6. Validation without a labelled set
**Decision (2026-11-23): no labelled test set for now.** Instead:
1. **Spike (1-2 days, before building).** Run the pick logic offline on 3-5 existing videos (include a far-away and a crowded camera) and write one picture per mark with all boxes drawn and the chosen one highlighted, marked "confident" or "unsure". Flip through about 50 of them and tally right / wrong / unsure by eye. Also time it on the server CPU. Go / picker-only / stop, as in the roadmap (Stage 1.4).
2. **Measure in real use.** Each identification records whether the computer was confident and whether the reviewer accepted or corrected it (`overridden`). A small stat shows the correction rate. Every correction is a free label, so accuracy is measured without a separate labelling effort.
3. **Optional later.** If a hard number is needed (for example before turning it on for all projects), label 100-200 marks with the existing 📍 tool and compare methods offline. The method table (nearest to line at mark time; nearest within ±1 s; tracked crossing in the matching direction; detector size sweep) is kept in the roadmap's history and can be revived.

## 7. Phased delivery
| Phase | Work | Output |
|---|---|---|
| 0 | Quick spike on real videos (no labelling) | Go / picker-only / stop |
| 1 | `in_side` on lines (schema, editor toggle, frontend geometry helpers, tests) | Direction known |
| 2 | Backend: vision queue, frame extractor, detect/track, candidates endpoint, crops on disk; tests with a short fixture clip and a stubbed detector | `GET/POST /marks/{id}/person` |
| 3 | Frontend: "Who?" dialog, numbered-box picker, crop in marks list, save/clear | Reviewer flow |
| 4 | Export/import of `person`, optional batch "Identify all", deploy docs (new worker, model file, licence note) | Production ready |

Rough effort: Phase 0 about 1-2 days, Phase 1 about 1 day, Phase 2 about 3-4 days, Phase 3 about 3-4 days, Phase 4 about 2 days.

## 8. Open questions
1. ~~Is the production server CPU-only?~~ **Answered (2026-11-23): yes.** 4 vCPU AMD EPYC 9555 with AVX2/AVX-512, 11 GB RAM, no GPU. Use a small ONNX detector on CPU.
2. ~~Is the AGPL licence of ultralytics acceptable?~~ **Decided (2026-11-23): any option is acceptable.** Default: Ultralytics YOLO for the R&D, exported to ONNX for the server. (Note: the licence is about publishing source code, unrelated to CPU or GPU. Revisit only if the tool is ever sold or hosted for outside customers.)
3. ~~Should the crop be kept forever or only while the video exists?~~ **Decided (2026-11-23):** crops stay even if the video is deleted, are viewable on the timeline, and are deleted only separately by choice (see 3.3).
4. ~~Who labels the 100-200 marks?~~ **Decided (2026-11-23): nobody for now.** Replaced by the spike and by reviewer corrections in real use (section 6).

## 9. Stage 1 spike results (2026-11-23)
**Setup.** `scripts/spike_person.py` (separate environment `data/rnd/venv`, Ultralytics YOLO11 + ByteTrack, never part of the app). Test video: "entance3 2026-11-19 09:23" (pitapilil, 1280x720, about 9 fps, 256 s), marked by hand with a line and 6 marks (5 IN, 1 OUT), every mark pinned with 📍. The pins served as free answers: the computer is "right" when its chosen person is the one under the pin. Only 6 marks on one video, so treat the numbers as a first look, not a measurement.

**What we measured**
| Question | yolo11n | yolo11s |
|---|---|---|
| Person under the pin found by the detector | 5 of 6 | 5 of 6 |
| Strict rule (tracked foot crosses the line in the mark's direction): a crossing found | 1 of 6, and it was the right person | 1 of 6, right |
| **Nearest person to the line around the mark (±1 s): right person is first** | 2 of 5 | 3 of 5 |
| **Right person is among the 3 nearest** | **5 of 5** | **5 of 5** |
| Speed on the laptop GPU (RTX 3050) | about 30 ms per frame | about 32 ms |
| Speed on CPU, 4 threads (laptop, busy at the time) | about 74 ms per frame | about 116 ms |

A mark needs about 20 frames (a 2 s window at 8-9 fps), so about **1.5 s per mark with yolo11n and 2.3 s with yolo11s on 4 CPU threads**. The server's CPU has not been measured.

**Why the strict crossing rule found so little (from the pictures)**
1. **The mark is not made when the feet cross the line.** For the OUT mark, the system found a different person entering at that moment; the person the counter pinned had left through the door earlier. People are marked at the door, not at the virtual line, and the gap varies, especially for OUT.
2. **Video start.** Two marks are at 0.9 s and 2.9 s: the group was already at the line when the recording started, so there is no crossing to see.
3. **Corrupted recording.** Two marks fall in stretches where the recorded video itself is blocky and pixelated (decode errors in the source file); the pinned person was not even detectable. Nothing in the pipeline can fix this.
4. **Standing people.** On the other video (158) a staff member standing near the end of the line, plus reflections in the glass door, produced false "crossings" until a clear-side margin and a "beside the line's end" filter were added.
5. **Longer windows (up to 4.5 s before the mark) and a more tolerant line end did not change the result**, so the misses are not simply a window-size problem.

**What it means for the design**
- **Detection and tracking work** on this footage (people found, tracks stable enough), and fast enough on CPU for one mark at a time.
- **Do not rely on the crossing rule as the main picker.** Use it to boost confidence when exactly one person crosses in the mark's direction (that case was right), and otherwise fall back to the people nearest to the line around the mark.
- **The "pick one of 2-3 boxes" idea is the right primary design.** The right person was within the 3 nearest in 5 of 5 cases, but first only 2-3 of 5 times, so full auto-choice would often be wrong. Auto-choose only when confident, otherwise show up to 3 numbered boxes.
- **Pins are valuable.** If a reviewer already pinned a person, use the pin to pick the box and record whether the computer agreed; this also gives accuracy for free in real use.
- **Unknowns:** one video and 6 marks; no crowd with 4+ people; no night footage; server CPU speed not measured; some recordings are corrupted at the source.

**Recommendation: GO, picker-first.** Build Stages 2-5 with this change: Stage 3's pick logic returns a ranked list (strict crossing first when exactly one, then nearest to the line), and Stage 4 always offers click-to-select among the top 3. Auto-accept only for the confident single-crossing case. Before turning it on widely, mark 2-3 more videos (with more people and different times) and re-run the spike (`--mode marks`) to confirm top-3 stays high.
