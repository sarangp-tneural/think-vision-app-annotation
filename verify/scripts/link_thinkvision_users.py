"""One-off: link Sakshi Verify accounts from before the ThinkVision merge to ThinkVision users, by email.

Dry run by default. Reads ThinkVision's MongoDB (users collection) and sets users.external_id on each Verify account
whose email matches a ThinkVision user, so that person keeps all their projects when they sign in through ThinkVision.
Accounts with no ThinkVision match are only reported (never deleted).

  uv run python scripts/link_thinkvision_users.py                      # dry run
  uv run python scripts/link_thinkvision_users.py --apply
Env: MONGO_URL (default mongodb://localhost:27017), DB_NAME (default thinkvision) - the same values as ThinkVision's backend/.env.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from pymongo import MongoClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.models import User  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the links (default: only report)")
    args = ap.parse_args()

    mongo = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"), serverSelectionTimeoutMS=5000)
    tv = {u["email"].lower(): u["id"] for u in mongo[os.environ.get("DB_NAME", "thinkvision")].users.find({}, {"email": 1, "id": 1})}

    linked = unmatched = already = 0
    with SessionLocal() as db:
        for u in db.scalars(select(User).order_by(User.id)):
            if u.external_id:
                already += 1
                continue
            ext = tv.get(u.email.lower())
            if not ext:
                unmatched += 1
                print(f"NO MATCH   {u.email}  (stays as is; the person must register in ThinkVision with this email)")
                continue
            if db.scalar(select(User).where(User.external_id == ext)):
                print(f"CONFLICT   {u.email}  ThinkVision user {ext} is already linked to another Verify account; skipped")
                continue
            print(f"{'LINK' if args.apply else 'would link'}  {u.email} -> {ext}")
            if args.apply:
                u.external_id = ext
            linked += 1
        if args.apply:
            db.commit()
    print(f"\n{'linked' if args.apply else 'would link'}: {linked}, already linked: {already}, no match: {unmatched}")
    if not args.apply and linked:
        print("Dry run only. Re-run with --apply to write.")


if __name__ == "__main__":
    main()
