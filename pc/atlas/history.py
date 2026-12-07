"""Historique des conversations, enregistrées dans data/conversations/."""

import json
import time
import uuid
from pathlib import Path

from .config import HISTORY_DIR


def new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]


def _path(conv_id: str) -> Path:
    return HISTORY_DIR / f"{Path(conv_id).name}.json"


def save(conv: dict):
    conv["updated"] = time.time()
    _path(conv["id"]).write_text(json.dumps(conv, ensure_ascii=False, indent=1), encoding="utf-8")


def load(conv_id: str) -> dict | None:
    p = _path(conv_id)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def delete(conv_id: str):
    _path(conv_id).unlink(missing_ok=True)


def list_all(owner: str = "admin") -> list[dict]:
    items = []
    for p in HISTORY_DIR.glob("*.json"):
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if c.get("owner", "admin") != owner:  # chacun ne voit que ses conversations
            continue
        items.append({"id": c["id"], "title": c.get("title") or "Conversation",
                      "updated": c.get("updated", 0)})
    return sorted(items, key=lambda c: c["updated"], reverse=True)


def make_title(text: str) -> str:
    t = " ".join(text.split())
    return (t[:57] + "…") if len(t) > 60 else (t or "Nouvelle conversation")
