"""Visits: how long each person stayed, from the matched IN and OUT pictures, in REAL time (not video time).

A visit is an OUT picture whose IN picture a person confirmed (match_source "reviewer"). Its stay is the real time between the two
pictures. A visit shorter than the project's bounce time is a bounce. Pictures without a real time, or pairs that run backwards, are
listed as problems instead of being guessed. Pure functions over objects with the PersonCrop fields; no database here."""
from statistics import median


def _visit(i, o, bounce_s: int) -> dict:
    stay = (o.clock_at - i.clock_at).total_seconds()
    return {"in_id": i.id, "out_id": o.id, "in_at": i.clock_at, "out_at": o.clock_at, "stay_s": stay, "bounced": stay < bounce_s,
            "in_video_id": i.video_id, "out_video_id": o.video_id, "in_video_name": i.video_name, "out_video_name": o.video_name}


def build_visits(crops: list, bounce_s: int) -> dict:
    """-> {visits, problems, stats}. `stats` has matched, average_s, median_s, shortest_s, longest_s, bounced, bounce_rate (0..1, None
    with no visits), still_inside (INs with no OUT matched to them), out_no_in (OUTs checked and found to have no IN), out_unchecked."""
    by_id = {c.id: c for c in crops}
    ins = [c for c in crops if c.direction == "in"]
    outs = [c for c in crops if c.direction == "out"]
    visits, problems, claimed = [], [], set()
    for o in outs:
        if o.match_source != "reviewer" or o.matched_crop_id is None:
            continue
        i = by_id.get(o.matched_crop_id)
        if i is None:
            continue
        claimed.add(i.id)
        if i.clock_at is None or o.clock_at is None:
            problems.append({"in_id": i.id, "out_id": o.id, "why": "no_clock"})
        elif o.clock_at <= i.clock_at:
            problems.append({"in_id": i.id, "out_id": o.id, "why": "out_before_in"})
        else:
            visits.append(_visit(i, o, bounce_s))
    visits.sort(key=lambda v: v["in_at"])
    stays = [v["stay_s"] for v in visits]
    bounced = sum(1 for v in visits if v["bounced"])
    stats = {
        "matched": len(visits),
        "average_s": round(sum(stays) / len(stays), 1) if stays else None,
        "median_s": round(median(stays), 1) if stays else None,
        "shortest_s": min(stays) if stays else None,
        "longest_s": max(stays) if stays else None,
        "bounced": bounced,
        "bounce_rate": round(bounced / len(visits), 4) if visits else None,
        "still_inside": sum(1 for i in ins if i.id not in claimed),
        "out_no_in": sum(1 for o in outs if o.match_source == "none"),
        "out_unchecked": sum(1 for o in outs if o.match_source is None),
    }
    return {"visits": visits, "problems": problems, "stats": stats, "bounce_s": bounce_s}
