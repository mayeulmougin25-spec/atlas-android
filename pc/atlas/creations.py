"""Ce qu'Atlas sait créer : images (Stable Diffusion), documents, tableaux,
graphiques, et capture de ton écran pour qu'il puisse le regarder."""

import base64
import datetime
import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import config
from .tools import ToolOutput, output_path, register_output, tool


def _stamp() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d_%Hh%M")


# --------------------------------------------------------------------------- #
#  Images (Stable Diffusion Forge sur ce PC — Atlas le lance tout seul)
# --------------------------------------------------------------------------- #
import os
import subprocess
import threading
import time

_forge = {"proc": None}
_forge_lock = threading.Lock()
FAST_WORDS = ("lightning", "turbo", "hyper", "dmd", "lcm", "schnell")
XL_WORDS = ("xl", "pony", "illustrious", "noob")


def _sd_get(path: str, timeout: float = 4):
    with urllib.request.urlopen(f"{config.SD_URL}{path}", timeout=timeout) as r:
        return json.loads(r.read())


def _sd_alive() -> bool:
    try:
        _sd_get("/sdapi/v1/options", 3)
        return True
    except urllib.error.HTTPError:
        return True          # Forge répond (même sans cette page)
    except Exception:
        return False


def find_forge() -> Path | None:
    """Trouve le dossier de Forge (celui qui contient run.bat)."""
    cands = []
    if config.SD_FORGE_DIR:
        cands.append(Path(config.SD_FORGE_DIR).expanduser())
    home = Path.home()
    for base in (Path("C:/"), home, home / "Downloads", home / "Desktop", home / "Documents",
                 home / "Téléchargements", home / "OneDrive" / "Desktop", home / "OneDrive" / "Bureau"):
        try:
            cands += [p for p in base.glob("*") if p.is_dir() and
                      any(w in p.name.lower() for w in ("forge", "stable", "diffusion"))]
        except OSError:
            pass
    for c in cands:
        for d in (c, *[p for p in c.glob("*") if p.is_dir()]):
            if (d / "run.bat").exists() and ((d / "webui").is_dir() or (d / "webui-user.bat").exists()):
                return d
    return None


def _webui_dir(forge: Path) -> Path:
    return forge / "webui" if (forge / "webui").is_dir() else forge


def _ensure_api_flag(forge: Path):
    """Ajoute --api dans webui-user.bat et empêche Forge d'ouvrir son propre onglet."""
    cfg = _webui_dir(forge) / "config.json"
    try:
        c = json.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {}
        if c.get("auto_launch_browser") != "Disable":
            c["auto_launch_browser"] = "Disable"
            cfg.write_text(json.dumps(c, indent=4), encoding="utf-8")
    except Exception:
        pass
    f = _webui_dir(forge) / "webui-user.bat"
    if not f.exists():
        return
    txt = f.read_text(encoding="utf-8", errors="replace")
    lines = txt.splitlines()
    for i, line in enumerate(lines):
        if line.strip().lower().startswith("set commandline_args="):
            if "--api" not in line:
                lines[i] = line.rstrip() + " --api"
                f.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
            return
    # pas de ligne COMMANDLINE_ARGS : on l'ajoute avant le lancement de webui.bat
    at = next((i for i, l in enumerate(lines) if l.strip().lower().startswith("call webui.bat")), len(lines))
    lines.insert(at, "set COMMANDLINE_ARGS=--api")
    f.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")


def _api_ok() -> bool:
    try:
        _sd_get("/sdapi/v1/options", 5)
        return True
    except Exception:
        return False


def _restart_without_api(forge: Path) -> bool:
    """Forge a été ouvert à la main sans --api : on ferme ce Forge-là (seulement s'il vient
    bien du dossier de Forge) pour le relancer avec l'option. Windows seulement."""
    if os.name != "nt":
        return False
    port = urllib.parse.urlparse(config.SD_URL).port or 7860
    ps = (f"$c = Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | "
          "Select-Object -First 1; if ($c) { $p = Get-CimInstance Win32_Process -Filter \"ProcessId=$($c.OwningProcess)\"; "
          "Write-Output \"$($p.ProcessId)|$($p.CommandLine)\" }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                           timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        pid, _, cmd = r.stdout.strip().partition("|")
        if not pid.isdigit() or str(forge).lower() not in cmd.lower().replace("/", "\\"):
            return False
        subprocess.run(["taskkill", "/F", "/T", "/PID", pid], capture_output=True, timeout=30)
        time.sleep(3)
        return True
    except Exception:
        return False


def model_count(forge: Path) -> int:
    d = _webui_dir(forge) / "models" / "Stable-diffusion"
    return sum(1 for p in d.rglob("*") if p.suffix.lower() in (".safetensors", ".ckpt", ".gguf")) if d.exists() else 0


def start_forge(wait: int = 420) -> str:
    """Lance Forge en arrière-plan si besoin. Renvoie "" si prêt, sinon un message d'erreur."""
    with _forge_lock:
        forge = find_forge()
        if _sd_alive():
            if _api_ok():
                return ""
            # Forge tourne sans --api (ouvert à la main) : on le relance nous-mêmes
            if not forge or not _restart_without_api(forge):
                return ("Erreur : Forge tourne mais sans l'option --api. Il faut fermer la fenêtre de Forge "
                        "puis redemander l'image : Atlas le relancera avec la bonne option.")
        if not forge:
            return ("Erreur : Stable Diffusion Forge n'est pas installé sur ce PC (ou introuvable). "
                    "Explique à l'utilisateur de suivre la partie « Création d'images » du README d'Atlas, "
                    "ou de mettre le dossier de Forge dans ATLAS_SD_FORGE_DIR du fichier .env.")
        if model_count(forge) == 0:
            return ("Erreur : Forge est installé mais il n'a aucun modèle d'image. Il faut télécharger un modèle "
                    f"(.safetensors) et le mettre dans {_webui_dir(forge) / 'models' / 'Stable-diffusion'}.")
        _ensure_api_flag(forge)
        if _forge["proc"] is None or _forge["proc"].poll() is not None:
            log = open(config.DATA_DIR / "forge.log", "ab")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            _forge["proc"] = subprocess.Popen(["cmd", "/c", "run.bat"], cwd=str(forge), stdout=log,
                                              stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                              creationflags=flags)
        t0 = time.time()
        while time.time() - t0 < wait:
            if _sd_alive():
                return ""
            if _forge["proc"].poll() is not None:
                return ("Erreur : Forge s'est arrêté au démarrage. Le détail est dans data/forge.log ; "
                        "conseille de lancer run.bat de Forge à la main pour voir le message.")
            time.sleep(3)
        return "Erreur : Forge met trop de temps à démarrer. Réessaie dans une minute."


def stop_forge():
    p = _forge["proc"]
    if p and p.poll() is None:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)


def _preset() -> dict:
    """Réglages adaptés au modèle choisi dans Forge."""
    try:
        name = (_sd_get("/sdapi/v1/options").get("sd_model_checkpoint") or "").lower()
    except Exception:
        name = ""
    xl = any(w in name for w in XL_WORDS)
    if any(w in name for w in FAST_WORDS):
        p = {"steps": 6, "cfg_scale": 2, "sampler_name": "DPM++ SDE", "scheduler": "Karras"}
    else:
        p = {"steps": config.SD_STEPS or 25, "cfg_scale": config.SD_CFG or (6 if xl else 7)}
    if config.SD_SAMPLER:
        p["sampler_name"] = config.SD_SAMPLER
    p["max_side"] = config.SD_MAX_SIDE if xl else min(config.SD_MAX_SIDE, 768)
    return p


def _fit(w: int, h: int, max_side: int) -> tuple[int, int]:
    k = min(1.0, max_side / max(w, h))
    return int(w * k) // 64 * 64 or 64, int(h * k) // 64 * 64 or 64


@tool("generate_image",
      "Crée une image (dessin, illustration, photo réaliste...) avec Stable Diffusion sur le PC. "
      "Écris le prompt EN ANGLAIS, détaillé : sujet, style, lumière, cadrage, qualité. "
      "L'image s'affiche automatiquement pour l'utilisateur. La 1re image peut prendre 1 à 3 minutes "
      "(démarrage du générateur), préviens l'utilisateur si besoin.",
      {"prompt": {"type": "string", "description": "Description détaillée en anglais"},
       "negative_prompt": {"type": "string", "description": "Ce qu'il faut éviter (anglais)"},
       "width": {"type": "integer", "enum": [512, 768, 832, 1024, 1216]},
       "height": {"type": "integer", "enum": [512, 768, 832, 1024, 1216]},
       "filename": {"type": "string", "description": "Nom court en français, sans extension"}},
      required=("prompt",))
def generate_image(prompt: str, negative_prompt: str = "", width: int = 1024, height: int = 1024,
                   filename: str = ""):
    problem = start_forge()
    if problem:
        return problem
    p = _preset()
    w, h = _fit(width, height, p.pop("max_side"))
    body = {"prompt": prompt,
            "negative_prompt": negative_prompt or "lowres, blurry, bad anatomy, extra fingers, watermark, text",
            "width": w, "height": h, **p}

    def call(b):
        req = urllib.request.Request(f"{config.SD_URL}/sdapi/v1/txt2img", data=json.dumps(b).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.loads(r.read())

    try:
        try:
            data = call(body)
        except urllib.error.HTTPError as e:
            if e.code not in (404, 422, 500):
                raise
            for k in ("sampler_name", "scheduler"):   # version de Forge qui ne connaît pas ces réglages
                body.pop(k, None)
            data = call(body)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        if e.code == 404:
            return ("Erreur : Forge tourne mais sans l'option --api. Il faut fermer Forge et relancer : "
                    "Atlas ajoutera l'option tout seul.")
        return f"Erreur du générateur d'images ({e.code}) : {detail}"
    except (urllib.error.URLError, TimeoutError, OSError):
        return "Erreur : le générateur d'images (Forge) ne répond plus. Réessaie dans une minute."
    path = output_path(filename or f"image_{_stamp()}", "png")
    path.write_bytes(base64.b64decode(data["images"][0].split(",", 1)[-1]))
    register_output(path, "image")
    return f"Image créée et affichée à l'utilisateur : {path.name} (enregistrée dans {path.parent})."


# --------------------------------------------------------------------------- #
#  Documents Word / PDF / texte
# --------------------------------------------------------------------------- #
_INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")


def _docx_runs(paragraph, text: str):
    for part in _INLINE.split(text):
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            paragraph.add_run(part[2:-2]).bold = True
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            paragraph.add_run(part[1:-1]).italic = True
        elif part:
            paragraph.add_run(part)


def _write_docx(path: Path, title: str, content: str):
    import docx
    d = docx.Document()
    if title:
        d.add_heading(title, level=0)
    for line in content.splitlines():
        s = line.rstrip()
        if not s.strip():
            continue
        if s.startswith("### "):
            d.add_heading(s[4:], level=3)
        elif s.startswith("## "):
            d.add_heading(s[3:], level=2)
        elif s.startswith("# "):
            d.add_heading(s[2:], level=1)
        elif re.match(r"^\s*[-*•] ", s):
            _docx_runs(d.add_paragraph(style="List Bullet"), re.sub(r"^\s*[-*•] ", "", s))
        elif re.match(r"^\s*\d+[.)] ", s):
            _docx_runs(d.add_paragraph(style="List Number"), re.sub(r"^\s*\d+[.)] ", "", s))
        else:
            _docx_runs(d.add_paragraph(), s)
    d.save(str(path))


def _pdf_font(pdf) -> str:
    """Police avec accents : Arial (Windows) ou DejaVu (Linux), sinon Helvetica."""
    for regular, bold in [("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
                          ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]:
        if Path(regular).exists():
            pdf.add_font("Main", "", regular)
            pdf.add_font("Main", "B", bold if Path(bold).exists() else regular)
            return "Main"
    return "Helvetica"


def _write_pdf(path: Path, title: str, content: str):
    from fpdf import FPDF
    pdf = FPDF()
    pdf.set_auto_page_break(True, margin=18)
    pdf.add_page()
    font = _pdf_font(pdf)
    clean = (lambda t: t) if font == "Main" else (lambda t: t.encode("latin-1", "replace").decode("latin-1"))
    w = pdf.epw
    if title:
        pdf.set_font(font, "B", 20)
        pdf.multi_cell(w, 10, clean(title))
        pdf.ln(4)
    for line in content.splitlines():
        s = line.rstrip()
        if not s.strip():
            pdf.ln(3)
            continue
        size, style, indent = 11, "", 0
        if s.startswith("### "):
            s, size, style = s[4:], 13, "B"
        elif s.startswith("## "):
            s, size, style = s[3:], 15, "B"
        elif s.startswith("# "):
            s, size, style = s[2:], 17, "B"
        elif re.match(r"^\s*[-*•] ", s):
            s, indent = "•  " + re.sub(r"^\s*[-*•] ", "", s), 5
        pdf.set_font(font, style, size)
        pdf.set_x(pdf.l_margin + indent)
        pdf.multi_cell(w - indent, size * 0.55, clean(s), markdown=True)
        if style:
            pdf.ln(1)
    pdf.output(str(path))


@tool("create_document",
      "Crée un document (Word, PDF, texte ou Markdown) dans Documents/Atlas. Le contenu s'écrit "
      "en Markdown simple : # titres, - listes, 1. listes numérotées, **gras**, *italique*.",
      {"format": {"type": "string", "enum": ["docx", "pdf", "txt", "md"]},
       "filename": {"type": "string", "description": "Nom du fichier, sans extension"},
       "title": {"type": "string"},
       "content": {"type": "string"}},
      required=("format", "filename", "content"))
def create_document(format: str, filename: str, content: str, title: str = ""):
    path = output_path(filename, format)
    if format == "docx":
        _write_docx(path, title, content)
    elif format == "pdf":
        _write_pdf(path, title, content)
    else:
        path.write_text((f"# {title}\n\n" if title and format == "md" else
                         (title + "\n\n" if title else "")) + content, encoding="utf-8")
    register_output(path, "file")
    return f"Document créé : {path}"


# --------------------------------------------------------------------------- #
#  Tableaux Excel
# --------------------------------------------------------------------------- #
@tool("create_spreadsheet",
      "Crée un tableau Excel (.xlsx) dans Documents/Atlas. Chaque feuille a des lignes ; la première "
      "ligne sert d'en-tête. Une cellule qui commence par = est une formule Excel (ex : =SUM(B2:B10)).",
      {"filename": {"type": "string"},
       "sheets": {"type": "array", "items": {
           "type": "object",
           "properties": {"name": {"type": "string"},
                          "rows": {"type": "array", "items": {"type": "array", "items": {}}}},
           "required": ["name", "rows"]}}},
      required=("filename", "sheets"))
def create_spreadsheet(filename: str, sheets: list):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sh in sheets:
        ws = wb.create_sheet(str(sh.get("name") or "Feuille")[:31])
        for row in sh.get("rows", []):
            ws.append(list(row))
        if ws.max_row >= 1:
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1E3A8A")
            ws.freeze_panes = "A2"
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            ws.column_dimensions[get_column_letter(col[0].column)].width = min(max(width + 2, 8), 60)
    path = output_path(filename, "xlsx")
    wb.save(str(path))
    register_output(path, "file")
    return f"Tableau créé : {path}"


# --------------------------------------------------------------------------- #
#  Graphiques
# --------------------------------------------------------------------------- #
@tool("create_chart",
      "Crée un graphique (barres, courbes, camembert, nuage de points) en image PNG, affiché à "
      "l'utilisateur.",
      {"chart_type": {"type": "string", "enum": ["bar", "line", "pie", "scatter"]},
       "title": {"type": "string"},
       "labels": {"type": "array", "items": {"type": "string"},
                  "description": "Étiquettes de l'axe horizontal (ou des parts du camembert)"},
       "series": {"type": "array", "items": {
           "type": "object",
           "properties": {"name": {"type": "string"},
                          "values": {"type": "array", "items": {"type": "number"}}},
           "required": ["name", "values"]}},
       "x_label": {"type": "string"}, "y_label": {"type": "string"},
       "filename": {"type": "string"}},
      required=("chart_type", "title", "labels", "series"))
def create_chart(chart_type: str, title: str, labels: list, series: list,
                 x_label: str = "", y_label: str = "", filename: str = ""):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    palette = ["#1E3A8A", "#E11D2A", "#38BDF8", "#F59E0B", "#10B981", "#8B5CF6"]
    fig, ax = plt.subplots(figsize=(9, 5.5), dpi=130)
    if chart_type == "pie":
        ax.pie(series[0]["values"], labels=labels, autopct="%1.0f%%", colors=palette, startangle=90)
        ax.axis("equal")
    else:
        n = len(series)
        for i, s in enumerate(series):
            color = palette[i % len(palette)]
            if chart_type == "bar":
                width = 0.8 / n
                xs = [x + (i - (n - 1) / 2) * width for x in range(len(labels))]
                ax.bar(xs, s["values"], width=width, label=s["name"], color=color)
            elif chart_type == "line":
                ax.plot(labels, s["values"], marker="o", label=s["name"], color=color, linewidth=2)
            else:
                ax.scatter(labels, s["values"], label=s["name"], color=color)
        if chart_type == "bar":
            ax.set_xticks(range(len(labels)), labels)
        ax.set_xlabel(x_label)
        ax.set_ylabel(y_label)
        ax.grid(axis="y", alpha=0.3)
        ax.spines[["top", "right"]].set_visible(False)
        if n > 1:
            ax.legend(frameon=False)
    ax.set_title(title, fontsize=14, fontweight="bold")
    fig.tight_layout()
    path = output_path(filename or f"graphique_{_stamp()}", "png")
    fig.savefig(path)
    plt.close(fig)
    register_output(path, "image")
    return f"Graphique créé et affiché : {path.name}"


# --------------------------------------------------------------------------- #
#  Regarder l'écran du PC
# --------------------------------------------------------------------------- #
@tool("look_at_screen",
      "Prend une capture de l'écran du PC pour que tu puisses le voir. À utiliser seulement quand "
      "l'utilisateur te demande de regarder son écran ou de l'aider avec ce qui est affiché.")
def look_at_screen():
    from PIL import ImageGrab
    from .config import UPLOAD_DIR
    try:
        shot = ImageGrab.grab(all_screens=False)
    except Exception as e:
        return f"Erreur : capture d'écran impossible ({e})."
    path = UPLOAD_DIR / f"{secrets.token_hex(5)}_ecran_{_stamp()}.png"  # nom impossible à deviner
    shot.save(path)
    return ToolOutput("Voici la capture de l'écran de l'utilisateur.", image=path)
