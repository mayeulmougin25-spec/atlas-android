"""Mises à jour automatiques d'Atlas sur le PC.

Le PC et l'appli du téléphone sont publiés ensemble sur GitHub (même version).
Atlas regarde régulièrement s'il y a du nouveau ; si oui, il télécharge la
nouvelle version, remplace ses fichiers (sans toucher à data/, .env ni .venv)
et redémarre tout seul. Pour désactiver : ATLAS_AUTO_UPDATE=0 dans .env.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from .config import DATA_DIR, ROOT

REPO = os.getenv("ATLAS_UPDATE_REPO", "mayeulmougin25-spec/atlas-android")
AUTO = os.getenv("ATLAS_AUTO_UPDATE", "1") != "0"
ASSET = "Atlas_PC.zip"
KEEP = {"data", ".env", ".venv", "python", "__pycache__"}       # jamais remplacés
CHECK_EVERY = 3600                                   # toutes les heures

_lock = threading.Lock()
status = {"state": "idle", "message": "", "latest": None}


def current() -> str:
    try:
        return (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "dev"


def _num(tag: str | None) -> tuple:
    digits = "".join(c if c.isdigit() else " " for c in (tag or "")).split()
    return tuple(int(d) for d in digits) or (0,)


def latest() -> dict | None:
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "Atlas-PC"})
    with urllib.request.urlopen(req, timeout=15) as r:
        rel = json.loads(r.read())
    url = next((a["browser_download_url"] for a in rel.get("assets", []) if a.get("name") == ASSET), None)
    return {"tag": rel.get("tag_name"), "url": url} if url else None


def update_available() -> dict | None:
    cur = current()
    if cur == "dev":           # copie de développement : pas de mise à jour automatique
        return None
    rel = latest()
    status["latest"] = rel and rel["tag"]
    if rel and _num(rel["tag"]) > _num(cur):
        return rel
    return None


def _install(rel: dict):
    work = DATA_DIR / "mise_a_jour"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    zpath = work / ASSET
    req = urllib.request.Request(rel["url"], headers={"User-Agent": "Atlas-PC"})
    with urllib.request.urlopen(req, timeout=120) as r, open(zpath, "wb") as f:
        shutil.copyfileobj(r, f)
    with zipfile.ZipFile(zpath) as z:
        for name in z.namelist():                     # sécurité : pas de chemins bizarres
            if name.startswith("/") or ".." in Path(name).parts:
                raise ValueError("archive invalide")
        z.extractall(work / "new")
    src = work / "new" / "atlas"
    if not (src / "main.py").exists():
        raise ValueError("archive incomplète")
    old_req = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""
    for item in src.iterdir():
        if item.name in KEEP:
            continue
        dest = ROOT / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dest)
    new_req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    if new_req != old_req:                            # nouveaux modules à installer
        py = Path(sys.executable)
        py = py.with_name("python.exe") if py.with_name("python.exe").exists() else py
        subprocess.run([str(py), "-m", "pip", "install", "-q", "-r", "requirements.txt"], cwd=str(ROOT),
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=900)
    shutil.rmtree(work, ignore_errors=True)


def restart():
    """Relance Atlas (le nouveau attend que l'ancien ait libéré la place)."""
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    args = [str(pyw if pyw.exists() else exe), "main.py", "--app", "--sans-fenetre", "--apres-maj"]
    flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    # Le veilleur est relancé aussi, pour qu'il profite de la nouvelle version
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{os.getenv('ATLAS_VEILLEUR_PORT', '8766')}/quitter",
                                     data=b"{}", method="POST")
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:
        pass
    subprocess.Popen(args, cwd=str(ROOT), creationflags=flags, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    threading.Timer(1.0, os._exit, args=(0,)).start()


def check_and_update(busy=lambda: False) -> str:
    """Vérifie et installe. Renvoie un message pour l'utilisateur."""
    if not _lock.acquire(blocking=False):
        return "Une mise à jour est déjà en cours."
    try:
        status.update(state="checking", message="Recherche d'une mise à jour…")
        rel = update_available()
        if not rel:
            status.update(state="idle", message=f"Atlas est à jour ({current()}).")
            return status["message"]
        for _ in range(120):                          # on attend qu'Atlas ait fini de répondre
            if not busy():
                break
            time.sleep(5)
        status.update(state="installing", message=f"Installation de {rel['tag']}…")
        print(time.strftime("%d/%m %H:%M"), "Mise à jour :", current(), "->", rel["tag"])
        _install(rel)
        status.update(state="restarting", message=f"Atlas passe en {rel['tag']} et redémarre…")
        restart()
        return status["message"]
    except Exception as e:
        status.update(state="error", message=f"Mise à jour impossible : {e}")
        print("Mise à jour impossible :", e)
        return status["message"]
    finally:
        _lock.release()


def start_background(busy=lambda: False):
    if not AUTO or current() == "dev":
        return

    def loop():
        time.sleep(60)
        while True:
            check_and_update(busy)
            time.sleep(CHECK_EVERY)

    threading.Thread(target=loop, daemon=True, name="atlas-maj").start()
