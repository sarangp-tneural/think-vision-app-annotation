import { useCallback, useRef, type RefObject } from "react";
import { useTick } from "../lib/useTick";

const DRIFT_S = 0.25;

/**
 * Extra tiles that follow the active player (the one the counting page drives): same moment, same speed, play and pause together.
 * `offsets[id]` is the video time of each video at shared time 0 (see lib/compare).
 */
export function useFollowers(active: RefObject<HTMLVideoElement | null>, activeId: number, ids: number[], offsets: Record<number, number>, durations: Record<number, number>) {
  const els = useRef(new Map<number, HTMLVideoElement>());
  const refs = useRef(new Map<number, (el: HTMLVideoElement | null) => void>());
  const live = useRef({ activeId, ids, offsets, durations }); live.current = { activeId, ids, offsets, durations };

  useTick(() => {
    const p = active.current;
    if (!p) return;
    const { activeId: aid, ids: fids, offsets: off, durations: dur } = live.current;
    for (const id of fids) {
      const el = els.current.get(id);
      if (!el || el.readyState === 0) continue;
      const raw = p.currentTime - (off[aid] ?? 0) + (off[id] ?? 0);
      const end = dur[id] ?? el.duration;
      const inside = raw >= 0 && (!Number.isFinite(end) || raw <= end);
      const target = Math.min(Math.max(raw, 0), Number.isFinite(end) ? end : raw);
      if (!inside || p.paused) { // stand on the nearest frame while the active one is paused, or this camera has no footage at this moment
        if (!el.paused) el.pause();
        if (Math.abs(el.currentTime - target) > 0.04) el.currentTime = target;
        continue;
      }
      if (el.playbackRate !== p.playbackRate) el.playbackRate = p.playbackRate;
      if (Math.abs(el.currentTime - target) > DRIFT_S) el.currentTime = target;
      if (el.paused) void el.play().catch(() => { /* refused: it will try again on the next tick */ });
    }
  }, 100);

  /** The same callback every time for one id, so the tile is not detached on each render. */
  const register = useCallback((id: number) => {
    let f = refs.current.get(id);
    if (!f) {
      f = (el: HTMLVideoElement | null) => {
        if (!el) { els.current.delete(id); return; }
        els.current.set(id, el); el.muted = true;
      };
      refs.current.set(id, f);
    }
    return f;
  }, []);

  const timeOf = useCallback((id: number) => els.current.get(id)?.currentTime ?? 0, []);
  return { register, timeOf };
}
