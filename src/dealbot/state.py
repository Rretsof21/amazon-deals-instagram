"""JSON state kept in the repo (committed by the workflows)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from .config import ROOT

STATE_PATH = ROOT / "data" / "state.json"
EMPTY = {"history": {}, "pending": None, "queue": [], "posted": [], "slots_done": {}, "drip": []}


def load_state(path: Path = STATE_PATH) -> dict:
    if not path.exists():
        return json.loads(json.dumps(EMPTY))
    state = json.loads(path.read_text())
    for key, value in EMPTY.items():
        state.setdefault(key, json.loads(json.dumps(value)))
    return state


def save_state(state: dict, path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def prune(state: dict, now: datetime, keep_days: int = 30) -> None:
    """Drop old history, posted records and slot markers so the file stays small."""
    cutoff = now - timedelta(days=keep_days)
    state["history"] = {a: t for a, t in state["history"].items()
                        if datetime.fromisoformat(t) >= cutoff}
    state["posted"] = [p for p in state["posted"]
                       if datetime.fromisoformat(p["posted_at"]) >= cutoff]
    cutoff_day = cutoff.date().isoformat()
    state["slots_done"] = {d: s for d, s in state["slots_done"].items() if d >= cutoff_day}
