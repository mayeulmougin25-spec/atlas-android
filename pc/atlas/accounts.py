"""Qui parle à Atlas ?

- L'ADMINISTRATEUR, c'est le créateur d'Atlas. Il est reconnu grâce à son compte
  Google (connexion faite une fois, sur le PC). Il a accès à tout.
- Les INVITÉS, ce sont les personnes qui ont seulement le code d'accès. Ils peuvent
  discuter avec Atlas, mais pas toucher au PC, à la mémoire ni au compte Google.

Tant qu'aucun compte Google n'est enregistré, le code d'accès donne les droits
d'administrateur (pour que tu puisses faire l'installation).
Pour changer de propriétaire : supprime data/proprietaire.json et relance Atlas.
"""

import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path

from .config import DATA_DIR, ROOT

OWNER_FILE = DATA_DIR / "proprietaire.json"
SESSIONS_FILE = DATA_DIR / "sessions.json"
TOKEN_FILE = DATA_DIR / "google_token.json"

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/gmail.modify",   # lire, classer et envoyer des e-mails
    "https://www.googleapis.com/auth/calendar",       # Google Agenda
    "https://www.googleapis.com/auth/drive",          # Google Drive
]
# Google renvoie parfois les autorisations dans un autre ordre : ce n'est pas une erreur
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

_lock = threading.Lock()


class GoogleNotConnected(Exception):
    pass


# --------------------------------------------------------------------------- #
#  Le propriétaire (créateur et administrateur)
# --------------------------------------------------------------------------- #
def owner() -> dict | None:
    if not OWNER_FILE.exists():
        return None
    try:
        return json.loads(OWNER_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _set_owner(info: dict):
    OWNER_FILE.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")


def owner_name() -> str:
    o = owner()
    return (o.get("given_name") or o.get("name") or "") if o else ""


# --------------------------------------------------------------------------- #
#  Sessions : chaque appareil connecté reçoit un jeton secret
# --------------------------------------------------------------------------- #
def _load() -> dict:
    try:
        return json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _save(sessions: dict):
    SESSIONS_FILE.write_text(json.dumps(sessions, indent=1), encoding="utf-8")


def create_session(role: str, via: str) -> str:
    """role = admin | guest ; via = google | pin | code"""
    token = secrets.token_urlsafe(24)
    with _lock:
        s = _load()
        s[token] = {"role": role, "via": via, "created": time.time()}
        _save(s)
    return token


def get_session(token: str) -> dict | None:
    if not token:
        return None
    with _lock:
        info = _load().get(token)
    if info:
        info = dict(info)
        # identifiant stable pour l'historique, sans écrire le jeton secret sur le disque
        info["user"] = "admin" if info["role"] == "admin" else \
            "invite-" + hashlib.sha256(token.encode()).hexdigest()[:12]
    return info


def delete_session(token: str):
    with _lock:
        s = _load()
        s.pop(token, None)
        _save(s)


def logout_other_devices(keep: str):
    """Déconnecte tous les appareils sauf celui-ci."""
    with _lock:
        s = _load()
        _save({t: v for t, v in s.items() if t == keep})


def _downgrade_code_sessions():
    """Quand le propriétaire est enregistré, ceux qui n'avaient que le code deviennent invités."""
    with _lock:
        s = _load()
        for v in s.values():
            if v["via"] == "code":
                v["role"] = "guest"
        _save(s)


# --------------------------------------------------------------------------- #
#  Code de liaison à 6 chiffres (pour connecter ton téléphone en administrateur)
# --------------------------------------------------------------------------- #
_pin: dict = {}


def new_pin() -> dict:
    global _pin
    _pin = {"code": f"{secrets.randbelow(10**6):06d}", "expires": time.time() + 300, "tries": 0}
    return {"pin": _pin["code"], "expires_in": 300}


def use_pin(code: str) -> bool:
    global _pin
    if not _pin or time.time() > _pin["expires"]:
        return False
    if secrets.compare_digest(code.strip(), _pin["code"]):
        _pin = {}  # utilisable une seule fois
        return True
    _pin["tries"] += 1
    if _pin["tries"] >= 5:  # trop d'essais : le code est annulé
        _pin = {}
    return False


# --------------------------------------------------------------------------- #
#  Connexion Google
# --------------------------------------------------------------------------- #
def client_file() -> Path | None:
    """Le fichier d'identifiants OAuth téléchargé depuis Google Cloud (voir README)."""
    for p in [DATA_DIR / "google_client.json", ROOT / "google_client.json",
              *sorted(ROOT.glob("client_secret*.json")), *sorted(DATA_DIR.glob("client_secret*.json"))]:
        if p.is_file():
            return p
    return None


def google_status() -> dict:
    return {"configured": client_file() is not None, "connected": TOKEN_FILE.exists()}


_flows: dict = {}


def google_login_url(redirect_uri: str) -> str:
    from google_auth_oauthlib.flow import Flow
    cf = client_file()
    if not cf:
        raise FileNotFoundError("google_client.json introuvable")
    flow = Flow.from_client_secrets_file(str(cf), scopes=SCOPES, redirect_uri=redirect_uri)
    url, state = flow.authorization_url(access_type="offline", prompt="consent")
    _flows[state] = flow
    return url


def google_callback(state: str, code: str) -> dict:
    """Termine la connexion. Renvoie le profil Google, ou lève PermissionError
    si ce n'est pas le compte du propriétaire."""
    from google.auth.transport.requests import AuthorizedSession
    flow = _flows.pop(state, None)
    if flow is None:
        raise ValueError("Connexion expirée, recommence.")
    flow.fetch_token(code=code)
    creds = flow.credentials
    info = AuthorizedSession(creds).get("https://openidconnect.googleapis.com/v1/userinfo").json()
    if not info.get("email"):
        raise ValueError("Google n'a pas donné l'adresse e-mail du compte.")
    own = owner()
    if own and own["email"].lower() != info["email"].lower():
        raise PermissionError(info["email"])
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    profile = {"email": info["email"], "name": info.get("name", ""),
               "given_name": info.get("given_name", ""), "picture": info.get("picture", ""),
               "since": (own or {}).get("since", time.strftime("%d/%m/%Y"))}
    _set_owner(profile)
    if not own:
        _downgrade_code_sessions()
    return profile


def google_credentials():
    """Identifiants Google valides (rafraîchis si besoin), ou GoogleNotConnected."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    if not TOKEN_FILE.exists():
        raise GoogleNotConnected()
    with _lock:
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE))
        if not creds.valid:
            if not creds.refresh_token:
                raise GoogleNotConnected()
            try:
                creds.refresh(Request())
            except RefreshError as e:
                raise GoogleNotConnected() from e
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return creds


def google_disconnect():
    """Oublie l'accès Google (le propriétaire reste enregistré)."""
    TOKEN_FILE.unlink(missing_ok=True)
