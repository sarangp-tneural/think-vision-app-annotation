import { useCallback, useEffect, useRef, useState, type SyntheticEvent } from "react";
import { refreshMediaToken } from "@/lib/api";
import { streamUrl } from "../api";

/** A link older than this that stops working is taken to have expired (ThinkVision's media token lives 1 hour). */
export const RECOVER_AFTER_MS = 5 * 60_000;

/**
 * The video link for <video src>, kept STABLE for as long as the page is open. ThinkVision's media token is renewed in the
 * background every 45 minutes; building the link on every render would hand the player a new src then, and it would
 * reload and lose its place. Counting sessions are long, so instead: keep the link, and when the player reports an
 * error on a link that has been open for a while (the token behind it has expired), get a fresh token, switch to the new
 * link and put the player back where it was, playing or paused as before. An error soon after loading is a real
 * one (file missing, not a video) and is left alone, so this can never loop.
 */
export function useStreamSrc(id: number) {
  const [src, setSrc] = useState(() => streamUrl(id));
  const born = useRef(Date.now());
  const busy = useRef(false);
  useEffect(() => { setSrc(streamUrl(id)); born.current = Date.now(); }, [id]);

  const onError = useCallback((e: SyntheticEvent<HTMLVideoElement>) => {
    const v = e.currentTarget;
    if (busy.current || Date.now() - born.current < RECOVER_AFTER_MS) return;
    busy.current = true;
    const at = v.currentTime, wasPlaying = !v.paused;
    refreshMediaToken()
      .then(() => {
        born.current = Date.now();
        setSrc(streamUrl(id));
        v.addEventListener("loadedmetadata", () => { v.currentTime = at; if (wasPlaying) void v.play().catch(() => undefined); }, { once: true });
      })
      .catch(() => undefined)
      .finally(() => { busy.current = false; });
  }, [id]);

  return { src, onError };
}
