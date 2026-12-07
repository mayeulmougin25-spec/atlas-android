"""Fichiers et images envoyés à Atlas : enregistrement, lecture, préparation pour l'IA."""

import base64
import csv
import io
import json
import mimetypes
import uuid
from pathlib import Path

from .config import UPLOAD_DIR

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
MAX_IMAGE_SIDE = 1568  # au-delà, Claude réduit l'image de toute façon


def kind_of(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext == ".pdf":
        return "pdf"
    return "file"


def save_upload(filename: str, data: bytes) -> dict:
    """Enregistre un fichier envoyé depuis l'interface et renvoie sa description."""
    name = Path(filename or "fichier").name
    stored = UPLOAD_DIR / f"{uuid.uuid4().hex[:10]}_{name}"
    stored.write_bytes(data)
    return describe(stored)


def describe(path: Path) -> dict:
    original = path.name.split("_", 1)[1] if "_" in path.name else path.name
    return {"id": path.name, "name": original, "kind": kind_of(path), "url": f"/uploads/{path.name}"}


def find(upload_id: str) -> Path | None:
    p = UPLOAD_DIR / Path(upload_id).name
    return p if p.is_file() else None


# --------------------------------------------------------------------------- #
#  Lecture du contenu
# --------------------------------------------------------------------------- #
def extract_text(path: Path, limit: int = 100_000) -> str:
    """Texte lisible d'un document (PDF, Word, Excel, CSV, texte, code...)."""
    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            text = "\n\n".join(f"--- Page {i + 1} ---\n{p.extract_text() or ''}"
                               for i, p in enumerate(reader.pages))
        elif ext == ".docx":
            import docx
            d = docx.Document(str(path))
            parts = [p.text for p in d.paragraphs]
            for table in d.tables:
                for row in table.rows:
                    parts.append(" | ".join(c.text for c in row.cells))
            text = "\n".join(parts)
        elif ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
            parts = []
            for ws in wb.worksheets:
                parts.append(f"--- Feuille « {ws.title} » ---")
                for row in ws.iter_rows(values_only=True, max_row=2000):
                    if any(v is not None for v in row):
                        parts.append(" | ".join("" if v is None else str(v) for v in row))
            text = "\n".join(parts)
        elif ext == ".csv":
            raw = path.read_text(encoding="utf-8", errors="replace")
            rows = list(csv.reader(io.StringIO(raw)))[:2000]
            text = "\n".join(" | ".join(r) for r in rows)
        elif ext == ".json":
            text = json.dumps(json.loads(path.read_text(encoding="utf-8")), indent=2, ensure_ascii=False)
        elif kind_of(path) == "image":
            return f"[image : {path.name}]"
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"[Impossible de lire {path.name} : {e}]"
    if len(text) > limit:
        text = text[:limit] + "\n[... document tronqué, trop long ...]"
    return text


def image_b64(path: Path) -> tuple[str, str]:
    """Image redimensionnée si besoin, encodée en base64 -> (media_type, données)."""
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGBA") if im.mode in ("P", "LA") else im
        if max(im.size) > MAX_IMAGE_SIDE:
            im.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        buf = io.BytesIO()
        if im.mode == "RGBA":
            im.save(buf, "PNG")
            media = "image/png"
        else:
            im.convert("RGB").save(buf, "JPEG", quality=88)
            media = "image/jpeg"
    return media, base64.standard_b64encode(buf.getvalue()).decode()


# --------------------------------------------------------------------------- #
#  Mise en forme pour chaque cerveau
# --------------------------------------------------------------------------- #
def claude_blocks(path: Path, display_name: str) -> list[dict]:
    """Blocs de contenu Claude pour une pièce jointe."""
    k = kind_of(path)
    if k == "image":
        media, data = image_b64(path)
        return [{"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}]
    if k == "pdf" and path.stat().st_size < 30 * 1024 * 1024:
        data = base64.standard_b64encode(path.read_bytes()).decode()
        return [{"type": "document", "title": display_name,
                 "source": {"type": "base64", "media_type": "application/pdf", "data": data}}]
    return [{"type": "text", "text": f"<document nom=\"{display_name}\">\n{extract_text(path)}\n</document>"}]


def local_parts(path: Path, display_name: str) -> tuple[str, list[str]]:
    """Pour le modèle local : (texte à ajouter, chemins d'images)."""
    if kind_of(path) == "image":
        return "", [str(path)]
    return f"\n\n<document nom=\"{display_name}\">\n{extract_text(path, 30_000)}\n</document>", []


def guess_mime(path: Path) -> str:
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"
