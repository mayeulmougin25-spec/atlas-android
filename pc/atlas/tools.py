"""Les « super-pouvoirs » d'Atlas : tout ce qu'il peut faire sur ton PC.

Pour ajouter une capacité, écris une fonction et mets @tool(...) au-dessus.
Atlas la découvrira tout seul. Mets sensitive=True pour qu'Atlas te demande
confirmation avant de l'exécuter (éteindre le PC, lancer une commande...).
"""

import datetime
import json
import os
import platform
import subprocess
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import quote_plus

import psutil

from .config import DATA_DIR, OUTPUT_DIR

IS_WINDOWS = platform.system() == "Windows"


# --------------------------------------------------------------------------- #
#  Mécanique d'enregistrement des outils
# --------------------------------------------------------------------------- #
@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    func: Callable
    sensitive: bool = False


TOOLS: dict[str, Tool] = {}

# Ce que les INVITÉS (personnes qui n'ont que le code d'accès) ont le droit d'utiliser.
# Tout le reste (actions sur le PC, mémoire, Google...) est réservé à l'administrateur.
GUEST_TOOLS = {"get_datetime", "generate_image", "create_document", "create_spreadsheet",
               "create_chart"}

# Qui parle en ce moment (réglé par le cerveau avant chaque tour) : admin ou guest
CURRENT = {"role": "admin"}


def allowed(name: str, role: str) -> bool:
    return role == "admin" or name in GUEST_TOOLS


@dataclass
class ToolOutput:
    """Résultat riche d'un outil : du texte, et éventuellement une image que
    l'IA doit voir (ex : capture d'écran)."""
    text: str
    image: Path | None = None


# Fichiers créés pendant le tour en cours (images, documents...), affichés dans l'interface
_produced: list[dict] = []


def register_output(path: Path, kind: str):
    """Signale un fichier créé, pour que l'interface l'affiche / le propose au téléchargement."""
    prefix = "/files/invites/" if path.parent.name == GUEST_SUBDIR else "/files/"
    _produced.append({"name": path.name, "kind": kind, "url": prefix + path.name})


def take_produced() -> list[dict]:
    out = list(_produced)
    _produced.clear()
    return out


GUEST_SUBDIR = "Invites"  # les créations des invités vont dans Documents/Atlas/Invites


def output_dir(role: str | None = None) -> Path:
    if (role or CURRENT["role"]) == "admin":
        return OUTPUT_DIR
    d = OUTPUT_DIR / GUEST_SUBDIR
    d.mkdir(exist_ok=True)
    return d


def output_path(stem: str, ext: str) -> Path:
    """Chemin libre dans Documents/Atlas pour un nouveau fichier."""
    safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in stem).strip() or "atlas"
    folder = output_dir()
    p = folder / f"{safe}.{ext}"
    i = 2
    while p.exists():
        p = folder / f"{safe} ({i}).{ext}"
        i += 1
    return p


def tool(name: str, description: str, params: dict | None = None,
         required: tuple = (), sensitive: bool = False):
    def decorator(func):
        TOOLS[name] = Tool(
            name=name,
            description=description,
            schema={
                "type": "object",
                "properties": params or {},
                "required": list(required),
                "additionalProperties": False,
            },
            func=func,
            sensitive=sensitive,
        )
        return func
    return decorator


def run_tool(name: str, args: dict) -> ToolOutput:
    """Exécute un outil et renvoie toujours un résultat (jamais d'exception)."""
    t = TOOLS.get(name)
    if t is None:
        return ToolOutput(f"Erreur : l'outil « {name} » n'existe pas.")
    if not allowed(name, CURRENT["role"]):
        return ToolOutput("Erreur : action réservée à l'administrateur d'Atlas.")
    try:
        result = t.func(**(args or {}))
        if isinstance(result, ToolOutput):
            return result
        return ToolOutput(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
    except Exception as e:  # on renvoie l'erreur à l'IA pour qu'elle s'adapte
        return ToolOutput(f"Erreur pendant « {name} » : {e}")


def describe_call(name: str, args: dict) -> str:
    """Phrase lisible pour la fenêtre de confirmation."""
    args_txt = ", ".join(f"{k} = {v}" for k, v in (args or {}).items())
    return f"{name}({args_txt})"


def claude_tools(role: str = "admin") -> list[dict]:
    return [{"name": t.name, "description": t.description, "input_schema": t.schema}
            for t in TOOLS.values() if allowed(t.name, role)]


def ollama_tools(role: str = "admin") -> list[dict]:
    return [{"type": "function",
             "function": {"name": t.name, "description": t.description, "parameters": t.schema}}
            for t in TOOLS.values() if allowed(t.name, role)]


# --------------------------------------------------------------------------- #
#  Événements envoyés à l'interface (rappels, minuteurs...)
# --------------------------------------------------------------------------- #
_events: list[dict] = []
_events_lock = threading.Lock()


def push_event(kind: str, text: str):
    with _events_lock:
        _events.append({"id": len(_events) + 1, "kind": kind, "text": text,
                        "time": time.time()})


def events_since(last_id: int) -> list[dict]:
    with _events_lock:
        return [e for e in _events if e["id"] > last_id]


# --------------------------------------------------------------------------- #
#  Petites aides
# --------------------------------------------------------------------------- #
SPECIAL_FOLDERS = {
    "bureau": "Desktop", "desktop": "Desktop",
    "documents": "Documents",
    "téléchargements": "Downloads", "telechargements": "Downloads", "downloads": "Downloads",
    "images": "Pictures", "photos": "Pictures", "pictures": "Pictures",
    "musique": "Music", "music": "Music",
    "vidéos": "Videos", "videos": "Videos",
}


def resolve_path(path: str) -> Path:
    key = path.strip().lower()
    if key in SPECIAL_FOLDERS:
        return Path.home() / SPECIAL_FOLDERS[key]
    return Path(os.path.expandvars(os.path.expanduser(path)))


def _windows_only() -> str:
    return "Cette action n'est disponible que sous Windows."


def _start(target: str):
    """Ouvre un programme, un fichier, un dossier ou un lien comme un double-clic."""
    if IS_WINDOWS:
        subprocess.Popen(f'start "" "{target}"', shell=True)
    else:
        subprocess.Popen(["xdg-open", target])


# --------------------------------------------------------------------------- #
#  Infos
# --------------------------------------------------------------------------- #
@tool("get_datetime", "Donne la date et l'heure actuelles de l'ordinateur.")
def get_datetime():
    now = datetime.datetime.now()
    jours = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    return f"Nous sommes {jours[now.weekday()]} {now:%d/%m/%Y}, il est {now:%H:%M}."


@tool("system_status", "Etat de l'ordinateur : processeur, mémoire, disque, batterie.")
def system_status():
    disk = psutil.disk_usage(str(Path.home().anchor or "/"))
    info = {
        "processeur_utilise_pourcent": psutil.cpu_percent(interval=0.5),
        "memoire_utilisee_pourcent": psutil.virtual_memory().percent,
        "disque_libre_Go": round(disk.free / 1e9, 1),
        "disque_utilise_pourcent": disk.percent,
    }
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    if battery:
        info["batterie_pourcent"] = round(battery.percent)
        info["sur_secteur"] = battery.power_plugged
    return info


# --------------------------------------------------------------------------- #
#  Applications, sites, dossiers
# --------------------------------------------------------------------------- #
KNOWN_APPS = {
    "bloc-notes": "notepad", "notepad": "notepad",
    "calculatrice": "calc", "calculator": "calc",
    "explorateur": "explorer", "explorateur de fichiers": "explorer",
    "paramètres": "ms-settings:", "parametres": "ms-settings:", "settings": "ms-settings:",
    "gestionnaire des tâches": "taskmgr", "task manager": "taskmgr",
    "paint": "mspaint",
    "terminal": "wt", "powershell": "powershell",
    "chrome": "chrome", "google chrome": "chrome",
    "edge": "msedge", "firefox": "firefox",
    "spotify": "spotify:", "discord": "discord:",
    "word": "winword", "excel": "excel", "powerpoint": "powerpnt", "outlook": "outlook",
    "vscode": "code", "vs code": "code", "visual studio code": "code",
    "steam": "steam:",
}


@tool("open_application",
      "Ouvre une application sur le PC (ex : chrome, spotify, bloc-notes, calculatrice, "
      "word, paramètres, vscode, discord, steam).",
      {"name": {"type": "string", "description": "Nom de l'application"}},
      required=("name",))
def open_application(name: str):
    target = KNOWN_APPS.get(name.strip().lower(), name.strip())
    _start(target)
    return f"J'ai lancé « {name} »."


@tool("open_website", "Ouvre une adresse web dans le navigateur.",
      {"url": {"type": "string", "description": "Adresse, ex : https://youtube.com"}},
      required=("url",))
def open_website(url: str):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    webbrowser.open(url)
    return f"J'ai ouvert {url}."


@tool("search_in_browser",
      "Lance une recherche Google ou YouTube dans le navigateur, pour que l'utilisateur "
      "voie les résultats à l'écran.",
      {"query": {"type": "string"},
       "site": {"type": "string", "enum": ["google", "youtube"]}},
      required=("query",))
def search_in_browser(query: str, site: str = "google"):
    if site == "youtube":
        url = "https://www.youtube.com/results?search_query=" + quote_plus(query)
    else:
        url = "https://www.google.com/search?q=" + quote_plus(query)
    webbrowser.open(url)
    return f"Recherche « {query} » ouverte sur {site}."


@tool("open_folder",
      "Ouvre un dossier dans l'explorateur (bureau, documents, téléchargements, images, "
      "musique, vidéos, ou un chemin complet).",
      {"path": {"type": "string"}}, required=("path",))
def open_folder(path: str):
    p = resolve_path(path)
    if not p.exists():
        return f"Le dossier {p} n'existe pas."
    _start(str(p))
    return f"Dossier {p} ouvert."


@tool("list_folder", "Liste le contenu d'un dossier (fichiers et sous-dossiers).",
      {"path": {"type": "string"}}, required=("path",))
def list_folder(path: str):
    p = resolve_path(path)
    if not p.is_dir():
        return f"{p} n'est pas un dossier."
    items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    lines = [("[dossier] " if i.is_dir() else "") + i.name for i in items[:200]]
    more = f"\n... et {len(items) - 200} autres" if len(items) > 200 else ""
    return f"Contenu de {p} :\n" + "\n".join(lines) + more


@tool("read_file",
      "Lit un fichier du PC : texte, code, PDF, Word (.docx), Excel (.xlsx), CSV.",
      {"path": {"type": "string"}}, required=("path",))
def read_file(path: str):
    from .attachments import extract_text
    p = resolve_path(path)
    if not p.is_file():
        return f"Le fichier {p} n'existe pas."
    return extract_text(p, limit=40000)


@tool("open_file", "Ouvre un fichier avec son application habituelle (document, image...).",
      {"path": {"type": "string", "description": "Chemin complet ou nom d'un fichier créé par Atlas"}},
      required=("path",))
def open_file(path: str):
    p = resolve_path(path)
    if not p.exists():
        p = OUTPUT_DIR / path
    if not p.exists():
        return f"Fichier introuvable : {path}"
    _start(str(p))
    return f"{p.name} ouvert."


# --------------------------------------------------------------------------- #
#  Musique et volume (touches multimédia du clavier)
# --------------------------------------------------------------------------- #
MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1,
              "mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF}


@tool("media_control",
      "Contrôle la musique et le son : play_pause, next, previous, mute, volume_up, "
      "volume_down. 'steps' = nombre d'appuis (1 appui = 2 % de volume).",
      {"action": {"type": "string", "enum": list(MEDIA_KEYS)},
       "steps": {"type": "integer", "minimum": 1, "maximum": 50}},
      required=("action",))
def media_control(action: str, steps: int = 1):
    if not IS_WINDOWS:
        return _windows_only()
    import ctypes
    vk = MEDIA_KEYS[action]
    for _ in range(steps if action.startswith("volume") else 1):
        ctypes.windll.user32.keybd_event(vk, 0, 1, 0)       # appui
        ctypes.windll.user32.keybd_event(vk, 0, 1 | 2, 0)   # relâchement
        time.sleep(0.02)
    return f"Action « {action} » effectuée."


# --------------------------------------------------------------------------- #
#  Rappels et mémoire
# --------------------------------------------------------------------------- #
@tool("set_reminder",
      "Programme un rappel : dans X minutes, Atlas préviendra l'utilisateur "
      "(sur le PC et le téléphone).",
      {"minutes": {"type": "number", "minimum": 0.1},
       "message": {"type": "string"}},
      required=("minutes", "message"))
def set_reminder(minutes: float, message: str):
    timer = threading.Timer(minutes * 60, push_event, args=("rappel", message))
    timer.daemon = True
    timer.start()
    return f"Rappel programmé dans {minutes:g} minute(s) : {message}"


MEMORY_FILE = DATA_DIR / "memoire.json"


def load_memory() -> list[str]:
    if MEMORY_FILE.exists():
        return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    return []


@tool("remember",
      "Mémorise durablement une information sur l'utilisateur (préférence, prénom, "
      "habitude...) pour s'en souvenir dans les prochaines conversations.",
      {"fact": {"type": "string"}}, required=("fact",))
def remember(fact: str):
    facts = load_memory()
    facts.append(fact)
    MEMORY_FILE.write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8")
    return f"C'est noté : {fact}"


@tool("forget", "Oublie une information mémorisée (donner le texte exact ou un mot clé).",
      {"fact": {"type": "string"}}, required=("fact",))
def forget(fact: str):
    facts = load_memory()
    kept = [f for f in facts if fact.lower() not in f.lower()]
    MEMORY_FILE.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
    return f"{len(facts) - len(kept)} souvenir(s) oublié(s)."


# --------------------------------------------------------------------------- #
#  Actions sensibles : Atlas demande TOUJOURS confirmation avant
# --------------------------------------------------------------------------- #
@tool("lock_computer", "Verrouille la session Windows.")
def lock_computer():
    if not IS_WINDOWS:
        return _windows_only()
    subprocess.Popen("rundll32.exe user32.dll,LockWorkStation", shell=True)
    return "PC verrouillé."


@tool("power_action",
      "Eteint, redémarre ou met en veille le PC, ou annule un arrêt programmé.",
      {"action": {"type": "string", "enum": ["shutdown", "restart", "sleep", "cancel"]},
       "delay_seconds": {"type": "integer", "minimum": 0, "maximum": 86400}},
      required=("action",), sensitive=True)
def power_action(action: str, delay_seconds: int = 30):
    if not IS_WINDOWS:
        return _windows_only()
    commands = {
        "shutdown": f"shutdown /s /t {delay_seconds}",
        "restart": f"shutdown /r /t {delay_seconds}",
        "cancel": "shutdown /a",
        "sleep": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0",
    }
    subprocess.Popen(commands[action], shell=True)
    return f"Action « {action} » lancée."


@tool("run_command",
      "Exécute une commande PowerShell sur le PC et renvoie le résultat. A utiliser "
      "seulement quand aucun autre outil ne convient.",
      {"command": {"type": "string"}}, required=("command",), sensitive=True)
def run_command(command: str):
    shell = ["powershell", "-NoProfile", "-Command", command] if IS_WINDOWS \
        else ["bash", "-c", command]
    out = subprocess.run(shell, capture_output=True, text=True, timeout=60,
                         encoding="utf-8", errors="replace")
    result = (out.stdout + out.stderr).strip() or "(aucune sortie)"
    return result[:8000]
