"""Exercise the same command that a workspace owner runs from the terminal."""

import sys

from backend import role
from backend.tests.test_api import engine as engine  # noqa: PLC0414
from backend.tests.test_api import member


def test_role_change_ends_only_affected_sessions(engine, monkeypatch):
    target, other = member(), member()
    name = target.get("/api/me").json()["username"]
    monkeypatch.setattr(role, "engine", engine)
    monkeypatch.setattr(sys, "argv", ["backend.role", "--", name, "Viewer"])
    role.main()
    assert target.get("/api/me").status_code == 401
    assert other.get("/api/me").is_success
