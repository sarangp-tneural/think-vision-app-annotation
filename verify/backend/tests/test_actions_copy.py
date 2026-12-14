"""The player-action list exists twice: verify/shared/actions.json (the server validates against it) and a copy inside the
frontend (the React build cannot import outside src/). They must stay identical."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_frontend_copy_of_actions_matches_the_shared_file():
    shared = ROOT / "verify" / "shared" / "actions.json"
    copy = ROOT / "frontend" / "src" / "modules" / "verify" / "keys" / "actions.json"
    assert json.loads(shared.read_text()) == json.loads(copy.read_text()), "copy verify/shared/actions.json over the frontend copy"
