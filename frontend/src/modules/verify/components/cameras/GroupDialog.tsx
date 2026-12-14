import { useState } from "react";
import { api, type Camera, type CameraGroup } from "../../api";
import { Button, Field } from "../ui/bits";
import { Modal } from "../ui/Modal";
import { useToast } from "../ui/Toast";

/** Edit a saved group: rename it and tick which cameras belong to it (add an extra one, or remove one). */
export default function GroupDialog({ group, cameras, onSaved, onClose }: { group: CameraGroup; cameras: Camera[]; onSaved: () => void; onClose: () => void }) {
  const [name, setName] = useState(group.name);
  const [area, setArea] = useState(group.area ?? "");
  const [same, setSame] = useState(group.same_event);
  const [ids, setIds] = useState<number[]>(group.camera_ids);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const toggle = (id: number, on: boolean) => setIds((p) => (on ? [...p, id] : p.filter((x) => x !== id)));
  const problem = !name.trim() ? "Give the group a name" : ids.length < 2 ? "Pick at least two cameras" : ids.length > 8 ? "At most 8 cameras" : "";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (problem) return setErr(problem);
    setBusy(true); setErr("");
    try {
      await api.updateCameraGroup(group.id, { name: name.trim(), area: area.trim(), same_event: same, camera_ids: ids });
      toast.success("Group updated");
      onSaved(); onClose();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }

  return (
    <Modal title="Edit group" onClose={onClose}>
      <form className="stack" onSubmit={submit} noValidate>
        <Field label="Name" htmlFor="grp-name" error={null}>
          <input id="grp-name" type="text" maxLength={100} autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
        </Field>
        <Field label="Area (optional)" htmlFor="grp-area" error={null} hint="Where these cameras look, for example Entrance, when they are different angles of one position.">
          <input id="grp-area" type="text" maxLength={100} autoComplete="off" value={area} placeholder="Entrance" onChange={(e) => setArea(e.target.value)} />
        </Field>
        <label className="row" style={{ gap: "var(--s-2)" }}>
          <input type="checkbox" checked={same} onChange={(e) => setSame(e.target.checked)} />
          <span><strong>Same event</strong> <span className="small muted">The cameras watch the same moment from different angles, so they can be counted together and one key press marks all of them.</span></span>
        </label>
        <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
          <legend className="label">Cameras in this group</legend>
          {cameras.map((c) => (
            <label key={c.id} className="row" style={{ gap: "var(--s-2)" }}>
              <input type="checkbox" checked={ids.includes(c.id)} onChange={(e) => toggle(c.id, e.target.checked)} /> {c.name}
            </label>
          ))}
        </fieldset>
        {err && <p role="alert" className="error">{err}</p>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy || !!problem}>{busy ? "Saving…" : "Save"}</Button>
        </div>
      </form>
    </Modal>
  );
}
