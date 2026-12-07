"""Fiche « À propos de moi » : ce que chaque utilisateur veut qu'Atlas sache de lui.
Un texte libre par utilisateur ("admin" ou "invite-xxxx"), lu en priorité par Atlas."""
import json
import threading
import time

from .config import DATA_DIR

PROFILE_FILE = DATA_DIR / "profils.json"
MAX_LEN = 8000
_lock = threading.Lock()


def _load() -> dict:
    try:
        return json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def get(user: str) -> dict:
    p = _load().get(user) or {}
    return {"text": p.get("text", ""), "updated": p.get("updated", 0)}


def text(user: str) -> str:
    return get(user)["text"].strip()


def set(user: str, text: str, updated: float | None = None) -> dict:
    with _lock:
        data = _load()
        data[user] = {"text": (text or "").strip()[:MAX_LEN], "updated": updated or time.time()}
        PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True)
        PROFILE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        return data[user]


def prompt_block(user: str, who: str = "ton interlocuteur") -> str:
    """Bloc à mettre en tête du prompt système (prioritaire sur le reste)."""
    t = text(user)
    if not t:
        return ""
    return (f"\n\nFICHE PROFIL — écrite par {who} lui-même, à garder en tête en priorité "
            f"(elle prime sur la mémoire si elles se contredisent). Tu la connais déjà : ne demande jamais "
            f"qu'on te la redonne, et si on te demande qui il est ou ce que tu sais de lui, réponds avec :\n"
            f"\"\"\"\n{t}\n\"\"\"\n")
