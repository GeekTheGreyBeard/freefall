"""protocol/ui-control.v1.json: a valid JSON Schema, and the messages the
Linux daemon actually writes (see .sprint-evidence/ui-smoke.py) validate."""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT / "protocol" / "ui-control.v1.json").read_text(encoding="utf-8"))


def test_schema_is_valid_json_schema():
    Draft202012Validator.check_schema(SPEC)


def test_control_messages_validate():
    v = Draft202012Validator(SPEC)
    good = [
        {"id": "1", "method": "hello", "params": {"client": "freefall-tray", "version": "0.1"}},
        {"id": "2", "method": "subscribe", "params": {"events": ["state", "say"]}},
        {"id": "3", "method": "status", "params": {}},
        {"id": "4", "method": "session.start", "params": {"mode": "dry-run", "text": "hi"}},
        {"id": "5", "method": "confirm.reply", "params": {"confirm_id": "c1", "approved": True}},
        {"id": "6", "ok": True, "result": {}},
        {"id": "7", "ok": False, "error": {"code": "not_ready", "message": "No session is running."}},
        {"event": "pointer.cue", "data": {"display": 1, "x": 640, "y": 400, "kind": "click", "label": "Search"}},
        {"event": "state", "data": {"state": "idle"}},
        {"event": "confirm.request", "data": {"confirm_id": "c1", "text": "Open it?", "risk": 0.2}},
    ]
    for m in good:
        v.validate(m)
    bad = [
        {"id": "1", "method": "nope", "params": {}},
        {"id": "1", "ok": True},  # ok:true needs a result
        {"id": "1", "ok": False},  # ok:false needs an error
        {"event": "state", "data": {"state": "sleeping"}},
    ]
    for m in bad:
        assert list(v.iter_errors(m)), m
