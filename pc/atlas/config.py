"""Réglages d'Atlas, lus depuis le fichier .env à la racine du projet."""

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
UPLOAD_DIR = DATA_DIR / "envois"          # fichiers et images que tu envoies à Atlas
UPLOAD_DIR.mkdir(exist_ok=True)
HISTORY_DIR = DATA_DIR / "conversations"  # historique des conversations
HISTORY_DIR.mkdir(exist_ok=True)

load_dotenv(ROOT / ".env")

# Une clé laissée vide dans .env ne doit pas masquer une connexion `ant auth login`
for _var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    if os.environ.get(_var, None) == "":
        del os.environ[_var]

# --- Cerveau -----------------------------------------------------------------
# "auto"   : Claude si une clé est configurée, sinon le modèle local (et bascule
#            sur le local si Claude ne répond pas, par exemple sans internet)
# "claude" : toujours Claude
# "mistral": toujours Mistral (sur ce PC via Ollama, ou par l'API payante si MISTRAL_API_KEY est remplie)
# "local"  : toujours le modèle local (Ollama)
# En "auto", l'ordre de secours est : Claude -> Mistral -> Ollama.
MODE = os.getenv("ATLAS_MODE", "auto").lower()
# En mode auto : 1 = les modèles gratuits du PC d'abord (Claude seulement pour les demandes
# complexes ou en dernier secours) ; 0 = Claude d'abord pour tout.
PRIORITY_FREE = os.getenv("ATLAS_PRIORITY_FREE", "1") != "0"

CLAUDE_MODEL = os.getenv("ATLAS_CLAUDE_MODEL", "claude-opus-5-5")
# low = réponses rapides (idéal pour la voix), medium/high = réfléchit davantage
CLAUDE_EFFORT = os.getenv("ATLAS_CLAUDE_EFFORT", "low")

# Effort séparé : réponses parlées rapides, réponses écrites plus soignées
CLAUDE_EFFORT_VOICE = os.getenv("ATLAS_CLAUDE_EFFORT_VOICE", CLAUDE_EFFORT)
CLAUDE_EFFORT_TEXT = os.getenv("ATLAS_CLAUDE_EFFORT_TEXT", "medium")

# Claude rapide (Haiku) pour les demandes simples : bien plus rapide et beaucoup moins cher.
# Le grand modèle (ATLAS_CLAUDE_MODEL) reste utilisé pour le code, les documents, les fichiers…
# Laisse vide pour toujours utiliser le grand modèle.
CLAUDE_FAST_MODEL = os.getenv("ATLAS_CLAUDE_FAST_MODEL", "claude-haiku-5-5").strip()
# Le plus puissant (et le plus cher) : utilisé seulement quand on le choisit soi-même
# (« Atlas · Fable »), jamais en Auto ni en secours.
CLAUDE_TOP_MODEL = os.getenv("ATLAS_CLAUDE_TOP_MODEL", "claude-fable-5-2").strip()
CLAUDE_FAST_EFFORT = os.getenv("ATLAS_CLAUDE_FAST_EFFORT", "low")

OLLAMA_MODEL = os.getenv("ATLAS_OLLAMA_MODEL", "qwen2.5:7b")
OLLAMA_CTX = int(os.getenv("ATLAS_OLLAMA_CTX", "16384"))  # taille de la mémoire de travail du modèle local
# Combien de temps le modèle du PC reste chargé après une question (-1 = toujours, « 30m » = 30 minutes).
# Toujours chargé = réponses immédiates, mais il garde de la mémoire (et de la carte graphique) occupée.
_ka = os.getenv("ATLAS_OLLAMA_KEEP_ALIVE", "-1").strip() or "-1"
try:
    OLLAMA_KEEP_ALIVE: float | str = float(_ka)
except ValueError:
    OLLAMA_KEEP_ALIVE = _ka

# Mistral : gratuit sur ce PC via Ollama (« ollama pull mistral »).
# L'API de Mistral AI (console.mistral.ai) est payante à l'usage : laisse la clé vide pour rester gratuit.
MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY", "").strip()
MISTRAL_MODEL = os.getenv("ATLAS_MISTRAL_MODEL", "mistral-small-latest")
MISTRAL_LOCAL_MODEL = os.getenv("ATLAS_MISTRAL_LOCAL_MODEL", "mistral").strip()

# Profil Deezer public (numéro ou lien du profil) : pour lancer tes playlists par la voix
DEEZER_PROFILE = os.getenv("ATLAS_DEEZER_PROFILE", "").strip()

# --- Création d'images (Stable Diffusion sur ce PC, via Forge / AUTOMATIC1111) ---
SD_URL = os.getenv("ATLAS_SD_URL", "http://127.0.0.1:7860").rstrip("/")
SD_STEPS = int(os.getenv("ATLAS_SD_STEPS", "0") or 0)       # 0 = choisi selon le modèle
SD_CFG = float(os.getenv("ATLAS_SD_CFG", "0") or 0)          # 0 = choisi selon le modèle
SD_SAMPLER = os.getenv("ATLAS_SD_SAMPLER", "")
SD_MAX_SIDE = int(os.getenv("ATLAS_SD_MAX_SIDE", "1024") or 1024)  # taille max (petite carte = 768)
# Dossier de Stable Diffusion Forge (celui qui contient run.bat). Vide = Atlas le cherche tout seul.
SD_FORGE_DIR = os.getenv("ATLAS_SD_FORGE_DIR", "")

# Dossier où Atlas range ce qu'il crée (images, documents, tableaux...)
OUTPUT_DIR = Path(os.getenv("ATLAS_OUTPUT_DIR") or str(Path.home() / "Documents" / "Atlas")).expanduser()
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
OLLAMA_HOST = os.getenv("ATLAS_OLLAMA_HOST", "http://localhost:11434")

# --- Serveur -----------------------------------------------------------------
HOST = os.getenv("ATLAS_HOST", "0.0.0.0")  # 0.0.0.0 = accessible depuis le téléphone
PORT = int(os.getenv("ATLAS_PORT", "8765"))

USER_NAME = os.getenv("ATLAS_USER_NAME", "")


def has_claude_credentials() -> bool:
    """Vrai si une clé API Claude (ou une connexion `ant auth login`) est disponible."""
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return True
    return (Path.home() / ".config" / "anthropic").exists()


def get_access_code() -> str:
    """Code secret demandé par l'interface, pour que personne d'autre sur
    ton Wi-Fi ne puisse piloter ton PC. Créé automatiquement au 1er lancement."""
    code = os.getenv("ATLAS_ACCESS_CODE")
    if code:
        return code
    f = DATA_DIR / "code_acces.txt"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(9), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip()
