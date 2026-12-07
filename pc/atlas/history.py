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


# Conversations supprimées : on s'en souvient pour que le téléphone les supprime aussi
DELETED_FILE = HISTORY_DIR / "_supprimees.json"


def deleted() -> dict[str, float]:
    try:
        return json.loads(DELETED_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def delete(conv_id: str):
    _path(conv_id).unlink(missing_ok=True)
    tomb = deleted()
    tomb[Path(conv_id).name] = time.time()
    # on ne garde que les 90 derniers jours
    tomb = {k: v for k, v in tomb.items() if v > time.time() - 90 * 86400}
    DELETED_FILE.write_text(json.dumps(tomb), encoding="utf-8")


def store(conv: dict):
    """Enregistre une conversation reçue d'un autre appareil, sans changer sa date."""
    tomb = deleted()
    if tomb.get(conv["id"], 0) >= conv.get("updated", 0):
        return False                      # supprimée ailleurs après cette version
    if conv["id"] in tomb:
        del tomb[conv["id"]]
        DELETED_FILE.write_text(json.dumps(tomb), encoding="utf-8")
    _path(conv["id"]).write_text(json.dumps(conv, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


def list_all(owner: str = "admin") -> list[dict]:
    items = []
    for p in HISTORY_DIR.glob("*.json"):
        if p.name.startswith("_"):
            continue
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if c.get("owner", "admin") != owner:  # chacun ne voit que ses conversations
            continue
        item = {"id": c["id"], "title": c.get("title") or "Conversation", "updated": c.get("updated", 0)}
        if c.get("project"):
            item["project"] = c["project"]
        items.append(item)
    return sorted(items, key=lambda c: c["updated"], reverse=True)


def make_title(text: str) -> str:
    t = " ".join(text.split())
    return (t[:57] + "…") if len(t) > 60 else (t or "Nouvelle conversation")
