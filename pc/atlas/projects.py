"""Projets d'Atlas (comme sur Claude) et espaces Atlas Code.

Un projet a un nom, des instructions pour Atlas et des fichiers qu'il connaît ;
toutes ses conversations en profitent. Un projet « code » (Atlas Code) a en plus
un dossier de travail sur le PC où Atlas écrit, modifie et lance des programmes.
"""

import json
import re
import shutil
import time
import uuid
from pathlib import Path

from . import attachments
from .config import DATA_DIR

PROJECTS_DIR = DATA_DIR / "projets"
PROJECTS_DIR.mkdir(exist_ok=True)
CODE_ROOT = Path.home() / "AtlasCode"          # dossiers de travail d'Atlas Code
MAX_CONTEXT = 60_000                            # caractères de fichiers donnés à Atlas


def _dir(pid: str) -> Path:
    return PROJECTS_DIR / Path(pid).name


def _meta_path(pid: str) -> Path:
    return _dir(pid) / "projet.json"


def _slug(name: str) -> str:
    s = re.sub(r"[^\w\- ]", "", name, flags=re.UNICODE).strip().replace(" ", "-")
    return s[:40] or "projet"


def get(pid: str) -> dict | None:
    p = _meta_path(pid)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _save(proj: dict):
    proj["updated"] = time.time()
    _dir(proj["id"]).mkdir(parents=True, exist_ok=True)
    _meta_path(proj["id"]).write_text(json.dumps(proj, ensure_ascii=False, indent=1), encoding="utf-8")


def list_all(owner: str, kind: str | None = None) -> list[dict]:
    out = []
    for d in PROJECTS_DIR.iterdir():
        proj = get(d.name) if d.is_dir() else None
        if proj and proj.get("owner") == owner and (kind is None or proj.get("kind", "chat") == kind):
            out.append(proj)
    return sorted(out, key=lambda p: p.get("updated", 0), reverse=True)


def create(owner: str, name: str, instructions: str = "", kind: str = "chat") -> dict:
    name = name.strip()[:80] or ("Nouveau code" if kind == "code" else "Nouveau projet")
    proj = {"id": time.strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:8], "name": name,
            "instructions": instructions.strip()[:8000], "kind": "code" if kind == "code" else "chat",
            "owner": owner, "created": time.time()}
    if proj["kind"] == "code":
        folder = CODE_ROOT / _slug(name)
        n = 2
        while folder.exists():
            folder = CODE_ROOT / f"{_slug(name)}-{n}"; n += 1
        folder.mkdir(parents=True)
        proj["folder"] = str(folder)
    _save(proj)
    return proj


def update(pid: str, name: str | None = None, instructions: str | None = None) -> dict | None:
    proj = get(pid)
    if not proj:
        return None
    if name is not None and name.strip():
        proj["name"] = name.strip()[:80]
    if instructions is not None:
        proj["instructions"] = instructions.strip()[:8000]
    _save(proj)
    return proj


def delete(pid: str):
    """Supprime le projet et ses fichiers (le dossier d'Atlas Code, lui, est gardé)."""
    shutil.rmtree(_dir(pid), ignore_errors=True)


# --- Fichiers du projet ------------------------------------------------------
def files_dir(pid: str) -> Path:
    d = _dir(pid) / "fichiers"
    d.mkdir(parents=True, exist_ok=True)
    return d


def files(pid: str) -> list[dict]:
    return [{"name": f.name, "size": f.stat().st_size, "kind": attachments.kind_of(f)}
            for f in sorted(files_dir(pid).iterdir()) if f.is_file()]


def add_file(pid: str, filename: str, data: bytes) -> dict:
    name = Path(filename or "fichier").name.replace("..", "_")[:120] or "fichier"
    dest = files_dir(pid) / name
    dest.write_bytes(data)
    proj = get(pid)
    if proj:
        _save(proj)
    return {"name": dest.name, "size": len(data), "kind": attachments.kind_of(dest)}


def remove_file(pid: str, name: str):
    p = files_dir(pid) / Path(name).name
    if p.exists():
        p.unlink()


def context(pid: str) -> str:
    """Ce qu'Atlas doit savoir du projet : instructions + contenu des fichiers."""
    proj = get(pid)
    if not proj:
        return ""
    out = f"\n\n# Projet « {proj['name']} »\n"
    out += ("Tu travailles dans ce projet. Instructions de ton créateur pour ce projet :\n"
            + proj["instructions"] + "\n") if proj.get("instructions") else ""
    budget = MAX_CONTEXT
    docs = []
    for f in files(pid):
        path = files_dir(pid) / f["name"]
        if f["kind"] == "image":
            docs.append(f"- {f['name']} (image)")
            continue
        try:
            text = attachments.extract_text(path, limit=min(budget, 30_000))
        except Exception:
            text = ""
        if text and budget > 0:
            text = text[:budget]
            budget -= len(text)
            docs.append(f"<fichier nom=\"{f['name']}\">\n{text}\n</fichier>")
        else:
            docs.append(f"- {f['name']}")
    if docs:
        out += "Fichiers du projet (connaissances à utiliser) :\n" + "\n".join(docs) + "\n"
    if proj.get("kind") == "code":
        out += CODE_GUIDE.format(folder=proj["folder"])
    return out


CODE_GUIDE = """
# Mode Atlas Code
Tu es un développeur expert. Tu travailles dans le dossier {folder} sur le PC de ton créateur.
Tu as des outils pour coder pour de vrai : code_list (voir les fichiers), code_read (lire),
code_write (créer ou remplacer un fichier entier), code_edit (remplacer un passage précis),
code_run (lancer une commande dans le dossier : python, pip, node, npm, git…).
Méthode :
- Regarde d'abord ce qui existe (code_list) avant de modifier.
- Écris du code complet, propre et commenté en français, qui marche du premier coup si possible.
- Lance le programme ou les tests avec code_run pour vérifier ; s'il y a une erreur, corrige et relance.
- Pour un programme qui ouvre une fenêtre (jeu, interface), lance-le avec background=true.
- Ton créateur débute : à la fin, explique simplement ce que tu as fait et comment lancer le programme.
"""
