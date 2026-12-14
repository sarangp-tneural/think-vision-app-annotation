import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Link } from "../router";
import { api, type Video } from "../api";
import { useSettings } from "../SettingsContext";
import { SPEEDS } from "../keys/registry";
import { capture } from "../keys/capture";
import { decideKey } from "../lib/keyEvents";
import { MAX_TILES, alignVideos, columnsFor, keepInstant, nudgeKey, countUrl, MAX_COUNT_TILES, type Alignment, type Nudges } from "../lib/compare";
import { isOpenable } from "../lib/videoRow";
import { useSyncedPlayers } from "../hooks/useSyncedPlayers";
import { useToast } from "../components/ui/Toast";
import { Button, Crumbs, LoadError, Spinner } from "../components/ui/bits";
import { Modal } from "../components/ui/Modal";
import ControllerBar from "../components/ControllerBar";
import CompareTile from "../components/compare/CompareTile";

const STEP_ACTIONS = ["step_back", "step_forward"];
const playable = (v: Video) => isOpenable(v) && !v.video_removed_at;

function loadNudges(ids: number[]): Nudges {
  try { return JSON.parse(localStorage.getItem(nudgeKey(ids)) ?? "{}") as Nudges; } catch { return {}; }
}

/** Several videos side by side, playing as one. The address holds the ids (?ids=3,4,5), or a recording group (?group=7). */
export default function Compare() {
  const [params, setParams] = useSearchParams();
  const { settings } = useSettings();
  const toast = useToast();
  const [ids, setIds] = useState<number[] | null>(null);
  const [videos, setVideos] = useState<Video[]>([]);
  const [load, setLoad] = useState<"loading" | "ok" | "error">("loading");
  const [err, setErr] = useState("");
  const [nudges, setNudges] = useState<Nudges>({});
  const [audioId, setAudioId] = useState<number | null>(null);
  const [focusId, setFocusId] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);


  // 1. which videos: ?ids=… and/or ?group=… (a group is expanded to its videos)
  const idsParam = params.get("ids") ?? "", groupParam = params.get("group");
  useEffect(() => {
    let alive = true;
    const fromIds = idsParam.split(",").map(Number).filter((n) => Number.isInteger(n) && n > 0);
    const done = (list: number[]) => { if (alive) setIds([...new Set(list)].slice(0, MAX_TILES)); };
    if (!groupParam) { done(fromIds); return () => { alive = false; }; }
    api.recordingGroup(Number(groupParam)).then((g) => done([...fromIds, ...g.videos.map((x) => x.id)])).catch((e) => { if (alive) { setErr(e.message); setLoad("error"); } });
    return () => { alive = false; };
  }, [idsParam, groupParam]);

  // 2. load them (one that cannot be loaded is left out)
  const idsKey = ids?.join(",") ?? "";
  useEffect(() => {
    if (!ids) return;
    if (ids.length === 0) { setVideos([]); setLoad("ok"); return; }
    let alive = true;
    setLoad("loading");
    Promise.allSettled(ids.map((i) => api.video(i))).then((rs) => {
      if (!alive) return;
      const ok = rs.flatMap((r) => (r.status === "fulfilled" ? [r.value] : []));
      if (!ok.length) { setErr("These videos could not be loaded."); setLoad("error"); return; }
      if (ok.length < ids.length) toast.error(new Error("Some videos could not be loaded and were left out."));
      setVideos(ok); setNudges(loadNudges(ok.map((v) => v.id))); setLoad("ok");
    });
    return () => { alive = false; };
  }, [idsKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const tiles = useMemo(() => videos.filter(playable), [videos]);
  const tileIds = useMemo(() => tiles.map((v) => v.id), [tiles]);
  const alignment = useMemo<Alignment>(() => alignVideos(tiles, nudges), [tiles, nudges]);
  const sync = useSyncedPlayers(tileIds, alignment.offsets, alignment.length);

  // changing the alignment must not move the picture: remember the instant, then seek to it once the new offsets are in
  const keep = useRef<number | null>(null);
  useEffect(() => { if (keep.current !== null) { sync.seek(keep.current); keep.current = null; } }, [alignment]); // eslint-disable-line react-hooks/exhaustive-deps
  const changeNudges = useCallback((next: Nudges) => {
    const before = alignVideos(tiles, nudges), after = alignVideos(tiles, next);
    keep.current = keepInstant(before, after, sync.shared());
    setNudges(next);
    try { localStorage.setItem(nudgeKey(videos.map((v) => v.id)), JSON.stringify(next)); } catch { /* ignore */ }
  }, [tiles, nudges, videos, sync]);
  const nudge = (id: number, d: number) => changeNudges({ ...nudges, [id]: Math.round(((nudges[id] ?? 0) + d) * 10) / 10 });

  // sound: only one tile at a time; none until asked
  useEffect(() => { sync.mutedExcept(audioId); }, [audioId, tileIds.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps

  const fps = tiles[0]?.fps || 25;
  const step = useCallback((d: 1 | -1) => { sync.pause(); sync.seek(sync.shared() + (d * Math.max(1, Math.round(sync.rate))) / fps); }, [sync, fps]);
  const jumpBack = useCallback(() => sync.seek(sync.shared() - 3), [sync]);

  // the user's own keys for play, step, jump and speed (the counting keys do nothing here)
  const S = useRef(settings); S.current = settings;
  const K = useRef({ sync, step, jumpBack }); K.current = { sync, step, jumpBack };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const d = decideKey(e, S.current.key_bindings, { capturing: capture.active, repeatable: STEP_ACTIONS });
      if (d.type === "ignore") return;
      if (d.type === "swallow") { e.preventDefault(); return; }
      const a = d.action;
      const { sync: s, step: st, jumpBack: jb } = K.current;
      if (a === "play_pause") s.toggle();
      else if (a in SPEEDS) s.setRate(SPEEDS[a]);
      else if (a === "jump_back") jb();
      else if (a === "step_back") st(-1);
      else if (a === "step_forward") st(1);
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const setIdList = (next: number[]) => setParams(next.length ? { ids: next.join(",") } : {}, { replace: true });
  const remove = (id: number) => setIdList(videos.map((v) => v.id).filter((x) => x !== id));
  const projectId = videos[0]?.project_id;
  const cols = focusId === null ? columnsFor(videos.length) : 1;
  const warnings = alignment.warnings;
  // counting together is offered for 2-3 videos; the counting page checks the timelines and comes back here if they do not line up
  const countHref = tiles.length >= 2 && tiles.length <= MAX_COUNT_TILES ? countUrl(tileIds) : null;

  if (load === "error") return <div className="count-wrap"><LoadError message={err} onRetry={() => location.reload()} /></div>;
  if (!ids || load === "loading") return <div className="count-wrap"><Spinner /> Loading videos…</div>;

  const tile = (v: Video, big: boolean) => (
    <CompareTile key={v.id} video={v} playable={playable(v)} register={sync.register(v.id)} nudge={nudges[v.id] ?? 0} audio={audioId === v.id} big={big}
      onNudge={(d) => nudge(v.id, d)} onAudio={() => setAudioId((a) => (a === v.id ? null : v.id))}
      onFocus={() => setFocusId((f) => (f === v.id ? null : v.id))} onRemove={() => remove(v.id)} onTogglePlay={sync.toggle}
      timeOf={() => sync.times()[v.id] ?? 0} />
  );
  const focused = focusId !== null ? videos.find((v) => v.id === focusId) : undefined;

  return (
    <div className="count-wrap cmp-wrap">
      <header className="count-head">
        <div className="head-id">
          <Crumbs items={[
            { label: "Projects", to: "/", icon: "⌂" },
            ...(projectId ? [{ label: "Videos", to: `/projects/${projectId}` }] : []),
            { label: `Side by side · ${videos.length} videos` },
          ]} />
        </div>
        <div className="head-tools">
          {sync.buffering && <span className="small muted" role="status"><Spinner label="Loading" /> waiting for all videos…</span>}
          {countHref && <Link className="btn sm primary" to={countHref} title="If they show the same event: count all of them at once">Count together</Link>}
          {Object.values(nudges).some((n) => n !== 0) && <Button size="sm" variant="ghost" onClick={() => changeNudges({})}>Reset lining up</Button>}
          <Button size="sm" disabled={videos.length >= MAX_TILES || !projectId} onClick={() => setAdding(true)} title={videos.length >= MAX_TILES ? `At most ${MAX_TILES} videos at once` : "Add another video"}>＋ Add video</Button>
        </div>
      </header>

      {warnings.map((w) => <div key={w} className="count-notice" role="status">{w}</div>)}
      {tiles.length < videos.length && <div className="count-notice" role="status">Videos that are not ready are shown greyed out and are not played.</div>}

      {videos.length === 0 ? (
        <div className="card"><p>Nothing to show. Pick videos in the list (tick them) or add one here.</p></div>
      ) : (
        <>
          {focused ? (
            <div className="cmp-focus">
              <div className="cmp-big">{tile(focused, true)}</div>
              <div className="cmp-strip">{videos.filter((v) => v.id !== focusId).map((v) => tile(v, false))}</div>
            </div>
          ) : (
            <div className="cmp-grid" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>{videos.map((v) => tile(v, false))}</div>
          )}
          {tiles.length > 0 && (
            <ControllerBar videoRef={sync.clockRef} duration={alignment.length} playing={sync.playing} rate={sync.rate}
              muted={audioId === null} onToggleMute={() => setAudioId((a) => (a === null ? tileIds[0] ?? null : null))}
              marks={[]} selectedId={null} onSelect={() => {}} stills={null} skipStills={false}
              onTogglePlay={sync.toggle} onStep={step} onJumpBack={jumpBack} onSetSpeed={sync.setRate} />
          )}
        </>
      )}

      {adding && projectId && (
        <AddVideoDialog projectId={projectId} have={videos.map((v) => v.id)} room={MAX_TILES - videos.length}
          onAdd={(more) => { setAdding(false); setIdList([...videos.map((v) => v.id), ...more]); }} onClose={() => setAdding(false)} />
      )}
    </div>
  );
}

/** Pick more videos of the project to add. Any ready video, from any camera or none. */
function AddVideoDialog({ projectId, have, room, onAdd, onClose }: { projectId: number; have: number[]; room: number; onAdd: (ids: number[]) => void; onClose: () => void }) {
  const [list, setList] = useState<Video[] | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [err, setErr] = useState("");
  useEffect(() => {
    api.videos(projectId, new URLSearchParams([["page_size", "100"], ["status", "ready"], ["status", "partial"]]))
      .then((r) => setList(r.items.filter((v) => !have.includes(v.id) && playable(v)))).catch((e) => setErr(e.message));
  }, [projectId]); // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = (id: number) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : p.length < room ? [...p, id] : p));
  return (
    <Modal title="Add videos" onClose={onClose}>
      <div className="stack">
        {err && <p role="alert" className="error">{err}</p>}
        {!list && !err && <Spinner />}
        {list && list.length === 0 && <p className="muted">No other ready videos in this project.</p>}
        {list?.map((v) => (
          <label key={v.id} className="row" style={{ gap: "var(--s-2)" }}>
            <input type="checkbox" checked={picked.includes(v.id)} disabled={!picked.includes(v.id) && picked.length >= room} onChange={() => toggle(v.id)} />
            <span>{v.name}</span>
          </label>
        ))}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!picked.length} onClick={() => onAdd(picked)}>Add {picked.length || ""}</Button>
        </div>
      </div>
    </Modal>
  );
}
