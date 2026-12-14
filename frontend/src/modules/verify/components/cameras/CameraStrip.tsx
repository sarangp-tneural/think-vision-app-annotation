import { useState } from "react";
import type { Camera, CameraGroup } from "../../api";
import { Button } from "../ui/bits";
import { lengthOptions } from "../../lib/cameras";
import GroupCard from "./GroupCard";
import CameraCard from "./CameraCard";

interface Props {
  cameras: Camera[];
  groups: CameraGroup[];
  onSaveGroup: (name: string, area: string, sameEvent: boolean, cameras: Camera[]) => Promise<boolean>;
  onEditGroup: (g: CameraGroup) => void;
  onDeleteGroup: (g: CameraGroup) => void;
  now: number;
  startingId: number | null;
  onAdd: () => void;
  onStart: (c: Camera, minutes: number) => void;
  onStartTogether: (cameras: Camera[], minutes: number, group?: CameraGroup) => void | Promise<void>;
  onStopGroup: (groupId: number) => void;
  onStop: (c: Camera) => void;
  onPreview: (c: Camera) => void;
  onEdit: (c: Camera) => void;
  onDelete: (c: Camera) => void;
}

export default function CameraStrip({ cameras, groups, onSaveGroup, onEditGroup, onDeleteGroup, now, startingId, onAdd, onStart, onStartTogether, onStopGroup, onStop, onPreview, onEdit, onDelete }: Props) {
  const [picked, setPicked] = useState<number[]>([]);
  const [minutes, setMinutes] = useState<number | null>(null);
  const [startingGroup, setStartingGroup] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [groupName, setGroupName] = useState("");
  const [groupArea, setGroupArea] = useState("");
  const [groupSame, setGroupSame] = useState(false);
  const chosen = cameras.filter((c) => picked.includes(c.id) && !c.recording_status);
  const defaultMin = chosen.length ? Math.min(...chosen.map((c) => c.default_minutes)) : 30;
  if (cameras.length === 0) {
    return (
      <div className="camempty">
        <span>Save a camera for one-click recording.</span>
        <Button size="sm" onClick={onAdd}>+ Add camera</Button>
      </div>
    );
  }
  return (
    <section aria-labelledby="cams-h" className="stack" style={{ gap: "var(--s-2)" }}>
      <div className="row">
        <h2 id="cams-h" style={{ fontSize: "var(--fs-md)" }}>Cameras</h2>
        <span className="spacer" />
        <Button size="sm" onClick={onAdd}>+ Add camera</Button>
      </div>
      {chosen.length >= 2 && (
        <div className="row" role="group" aria-label="Record the selected cameras together">
          <span>{chosen.length} cameras selected</span>
          <label className="sr-only" htmlFor="together-min">Length</label>
          <select id="together-min" value={minutes ?? defaultMin} onChange={(e) => setMinutes(Number(e.target.value))}>
            {lengthOptions(defaultMin).map((m) => <option key={m} value={m}>{m} min</option>)}
          </select>
          <Button variant="primary" onClick={() => { onStartTogether(chosen, minutes ?? defaultMin); setPicked([]); setMinutes(null); }}>
            <span className="rec-dot sm" aria-hidden /> Record {chosen.length} together
          </Button>
          {saving ? (
            <form className="row" onSubmit={async (e) => { e.preventDefault(); if (await onSaveGroup(groupName, groupArea, groupSame, chosen)) { setSaving(false); setGroupName(""); setGroupArea(""); setGroupSame(false); setPicked([]); } }}>
              <label className="sr-only" htmlFor="group-name">Group name</label>
              <input id="group-name" autoFocus value={groupName} maxLength={100} placeholder="Group name" onChange={(e) => setGroupName(e.target.value)} />
              <label className="sr-only" htmlFor="group-area">Area</label>
              <input id="group-area" value={groupArea} maxLength={100} placeholder="Area, e.g. Entrance (optional)" onChange={(e) => setGroupArea(e.target.value)} />
              <label className="row small" style={{ gap: "var(--s-1)" }} title="The cameras watch the same moment from different angles: they can be counted together">
                <input type="checkbox" checked={groupSame} onChange={(e) => setGroupSame(e.target.checked)} /> Same event
              </label>
              <Button size="sm" variant="primary" type="submit" disabled={!groupName.trim()}>Save</Button>
              <Button size="sm" type="button" onClick={() => setSaving(false)}>Cancel</Button>
            </form>
          ) : <Button size="sm" onClick={() => setSaving(true)}>Save as group…</Button>}
          <Button size="sm" onClick={() => setPicked([])}>Clear</Button>
        </div>
      )}
      <div className="camgrid">
        {groups.map((g) => (
          <GroupCard key={`g${g.id}`} group={g} cameras={cameras.filter((c) => g.camera_ids.includes(c.id))} now={now}
            starting={startingGroup === g.id}
            onStart={(m) => { setStartingGroup(g.id); Promise.resolve(onStartTogether(cameras.filter((c) => g.camera_ids.includes(c.id)), m, g)).finally(() => setStartingGroup(null)); }}
            onStopGroup={onStopGroup} onEdit={() => onEditGroup(g)} onDelete={() => onDeleteGroup(g)} />
        ))}
        {cameras.map((c) => (
          <CameraCard key={c.id} camera={c} now={now} starting={startingId === c.id}
            selected={picked.includes(c.id)} onSelect={(on) => setPicked((p) => on ? [...p, c.id] : p.filter((x) => x !== c.id))}
            onStart={(m) => onStart(c, m)} onStop={() => onStop(c)} onPreview={() => onPreview(c)} onEdit={() => onEdit(c)} onDelete={() => onDelete(c)} />
        ))}
      </div>
    </section>
  );
}
