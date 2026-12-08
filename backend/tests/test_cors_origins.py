"""CORS origins: never '*' by default, and '*' is refused in production."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
import _inprocess  # noqa: E402

server = _inprocess.server


def test_unset_defaults_to_local_dev_only():
    assert server.parse_cors_origins(None) == server.DEV_CORS_ORIGINS
    assert "*" not in server.parse_cors_origins("")


def test_list_is_trimmed_and_normalised():
    assert server.parse_cors_origins(" https://a.example/ , https://b.example ,") == ["https://a.example", "https://b.example"]


def test_wildcard_refused_in_production_but_warned_elsewhere():
    with pytest.raises(RuntimeError):
        server.parse_cors_origins("*", "production")
    assert server.parse_cors_origins("*", "") == ["*"]
