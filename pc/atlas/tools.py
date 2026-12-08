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
from urllib.parse import quote, quote_plus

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
    def short(v):
        v = str(v).replace("\n", " ")
        return v if len(v) <= 80 else v[:77] + "…"
    args_txt = ", ".join(f"{k} = {short(v)}" for k, v in (args or {}).items())
    return f"{name}({args_txt})"


def _offered(name: str, role: str, code: bool) -> bool:
    return allowed(name, role) and (code or not name.startswith("code_"))


def claude_tools(role: str = "admin", code: bool = False) -> list[dict]:
    return [{"name": t.name, "description": t.description, "input_schema": t.schema}
            for t in TOOLS.values() if _offered(t.name, role, code)]


def ollama_tools(role: str = "admin", code: bool = False) -> list[dict]:
    return [{"type": "function",
             "function": {"name": t.name, "description": t.description, "parameters": t.schema}}
            for t in TOOLS.values() if _offered(t.name, role, code)]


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
    "spotify": "spotify:", "discord": "discord:", "deezer": "deezer:",
    "word": "winword", "excel": "excel", "powerpoint": "powerpnt", "outlook": "outlook",
    "vscode": "code", "vs code": "code", "visual studio code": "code",
    "steam": "steam:",
}


@tool("open_application",
      "Ouvre une application sur le PC (ex : chrome, deezer, bloc-notes, calculatrice, "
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
#  Deezer : catalogue public (sans compte) + ouverture de l'appli Deezer du PC
# --------------------------------------------------------------------------- #
def _deezer_search(query: str, kind: str):
    """Cherche dans le catalogue public de Deezer. Renvoie (type, id, description) ou None."""
    import urllib.request
    kind = kind if kind in ("album", "artist", "playlist") else "track"
    path = "search" if kind == "track" else f"search/{kind}"
    try:
        req = urllib.request.Request(f"https://api.deezer.com/{path}?limit=1&q={quote(query)}",
                                     headers={"User-Agent": "Atlas"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read()).get("data") or []
    except Exception:
        return None
    if not data:
        return None
    o = data[0]
    artiste = (o.get("artist") or {}).get("name", "")
    label = {"track": f"« {o.get('title')} » de {artiste}",
             "album": f"l'album « {o.get('title')} » de {artiste}",
             "artist": o.get("name", query),
             "playlist": f"la playlist « {o.get('title')} »"}[kind]
    return kind, o["id"], label


def _deezer_app_installed() -> bool:
    if not IS_WINDOWS:
        return False
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_CLASSES_ROOT):
        try:
            key = r"Software\Classes\deezer" if root == winreg.HKEY_CURRENT_USER else "deezer"
            winreg.CloseKey(winreg.OpenKey(root, key))
            return True
        except OSError:
            continue
    return False


# --- Les playlists de l'utilisateur (profil Deezer public) ---
_playlists_cache: dict = {"id": None, "time": 0.0, "items": []}


def _norm(t: str) -> str:
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def deezer_profile_id(text: str) -> tuple[str, str]:
    """Lien ou numéro de profil Deezer -> (numéro, nom affiché). Lève ValueError si introuvable."""
    import re
    import urllib.request
    text = (text or "").strip()
    m = re.search(r"profile/(\d+)", text) or re.fullmatch(r"(\d{3,})", text)
    if not m and text.startswith(("http://", "https://", "link.deezer", "deezer.page")):
        url = text if text.startswith("http") else "https://" + text
        try:                                        # lien court de partage : on suit la redirection
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                final, body = r.geturl(), r.read(200000).decode("utf-8", "ignore")
            m = re.search(r"profile/(\d+)", final) or re.search(r"profile/(\d+)", body)
        except Exception:
            m = None
    if not m:
        raise ValueError("Je ne trouve pas de numéro de profil dans ce lien.")
    uid = m.group(1)
    try:
        req = urllib.request.Request(f"https://api.deezer.com/user/{uid}", headers={"User-Agent": "Atlas"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read())
    except Exception as e:
        raise ValueError(f"Deezer ne répond pas ({e}).")
    if "error" in data:
        raise ValueError("Ce profil Deezer n'existe pas ou n'est pas public.")
    return uid, data.get("name", "")


def _my_playlists() -> list[dict]:
    from . import config
    if not config.DEEZER_PROFILE:
        raise ValueError("Ton profil Deezer n'est pas encore enregistré : menu de ton compte (en bas à gauche) "
                         "> « Mon profil Deezer », puis colle le lien de ton profil.")
    uid = config.DEEZER_PROFILE
    if _playlists_cache["id"] == uid and time.time() - _playlists_cache["time"] < 300:
        return _playlists_cache["items"]
    import urllib.request
    items, url = [], f"https://api.deezer.com/user/{uid}/playlists?limit=100"
    while url and len(items) < 500:
        req = urllib.request.Request(url, headers={"User-Agent": "Atlas"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read())
        if "error" in data:
            raise ValueError("Deezer refuse de montrer tes playlists : vérifie que ton profil est public.")
        items += data.get("data", [])
        url = data.get("next")
    _playlists_cache.update(id=uid, time=time.time(), items=items)
    return items


_LOVED = {"coups de coeur", "coup de coeur", "favoris", "mes favoris", "titres likes", "j aime", "loved", "mes likes"}


def _find_playlist(name: str, items: list[dict]):
    import difflib
    q = _norm(name).removeprefix("ma playlist ").removeprefix("playlist ").strip()
    if q in _LOVED or "coup de coeur" in q or "favori" in q:
        return next((p for p in items if p.get("is_loved_track")), None)
    best, score = None, 0.0
    for p in items:
        t = _norm(p.get("title", ""))
        s = difflib.SequenceMatcher(None, q, t).ratio()
        if q and (q == t):
            s = 2
        elif q and (q in t or t in q):
            s = max(s, 0.85)
        elif set(w for w in q.split() if len(w) >= 3) & set(t.split()):
            s = max(s, 0.6 + 0.1 * len(set(q.split()) & set(t.split())))
        if s > score:
            best, score = p, s
    return best if score >= 0.55 else None


@tool("my_deezer_playlists", "Liste les playlists Deezer de l'utilisateur (son profil public).")
def my_deezer_playlists():
    try:
        items = _my_playlists()
    except ValueError as e:
        return str(e)
    if not items:
        return "Ton profil Deezer n'a aucune playlist publique."
    lignes = [f"- {'Coups de cœur' if p.get('is_loved_track') else p.get('title')} ({p.get('nb_tracks', 0)} titres)"
              for p in items[:60]]
    return f"Tes playlists Deezer ({len(items)}) :\n" + "\n".join(lignes)


@tool("play_my_playlist",
      "Lance une des playlists Deezer de l'utilisateur (« ma playlist Sport », « mes coups de cœur »). "
      "name : le nom dit par l'utilisateur.",
      {"name": {"type": "string"}}, required=("name",))
def play_my_playlist(name: str):
    try:
        items = _my_playlists()
    except ValueError as e:
        return str(e)
    p = _find_playlist(name, items)
    if not p:
        noms = ", ".join(x.get("title", "") for x in items[:15])
        return f"Je ne trouve pas de playlist « {name} ». Tes playlists : {noms}."
    titre = "tes coups de cœur" if p.get("is_loved_track") else f"ta playlist « {p.get('title')} »"
    page = f"www.deezer.com/playlist/{p['id']}?autoplay=true"
    if _deezer_app_installed():
        _start("deezer://" + page)
        return f"Je lance {titre} sur Deezer."
    webbrowser.open("https://" + page)
    return f"J'ouvre {titre} sur Deezer dans le navigateur."


@tool("play_music",
      "Joue de la musique sur le PC avec Deezer (l'appli de musique de l'utilisateur). "
      "kind : track (une chanson), album, artist (un artiste), playlist, flow (« mon Flow », la radio perso Deezer). "
      "query : titre et/ou artiste, ex : « Get Lucky Daft Punk ». Pour pause / suivant / volume, utilise media_control.",
      {"query": {"type": "string"},
       "kind": {"type": "string", "enum": ["track", "album", "artist", "playlist", "flow"]}},
      required=("query",))
def play_music(query: str, kind: str = "track"):
    app = _deezer_app_installed()
    if kind == "flow":
        if app:
            _start("deezer://www.deezer.com/")
            return "J'ouvre Deezer : clique sur « Flow » pour lancer ta radio."
        webbrowser.open("https://www.deezer.com/")
        return "J'ouvre Deezer dans le navigateur : clique sur « Flow » pour lancer ta radio."
    hit = _deezer_search(query, kind)
    if not hit:
        page = "www.deezer.com/search/" + quote(query)
        _start("deezer://" + page) if app else webbrowser.open("https://" + page)
        return f"Je n'ai pas trouvé exactement « {query} » : j'ouvre la recherche sur Deezer."
    type_, id_, label = hit
    page = f"www.deezer.com/{type_}/{id_}?autoplay=true"
    if app:
        _start("deezer://" + page)
        return f"Je lance {label} sur Deezer."
    webbrowser.open("https://" + page)
    return (f"J'ouvre {label} sur Deezer dans le navigateur (l'appli Deezer pour PC n'est pas installée : "
            "avec elle, la musique se lancerait directement).")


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


# --------------------------------------------------------------------------- #
#  Atlas Code : travailler dans le dossier d'un projet de code
#  (outils proposés à l'IA uniquement dans une conversation Atlas Code)
# --------------------------------------------------------------------------- #
CODE_TOOLS = {"code_list", "code_read", "code_write", "code_edit", "code_run"}
_SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vscode", "dist", "build"}


def _workspace() -> Path:
    ws = CURRENT.get("workspace")
    if not ws:
        raise ValueError("pas de dossier Atlas Code ouvert")
    return Path(ws)


def _in_workspace(path: str) -> Path:
    root = _workspace().resolve()
    p = (root / (path or ".")).resolve()
    if p != root and root not in p.parents:
        raise ValueError("ce chemin sort du dossier du projet")
    return p


@tool("code_list", "Atlas Code : liste les fichiers du dossier du projet (ou d'un sous-dossier).",
      {"path": {"type": "string", "description": "Sous-dossier, vide pour tout le projet"}})
def code_list(path: str = ""):
    base = _in_workspace(path)
    root = _workspace().resolve()
    lines = []
    for p in sorted(base.rglob("*")):
        if any(part in _SKIP for part in p.relative_to(root).parts):
            continue
        rel = p.relative_to(root).as_posix()
        lines.append(rel + ("/" if p.is_dir() else f"  ({p.stat().st_size} o)"))
        if len(lines) >= 400:
            lines.append("… (liste coupée)")
            break
    return "\n".join(lines) or "(dossier vide)"


@tool("code_read", "Atlas Code : lit un fichier du projet (avec numéros de ligne).",
      {"path": {"type": "string"}}, required=("path",))
def code_read(path: str):
    p = _in_workspace(path)
    text = p.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    out = "\n".join(f"{i + 1:>4}  {l}" for i, l in enumerate(lines[:2000]))
    return out + ("\n… (fichier coupé à 2000 lignes)" if len(lines) > 2000 else "") or "(fichier vide)"


@tool("code_write", "Atlas Code : crée ou remplace entièrement un fichier du projet.",
      {"path": {"type": "string"}, "content": {"type": "string"}}, required=("path", "content"))
def code_write(path: str, content: str):
    p = _in_workspace(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    existed = p.exists()
    p.write_text(content, encoding="utf-8", newline="\n")
    return f"{'Modifié' if existed else 'Créé'} : {path} ({len(content.splitlines())} lignes)"


@tool("code_edit", "Atlas Code : remplace un passage exact d'un fichier par un nouveau texte "
      "(old_text doit apparaître une seule fois).",
      {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}},
      required=("path", "old_text", "new_text"))
def code_edit(path: str, old_text: str, new_text: str):
    p = _in_workspace(path)
    text = p.read_text(encoding="utf-8")
    n = text.count(old_text)
    if n != 1:
        return f"Erreur : le passage apparaît {n} fois dans {path} (il doit apparaître exactement une fois)."
    p.write_text(text.replace(old_text, new_text), encoding="utf-8", newline="\n")
    return f"Modifié : {path}"


@tool("code_run", "Atlas Code : lance une commande dans le dossier du projet (python main.py, pip install …, "
      "npm test…) et renvoie la sortie. background=true pour un programme qui reste ouvert (jeu, fenêtre, serveur).",
      {"command": {"type": "string"}, "background": {"type": "boolean"}}, required=("command",))
def code_run(command: str, background: bool = False):
    cwd = _workspace()
    shell = ["powershell", "-NoProfile", "-Command", command] if IS_WINDOWS else ["bash", "-c", command]
    if background:
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        subprocess.Popen(shell, cwd=str(cwd), creationflags=flags)
        return "Programme lancé (il tourne dans sa propre fenêtre)."
    try:
        out = subprocess.run(shell, cwd=str(cwd), capture_output=True, text=True, timeout=120,
                             encoding="utf-8", errors="replace",
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return "Arrêté au bout de 2 minutes (programme trop long ou qui attend quelque chose). " \
               "S'il doit rester ouvert, relance-le avec background=true."
    result = (out.stdout + out.stderr).strip() or "(aucune sortie)"
    if len(result) > 12000:
        result = result[:4000] + "\n…\n" + result[-8000:]
    return f"Code de sortie : {out.returncode}\n{result}"
