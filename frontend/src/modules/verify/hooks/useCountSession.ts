import { useCallback, useEffect, useRef, useState } from "react";
import { api, type CountingSession, type SessionRole } from "../api";

/** The saved counting session of the video on screen (cameras counted together). It is created the first time it is needed
 *  (a mark made while counting together, or a role chosen), so "continue later" always finds it. */
export function useCountSession(videoId: number, projectId: number | null, otherIds: number[], onError: (e: unknown) => void) {
  const [cs, setCs] = useState<CountingSession | null>(null);
  const ids = [videoId, ...otherIds].join(",");
  const csRef = useRef(cs); csRef.current = cs;
  const err = useRef(onError); err.current = onError;
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    setCs(null);
    let alive = true;
    api.videoSession(videoId).then((s) => { if (alive) setCs(s); }, () => { /* no session: single camera as always */ });
    return () => { alive = false; window.clearTimeout(timer.current); };
  }, [videoId]);

  /** The session for the cameras on screen: the one they already belong to, or a new one. Several calls at once share one request. */
  const pending = useRef<Promise<CountingSession | null> | null>(null);
  const ensure = useCallback((): Promise<CountingSession | null> => {
    const have = csRef.current;
    const want = ids.split(",").map(Number);
    if (have && want.every((v) => have.videos.some((x) => x.video_id === v))) return Promise.resolve(have);
    if (projectId === null || want.length < 2) return Promise.resolve(have);
    if (!pending.current) {
      pending.current = api.openSession(projectId, want).then((s) => { setCs(s); return s; })
        .catch((e) => { err.current(e); return null; }).finally(() => { pending.current = null; });
    }
    return pending.current;
  }, [ids, projectId]);

  const setRole = useCallback(async (video: number, role: SessionRole) => {
    const s = await ensure();
    if (!s) return;
    try { setCs(await api.patchSession(s.id, { roles: { [video]: role } })); } catch (e) { err.current(e); }
  }, [ensure]);

  /** Save the by-hand alignment of the cameras (waits a moment, so several nudges are one save). */
  const saveNudges = useCallback((nudges: Record<number, number>) => {
    const s = csRef.current;
    if (!s) return;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => { api.patchSession(s.id, { nudges }).then(setCs, (e) => err.current(e)); }, 600);
  }, []);

  const roleOf = (video: number): SessionRole => cs?.videos.find((v) => v.video_id === video)?.role ?? "both";
  return { cs, ensure, setRole, saveNudges, roleOf };
}
