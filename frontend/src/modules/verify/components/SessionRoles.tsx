import type { SessionRole } from "../api";

export const ROLE_LABEL: Record<SessionRole, string> = { in: "IN door", out: "OUT door", both: "IN and OUT" };

/** Which door each camera watches. Only people care: an IN door camera identifies the people behind IN marks, an OUT door camera
 *  those behind OUT marks, "IN and OUT" works like a single camera. Marking itself is not changed. */
export default function SessionRoles({ cameras, roleOf, onChange }: { cameras: { id: number; label: string }[]; roleOf: (id: number) => SessionRole; onChange: (id: number, r: SessionRole) => void }) {
  return (
    <div className="roles" role="group" aria-label="What each camera watches">
      {cameras.map((c) => (
        <label key={c.id} className={`role role-${roleOf(c.id)}`} title="Which door this camera watches: used when finding the people behind the marks">
          <span className="role-name">{c.label}</span>
          <select value={roleOf(c.id)} onChange={(e) => onChange(c.id, e.target.value as SessionRole)} aria-label={`${c.label}: what it watches`}>
            {(Object.keys(ROLE_LABEL) as SessionRole[]).map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
          </select>
        </label>
      ))}
    </div>
  );
}
