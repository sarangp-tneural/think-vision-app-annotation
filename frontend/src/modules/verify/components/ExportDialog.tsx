import { useEffect, useState } from "react";
import { api, downloadBundleUrl, downloadExport, downloadMarkings, downloadVideoUrl, type Video } from "../api";
import { fmtBytes } from "../lib/format";
import { Modal } from "./ui/Modal";
import { Button, Spinner } from "./ui/bits";
import { useToast } from "./ui/Toast";

type What = "bundle" | "video" | "markings" | "report";

export default function ExportDialog({ videoId, videoName, onClose, mode }: { videoId: number; videoName: string; onClose: () => void; mode: "files" | "report" }) {
  const [what, setWhat] = useState<What>(mode === "report" ? "report" : "bundle");
  const [kind, setKind] = useState<"csv" | "xlsx">("xlsx");
  const [file, setFile] = useState<"original" | "playback">("original");
  const [count, setCount] = useState<number | null>(null);
  const [video, setVideo] = useState<Video | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  useEffect(() => {
    api.marks(videoId).then((m) => setCount(m.length)).catch(() => setCount(null));
    api.video(videoId).then(setVideo).catch(() => setVideo(null));
  }, [videoId]);

  const removed = !!video?.video_removed_at;
  useEffect(() => { if (removed) setWhat((w) => (w === "bundle" || w === "video" ? "markings" : w)); }, [removed]);
  const hasPlayback = !!video?.playback_size;

  async function go() {
    setBusy(true);
    try {
      if (what === "video" || what === "bundle") {
        const a = document.createElement("a");  // the browser streams the file to disk itself
        a.href = (what === "bundle" ? downloadBundleUrl : downloadVideoUrl)(videoId, file); a.download = "";
        document.body.appendChild(a); a.click(); a.remove();
        toast.success("Download started");
      } else if (what === "markings") {
        await downloadMarkings(videoId); toast.success("Markings downloaded");
      } else {
        await downloadExport(videoId, kind); toast.success("Export downloaded");
      }
      onClose();
    } catch (e) { toast.error(e); } finally { setBusy(false); }
  }

  return (
    <Modal title={mode === "report" ? "Export report" : "Export video / markings"} onClose={onClose}>
      <p className="muted" style={{ margin: 0 }}>{videoName}</p>
      {mode === "files" && <fieldset style={{ border: "1px solid var(--border)", borderRadius: 8 }}>
        <legend>What to export</legend>
        <label className="switch"><input type="radio" name="what" checked={what === "bundle"} disabled={removed} onChange={() => setWhat("bundle")} /> Video and markings together (.zip){removed ? " (video deleted)" : ""}</label>
        <label className="switch"><input type="radio" name="what" checked={what === "video"} disabled={removed} onChange={() => setWhat("video")} /> Video file only{removed ? " (deleted)" : ""}</label>
        <label className="switch"><input type="radio" name="what" checked={what === "markings"} onChange={() => setWhat("markings")} /> Markings file only (.json)</label>
      </fieldset>}
      {what === "report" && (
        <>
          <fieldset style={{ border: "1px solid var(--border)", borderRadius: 8 }}>
            <legend>Format</legend>
            <label className="switch"><input type="radio" name="fmt" checked={kind === "xlsx"} onChange={() => setKind("xlsx")} /> Excel (.xlsx), sheets: Comparison, Evaluation and Marks</label>
            <label className="switch"><input type="radio" name="fmt" checked={kind === "csv"} onChange={() => setKind("csv")} /> CSV (.csv), comparison then marks in one file</label>
          </fieldset>
          <div>
            <b>Included</b>
            <ul style={{ margin: "4px 0 0", paddingLeft: 20 }}>
              <li>Comparison: IN, OUT, total and each marking (manual, Sakshi, difference, %)</li>
              <li>Marks: {count === null ? "…" : count} rows (time, marking, direction, created at)</li>
            </ul>
          </div>
        </>
      )}
      {what === "markings" && (
        <p className="muted" style={{ margin: 0 }}>{count === null ? "…" : count} marks with their markings, positions on the picture, and this video's lines and focus area.</p>
      )}
      {(what === "video" || what === "bundle") && (
        <fieldset style={{ border: "1px solid var(--border)", borderRadius: 8 }}>
          <legend>Which file</legend>
          <label className="switch"><input type="radio" name="file" checked={file === "original"} onChange={() => setFile("original")} /> Original, full quality{video?.file_size ? ` (${fmtBytes(video.file_size)})` : ""}</label>
          <label className="switch"><input type="radio" name="file" checked={file === "playback"} disabled={!hasPlayback} onChange={() => setFile("playback")} /> Playable copy (.mp4, may be smaller){video?.playback_size ? ` (${fmtBytes(video.playback_size)})` : ""}</label>
        </fieldset>
      )}
      {what === "bundle" && <p className="muted" style={{ margin: 0 }}>The zip holds the video and its markings file. To bring the markings back, unzip it and use Import markings with the .json inside.</p>}
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={busy || ((what === "video" || what === "bundle") && removed)} onClick={go}>{busy ? <><Spinner label="Exporting" /> Preparing…</> : "Download"}</Button>
      </div>
    </Modal>
  );
}
