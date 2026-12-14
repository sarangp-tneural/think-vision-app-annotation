import { useCallback, useMemo, useRef, useState } from "react";
import { useTick } from "../lib/useTick";

const DRIFT_S = 0.25; // a tile further than this from where it should be is moved
const READY = 3; // HTMLMediaElement.HAVE_FUTURE_DATA

/**
 * Several <video> elements that play as one. Shared time runs 0..length; tile i shows video time `shared + offsets[i]`.
 * The first tile leads. If any tile has to wait for data, all of them pause until every tile can play, so they never drift apart.
 * `clock` looks like a video element (currentTime, paused) so ControllerBar and Timeline can drive all the tiles.
 */
export function useSyncedPlayers(ids: number[], offsets: Record<number, number>, length: number) {
  const els = useRef(new Map<number, HTMLVideoElement>());
  const live = useRef({ ids, offsets, length }); live.current = { ids, offsets, length };
  const want = useRef(false); // the user wants it playing
  const gated = useRef(false); // paused only because some tile is still loading
  const [playing, setPlaying] = useState(false);
  const [rate, setRateState] = useState(1);
  const [buffering, setBuffering] = useState(false);
  const rateRef = useRef(1);

  const present = () => live.current.ids.filter((id) => els.current.has(id));
  const lead = () => { const id = present()[0]; return id === undefined ? null : { id, el: els.current.get(id) as HTMLVideoElement }; };
  const shared = useCallback(() => { const l = lead(); return l && l.el.readyState > 0 ? l.el.currentTime - (live.current.offsets[l.id] ?? 0) : 0; }, []);

  const seek = useCallback((t: number) => {
    const { offsets: off, length: len } = live.current;
    const s = Math.min(Math.max(0, t), len);
    for (const [id, el] of els.current) el.currentTime = Math.max(0, s + (off[id] ?? 0));
  }, []);

  const pauseAll = () => { for (const el of els.current.values()) el.pause(); };
  const playAll = () => { for (const el of els.current.values()) void el.play().catch(() => { /* the browser refused; the user can press play again */ }); };

  const play = useCallback(() => {
    if (live.current.length <= 0) return;
    if (shared() >= live.current.length - 0.1) seek(0);
    want.current = true; setPlaying(true);
    gated.current = true; // the tick starts everyone once all tiles are ready
  }, [seek, shared]);
  const pause = useCallback(() => { want.current = false; gated.current = false; setPlaying(false); setBuffering(false); pauseAll(); }, []);
  const toggle = useCallback(() => (want.current ? pause() : play()), [pause, play]);
  const setRate = useCallback((r: number) => { rateRef.current = r; setRateState(r); for (const el of els.current.values()) el.playbackRate = r; }, []);

  useTick(() => {
    if (!want.current) return;
    const all = [...els.current.values()];
    if (!all.length) return;
    const waiting = all.some((el) => el.readyState < READY && !el.ended);
    if (waiting) {
      if (!gated.current) { gated.current = true; pauseAll(); }
      setBuffering(true);
      return;
    }
    if (gated.current) { // everyone has data: line up and go together
      gated.current = false; setBuffering(false);
      seek(shared());
      for (const el of all) el.playbackRate = rateRef.current;
      playAll();
      return;
    }
    const s = shared();
    if (s >= live.current.length - 0.05) { seek(live.current.length); pause(); return; }
    const l = lead();
    for (const [id, el] of els.current) {
      if (l && id === l.id) continue;
      const target = s + (live.current.offsets[id] ?? 0);
      if (Math.abs(el.currentTime - target) > DRIFT_S) el.currentTime = Math.max(0, target);
    }
  }, 100);

  const refs = useRef(new Map<number, (el: HTMLVideoElement | null) => void>());
  const make = useCallback((id: number) => (el: HTMLVideoElement | null) => {
    const prev = els.current.get(id);
    if (!el) { els.current.delete(id); return; }
    if (prev === el) return;
    els.current.set(id, el);
    el.playbackRate = rateRef.current;
    // once it knows its length, go to where the others are (or to the start of the overlap, for the first one)
    el.addEventListener("loadedmetadata", () => {
      const l = lead();
      const s = l && l.id !== id ? shared() : 0;
      el.currentTime = Math.max(0, s + (live.current.offsets[id] ?? 0));
    }, { once: true });
  }, [shared]);
  /** The same callback every time for one id, so React does not detach and re-attach the tile on each render. */
  const register = useCallback((id: number) => { let f = refs.current.get(id); if (!f) { f = make(id); refs.current.set(id, f); } return f; }, [make]);

  const clock = useMemo(() => {
    const c = {} as HTMLVideoElement;
    Object.defineProperties(c, {
      currentTime: { get: () => shared(), set: (t: number) => seek(t) },
      paused: { get: () => !want.current },
    });
    return c;
  }, [shared, seek]);
  const clockRef = useRef<HTMLVideoElement | null>(clock); clockRef.current = clock;

  /** The video time each tile shows right now. */
  const times = useCallback(() => { const t: Record<number, number> = {}; for (const [id, el] of els.current) t[id] = el.currentTime; return t; }, []);
  const mutedExcept = useCallback((audioId: number | null) => { for (const [id, el] of els.current) el.muted = id !== audioId; }, []);

  return { register, clockRef, playing, rate, buffering, toggle, play, pause, seek, setRate, shared, times, mutedExcept };
}
