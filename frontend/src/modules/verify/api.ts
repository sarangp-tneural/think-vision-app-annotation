import type { Bindings } from "./keys/registry";
import type { VirtualLine } from "./lib/lines";
import type { Keyframes, StillsState } from "./lib/stills";
import type { Metric } from "./lib/format";
import type { MarkingsFile } from "./lib/markingsFile";

import { clearAuth, getToken, mediaUrl } from "@/lib/api";

// Signing in is ThinkVision's: its login token (vf_token) and media token (?mt=) are used as they are.
export { getToken };
/** The Verify API lives next to ThinkVision's, under /api/verify (see nginx). */
// In development the Verify API runs on its own port: set REACT_APP_VERIFY_URL (e.g. http://localhost:8100) in frontend/.env.
export const BASE = `${process.env.REACT_APP_VERIFY_URL ?? process.env.REACT_APP_BACKEND_URL ?? ""}/api/verify`;

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const t = getToken();
  if (t) headers.set("Authorization", `Bearer ${t}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const r = await fetch(BASE + path, { ...init, headers });
  if (r.status === 401) {
    clearAuth();
    location.href = "/auth";
  }
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch { /* not json */ }
    throw new ApiError(r.status, msg);
  }
  return r.status === 204 ? (undefined as T) : r.json();
}
const body = (b: unknown) => JSON.stringify(b);

export interface Project {
  id: number; name: string; created_at: string; still_moments: boolean; keep_format: boolean; identify_people: boolean; person_model: string | null; bounce_s: number; cleanup_days?: number | null;
  video_count: number; recording_count: number; connecting_count: number; processing_count: number; failed_count: number; camera_count: number;
  mark_total: number; mark_in: number; mark_out: number; compared_count: number; total_duration_s: number; last_activity_at: string | null;
}
export interface Roi { x: number; y: number; w: number; h: number } // the focus area, 0..1
export interface Video {
  id: number; project_id: number; name: string; source: "upload" | "rtsp";
  status: "connecting" | "processing" | "ready" | "recording" | "partial" | "failed";
  status_reason: string | null; duration_s: number | null; fps: number | null;
  rtsp_url_masked: string | null; rtsp_minutes: number | null; created_at: string;
  started_at: string | null; ended_at: string | null; file_size: number | null;
  width: number | null; height: number | null; vcodec: string | null;
  mark_total: number; mark_in: number; mark_out: number; mark_types: Record<string, number>; sakshi_entered: boolean; camera_id: number | null; camera_name: string | null;
  group_id?: number | null; group_name?: string | null; group_size?: number | null; group_no?: number | null; group_area?: string | null; group_same_event?: boolean; group_at?: string | null; sync_offset_s?: number | null; // recorded together with other cameras
  video_removed_at?: string | null; disk_bytes?: number | null; // set once only the video FILE was deleted
  // after recording: when the playable copy was queued, its conversion started and ended; and its size (null on older videos)
  picked_up_at?: string | null; queued_at?: string | null; converting_at?: string | null; converted_at?: string | null;
  playback_size?: number | null;
  playback_vcodec?: string | null; playback_width?: number | null; playback_height?: number | null; playback_fps?: number | null; // the copy's own format
  lines: VirtualLine[];
  roi?: Roi | null;
}
export interface MarkingType {
  id: number; project_id: number; label: string; direction: "in" | "out" | null; key_code: string; color: string | null;
  sort_order: number; archived: boolean; mark_count: number;
}
export type MarkingTypeFields = { label: string; direction: "in" | "out" | null; key_code: string; color: string | null };
export interface Mark { id: number; video_id: number; time_s: number; direction: "in" | "out" | null; marking_type_id: number | null; x: number | null; y: number | null; person_crop_id?: number | null }
/** One person the computer found around a mark. box and track are normalised 0..1 (track rows are [t, x1, y1, x2, y2]). */
export interface PersonCandidate { rank: number; reason: "pin" | "crossing" | "nearest"; t: number; dist_px: number | null; box: number[]; track: number[][] }
export interface PersonCrop {
  id: number; project_id: number; video_id: number | null; mark_id: number | null; video_name: string; time_s: number;
  direction: "in" | "out" | null; marking_label: string | null; box: number[]; track: number[][]; source: "auto" | "reviewer"; overridden: boolean; created_at: string;
  matched_crop_id?: number | null; clock_at?: string | null; match_source?: "reviewer" | "none" | null;
}
export type PersonStateName = "none" | "running" | "failed" | "needs_choice" | "chosen";
export interface PersonState { state: PersonStateName; confident: boolean | null; candidates: PersonCandidate[]; person: PersonCrop | null }
/** How often the computer's first pick was right, from the pictures saved in a project. */
export interface PersonStats { total: number; auto: number; confirmed: number; corrected: number; first_pick_right: number | null; matched?: number; match_first_right?: number | null }
export interface Visit {
  in_id: number; out_id: number; in_at: string; out_at: string; stay_s: number; bounced: boolean;
  in_video_id: number | null; out_video_id: number | null; in_video_name: string; out_video_name: string;
}
export interface VisitsData {
  visits: Visit[]; problems: { in_id: number; out_id: number; why: "no_clock" | "out_before_in" }[];
  stats: { matched: number; average_s: number | null; median_s: number | null; shortest_s: number | null; longest_s: number | null; bounced: number;
           bounce_rate: number | null; still_inside: number; out_no_in: number; out_unchecked: number };
  bounce_s: number; started_at: string | null;
}
export interface VideoPeople { crops: PersonCrop[]; needs_choice: number[]; running: number[]; searched_empty?: number[]; reid?: boolean }
/** Earlier IN people that look most like an OUT person, best first (the computer only suggests; a person confirms). */
export interface ReidSuggestion { crop_id: number; score: number; time_s: number; taken_by: number | null; video_id?: number | null; video_name?: string; clock_at?: string | null }
export interface ReidSuggestions { available: boolean; matched_crop_id: number | null; match_source: string | null; suggestions: ReidSuggestion[] }
export type SessionRole = "in" | "out" | "both";
export interface SessionVideo {
  video_id: number; role: SessionRole; name: string; camera_name: string | null; status: string; started_at: string | null; duration_s: number | null;
  video_removed_at: string | null; mark_in: number; mark_out: number;
}
/** Cameras counted together, saved in the project. nudges: {video id: seconds}, ids as text because they are JSON keys. */
export interface CountingSession { id: number; project_id: number; name: string; nudges: Record<string, number>; created_at: string; updated_at: string; videos: SessionVideo[] }
export type MarkFields = Pick<Mark, "time_s"> & { marking_type_id: number };
export interface Camera {
  id: number; project_id: number; name: string; rtsp_url_masked: string; default_minutes: number; created_at: string;
  door?: SessionRole; // which door it watches: the starting role of its videos in a counting session
  lines: VirtualLine[];
  roi?: Roi | null;
  last_recorded_at: string | null; recording_video_id: number | null; recording_status: "connecting" | "recording" | null; recording_note: string | null; recording_started_at: string | null; recording_created_at: string | null; recording_minutes: number | null; recording_group_id: number | null;
}
export interface CameraGroup { id: number; name: string; area: string | null; same_event: boolean; camera_ids: number[]; last_run: { id: number; at: string; same_event: boolean; video_ids: number[] } | null }
export interface VideoList {
  items: Video[]; total: number; page: number; page_size: number;
  status_counts: Record<"all" | "ready" | "connecting" | "recording" | "processing" | "partial" | "failed", number>;
  busy: boolean;
}
export interface Sakshi { counts: Record<string, number>; legacy?: Record<string, number> | null }
export interface TypeMetric extends Metric { id: number; label: string; direction: "in" | "out" | null; archived: boolean }
export interface Comparison { in: Metric; out: Metric; total: Metric; types: TypeMetric[] }
export interface EvalScalars {
  tp: number | null; gender_assigned: number | null; real_male_in_tp: number | null; real_female_in_tp: number | null;
  correct_male: number | null; correct_female: number | null;
}
export interface EvalInputs extends EvalScalars { type_tp: Record<string, number> }
export interface MarkingEval { id: number; label: string; direction: "in" | "out" | null; archived: boolean; metrics: MarkingMetrics }
export interface MarkingMetrics { actual: number; system: number | null; tp: number | null; fp: number | null; fn: number | null; over_under: number | null; precision: number | null; recall: number | null }
export interface EvalMetrics {
  actual: number; system: number | null; tp: number | null; fp: number | null; fn: number | null; over_under: number | null;
  precision: number | null; recall: number | null; gender_accuracy: number | null; male_accuracy: number | null;
  female_accuracy: number | null; gender_coverage: number | null;
}
export interface Evaluation { inputs: EvalInputs; tp_source: "manual" | "matched"; metrics: EvalMetrics; types: MarkingEval[]; problems: string[] }
export interface ProjectEvaluation {
  videos: { id: number; name: string; created_at: string; tp_source: string; metrics: EvalMetrics }[];
  total: EvalMetrics & { videos: number };
  types: { id: number; label: string; direction: "in" | "out" | null; archived: boolean; metrics: MarkingMetrics & { videos: number } }[];
}
export interface DashVideo {
  id: number; name: string; status: Video["status"]; source: string; created_at: string;
  project_id: number; project: string; camera_id: number | null; camera: string | null;
  marks: number; sakshi_entered: boolean; tp_source: string; actual: number; system: number | null; tp: number | null;
  metrics: EvalMetrics; problems: string[];
}
export type RolledMetrics = EvalMetrics & { videos: number };
export interface DashGroup { id: number; label: string; videos: number; with_tp: number; metrics: RolledMetrics }
export interface DashMarking { label: string; direction: "in" | "out" | null; marked: number; metrics: MarkingMetrics & { videos: number } }
export interface Finding { severity: "bad" | "warn" | "info"; text: string; link: string }
export interface DashTrend { date: string; videos: number; with_tp: number; actual: number; system: number; precision: number | null; recall: number | null }
export interface Dashboard {
  filters: { project_id: number | null; days: number; group: "project" | "camera" };
  projects: { id: number; name: string }[];
  cards: { added: number; marked: number; sakshi: number; tp: number; metrics: RolledMetrics; count_off_pct: number | null; actual_total: number; system_total: number };
  findings: Finding[]; groups: DashGroup[]; markings: DashMarking[]; trend: DashTrend[];
  activity: { marks_per_day: { date: string; marks: number }[]; videos_per_day: { date: string; videos: number }[]; funnel: { added: number; marked: number; sakshi: number; tp: number } };
  status_counts: Record<string, number>; videos: DashVideo[]; truncated: boolean;
}
export interface StorageProject { id: number; name: string; videos: number; bytes: number; cleanup_days: number | null }
export interface StorageSummary { total_bytes: number; used_bytes: number; free_bytes: number; min_free_bytes: number; low: boolean; user_videos_bytes: number; other_bytes: number; projects: StorageProject[] }
export type StorageTag = "no_marks" | "no_result" | "has_people";
export interface StorageVideo { id: number; name: string; project_id: number; project_name: string; source: string; status: string; recorded_at: string; disk_bytes: number; mark_total: number; sakshi_entered: boolean; has_people: boolean; tags: StorageTag[] }
export interface StorageVideos { items: StorageVideo[]; total: number; page: number; page_size: number; total_bytes: number }
export interface RemoveFilesResult { freed_bytes: number; removed: number[]; skipped: { id: number; reason: string }[] }
export interface CleanPreview { days: number | null; items: StorageVideo[]; total_bytes: number }
export interface UserSettings { reaction_delay_s: number; sound_enabled: boolean; slow_after_jump: boolean; key_bindings: Bindings }

export const api = {
  me: () => req<{ id: number; email: string }>("/auth/me"),
  projects: () => req<Project[]>("/projects"),
  updateProject: (id: number, patch: { still_moments?: boolean; keep_format?: boolean; identify_people?: boolean; person_model?: string; bounce_s?: number; cleanup_days?: number }) => req<Project>(`/projects/${id}`, { method: "PATCH", body: body(patch) }),
  deleteProject: (id: number) => req<void>(`/projects/${id}`, { method: "DELETE" }),
  createProject: (name: string) => req<Project>("/projects", { method: "POST", body: body({ name }) }),
  videos: (pid: number, params: URLSearchParams, signal?: AbortSignal) => req<VideoList>(`/projects/${pid}/videos?${params.toString()}`, { signal }),
  video: (id: number) => req<Video>(`/videos/${id}`),
  /** When the video REALLY started (ISO with a zone), or null to clear it. */
  setRecordedAt: (id: number, startedAt: string | null) => req<Video>(`/videos/${id}`, { method: "PATCH", body: body({ started_at: startedAt }) }),
  videoVisits: (id: number) => req<VisitsData>(`/videos/${id}/visits`),
  upload: (pid: number, file: File, recordedAt?: string | null) => {
    const fd = new FormData();
    fd.append("file", file);
    if (recordedAt) fd.append("recorded_at", recordedAt);
    return req<Video>(`/projects/${pid}/videos/upload`, { method: "POST", body: fd });
  },
  rtsp: (pid: number, url: string, minutes: number) => req<Video>(`/projects/${pid}/videos/rtsp`, { method: "POST", body: body({ url, minutes }) }),
  cameras: (pid: number) => req<Camera[]>(`/projects/${pid}/cameras`),
  createCamera: (pid: number, c: { name: string; url: string; default_minutes: number; door?: SessionRole }) => req<Camera>(`/projects/${pid}/cameras`, { method: "POST", body: body(c) }),
  updateCamera: (id: number, c: { name?: string; url?: string; default_minutes?: number; door?: SessionRole }) => req<Camera>(`/cameras/${id}`, { method: "PATCH", body: body(c) }),
  putCameraLines: (id: number, lines: VirtualLine[]) => req<Camera>(`/cameras/${id}/lines`, { method: "PUT", body: body({ lines }) }),
  /** The still-moment index; null while the server is still working on it (202). */
  /** Where the "find still moments" job is; the moments themselves come with state "ready". */
  keyframes: (id: number) => req<{ state: StillsState } & Partial<Keyframes>>(`/videos/${id}/keyframes`),
  analyzeStills: (id: number) => req<unknown>(`/videos/${id}/keyframes`, { method: "POST" }),
  cancelStills: (id: number) => req<unknown>(`/videos/${id}/keyframes/cancel`, { method: "POST" }),
  putCameraRoi: (id: number, roi: Roi | null) => req<Camera>(`/cameras/${id}/roi`, { method: "PUT", body: body({ roi }) }),
  putVideoRoi: (id: number, roi: Roi | null) => req<Video>(`/videos/${id}/roi`, { method: "PUT", body: body({ roi }) }),
  putVideoLines: (id: number, lines: VirtualLine[]) => req<Video>(`/videos/${id}/lines`, { method: "PUT", body: body({ lines }) }),
  deleteCamera: (id: number) => req<void>(`/cameras/${id}`, { method: "DELETE" }),
  recordCamera: (id: number, minutes?: number) => req<Video>(`/cameras/${id}/record`, { method: "POST", body: body(minutes === undefined ? {} : { minutes }) }),
  recordCameras: (pid: number, cameraIds: number[], minutes?: number, name?: string, area?: string | null, sameEvent?: boolean, cameraGroupId?: number) => req<{ id: number; videos: Video[] }>(`/projects/${pid}/recordings/start`, { method: "POST", body: body({ camera_ids: cameraIds, ...(minutes === undefined ? {} : { minutes }), ...(name ? { name } : {}), ...(area ? { area } : {}), ...(sameEvent ? { same_event: true } : {}), ...(cameraGroupId ? { camera_group_id: cameraGroupId } : {}) }) }),
  openSession: (pid: number, videoIds: number[]) => req<CountingSession>(`/projects/${pid}/sessions`, { method: "POST", body: body({ video_ids: videoIds }) }),
  sessions: (pid: number) => req<CountingSession[]>(`/projects/${pid}/sessions`),
  videoSession: (vid: number) => req<CountingSession | null>(`/videos/${vid}/session`),
  patchSession: (id: number, patch: { name?: string; roles?: Record<number, SessionRole>; nudges?: Record<number, number> }) => req<CountingSession>(`/sessions/${id}`, { method: "PATCH", body: body(patch) }),
  deleteSession: (id: number) => req<void>(`/sessions/${id}`, { method: "DELETE" }),
  sessionVisits: (id: number, videoId: number) => req<VisitsData>(`/sessions/${id}/visits?video_id=${videoId}`),
  recordingGroup: (groupId: number) => req<{ id: number; videos: Video[] }>(`/recording-groups/${groupId}`),
  stopGroup: (groupId: number) => req<{ id: number; videos: Video[] }>(`/recording-groups/${groupId}/stop`, { method: "POST" }),
  cameraGroups: (pid: number) => req<CameraGroup[]>(`/projects/${pid}/camera-groups`),
  createCameraGroup: (pid: number, name: string, cameraIds: number[], area?: string, sameEvent?: boolean) => req<CameraGroup>(`/projects/${pid}/camera-groups`, { method: "POST", body: body({ name, camera_ids: cameraIds, ...(area ? { area } : {}), ...(sameEvent ? { same_event: true } : {}) }) }),
  updateCameraGroup: (id: number, patch: { name?: string; area?: string; same_event?: boolean; camera_ids?: number[] }) => req<CameraGroup>(`/camera-groups/${id}`, { method: "PATCH", body: body(patch) }),
  deleteCameraGroup: (id: number) => req<void>(`/camera-groups/${id}`, { method: "DELETE" }),
  convertVideo: (id: number) => req<Video>(`/videos/${id}/convert`, { method: "POST" }),
  stopRecording: (id: number) => req<Video>(`/videos/${id}/stop`, { method: "POST" }),
  deleteVideo: (id: number) => req<void>(`/videos/${id}`, { method: "DELETE" }),
  removeVideoFile: (id: number) => req<{ video: Video; freed_bytes: number }>(`/videos/${id}/file`, { method: "DELETE" }),
  markingTypes: (pid: number) => req<MarkingType[]>(`/projects/${pid}/marking-types`),
  createMarkingType: (pid: number, t: MarkingTypeFields) => req<MarkingType>(`/projects/${pid}/marking-types`, { method: "POST", body: body(t) }),
  patchMarkingType: (id: number, t: Partial<MarkingTypeFields>) => req<MarkingType>(`/marking-types/${id}`, { method: "PATCH", body: body(t) }),
  deleteMarkingType: (id: number) => req<void>(`/marking-types/${id}`, { method: "DELETE" }),
  reorderMarkingTypes: (pid: number, ids: number[]) => req<MarkingType[]>(`/projects/${pid}/marking-types/order`, { method: "PUT", body: body({ ids }) }),
  marks: (vid: number) => req<Mark[]>(`/videos/${vid}/marks`),
  addMark: (vid: number, m: MarkFields) => req<Mark>(`/videos/${vid}/marks`, { method: "POST", body: body(m) }),
  patchMark: (id: number, m: Partial<MarkFields>) => req<Mark>(`/marks/${id}`, { method: "PATCH", body: body(m) }),
  setPoint: (id: number, x: number, y: number) => req<Mark>(`/marks/${id}/point`, { method: "PUT", body: body({ x, y }) }),
  clearPoint: (id: number) => req<Mark>(`/marks/${id}/point`, { method: "DELETE" }),
  deleteMark: (id: number) => req<void>(`/marks/${id}`, { method: "DELETE" }),
  importMarkings: (vid: number, mode: "append" | "replace", data: MarkingsFile) =>
    req<{ imported: number; skipped: number; created_types: string[]; people: number }>(`/videos/${vid}/marks/import`, { method: "POST", body: body({ mode, data }) }),
  videoPeople: (vid: number, session = false) => req<VideoPeople>(`/videos/${vid}/people${session ? "?scope=session" : ""}`),
  person: (markId: number) => req<PersonState>(`/marks/${markId}/person`),
  detectPerson: (markId: number) => req<PersonState>(`/marks/${markId}/person/detect`, { method: "POST" }),
  pickPersonAt: (markId: number, x: number, y: number, t: number, corner?: { x: number; y: number }) => req<PersonState>(`/marks/${markId}/person/manual`, { method: "PUT", body: body(corner ? { x, y, t, x2: corner.x, y2: corner.y } : { x, y, t }) }),
  choosePerson: (markId: number, rank: number) => req<PersonState>(`/marks/${markId}/person`, { method: "PUT", body: body({ rank }) }),
  personModels: () => req<{ models: { name: string; available: boolean }[]; default: string }>("/person-models"),
  identifyAll: (vid: number) => req<{ queued: number }>(`/videos/${vid}/people/detect-all`, { method: "POST" }),
  cancelIdentify: (vid: number) => req<void>(`/videos/${vid}/people/cancel`, { method: "POST" }),
  peopleStats: (pid: number) => req<PersonStats>(`/projects/${pid}/people-stats`),
  clearPerson: (markId: number) => req<void>(`/marks/${markId}/person`, { method: "DELETE" }),
  dismissPerson: (markId: number) => req<void>(`/marks/${markId}/person/candidates`, { method: "DELETE" }),
  projectPersonCrops: (pid: number) => req<PersonCrop[]>(`/projects/${pid}/person-crops`),
  reidSuggestions: (cropId: number) => req<ReidSuggestions>(`/person-crops/${cropId}/suggestions`),
  setMatch: (cropId: number, inCropId: number | null, rank: number | null) =>
    req<PersonCrop>(`/person-crops/${cropId}/match`, { method: "PUT", body: body({ in_crop_id: inCropId, rank }) }),
  clearMatch: (cropId: number) => req<void>(`/person-crops/${cropId}/match`, { method: "DELETE" }),
  deletePersonCrop: (id: number) => req<void>(`/person-crops/${id}`, { method: "DELETE" }),
  deleteVideoPersonCrops: (vid: number) => req<void>(`/videos/${vid}/person-crops`, { method: "DELETE" }),
  undo: (vid: number) => req<Mark>(`/videos/${vid}/marks/last`, { method: "DELETE" }),
  sakshi: (vid: number) => req<Sakshi>(`/videos/${vid}/sakshi`),
  putSakshi: (vid: number, s: Sakshi) => req<Sakshi>(`/videos/${vid}/sakshi`, { method: "PUT", body: body(s) }),
  comparison: (vid: number) => req<Comparison>(`/videos/${vid}/comparison`),
  dashboard: (p: { project_id?: number | null; days: number; group: "project" | "camera" }, signal?: AbortSignal) =>
    req<Dashboard>(`/dashboard?days=${p.days}&group=${p.group}${p.project_id ? `&project_id=${p.project_id}` : ""}`, { signal }),
  storageSummary: () => req<StorageSummary>("/storage/summary"),
  storageVideos: (q: { project_id?: number | null; sort: string; q: string; tag: string; page: number }) => {
    const p = new URLSearchParams({ sort: q.sort, tag: q.tag, page: String(q.page) });
    if (q.q.trim()) p.set("q", q.q.trim());
    if (q.project_id) p.set("project_id", String(q.project_id));
    return req<StorageVideos>(`/storage/videos?${p}`);
  },
  removeFiles: (video_ids: number[]) => req<RemoveFilesResult>("/storage/remove-files", { method: "POST", body: body({ video_ids }) }),
  cleanPreview: (project_id: number) => req<CleanPreview>(`/storage/clean-preview?project_id=${project_id}`),
  evaluation: (vid: number) => req<Evaluation>(`/videos/${vid}/evaluation`),
  putEvaluation: (vid: number, e: EvalInputs) => req<Evaluation>(`/videos/${vid}/evaluation`, { method: "PUT", body: body(e) }),
  projectEvaluation: (pid: number) => req<ProjectEvaluation>(`/projects/${pid}/evaluation`),
  settings: () => req<UserSettings>("/settings"),
  putSettings: (s: UserSettings) => req<UserSettings>("/settings", { method: "PUT", body: body(s) }),
  resetSettings: (action?: string) => req<UserSettings>("/settings/reset" + (action ? `?action=${action}` : ""), { method: "POST" }),
};

/** Upload with progress (fetch cannot report upload progress). Same endpoint and payload as api.upload. */
export function uploadWithProgress(pid: number, file: File, onProgress: (pct: number) => void, recordedAt?: string | null): { promise: Promise<Video>; cancel: () => void } {
  const xhr = new XMLHttpRequest();
  const promise = new Promise<Video>((resolve, reject) => {
    xhr.open("POST", `${BASE}/projects/${pid}/videos/upload`);
    const t = getToken();
    if (t) xhr.setRequestHeader("Authorization", `Bearer ${t}`);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress((e.loaded / e.total) * 100); };
    xhr.onload = () => {
      let body: { detail?: unknown } | Video | null = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* not json */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as Video);
      else {
        const d = (body as { detail?: unknown } | null)?.detail;
        reject(new ApiError(xhr.status, typeof d === "string" ? d : xhr.statusText || "Upload failed"));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "Network error during upload"));
    xhr.onabort = () => reject(new ApiError(0, "Upload cancelled"));
    const fd = new FormData();
    fd.append("file", file);
    if (recordedAt) fd.append("recorded_at", recordedAt);
    xhr.send(fd);
  });
  return { promise, cancel: () => xhr.abort() };
}

async function fetchJpeg(path: string, bodyObj: unknown, signal?: AbortSignal): Promise<string> {
  const r = await fetch(`${BASE}${path}`, {
    method: "POST", signal,
    headers: { Authorization: `Bearer ${getToken()}`, "Content-Type": "application/json" },
    body: JSON.stringify(bodyObj),
  });
  if (!r.ok) {
    let msg = `Preview failed (${r.status})`;
    try { const j = await r.json(); if (typeof j.detail === "string") msg = j.detail; } catch { /* not json */ }
    throw new ApiError(r.status, msg);
  }
  return URL.createObjectURL(await r.blob());
}

/** One still frame from an RTSP link (the link goes in the body, never in a URL). Returns an object URL. */
export const rtspPreview = (pid: number, url: string, signal?: AbortSignal) => fetchJpeg(`/projects/${pid}/rtsp/preview`, { url }, signal);
/** One still frame from a saved camera. */
export const cameraPreview = (id: number, signal?: AbortSignal) => fetchJpeg(`/cameras/${id}/preview`, {}, signal);

/** Download an export through fetch so the UI can show loading and errors. */
export async function downloadExport(id: number, kind: "csv" | "xlsx"): Promise<void> {
  const r = await fetch(`${BASE}/videos/${id}/export.${kind}`, { headers: { Authorization: `Bearer ${getToken()}` } });
  if (!r.ok) throw new ApiError(r.status, `Export failed (${r.status})`);
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url; a.download = `video-${id}.${kind}`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/** The markings file (JSON), re-importable with api.importMarkings. */
export async function downloadMarkings(id: number): Promise<void> {
  const r = await fetch(`${BASE}/videos/${id}/markings.json`, { headers: { Authorization: `Bearer ${getToken()}` } });
  if (!r.ok) throw new ApiError(r.status, `Export failed (${r.status})`);
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url; a.download = `markings-video-${id}.json`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/** A plain link the browser downloads itself (the file can be large, so it is not buffered in memory). */
export const downloadVideoUrl = (id: number, kind: "original" | "playback") => mediaUrl(`${BASE}/videos/${id}/download?kind=${kind}`);

export const downloadBundleUrl = (id: number, kind: "original" | "playback") => mediaUrl(`${BASE}/videos/${id}/bundle.zip?kind=${kind}`);

/** Pictures for <img src>: ThinkVision's media token (?mt=) goes in the link, like the video stream. */
export const personCropUrl = (id: number) => mediaUrl(`${BASE}/person-crops/${id}/image`);
export const personCandidateUrl = (markId: number, rank: number) => mediaUrl(`${BASE}/marks/${markId}/person/candidates/${rank}.jpg`);

export const streamUrl = (id: number) => mediaUrl(`${BASE}/videos/${id}/stream`);
export const exportUrl = (id: number, kind: "csv" | "xlsx") => mediaUrl(`${BASE}/videos/${id}/export.${kind}`);
