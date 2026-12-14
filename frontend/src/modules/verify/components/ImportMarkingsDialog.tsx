import { useRef, useState } from "react";
import { api } from "../api";
import { parseMarkingsFile, type ParsedMarkings } from "../lib/markingsFile";
import { Modal } from "./ui/Modal";
import { Button, Spinner } from "./ui/bits";
import { useToast } from "./ui/Toast";

export default function ImportMarkingsDialog({ videoId, videoName, onClose, onImported }: {
  videoId: number; videoName: string; onClose: () => void; onImported?: () => void;
}) {
  const [parsed, setParsed] = useState<ParsedMarkings | null>(null);
  const [fileName, setFileName] = useState("");
  const [mode, setMode] = useState<"append" | "replace">("append");
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const toast = useToast();

  async function pick(f: File | undefined) {
    if (!f) return;
    setFileName(f.name);
    setParsed(f.size > 20_000_000 ? { ok: false, error: "That file is too big to be a markings file." } : parseMarkingsFile(await f.text()));
  }
  async function go() {
    if (!parsed?.ok) return;
    setBusy(true);
    try {
      const r = await api.importMarkings(videoId, mode, parsed.data);
      const extra = [r.people ? `${r.people} picture${r.people === 1 ? "" : "s"} of people` : "", r.skipped ? `${r.skipped} skipped (past the end of the video)` : "", r.created_types.length ? `new markings: ${r.created_types.join(", ")}` : ""].filter(Boolean);
      toast.success(`Imported ${r.imported} mark${r.imported === 1 ? "" : "s"}${extra.length ? " · " + extra.join(" · ") : ""}`);
      onImported?.();
      onClose();
    } catch (e) { toast.error(e); } finally { setBusy(false); }
  }
  return (
    <Modal title="Import markings" onClose={onClose}>
      <p className="muted" style={{ margin: 0 }}>Into: {videoName}</p>
      <div className="row">
        <input ref={input} type="file" accept="application/json,.json" onChange={(e) => pick(e.target.files?.[0])} aria-label="Markings file" />
      </div>
      {parsed && !parsed.ok && <p role="alert" style={{ color: "var(--danger, #c0392b)", margin: 0 }}>{fileName}: {parsed.error}</p>}
      {parsed?.ok && (
        <>
          <p style={{ margin: 0 }}><b>{parsed.marks}</b> mark{parsed.marks === 1 ? "" : "s"} · {parsed.labels.length} marking{parsed.labels.length === 1 ? "" : "s"}: {parsed.labels.join(", ") || "none"}{parsed.people > 0 && <> · {parsed.people} with a picture of the person</>}</p>
          <fieldset style={{ border: "1px solid var(--border)", borderRadius: 8 }}>
            <legend>If this video already has marks</legend>
            <label className="switch"><input type="radio" name="imode" checked={mode === "append"} onChange={() => setMode("append")} /> Add these to the existing marks</label>
            <label className="switch"><input type="radio" name="imode" checked={mode === "replace"} onChange={() => setMode("replace")} /> Replace the existing marks (also takes the file's lines and focus area)</label>
          </fieldset>
          <p className="muted" style={{ margin: 0 }}>Markings are matched to this project's by name; any that don't exist yet are created. Marks past the end of the video are skipped.</p>
        </>
      )}
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={busy || !parsed?.ok} onClick={go}>{busy ? <><Spinner label="Importing" /> Importing…</> : mode === "replace" ? "Replace marks" : "Import"}</Button>
      </div>
    </Modal>
  );
}
