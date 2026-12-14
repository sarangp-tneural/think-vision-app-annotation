import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { Link, useNavigate } from "../router";
import { api, type Mark, type MarkingType, type PersonCrop, type PersonState, type Roi, type Video, type VideoPeople } from "../api";
import { useSettings } from "../SettingsContext";
import { SPEEDS } from "../keys/registry";
import { countMarks, directionIcon, markingIdOf, markLabel, typeColor, typesById, withMarkingKeys } from "../lib/markings";
import { capture } from "../keys/capture";
import { decideKey, isTypingTarget, nextRepeat } from "../lib/keyEvents";
import { markTime } from "../lib/reaction";
import type { VirtualLine } from "../lib/lines";
import { fmtTime } from "../lib/format";
import { nearestIndex } from "../lib/nearest";
import { alignVideos, canCountTogether, columnsFor, mapTime, nudgeKey, countUrl, watchUrl, type Nudges } from "../lib/compare";
import { isOpenable } from "../lib/videoRow";
import { useFollowers } from "../hooks/useFollowers";
import { useStreamSrc } from "../hooks/useStreamSrc";
import { useCountSession } from "../hooks/useCountSession";
import SessionRoles from "../components/SessionRoles";
import CompareTile, { type TilePeople } from "../components/compare/CompareTile";
import { nextInSession, ownerOf, personNote, pollNeeded, reviewKeyAction, sessionProgress } from "../lib/person";
import { nextKept, prevKept, stillSpans, type Keyframes, type StillsState } from "../lib/stills";
import { shouldRefocus, useShortcutsPaused } from "../lib/useShortcutState";
import { useTick } from "../lib/useTick";
import { Button, Crumbs, LoadError, Spinner } from "../components/ui/bits";
import { useToast } from "../components/ui/Toast";
import Popup, { type PopupHandle } from "../components/Popup";
import Counters, { type CountersHandle } from "../components/Counters";
import ControllerBar from "../components/ControllerBar";
import VideoViewport, { type PointMark, type ViewportHandle } from "../components/VideoViewport";
import type { TimelineMark } from "../components/Timeline";
import Legend from "../components/Legend";
import MarksList, { type MarkPatch } from "../components/MarksList";
import SakshiComparison from "../components/Comparison";
import EvaluationPanel from "../components/Evaluation";
import GoToTime from "../components/GoToTime";
import SettingsDrawer from "../components/SettingsDrawer";
import ExportDialog from "../components/ExportDialog";
import ImportMarkingsDialog from "../components/ImportMarkingsDialog";
import VideoUnavailable from "../components/VideoUnavailable";
import LinesPanel from "../components/lines/LinesPanel";
import PeopleDialog from "../components/PeopleDialog";
import type { PersonBoxData } from "../components/PersonOverlay";
import PeopleTimeline from "../components/PeopleTimeline";
import VisitsPanel from "../components/VisitsPanel";
import MatchReview from "../components/MatchReview";

type LocalMark = Mark & { pending?: boolean };
/** Going through all the unsure marks one after another: which are done, and how they went. */
interface ReviewSession { handled: number[]; chosen: number; none: number; skipped: number }
let tempId = -1;
const NEAR_WINDOW_S = 3;
const HOLD_TO_REPEAT = ["step_back", "step_forward"]; // holding these keeps stepping; counting keys count once per press

function beep() {
  try {
    const ctx = new AudioContext();
    const o = ctx.createOscillator(); const g = ctx.createGain();
    o.frequency.value = 880; g.gain.value = 0.05;
    o.connect(g); g.connect(ctx.destination); o.start(); o.stop(ctx.currentTime + 0.04);
    setTimeout(() => ctx.close(), 200);
  } catch { /* no audio */ }
}

export default function Count() {
  const id = Number(useParams().id);
  const [query] = useSearchParams();
  const startAt = Number(query.get("t")); // from the side-by-side view: open at this moment
  const { settings, update } = useSettings();
  const toast = useToast();
  const stream = useStreamSrc(id); // a link that stays put and survives the media token expiring
  const [video, setVideo] = useState<Video | null>(null);
  const [projectName, setProjectName] = useState("");
  const [load, setLoad] = useState<"loading" | "ok" | "error">("loading");
  const [loadErr, setLoadErr] = useState("");
  const [marks, setMarks] = useState<LocalMark[]>([]);
  const [types, setTypes] = useState<MarkingType[]>([]); // the project's markings, removed ones included
  const T = useRef(types); T.current = types;
  const byType = useMemo(() => typesById(types), [types]);
  const [showSettings, setShowSettings] = useState(false);
  const [showExport, setShowExport] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [showFiles, setShowFiles] = useState(false);
  const [duration, setDuration] = useState(0);
  const [rate, setRate] = useState(1);
  const [playing, setPlaying] = useState(false);
  const [version, setVersion] = useState(0);
  const [resultVersion, setResultVersion] = useState(0); // bumps when the Sakshi result is saved
  const [nearestId, setNearestId] = useState<number | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [pickFor, setPickFor] = useState<number | null>(null);
  const [showPoints, setShowPoints] = useState(() => { try { return localStorage.getItem("sv_points") !== "0"; } catch { return true; } });
  // virtual lines: shown on the video always, editable here (this video only; the camera and other videos are not touched)
  const [lines, setLines] = useState<VirtualLine[]>([]);
  const [editLines, setEditLines] = useState(false);
  // focus area: changes elsewhere in the picture are ignored when looking for still moments
  const [roi, setRoi] = useState<Roi | null>(null);
  const [editRoi, setEditRoi] = useState(false);
  const [stillMomentsOn, setStillMomentsOn] = useState(false); // the project setting: is Find / Skip still moments offered at all?
  const [stillsKey, setStillsKey] = useState(0); // bump to fetch the index again (it is redone after the focus area changes)
  // who was it? (project switch "Identify people"): the computer finds the person behind each mark, the reviewer confirms when it is unsure
  const [identifyOn, setIdentifyOn] = useState(false);
  const identifyRef = useRef(false); identifyRef.current = identifyOn;
  const [peopleAll, setPeopleAll] = useState<VideoPeople>({ crops: [], needs_choice: [], running: [], searched_empty: [] }); // every camera of the session (just this video when single)
  const [fmarks, setFmarks] = useState<Record<number, Mark[]>>({}); // the other cameras' marks
  const people = useMemo<VideoPeople>(() => { // the main video's own people: all the rest of the page works on this, as for a single camera
    const other = new Set(Object.values(fmarks).flatMap((ms) => ms.map((m) => m.id)));
    if (other.size === 0) return peopleAll;
    const mine = (m: number) => !other.has(m);
    return { ...peopleAll, crops: peopleAll.crops.filter((c) => c.mark_id === null || mine(c.mark_id)), needs_choice: peopleAll.needs_choice.filter(mine),
      running: peopleAll.running.filter(mine), searched_empty: (peopleAll.searched_empty ?? []).filter(mine) };
  }, [peopleAll, fmarks]);
  const [settingsKey, setSettingsKey] = useState(0); // bumps when the settings drawer closes (the bounce time may have changed)
  const [peopleKey, setPeopleKey] = useState(0); // bump to ask the server again
  const lastMarkAt = useRef<number | null>(null);
  const [showPeopleBoxes, setShowPeopleBoxes] = useState(() => { try { return localStorage.getItem("sv_people") !== "0"; } catch { return true; } });
  const [showPeople, setShowPeople] = useState(false); // the People dialog
  const [whoFor, setWhoFor] = useState<number | null>(null); // the mark whose person is being chosen
  const [whoState, setWhoState] = useState<PersonState | null>(null);
  const [whoBusy, setWhoBusy] = useState(false);
  const [whoClick, setWhoClick] = useState(false); // waiting for the reviewer to click the person on the video
  const manualFor = useRef<number | null>(null); // a click was sent for this mark and its result is awaited
  const [session, setSession] = useState<ReviewSession | null>(null);
  const sessionRef = useRef<ReviewSession | null>(null); sessionRef.current = session;
  const [batchTotal, setBatchTotal] = useState<number | null>(null); // "Identify all": how many marks were queued, while it runs
  const cropByMark = useMemo(() => new Map(people.crops.filter((c) => c.mark_id !== null).map((c) => [c.mark_id as number, c.id])), [people.crops]);
  const needSet = useMemo(() => new Set(people.needs_choice), [people.needs_choice]);
  const runSet = useMemo(() => new Set(people.running), [people.running]);
  const personBoxes = useMemo<PersonBoxData[]>(() => (showPeopleBoxes
    ? people.crops.filter((c) => c.mark_id !== null && c.track.length > 0).map((c) => ({ markId: c.mark_id as number, label: "✓ " + (c.marking_label ?? ""), track: c.track }))
    : []), [people.crops, showPeopleBoxes]);
  const [selectedLineId, setSelectedLineId] = useState<string | null>(null);
  const [linesSaving, setLinesSaving] = useState<"idle" | "saving" | "error">("idle");
  const pendingLines = useRef<VirtualLine[] | null>(null);
  const linesTimer = useRef<number | undefined>(undefined);
  const flushLines = useCallback(() => {
    window.clearTimeout(linesTimer.current);
    const next = pendingLines.current; if (!next) return Promise.resolve();
    pendingLines.current = null;
    setLinesSaving("saving");
    return api.putVideoLines(id, next).then(() => setLinesSaving((s) => (pendingLines.current ? s : "idle"))).catch((e) => { setLinesSaving("error"); toast.error(e); });
  }, [id, toast]);
  const changeLines = useCallback((next: VirtualLine[]) => {
    setLines(next);
    pendingLines.current = next;
    window.clearTimeout(linesTimer.current);
    linesTimer.current = window.setTimeout(() => void flushLines(), 500); // typing a name sends once, not per key
  }, [flushLines]);
  useEffect(() => () => { void flushLines(); }, [flushLines]); // leaving the page saves what is pending
  const jumped = useRef(false);
  const vref = useRef<HTMLVideoElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const [muted, setMuted] = useState(() => { try { return localStorage.getItem("sv_video_muted") === "1"; } catch { return false; } });
  const toggleMute = useCallback(() => setMuted((m) => { try { localStorage.setItem("sv_video_muted", m ? "0" : "1"); } catch { /* ignore */ } return !m; }), []);
  const viewport = useRef<ViewportHandle>(null);
  const stopAt = useRef<number | null>(null);
  const popup = useRef<PopupHandle>(null);
  const counters = useRef<CountersHandle>(null);
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const lastRepeat = useRef<ReturnType<typeof nextRepeat> | null>(null);
  const slowTimer = useRef<number | undefined>(undefined);
  const restoreRate = useRef<number | null>(null);
  const S = useRef(settings); S.current = settings;
  const paused = useShortcutsPaused();
  const noVideo = !!video?.video_removed_at; // only the file is gone: marks, counts and results remain

  const focusStage = useCallback(() => stage.current?.focus({ preventScroll: true }), []);

  // serialize every mark write so undo/edit/delete stay in order with creates
  const enqueue = useCallback((fn: () => Promise<unknown>) => {
    queue.current = queue.current.then(fn).catch((e) => toast.error(e));
    return queue.current;
  }, [toast]);

  const fetchAll = useCallback(() => {
    setLoad("loading");
    Promise.all([api.video(id), api.marks(id)])
      .then(async ([v, m]) => { setTypes(await api.markingTypes(v.project_id)); return [v, m] as const; })
      .then(([v, m]) => { setVideo(v); setLines(v.lines ?? []); setRoi(v.roi ?? null); setMarks(m); setDuration(v.duration_s ?? 0); setLoad("ok"); api.projects().then((ps) => { const pr = ps.find((p) => p.id === v.project_id); setProjectName(pr?.name ?? ""); setStillMomentsOn(!!pr?.still_moments); setIdentifyOn(!!pr?.identify_people); }).catch(() => {}); })
      .catch((e) => { setLoadErr(e.message); setLoad("error"); });
  }, [id]);
  useEffect(fetchAll, [fetchAll]);

  const counts = useMemo(() => countMarks(marks, types), [marks, types]);

  // ---- counting together: other cameras of the same event follow this video and get the same marks ----
  const nav = useNavigate();
  const withKey = query.get("with") ?? "";
  const withIds = useMemo(() => [...new Set(withKey.split(",").map(Number).filter((n) => Number.isInteger(n) && n > 0 && n !== id))].slice(0, 2), [withKey, id]);
  const [followers, setFollowers] = useState<Video[]>([]);
  const [nudges, setNudges] = useState<Nudges>({});
  const [fcounts, setFcounts] = useState<Record<number, string>>({});
  const [fbump, setFbump] = useState(0);
  const mirrored = useRef<number[][]>([]); // for each mark made in this session: which other videos got it (so Undo takes back the same ones)
  useEffect(() => { jumped.current = false; mirrored.current = []; }, [id, withKey]);
  useEffect(() => {
    if (!withIds.length) { setFollowers([]); return; }
    let alive = true;
    Promise.all(withIds.map((i) => api.video(i)))
      .then((vs) => { if (alive) { setFollowers(vs); try { setNudges(JSON.parse(localStorage.getItem(nudgeKey([id, ...withIds])) ?? "{}") as Nudges); } catch { setNudges({}); } } })
      .catch((e) => { if (alive) { toast.error(e); nav(`/videos/${id}`, { replace: true }); } });
    return () => { alive = false; };
  }, [withIds.join(","), id]); // eslint-disable-line react-hooks/exhaustive-deps
  const together = followers.length > 0 && !!video && video.id === id;
  const alignment = useMemo(() => (together && video ? alignVideos([video, ...followers], nudges) : null), [together, video, followers, nudges]);
  // only when the timelines really line up; otherwise the viewer that only watches
  useEffect(() => {
    if (!together || !video) return;
    const all = [video, ...followers];
    const bad = all.some((v) => !isOpenable(v) || v.video_removed_at) ? "Some of these videos are not ready." : canCountTogether(all, nudges).why;
    if (bad) { toast.info(`${bad} Opening them side by side instead.`); nav(`/compare?ids=${all.map((v) => v.id).join(",")}`, { replace: true }); }
  }, [together]); // eslint-disable-line react-hooks/exhaustive-deps
  const durations = useMemo(() => Object.fromEntries([video, ...followers].filter((v): v is Video => !!v && !!v.duration_s).map((v) => [v.id, v.duration_s as number])), [video, followers]);
  const fol = useFollowers(vref, id, followers.map((f) => f.id), alignment?.offsets ?? {}, durations);
  const { cs, ensure, setRole, saveNudges, roleOf } = useCountSession(id, video?.project_id ?? null, withIds, toast.error);
  const nudgesRef = useRef(nudges); nudgesRef.current = nudges;
  useEffect(() => { // a saved session knows its cameras' alignment: it wins over what this browser remembered
    if (together && cs && Object.keys(cs.nudges).length) setNudges(Object.fromEntries(Object.entries(cs.nudges).map(([k, v]) => [Number(k), v])));
  }, [cs?.id, together]); // eslint-disable-line react-hooks/exhaustive-deps
  const ensureRef = useRef(ensure); ensureRef.current = ensure;
  const MR = useRef({ followers, offsets: alignment?.offsets ?? {}, id }); MR.current = { followers, offsets: alignment?.offsets ?? {}, id };
  useEffect(() => { // how many marks each other camera has
    if (!followers.length) return;
    let alive = true;
    Promise.all(followers.map((f) => api.marks(f.id).then((ms) => [f.id, ms] as const)))
      .then((r) => {
        if (!alive) return;
        setFmarks(Object.fromEntries(r));
        setFcounts(Object.fromEntries(r.map(([fid, ms]) => [fid, `IN ${ms.filter((m) => m.direction === "in").length} · OUT ${ms.filter((m) => m.direction === "out").length}`])));
      }).catch(() => {});
    return () => { alive = false; };
  }, [followers, fbump]);
  useEffect(() => { if (!followers.length) setFmarks({}); }, [followers.length]);
  /** The same mark on the other cameras, at the matching moment of each. */
  const mirrorMark = useCallback(async (tActive: number, typeId: number) => {
    const { followers: fs, offsets: off, id: aid } = MR.current;
    if (!fs.length) return;
    void ensure().then((sn) => { if (sn && !Object.keys(sn.nudges).length && Object.keys(nudgesRef.current).length) saveNudges(nudgesRef.current); }); // the first mark saves the session: a row in the project to continue later
    const done: number[] = [];
    await Promise.all(fs.map(async (f) => {
      const tf = mapTime(tActive, off, aid, f.id);
      if (tf < 0 || tf > (f.duration_s ?? Infinity)) { toast.info(`No footage on ${f.camera_name ?? f.name} at this moment`); return; }
      try { await api.addMark(f.id, { time_s: tf, marking_type_id: typeId }); done.push(f.id); } catch (e) { toast.error(e); }
    }));
    mirrored.current.push(done);
    setFbump((b) => b + 1);
  }, [toast, ensure, saveNudges]);
  const unmirror = useCallback(async () => {
    const done = mirrored.current.pop();
    if (!done?.length) return;
    await Promise.all(done.map((fid) => api.undo(fid).catch(() => undefined)));
    setFbump((b) => b + 1);
  }, []);
  const nudgeFollower = (fid: number, d: number) => setNudges((n) => {
    const next = { ...n, [fid]: Math.round(((n[fid] ?? 0) + d) * 10) / 10 };
    try { localStorage.setItem(nudgeKey([id, ...withIds]), JSON.stringify(next)); } catch { /* ignore */ }
    saveNudges(next);
    return next;
  });
  const makeActive = (f: Video) => nav(`/videos/${f.id}?with=${[id, ...withIds.filter((x) => x !== f.id)].join(",")}&t=${fol.timeOf(f.id).toFixed(1)}`);
  const dropFollower = (fid: number) => { const rest = withIds.filter((x) => x !== fid); nav(rest.length ? `/videos/${id}?with=${rest.join(",")}` : `/videos/${id}`); };
  const openGroupTogether = (how: "count" | "watch") => {
    if (video?.group_id == null) return;
    api.recordingGroup(video.group_id).then((g) => {
      const ok = g.videos.filter((x) => isOpenable(x) && !x.video_removed_at).map((x) => x.id);
      const ids = [id, ...ok.filter((x) => x !== id)];
      nav(how === "count" ? countUrl(ids) : watchUrl(ids));
    }).catch(toast.error);
  };

  // nearest mark to the playhead (4x per second, only re-renders when the answer changes)
  const byTime = useMemo(() => [...marks].sort((a, b) => a.time_s - b.time_s), [marks]);
  const times = useMemo(() => byTime.map((m) => m.time_s), [byTime]);
  useEffect(() => {
    const t = setInterval(() => {
      const v = vref.current;
      if (!v) return;
      const i = nearestIndex(times, v.currentTime, NEAR_WINDOW_S);
      setNearestId(i < 0 ? null : byTime[i].id);
    }, 250);
    return () => clearInterval(t);
  }, [times, byTime]);

  const setSpeed = useCallback((r: number) => {
    const v = vref.current; if (!v) return;
    v.playbackRate = r; setRate(r);
    restoreRate.current = null; clearTimeout(slowTimer.current);
  }, []);

  const addMark = useCallback((typeId: number) => {
    const v = vref.current; if (!v) return;
    const type = T.current.find((t) => t.id === typeId && !t.archived); if (!type) return;
    // read the time straight from the element, at the moment of the press
    const t = markTime(v.currentTime, S.current.reaction_delay_s, v.playbackRate);
    const now = Date.now();
    lastRepeat.current = nextRepeat(lastRepeat.current, "mt:" + typeId, now);
    popup.current?.show({ kind: type.direction ?? "mark", text: type.label.toUpperCase(), color: type.color ?? undefined, times: lastRepeat.current.n });
    counters.current?.flash([...(type.direction ? [type.direction] : []), "t:" + typeId, "total"]);
    if (S.current.sound_enabled) beep();
    const tmp: LocalMark = { id: tempId--, video_id: id, time_s: t, direction: type.direction, marking_type_id: typeId, x: null, y: null, pending: true };
    setMarks((m) => [...m, tmp]);
    enqueue(async () => {
      try {
        if (MR.current.followers.length) await ensureRef.current(); // the session (with the camera roles) exists before the first mark, so that mark is looked at by the right camera only
        const saved = await api.addMark(id, { time_s: t, marking_type_id: typeId });
        setMarks((m) => m.map((x) => (x.id === tmp.id ? saved : x)));
        setVersion((x) => x + 1);
        await mirrorMark(t, typeId);
        if (identifyRef.current) { lastMarkAt.current = Date.now(); setPeopleKey((k) => k + 1); } // the computer starts looking: watch for the answer
      } catch (e) {
        setMarks((m) => m.filter((x) => x.id !== tmp.id));
        throw e;
      }
    });
  }, [id, enqueue, mirrorMark]);

  const undo = useCallback(() => {
    // most recently created = highest saved id; pending (negative) marks are newer than any saved one
    setMarks((cur) => {
      if (!cur.length) return cur;
      const real = cur.filter((m) => m.id > 0);
      const pending = cur.filter((m) => m.id < 0);
      const victim = pending.length ? pending[pending.length - 1] : real.reduce((a, b) => (b.id > a.id ? b : a));
      popup.current?.show({ kind: "undo", text: `UNDO: ${markLabel(victim, typesById(T.current)).toUpperCase()}` });
      return cur.filter((m) => m !== victim);
    });
    lastRepeat.current = null;
    enqueue(async () => { try { await api.undo(id); setVersion((x) => x + 1); await unmirror(); } catch (e) { if ((e as { status?: number }).status !== 404) throw e; } });
  }, [id, enqueue, unmirror]);

  const jumpBack = useCallback(() => {
    const v = vref.current; if (!v) return;
    v.currentTime = Math.max(0, v.currentTime - 3);
    if (S.current.slow_after_jump && restoreRate.current === null && v.playbackRate !== 1) {
      restoreRate.current = v.playbackRate; v.playbackRate = 1; setRate(1);
      slowTimer.current = window.setTimeout(() => {
        if (restoreRate.current !== null && vref.current) { vref.current.playbackRate = restoreRate.current; setRate(restoreRate.current); }
        restoreRate.current = null;
      }, 5000);
    }
  }, []);

  const togglePlay = useCallback(() => { const v = vref.current; if (!v) return; if (v.paused) void v.play(); else v.pause(); }, []);
  // frame step lives in the viewport: it knows the measured frame gap (variable frame rate) and snaps to frame centres
  // Left/Right (and the step buttons) move as many frames as the playback speed: 1x = 1 frame, 4x = 4 frames
  // "Skip Still Moments": Left/Right jump between the moments the server found worth looking at, instead of single frames
  const [skipStills, setSkipStills] = useState(() => { try { return localStorage.getItem("sv_skipstills") === "1"; } catch { return false; } });
  const [stills, setStills] = useState<Keyframes | null>(null); // the moments, once found
  const [stillsState, setStillsState] = useState<StillsState>("none");
  const skipOn = stillMomentsOn && skipStills; // the project switch is off: Left/Right and playback behave as before
  const stillsRef = useRef({ skip: skipOn, kept: stills?.kept });
  stillsRef.current = { skip: skipOn, kept: stills?.kept };
  // Finding still moments is manual: a button starts it, and it can be cancelled while it runs.
  const changeRoi = useCallback((next: Roi | null) => {
    const prev = roi, had = stillsState === "ready" || stillsState === "running"; // the server redoes the analysis only if there was one
    setRoi(next);
    if (had) { setStills(null); setStillsState("running"); }
    api.putVideoRoi(id, next).then(() => setStillsKey((k) => k + 1)).catch((e) => { setRoi(prev); setStillsKey((k) => k + 1); toast.error(e); });
  }, [id, roi, stillsState, toast]);
  useEffect(() => { // ask where it is; while it runs, ask again every few seconds
    if (!stillMomentsOn || !video || noVideo || (video.status !== "ready" && video.status !== "partial")) return;
    let alive = true, timer: number | undefined;
    const poll = () => api.keyframes(id).then((k) => {
      if (!alive) return;
      setStillsState(k.state);
      setStills(k.state === "ready" ? (k as Keyframes) : null);
      if (k.state === "running") timer = window.setTimeout(poll, 5000);
    }, () => { /* the feature just stays off */ });
    poll();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [id, video?.status, noVideo, stillsKey, stillMomentsOn]); // eslint-disable-line react-hooks/exhaustive-deps
  const findStills = () => { setStillsState("running"); api.analyzeStills(id).then(() => setStillsKey((k) => k + 1)).catch((e) => { toast.error(e); setStillsKey((k) => k + 1); }); };
  const cancelStills = () => { setStillsState("none"); api.cancelStills(id).then(() => setStillsKey((k) => k + 1)).catch(toast.error); };
  // while playing, jump over the skipped stretches too (not only on Left/Right)
  const skipSpans = useMemo(() => (stills ? stillSpans(stills.kept, stills.duration_s, stills.sample_fps) : []), [stills]);
  useTick(() => {
    const v = vref.current;
    if (!skipOn || !v || v.paused || v.seeking || !skipSpans.length) return;
    const t = v.currentTime;
    const span = skipSpans.find(([from, to]) => t >= from && t < to);
    if (span) v.currentTime = span[1];
  }, 50);
  const step = useCallback((dir: 1 | -1) => {
    const v = vref.current, { skip, kept } = stillsRef.current;
    if (skip && kept?.length && v) {
      const target = dir === 1 ? nextKept(kept, v.currentTime) : prevKept(kept, v.currentTime);
      if (target !== null) v.currentTime = target;
      return;
    }
    viewport.current?.step(dir, Math.max(1, Math.round(v?.playbackRate ?? 1)));
  }, []);

  // single global key handler; reads current bindings from the ref so rebinding applies immediately
  useEffect(() => {
    if (noVideo || showPeople) return; // counting and playback keys need a video, and do nothing under the People dialog
    const onKey = (e: KeyboardEvent) => {
      const d = decideKey(e, withMarkingKeys(S.current.key_bindings, T.current), { capturing: capture.active, repeatable: HOLD_TO_REPEAT });
      if (d.type === "ignore") return;
      e.preventDefault();
      if (d.type === "swallow") return;
      const a = d.action;
      const typeId = markingIdOf(a);
      if (typeId !== null) addMark(typeId);
      else if (a in SPEEDS) setSpeed(SPEEDS[a]);
      else if (a === "play_pause") togglePlay();
      else if (a === "undo") undo();
      else if (a === "jump_back") jumpBack();
      else if (a === "step_back") step(-1);
      else if (a === "step_forward") step(1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [addMark, setSpeed, togglePlay, undo, jumpBack, step, noVideo, showPeople]);

  useEffect(() => () => clearTimeout(slowTimer.current), []);

  const patchMark = useCallback((m: LocalMark, patch: MarkPatch) => {
    if (m.id < 0) return;
    const prev = m;
    setMarks((cur) => cur.map((x) => (x.id === m.id ? { ...x, ...patch } : x)));
    enqueue(async () => {
      try {
        const saved = await api.patchMark(m.id, patch);
        setMarks((cur) => cur.map((x) => (x.id === m.id ? saved : x)));
        setVersion((x) => x + 1);
      } catch (e) { setMarks((cur) => cur.map((x) => (x.id === m.id ? prev : x))); throw e; }
    });
  }, [enqueue]);

  const removeMark = useCallback((m: LocalMark) => {
    if (m.id < 0) return;
    setMarks((cur) => cur.filter((x) => x.id !== m.id));
    enqueue(async () => { await api.deleteMark(m.id); setVersion((x) => x + 1); });
    if (m.marking_type_id === null) { toast.info("Mark deleted"); return; }
    toast.info("Mark deleted", {
      label: "Undo",
      run: () => enqueue(async () => {
        const saved = await api.addMark(id, { time_s: m.time_s, marking_type_id: m.marking_type_id! });
        setMarks((cur) => [...cur, saved]); setVersion((x) => x + 1);
      }),
    });
  }, [enqueue, toast, id]);

  const seekTo = useCallback((m: LocalMark) => { setSelectedId(m.id); if (vref.current) vref.current.currentTime = m.time_s; }, []);
  const pointMarks = useMemo<PointMark[]>(() => byTime.filter((m) => m.x !== null && m.y !== null).map((m) => ({ id: m.id, time_s: m.time_s, direction: m.direction, color: (m.marking_type_id !== null ? byType.get(m.marking_type_id)?.color : null) ?? null, label: markLabel(m, byType), x: m.x!, y: m.y! })), [byTime, byType]);

  // ---- points: pause on the mark's frame, click the picture ----
  const startPick = useCallback((m: LocalMark) => {
    if (m.id < 0) return;
    const v = vref.current; if (!v) return;
    v.pause(); stopAt.current = null; v.currentTime = m.time_s;
    setSelectedId(m.id); setPickFor(m.id); setWhoFor(null); setSession(null);
    setTimeout(focusStage, 0);
  }, [focusStage]);
  useEffect(() => {
    if (pickFor === null) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { setPickFor(null); setTimeout(focusStage, 0); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pickFor, focusStage]);
  const placePoint = useCallback((x: number, y: number) => {
    const id0 = pickFor; setPickFor(null);
    setTimeout(focusStage, 0);
    if (id0 === null) return;
    const prev = marks.find((m) => m.id === id0);
    setMarks((cur) => cur.map((m) => (m.id === id0 ? { ...m, x, y } : m)));
    enqueue(async () => {
      try { const saved = await api.setPoint(id0, x, y); setMarks((cur) => cur.map((m) => (m.id === id0 ? saved : m))); toast.success("Point placed"); }
      catch (e) { setMarks((cur) => cur.map((m) => (m.id === id0 ? { ...m, x: prev?.x ?? null, y: prev?.y ?? null } : m))); throw e; }
    });
  }, [pickFor, marks, enqueue, toast, focusStage]);
  const clearPoint = useCallback((m: LocalMark) => {
    if (m.id < 0) return;
    const { x, y } = m;
    setMarks((cur) => cur.map((k) => (k.id === m.id ? { ...k, x: null, y: null } : k)));
    enqueue(async () => {
      try { await api.clearPoint(m.id); } catch (e) { setMarks((cur) => cur.map((k) => (k.id === m.id ? { ...k, x, y } : k))); throw e; }
    });
  }, [enqueue]);

  // ---- replay a mark: play from 2 s before to 2 s after, then pause ----
  const replay = useCallback((m: LocalMark) => {
    const v = vref.current; if (!v) return;
    setSelectedId(m.id);
    v.currentTime = Math.max(0, m.time_s - 2);
    stopAt.current = m.time_s + 2;
    void v.play();
  }, []);
  useTick(() => {
    const v = vref.current;
    if (v && stopAt.current !== null && v.currentTime >= stopAt.current) { stopAt.current = null; v.pause(); }
  }, 50);
  // ---- who was it? ----
  const [whoVideo, setWhoVideo] = useState(id); // the camera the mark being reviewed belongs to: the review is shown on that camera's tile, the main video never changes
  const lookup = useMemo(() => { // every mark of every camera on screen, by id
    const m = new Map<number, Mark>(marks.map((x) => [x.id, x]));
    for (const ms of Object.values(fmarks)) for (const x of ms) m.set(x.id, x);
    return m;
  }, [marks, fmarks]);
  useEffect(() => { setWhoVideo(id); }, [id]);
  const lookupRef = useRef(lookup); lookupRef.current = lookup;
  /** A mark's time on the main video's timeline. */
  const mainTime = useCallback((m: Mark) => (m.video_id === id ? m.time_s : Math.max(0, mapTime(m.time_s, MR.current.offsets, m.video_id, id))), [id]);
  const items = useMemo(() => peopleAll.needs_choice.flatMap((mid) => { const m = lookup.get(mid); return m ? [{ id: mid, time_s: mainTime(m) }] : []; }), [peopleAll.needs_choice, lookup, mainTime]); // unsure marks of every camera
  const itemsRef = useRef(items); itemsRef.current = items;
  const cropAll = useMemo(() => new Map(peopleAll.crops.filter((c) => c.mark_id !== null).map((c) => [c.mark_id as number, c.id])), [peopleAll.crops]);
  const needAll = useMemo(() => new Set(peopleAll.needs_choice), [peopleAll.needs_choice]);
  const runAll = useMemo(() => new Set(peopleAll.running), [peopleAll.running]);
  // each row of the marks list shows the person found on the camera of ITS door: for an IN row on the OUT camera that is the other camera's mark
  const owners = useMemo(() => {
    if (!together) return null;
    const cams = [{ videoId: id, role: roleOf(id), marks }, ...followers.map((f) => ({ videoId: f.id, role: roleOf(f.id), marks: fmarks[f.id] ?? [] }))];
    return new Map(marks.map((m) => [m.id, ownerOf(m, id, cams, alignment?.offsets ?? {})]));
  }, [together, id, marks, followers, fmarks, roleOf, alignment]);
  useEffect(() => { setPeopleAll({ crops: [], needs_choice: [], running: [], searched_empty: [] }); setFmarks({}); }, [id]); // another video: never show the last one's pictures while this one loads
  useEffect(() => { // ask what the computer found; keep asking only while it is looking, or just after a mark was made
    let alive = true, timer: number | undefined;
    const poll = () => api.videoPeople(id, together).then((p) => {
      if (!alive) return;
      setPeopleAll(p);
      if (identifyRef.current && pollNeeded(p.running, lastMarkAt.current, Date.now())) timer = window.setTimeout(poll, 3000);
    }, () => { /* the feature just stays quiet */ });
    poll();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [id, peopleKey, identifyOn, together]);
  const reviewMark = useMemo(() => { // the mark being decided, named on the video so it is clear which person to look for
    const m = whoFor === null ? undefined : lookup.get(whoFor);
    if (!m) return null;
    const t = m.marking_type_id === null ? undefined : types.find((x) => x.id === m.marking_type_id);
    return { label: t?.label ?? "Mark", color: typeColor(t), icon: directionIcon(t?.direction ?? null), time: fmtTime(m.time_s) };
  }, [whoFor, lookup, types]);
  const startWho = useCallback((m: LocalMark) => {
    if (m.id < 0) return;
    const v = vref.current;
    if (v) { v.pause(); stopAt.current = null; v.currentTime = mainTime(m); } // another camera's mark: the main video goes to that moment, the tile of its own camera follows
    if (m.video_id === id) setSelectedId(m.id);
    setPickFor(null); setWhoVideo(m.video_id); setWhoFor(m.id); setWhoState(null);
    setTimeout(focusStage, 0);
    api.person(m.id).then(async (s) => {
      if (s.state === "failed" || (s.state === "none" && s.confident === null)) { // never looked at, or it failed: look now
        try { await api.detectPerson(m.id); setWhoState({ state: "running", confident: null, candidates: [], person: null }); lastMarkAt.current = Date.now(); setPeopleKey((k) => k + 1); }
        catch (e) { toast.error(e); setWhoFor(null); }
        return;
      }
      setWhoState(s);
    }).catch((e) => { toast.error(e); setWhoFor(null); });
  }, [focusStage, toast, mainTime, id]);
  useEffect(() => { // while it is looking for the mark being reviewed, ask again soon
    if (whoFor === null || whoState?.state !== "running") return;
    let alive = true;
    const t = window.setTimeout(() => api.person(whoFor).then((s) => { if (alive) { setWhoState(s); if (s.state !== "running") setPeopleKey((k) => k + 1); } }, () => {}), 1200);
    return () => { alive = false; window.clearTimeout(t); };
  }, [whoFor, whoState]);
  useEffect(() => { setWhoClick(false); }, [whoFor]);
  const marksRef = useRef(marks); marksRef.current = marks;
  const needRef = useRef(needSet); needRef.current = needSet;
  const endReview = useCallback(() => { setWhoFor(null); setSession(null); setTimeout(focusStage, 0); }, [focusStage]);
  /** After a mark is dealt with: in a session go straight to the next unsure mark, otherwise just close. */
  const advance = useCallback((fromId: number, outcome: "chosen" | "none" | "skipped") => {
    const s0 = sessionRef.current;
    if (!s0) { setWhoFor(null); return; }
    const s: ReviewSession = { ...s0, handled: [...s0.handled, fromId], [outcome]: s0[outcome] + 1 };
    const done = new Set(s.handled);
    const remaining = itemsRef.current.filter((i) => !done.has(i.id));
    const from = lookupRef.current.get(fromId);
    const next = nextInSession(remaining, from ? mainTime(from) : -1);
    const nextMark = next === null ? undefined : lookupRef.current.get(next);
    if (!nextMark) {
      const parts = [s.chosen && `${s.chosen} chosen`, s.none && `${s.none} none of these`, s.skipped && `${s.skipped} skipped`].filter(Boolean);
      toast.success(`Review finished${parts.length ? `: ${parts.join(", ")}` : ""}.`);
      setSession(null); setWhoFor(null); setTimeout(focusStage, 0);
      return;
    }
    setSession(s); sessionRef.current = s;
    startWho(nextMark);
  }, [startWho, toast, focusStage, mainTime]);
  const choosePersonRank = useCallback((rank: number) => {
    if (whoFor === null || whoBusy) return;
    const mid = whoFor;
    setWhoBusy(true);
    api.choosePerson(mid, rank).then(() => { if (!sessionRef.current) toast.success("Person saved"); setPeopleKey((k) => k + 1); advance(mid, "chosen"); })
      .catch(toast.error).finally(() => { setWhoBusy(false); setTimeout(focusStage, 0); });
  }, [whoFor, whoBusy, toast, focusStage, advance]);
  const clickPerson = useCallback((x: number, y: number, corner?: { x: number; y: number }) => {
    if (whoFor === null || whoBusy) return;
    const mid = whoFor, wm = lookupRef.current.get(mid);
    const t = wm && wm.video_id !== id ? fol.timeOf(wm.video_id) : vref.current?.currentTime ?? wm?.time_s ?? 0; // the time of the camera that was clicked

    setWhoClick(false); setWhoBusy(true);
    api.pickPersonAt(mid, x, y, t, corner).then(() => { manualFor.current = mid; setWhoState({ state: "running", confident: null, candidates: [], person: null }); })
      .catch(toast.error).finally(() => { setWhoBusy(false); setTimeout(focusStage, 0); });
  }, [whoFor, whoBusy, toast, focusStage, id, fol]);
  useEffect(() => { // the clicked person was saved (or could not be): carry on like after any other choice
    const mid = manualFor.current;
    if (mid === null || mid !== whoFor || !whoState) return;
    if (whoState.state === "chosen") { manualFor.current = null; if (!sessionRef.current) toast.success("Person saved"); setPeopleKey((k) => k + 1); advance(mid, "chosen"); }
    else if (whoState.state === "failed") { manualFor.current = null; toast.error("Could not save the person you clicked"); }
  }, [whoState, whoFor, toast, advance]);
  const nonePerson = useCallback(() => {
    if (whoFor === null || whoBusy) return;
    const mid = whoFor, had = cropAll.has(mid);
    setWhoBusy(true);
    (had ? api.clearPerson(mid) : Promise.resolve()).then(() => api.dismissPerson(mid)).then(() => { setPeopleKey((k) => k + 1); advance(mid, "none"); })
      .catch(toast.error).finally(() => { setWhoBusy(false); setTimeout(focusStage, 0); });
  }, [whoFor, whoBusy, cropAll, toast, focusStage, advance]);
  const skipPerson = useCallback(() => { if (whoFor !== null && sessionRef.current && !whoBusy) advance(whoFor, "skipped"); }, [whoFor, whoBusy, advance]);
  useEffect(() => { // keys while a review is open: 1-3 choose, 0/N none of these, S skip, Esc stop. They win over the counting keys.
    if (whoFor === null) return;
    const ranks = (whoState?.candidates ?? []).map((c) => c.rank);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { if (whoClick) setWhoClick(false); else endReview(); return; }
      if (isTypingTarget(e.target)) return;
      const a = reviewKeyAction(e, ranks, sessionRef.current !== null);
      if (!a) return;
      e.preventDefault(); e.stopPropagation();
      if (e.repeat || whoState?.state === "running") return; // a held key must not choose again; wait until it has found the people
      if (a.type === "pick") choosePersonRank(a.rank); else if (a.type === "none") nonePerson(); else if (a.type === "click") setWhoClick((c) => !c); else skipPerson();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [whoFor, whoState, whoClick, choosePersonRank, nonePerson, skipPerson, endReview]);
  const startSession = useCallback(() => {
    const first = nextInSession(itemsRef.current, vref.current?.currentTime ?? -1); // from where the video is, wrapping round
    const m = first === null ? undefined : lookupRef.current.get(first);
    if (!m) return;
    const s: ReviewSession = { handled: [], chosen: 0, none: 0, skipped: 0 };
    setSession(s); sessionRef.current = s;
    startWho(m);
  }, [startWho]);
  const identifyAll = useCallback(() => {
    api.identifyAll(id).then(({ queued }) => {
      if (queued === 0) { toast.info("Every mark already has a person, or is waiting for you to choose."); return; }
      setBatchTotal(queued); lastMarkAt.current = Date.now(); setPeopleKey((k) => k + 1);
    }).catch(toast.error);
  }, [id, toast]);
  const cancelIdentifyAll = useCallback(() => {
    setBatchTotal(null);
    api.cancelIdentify(id).then(() => setPeopleKey((k) => k + 1)).catch(toast.error);
  }, [id, toast]);
  useEffect(() => { // the batch is over when nothing is being looked at any more
    if (batchTotal !== null && people.running.length === 0 && Date.now() - (lastMarkAt.current ?? 0) > 1500) {
      setBatchTotal(null);
      toast.success(`Finished looking at ${batchTotal} mark${batchTotal === 1 ? "" : "s"}.`);
    }
  }, [batchTotal, people.running, toast]);
  const emptySet = useMemo(() => new Set(people.searched_empty ?? []), [people.searched_empty]);
  const waitingMarks = useMemo(() => marks.filter((m) => m.id > 0 && !cropByMark.has(m.id) && !needSet.has(m.id) && !runSet.has(m.id) && !emptySet.has(m.id)).length, [marks, cropByMark, needSet, runSet, emptySet]);
  const reviewIds = useMemo(() => items.map((i) => i.id), [items]);
  const reviewProgress = sessionProgress(session?.handled.length ?? 0, reviewIds.filter((id0) => !session?.handled.includes(id0)).length);
  const reviewNoteText = whoClick ? "Click the person on the video, or drag a box round them." : whoState ? (personNote(whoState.state, whoState.confident, whoState.candidates.length) || (whoState.state === "chosen" ? "Saved. Click another person to change it." : "")) : "Looking for the person…";
  /** The other cameras' tiles: green boxes of their saved people, and the review when the mark being decided is theirs. */
  const tilePeople = (f: Video): TilePeople | undefined => {
    const reviewing = whoFor !== null && whoVideo === f.id;
    const boxes = showPeopleBoxes ? peopleAll.crops.filter((c) => c.video_id === f.id && c.mark_id !== null && c.track.length > 0).map((c) => ({ markId: c.mark_id as number, label: "✓ " + (c.marking_label ?? ""), track: c.track })) : [];
    if (!reviewing && boxes.length === 0) return undefined;
    return {
      boxes, review: reviewing ? { markId: whoFor, candidates: whoState?.candidates ?? [] } : null, note: reviewNoteText, busy: whoBusy, clicking: reviewing && whoClick,
      mark: reviewing ? reviewMark : null, progress: session ? `Mark ${reviewProgress.index} of ${reviewProgress.total}` : undefined,
      hint: session ? "Keys: 1-3 choose · C click the person · 0 none of these · S skip · Esc stop" : "Keys: 1-3 choose · C click the person · 0 none of these · Esc cancel",
      onChoose: choosePersonRank, onNone: nonePerson, onClickPerson: () => setWhoClick((c) => !c), onCancel: endReview, onSkip: session ? skipPerson : undefined, onPick: clickPerson,
    };
  };
  /** What each row of the marks list shows (photo, "?", looking): taken from the mark that really carries the person. */
  const rowPeople = useMemo(() => {
    const of = (rowId: number) => (owners ? owners.get(rowId) ?? null : rowId);
    const crop = new Map<number, number>(), need = new Set<number>(), run = new Set<number>();
    for (const m of marks) {
      const o = of(m.id); if (o === null) continue;
      const c = cropAll.get(o); if (c !== undefined) crop.set(m.id, c);
      if (needAll.has(o)) need.add(m.id);
      if (runAll.has(o)) run.add(m.id);
    }
    return { cropByMark: crop, needs: need, running: run, onWho: (m: { id: number }) => { const o = of(m.id); const om = o === null ? undefined : lookupRef.current.get(o); if (om) { setSession(null); sessionRef.current = null; startWho(om); } } };
  }, [marks, owners, cropAll, needAll, runAll, startWho]);
  const timelineMarks = useMemo<TimelineMark[]>(() => byTime.map((m) => ({ id: m.id, time_s: m.time_s, direction: m.direction, color: (m.marking_type_id !== null ? byType.get(m.marking_type_id)?.color : null) ?? null, label: markLabel(m, byType), hasPoint: m.x !== null && m.y !== null, personCropId: rowPeople.cropByMark.get(m.id) ?? null, needsChoice: identifyOn && rowPeople.needs.has(m.id) })), [byTime, byType, rowPeople, identifyOn]);
  /** The pictures of every camera, with their times on the main video's timeline (for the People timeline, Visits and matching). */
  const crowd = useMemo(() => peopleAll.crops.map((c) => (c.video_id === null || c.video_id === id ? c : { ...c, time_s: Math.max(0, mapTime(c.time_s, alignment?.offsets ?? {}, c.video_id, id)) })), [peopleAll.crops, id, alignment]);
  const selectedOwner = selectedId === null ? null : owners?.get(selectedId) ?? selectedId;
  const [matching, setMatching] = useState(false);
  const colorByLabel = useMemo(() => new Map(types.map((t) => [t.label, t.color])), [types]);
  const seekToPerson = useCallback((c: PersonCrop) => { // from a photo at the bottom: jump to it in the video and scroll up to the video
    const v = vref.current; if (!v) return;
    if (c.mark_id !== null) setSelectedId(c.mark_id);
    v.currentTime = c.time_s;
    stage.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, []);
  const refocus = (e: React.SyntheticEvent) => { if (shouldRefocus(e.target)) setTimeout(focusStage, 0); };

  if (load === "loading") return <main className="page"><Spinner /> Loading video…</main>;
  if (load === "error" || !video) return <main className="page"><LoadError message={loadErr || "Could not load the video"} onRetry={fetchAll} /><Link to="/">← Back</Link></main>;
  if (video.status !== "ready" && video.status !== "partial")
    return <main className="page"><p>This video is <b>{video.status}</b>{video.status_reason ? `: ${video.status_reason}` : ""}.</p><Link to={`/projects/${video.project_id}`}>← Back to videos</Link></main>;

  return (
    <div className="count-wrap">
      <div className="count-screen" onClick={refocus} onPointerUp={refocus}>
        <div className="stage-col">
          <header className="count-head">
            <div className="head-id">
              <Crumbs items={[
                { label: "Projects", to: "/", icon: "⌂" },
                { label: projectName || "Project", to: `/projects/${video.project_id}` },
                { label: video.name },
              ]} />
              <span className="vmeta">
                {duration > 0 && <span className="num">{fmtTime(duration)}</span>}
                <span>{video.source === "rtsp" ? "RTSP recording" : "upload"}</span>
                {noVideo && <span className="vremoved" title="The video file was deleted to free space">Video removed</span>}
                {video.status === "partial" && <span className="badge partial" title={video.status_reason ?? ""}>partial recording</span>}
              </span>
            </div>
            <div className="head-tools">
              {video.group_id != null && followers.length === 0 && <>
                <Button size="sm" variant="primary" onClick={() => openGroupTogether("count")} title="Count this video and the cameras it was recorded together with, at once">Count together</Button>
                <Button size="sm" onClick={() => openGroupTogether("watch")} title="Only watch them side by side">⧉ Side by side</Button>
              </>}
              {followers.length > 0 && video && <SessionRoles cameras={[video, ...followers].map((v) => ({ id: v.id, label: v.camera_name ?? v.name }))} roleOf={roleOf} onChange={(vid, r) => void setRole(vid, r)} />}
              {followers.length > 0 && <span className="badge unknown" title="One key press marks every camera shown. Edits, deletes and points only change the main video.">Counting together · {followers.length + 1} cameras</span>}
              {followers.length > 0 && <Link className="btn sm" to={`/compare?ids=${[id, ...withIds].join(",")}`} title="Only watch them side by side">Watch only</Link>}
              {!noVideo && <span className={`kbd-state ${paused ? "off" : "on"}`} role="status"
                title={paused ? "Single-key shortcuts are paused while you type or rebind. Click the video to resume." : "Counting keys are active"}>
                {paused ? "⏸ Shortcuts paused" : "⌨ Shortcuts on"}
              </span>}
              {!noVideo && <GoToTime videoRef={vref} duration={duration} onDone={focusStage} />}
              <div className="tool-group" role="group" aria-label="Display and sound">
                {!noVideo && <Button size="sm" variant="ghost" aria-pressed={showPoints} title="Show points on the video"
                  onClick={() => setShowPoints((p) => { try { localStorage.setItem("sv_points", p ? "0" : "1"); } catch { /* ignore */ } return !p; })}>
                  <span aria-hidden>📍</span><span className="tl-label"> Points</span></Button>}
                {!noVideo && people.crops.length > 0 && <Button size="sm" variant="ghost" aria-pressed={showPeopleBoxes} title="Show a box around the person behind each mark while it plays"
                  onClick={() => setShowPeopleBoxes((p) => { try { localStorage.setItem("sv_people", p ? "0" : "1"); } catch { /* ignore */ } return !p; })}>
                  <span aria-hidden>🟩</span><span className="tl-label"> Boxes</span></Button>}
                {(identifyOn || people.crops.length > 0) && <Button size="sm" variant="ghost" title="Saved pictures of the people behind the marks" onClick={() => setShowPeople(true)}>
                  <span aria-hidden>👤</span><span className="tl-label"> People ({people.crops.length})</span></Button>}
                {!noVideo && identifyOn && (reviewIds.length > 0 || session) && <Button size="sm" title="The computer was not sure who these marks were about: go through them one after another (keys 1-3 choose, C click the person, 0 none of these, S skip)"
                  onClick={() => (session ? endReview() : startSession())}>
                  <span aria-hidden>👤</span> {session ? `Reviewing ${reviewProgress.index} of ${reviewProgress.total} · stop` : `${reviewIds.length} to review`}</Button>}
                {!noVideo && stillMomentsOn && stillsState === "ready" && <Button size="sm" variant="ghost" aria-pressed={skipStills}
                  title="Left/Right and playback jump between moments where something changes (the original video is not changed)"
                  onClick={() => { setSkipStills((s) => { try { localStorage.setItem("sv_skipstills", s ? "0" : "1"); } catch { /* ignore */ } return !s; }); setTimeout(focusStage, 0); }}>
                  <span aria-hidden>⏭</span><span className="tl-label"> Skip still moments</span></Button>}
                {!noVideo && stillMomentsOn && (stillsState === "none" || stillsState === "failed") && <Button size="sm" variant="ghost"
                  title={stillsState === "failed" ? "It did not finish. Try again." : "Look through the video once for moments where something changes, so you can skip the rest"}
                  onClick={findStills}><span aria-hidden>🔎</span><span className="tl-label"> {stillsState === "failed" ? "Retry finding still moments" : "Find still moments"}</span></Button>}
                {!noVideo && stillMomentsOn && stillsState === "running" && <>
                  <Button size="sm" variant="ghost" disabled><Spinner label="Finding still moments" /><span className="tl-label"> Finding still moments…</span></Button>
                  <Button size="sm" variant="ghost" title="Stop looking. The video is not changed." onClick={cancelStills}><span aria-hidden>✕</span><span className="tl-label"> Cancel</span></Button></>}
                {!noVideo && stillMomentsOn && <Button size="sm" variant="ghost" aria-pressed={editRoi} title="Mark the area to watch, so changes elsewhere are ignored when skipping still moments"
                  onClick={() => { setEditRoi((e) => !e); setEditLines(false); setTimeout(focusStage, 0); }}>
                  <span aria-hidden>🎯</span><span className="tl-label"> Focus area{roi ? " ✓" : ""}</span></Button>}
                {!noVideo && <Button size="sm" variant="ghost" aria-pressed={editLines} title="Draw or edit the virtual lines on this video"
                  onClick={() => { setEditLines((e) => !e); setEditRoi(false); setSelectedLineId(null); setTimeout(focusStage, 0); }}>
                  <span aria-hidden>📏</span><span className="tl-label"> Lines{lines.length ? ` (${lines.length})` : ""}</span></Button>}
                <Button size="sm" variant="ghost" aria-pressed={settings.sound_enabled} onClick={() => update({ sound_enabled: !settings.sound_enabled }).catch(toast.error)}
                  title="Beep on each mark (not the video audio)"><span aria-hidden>{settings.sound_enabled ? "🔔" : "🔕"}</span><span className="tl-label"> Click sound</span></Button>
              </div>
              <a className="btn sm" href="#result" title="Sakshi result and comparison"><span aria-hidden>↓</span> Result</a>
              {(people.crops.length > 0 || identifyOn) && <a className="btn sm" href="#people-timeline" title="Photos of the people behind the marks, by time"><span aria-hidden>↓</span> Photos</a>}
              <Button size="sm" onClick={() => setShowSettings(true)}><span aria-hidden>⚙</span> Settings</Button>
            </div>
          </header>
          {noVideo ? (
            <>
              <VideoUnavailable removedAt={video.video_removed_at} />
              <div className="count-notice" role="status">Counting needs the video. You can still review and edit marks, enter the Sakshi result and export.</div>
            </>
          ) : (<>
          <div className={followers.length ? "mgrid" : "mgrid single"} style={followers.length ? { gridTemplateColumns: `repeat(${columnsFor(followers.length + 1)}, minmax(0, 1fr))` } : undefined}>
          <div className={followers.length ? "mcell cmp-tile" : "mcell"}>
          {followers.length > 0 && (
            <div className="cmp-head">
              <strong className="cmp-name" title={video.name}>{video.camera_name ?? video.name}</strong>
              <span className="badge unknown num" title="Marks on this camera">IN {marks.filter((m) => m.direction === "in").length} · OUT {marks.filter((m) => m.direction === "out").length}</span>
              {duration > 0 && <span className="small muted num">{fmtTime(duration)}</span>}
              <span className="spacer" />
              <span className="small muted">main video</span>
            </div>
          )}
          <VideoViewport ref={viewport} videoRef={vref} stageRef={stage} src={stream.src} onError={stream.onError} fps={video.fps}
            points={pointMarks} selectedId={selectedId} showPoints={showPoints} muted={muted} pickMode={pickFor !== null || (whoClick && whoVideo === id)}
            roi={roi} editRoi={editRoi && stillMomentsOn && pickFor === null} onRoiChange={changeRoi}
            lines={lines} editLines={editLines && pickFor === null} selectedLineId={selectedLineId} onSelectLine={setSelectedLineId} onLinesChange={changeLines}
            onPick={whoClick && whoVideo === id ? clickPerson : placePoint} onToggle={togglePlay}
            people={personBoxes} review={whoFor === null || whoVideo !== id ? null : { markId: whoFor, candidates: whoState?.candidates ?? [] }}
            reviewMark={reviewMark}
            reviewNote={reviewNoteText}
            reviewBusy={whoBusy} onChoosePerson={choosePersonRank} onNonePerson={nonePerson} onClickPerson={() => setWhoClick((c) => !c)} clickingPerson={whoClick && whoVideo === id} onCancelReview={endReview}
            reviewProgress={session ? `Mark ${reviewProgress.index} of ${reviewProgress.total}` : undefined}
            reviewHint={session ? "Keys: 1-3 choose · C click the person · 0 none of these · S skip · Esc stop" : "Keys: 1-3 choose · C click the person · 0 none of these · Esc cancel"}
            onSkipPerson={session ? skipPerson : undefined}
            onLoadedMetadata={(v) => { if (v.duration) setDuration(v.duration); if (startAt > 0 && !jumped.current) { jumped.current = true; v.currentTime = Math.min(startAt, v.duration || startAt); } }}
            onPlay={() => setPlaying(true)} onPause={() => { stopAt.current = null; setPlaying(false); }}>
            <Popup ref={popup} />
          </VideoViewport>
          </div>
          {followers.map((f) => (
            <CompareTile key={f.id} video={f} playable register={fol.register(f.id)} nudge={nudges[f.id] ?? 0} audio={false} big={false} noCount showRoi={editRoi && stillMomentsOn} chip={fcounts[f.id]}
              onNudge={(d) => nudgeFollower(f.id, d)} onFocus={() => makeActive(f)} focusTitle="Make this the main video (its marks show on the right)"
              onRemove={() => dropFollower(f.id)} onTogglePlay={togglePlay} timeOf={() => fol.timeOf(f.id)} people={tilePeople(f)} />
          ))}
          </div>
          <ControllerBar videoRef={vref} duration={duration} playing={playing} rate={rate} muted={muted} onToggleMute={toggleMute} marks={timelineMarks}
            selectedId={selectedId} onSelect={setSelectedId}
            stills={stills} skipStills={skipOn && !!stills}
            onTogglePlay={togglePlay} onStep={step} onJumpBack={jumpBack} onSetSpeed={setSpeed}
            extra={<>
              <Button onClick={() => setShowFiles(true)} title="Download the video and/or its markings"><span aria-hidden>⭳</span> Export</Button>
              <Button onClick={() => setShowImport(true)} title="Load markings from a file"><span aria-hidden>⭱</span> Import</Button>
            </>}
            />
          </>)}
        </div>

        <aside className="side">
          <Counters ref={counters} counts={counts} />
          {editRoi && stillMomentsOn && !noVideo && (
            <section className="card">
              <h3>Focus area</h3>
              <p className="small muted">Drag on the picture to draw it, drag inside to move it, drag a corner to resize. Only changes inside it count when finding still moments. If you have not found them yet, use Find still moments afterwards.</p>
              <Button size="sm" disabled={!roi} onClick={() => changeRoi(null)}>Use the whole picture</Button>
            </section>
          )}
          {editLines && !noVideo && (
            <section className="card">
              <h3>Lines <span className="small muted">{linesSaving === "saving" ? "saving…" : linesSaving === "error" ? "not saved" : "saved"}</span></h3>
              <LinesPanel lines={lines} selectedId={selectedLineId} onSelect={setSelectedLineId} onChange={changeLines} />
            </section>
          )}
          <section className="card marks">
            <h3>Marks ({marks.length}) <span className="small muted">newest first</span></h3>
            <MarksList marks={marks} types={types} currentId={nearestId} selectedId={selectedId} pickingId={pickFor}
              onSeek={seekTo} onPatch={patchMark} onDelete={removeMark} onPlacePoint={startPick} onClearPoint={clearPoint} onReplay={replay} onDone={focusStage} noVideo={noVideo}
              people={identifyOn || people.crops.length > 0 ? rowPeople : undefined} />
          </section>
          {!noVideo && <Legend bindings={settings.key_bindings} types={types} />}
        </aside>

        {showSettings && <SettingsDrawer projectId={video.project_id} onMarkingsChange={setTypes} onStillMomentsChange={setStillMomentsOn} onIdentifyPeopleChange={setIdentifyOn} onClose={() => { setShowSettings(false); setSettingsKey((k) => k + 1); setTimeout(focusStage, 0); }} />}
      </div>

      <div className="result-wrap">
        <SakshiComparison videoId={id} types={types} marksVersion={version} onExport={() => setShowExport(true)} onSaved={() => setResultVersion((x) => x + 1)} />
        <EvaluationPanel videoId={id} version={version + resultVersion} />
      </div>
      <div className="pt-wrap">
        <PeopleTimeline reid={people.reid ?? false} onMatch={() => setMatching(true)} crops={crowd} colorOf={(label) => (label ? colorByLabel.get(label) ?? undefined : undefined)} selectedMarkId={selectedOwner}
          waiting={identifyOn ? reviewIds.length : 0} canSeek={!noVideo} identifyOn={identifyOn} onSeek={seekToPerson} onReview={startSession} />
        <VisitsPanel videoId={id} sessionId={cs?.id ?? null} crops={crowd} canSeek={!noVideo} identifyOn={identifyOn} onSeek={seekToPerson} onOpenSettings={() => setShowSettings(true)}
          refresh={`${peopleKey}:${settingsKey}:${crowd.map((c) => `${c.id}.${c.match_source}.${c.matched_crop_id}.${c.clock_at}`).join(",")}`}
          onRecordedAt={() => { api.video(id).then(setVideo).catch(() => {}); setPeopleKey((k) => k + 1); }} />
      </div>
      {matching && <MatchReview crops={crowd} colorOf={(label) => (label ? colorByLabel.get(label) ?? undefined : undefined)} onSeek={seekToPerson}
        onChanged={() => setPeopleKey((k) => k + 1)} onClose={() => { setMatching(false); setTimeout(focusStage, 0); }} />}
      {showPeople && <PeopleDialog projectId={video.project_id} videoId={id} refresh={people.crops.length * 1000 + people.needs_choice.length}
        identify={{ canRun: identifyOn && !noVideo, waiting: waitingMarks, running: people.running.length, batchTotal, onRun: identifyAll, onCancel: cancelIdentifyAll }} onClose={() => { setShowPeople(false); setTimeout(focusStage, 0); }} onChanged={() => setPeopleKey((k) => k + 1)} />}
      {showFiles && <ExportDialog mode="files" videoId={id} videoName={video.name} onClose={() => { setShowFiles(false); setTimeout(focusStage, 0); }} />}
      {showExport && <ExportDialog mode="report" videoId={id} videoName={video.name} onClose={() => { setShowExport(false); setTimeout(focusStage, 0); }} />}
      {showImport && <ImportMarkingsDialog videoId={id} videoName={video.name} onClose={() => { setShowImport(false); setTimeout(focusStage, 0); }} onImported={() => { Promise.all([api.video(id), api.marks(id)]).then(async ([v, m]) => { setTypes(await api.markingTypes(v.project_id)); setVideo(v); setLines(v.lines ?? []); setRoi(v.roi ?? null); setMarks(m); setVersion((x) => x + 1); setPeopleKey((k) => k + 1); }).catch((e) => toast.error(e)); }} />}
    </div>
  );
}
