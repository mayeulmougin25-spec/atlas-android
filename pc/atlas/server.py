"""Serveur web d'Atlas : l'interface PC et téléphone passent par ici.

Chaque appareil connecté reçoit un jeton de session (en-tête X-Atlas-Session) :
- administrateur : connecté avec le compte Google du créateur, ou lié avec un code à 6 chiffres ;
- invité : connecté avec le simple code d'accès.
"""

import html
import json
import os
import queue
import secrets
import threading
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import accounts, attachments, config, entrainement, history, updater
from .brain import Brain, warm_up_local
from .tools import GUEST_SUBDIR, events_since

WEB = Path(__file__).parent / "web"
ACCESS_CODE = config.get_access_code()
MAX_UPLOAD = 40 * 1024 * 1024  # 40 Mo
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}

app = FastAPI(title="Atlas")
app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")
brains: dict[str, Brain] = {}  # un cerveau (et un historique) par personne

# Mises à jour automatiques (on attend qu'Atlas ne soit pas en train de répondre)
updater.start_background(busy=lambda: Brain.lock.locked())
from . import ears  # noqa: E402
ears.start_if_installed()
warm_up_local()          # le modèle du PC est prêt avant la première question
from . import voix  # noqa: E402
voix.demarrer()          # « Atlas » et Ctrl + Espace, même fenêtre fermée
from . import discord_bot  # noqa: E402
threading.Thread(target=discord_bot.start_if_configured, daemon=True).start()


# --- Qui est connecté ? -----------------------------------------------------
def _from_token(token: str) -> dict | None:
    s = accounts.get_session(token)
    if s:
        s["token"] = token
    return s


def user(x_atlas_session: str = Header(default=""), x_atlas_code: str = Header(default="")) -> dict:
    s = _from_token(x_atlas_session)
    if s:
        return s
    # Compatibilité : appareil qui envoie directement le code d'accès
    if x_atlas_code and secrets.compare_digest(x_atlas_code, ACCESS_CODE):
        admin = accounts.owner() is None
        return {"role": "admin" if admin else "guest", "via": "code", "token": "",
                "user": "admin" if admin else "invite-code"}
    raise HTTPException(401, "Non connecté")


def user_query(s: str = Query(default="")) -> dict:
    """Pour les images et téléchargements (une balise <img> ne peut pas envoyer d'en-tête)."""
    info = _from_token(s)
    if not info:
        raise HTTPException(401, "Non connecté")
    return info


def admin(u: dict = Depends(user)) -> dict:
    if u["role"] != "admin":
        raise HTTPException(403, "Réservé à l'administrateur d'Atlas")
    return u


def brain_for(u: dict) -> Brain:
    b = brains.get(u["user"])
    if b is None or b.role != u["role"]:
        b = brains[u["user"]] = Brain(u["user"], u["role"])
    return b


def is_local(request: Request) -> bool:
    return bool(request.client and request.client.host in LOCAL_HOSTS)


class ChatIn(BaseModel):
    text: str = ""
    attachments: list[str] = []
    voice: bool = False


class ConfirmIn(BaseModel):
    id: str
    approved: bool


class EngineIn(BaseModel):
    engine: str  # auto | rapide | claude | mistral | local


class CodeIn(BaseModel):
    code: str


# --- Pages -------------------------------------------------------------------
@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


class ListenIn(BaseModel):
    max_wait: float = 8.0


def local_admin(request: Request, u: dict = Depends(admin)) -> dict:
    """Le micro du PC n'est utilisable que depuis le PC lui-même."""
    if not is_local(request):
        raise HTTPException(403, "Le micro du PC ne s'utilise que sur le PC")
    return u


# --- Atlas sur Discord ---------------------------------------------------------
class DiscordIn(BaseModel):
    token: str | None = None
    enabled: bool | None = None
    allow_claude: bool | None = None
    daily_limit: int | None = None


@app.get("/api/discord")
def discord_status(u: dict = Depends(local_admin)):
    from . import discord_bot
    return discord_bot.status()


@app.post("/api/discord")
def discord_update(body: DiscordIn, u: dict = Depends(local_admin)):
    from . import discord_bot
    if body.token is not None and body.token.strip():
        t = body.token.strip()
        if len(t) < 50 or any(c.isspace() for c in t) or t.count(".") < 2:
            raise HTTPException(400, "Ça ne ressemble pas à un jeton de bot Discord (trois parties séparées par des points).")
        discord_bot.set_token(t)
    s = discord_bot.save_settings(enabled=body.enabled, allow_claude=body.allow_claude, daily_limit=body.daily_limit)
    if body.token or body.enabled is not None:
        if s["enabled"]:
            threading.Thread(target=discord_bot.restart, daemon=True).start()
        else:
            threading.Thread(target=discord_bot.stop, daemon=True).start()
    return discord_bot.status()


class TtsIn(BaseModel):
    text: str


@app.post("/api/tts")
def tts_speak(body: TtsIn, u: dict = Depends(user)):
    """Voix de secours fabriquée par Windows (quand celle du navigateur ne marche pas)."""
    from fastapi.responses import Response
    from . import tts
    if not tts.available():
        raise HTTPException(501, "Voix du PC indisponible")
    try:
        return Response(tts.synthesize(body.text), media_type="audio/wav")
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/api/ears")
def ears_status(u: dict = Depends(local_admin)):
    return ears.status()


class EarsModelIn(BaseModel):
    model: str


@app.post("/api/ears/model")
def ears_model(body: EarsModelIn, u: dict = Depends(local_admin)):
    try:
        ears.set_model(body.model)
    except ValueError:
        raise HTTPException(400, "Modèle de voix inconnu")
    return ears.status()


@app.post("/api/ears/prepare")
def ears_prepare(u: dict = Depends(local_admin)):
    ears.prepare()
    return ears.status()


@app.post("/api/listen")
def listen(body: ListenIn, u: dict = Depends(local_admin)):
    """Écoute une phrase au micro du PC (transcrite sur le PC avec Whisper)."""
    return ears.listen(max_wait=min(max(body.max_wait, 1.0), 30.0))


@app.post("/api/listen/cancel")
def listen_cancel(u: dict = Depends(local_admin)):
    ears.cancel()
    return {"ok": True}


@app.get("/live")
def live_page():
    return FileResponse(WEB / "live.html")


class LiveIn(BaseModel):
    text: str = ""
    spontaneous: bool = False


@app.post("/api/live/open")
def live_open(u: dict = Depends(admin)):
    """Ouvre la petite fenêtre Atlas Live, toujours au premier plan."""
    from . import live
    ok = live.open_window(f"http://localhost:{config.PORT}/live")
    return {"ok": ok}


@app.post("/api/live/ask")
def live_ask(body: LiveIn, u: dict = Depends(admin)):
    from . import live
    text = body.text.strip()
    if not text and not body.spontaneous:
        return {"text": ""}
    # Même cerveau que dans la discussion : Haiku de base, Opus ou Fable seulement si on les a choisis
    mode = brain_for(u).mode
    model = (config.CLAUDE_TOP_MODEL if mode == "fable" else config.CLAUDE_MODEL if mode == "claude" else "")
    return live.session(u["user"]).ask(text[:2000], body.spontaneous, model)


@app.post("/api/live/stop")
def live_stop(u: dict = Depends(admin)):
    from . import live
    live.stop(u["user"])
    return {"ok": True}


@app.get("/manifest.json")
def manifest():
    return JSONResponse({
        "name": "Atlas AI", "short_name": "Atlas", "start_url": "/",
        "display": "standalone", "background_color": "#05080f", "theme_color": "#05080f",
        "icons": [
            {"src": "/assets/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/assets/icon-512.png", "sizes": "512x512", "type": "image/png"},
        ],
    })


# --- Connexion ---------------------------------------------------------------
@app.get("/api/public")
def public(request: Request):
    """Infos pour l'écran de connexion (sans être connecté)."""
    return {"has_owner": accounts.owner() is not None,
            "google_configured": accounts.client_file() is not None,
            "is_local": is_local(request)}


@app.post("/api/login")
def login(body: CodeIn):
    """Code d'accès -> invité (ou administrateur tant qu'aucun propriétaire n'existe)."""
    if not secrets.compare_digest(body.code.strip(), ACCESS_CODE):
        raise HTTPException(401, "Code d'accès incorrect")
    role = "admin" if accounts.owner() is None else "guest"
    return {"session": accounts.create_session(role, "code"), "role": role}


@app.post("/api/pair")
def pair(body: CodeIn):
    """Code de liaison à 6 chiffres (affiché sur le PC) -> administrateur."""
    if not accounts.use_pin(body.code):
        raise HTTPException(401, "Code de liaison incorrect ou expiré")
    return {"session": accounts.create_session("admin", "pin"), "role": "admin"}


@app.post("/api/pin")
def make_pin(u: dict = Depends(admin)):
    from . import netinfo
    return {**accounts.new_pin(), **netinfo.addresses(config.PORT)}


@app.post("/api/logout")
def logout(u: dict = Depends(user)):
    if u["token"]:
        accounts.delete_session(u["token"])
    return {"ok": True}


@app.post("/api/logout-others")
def logout_others(u: dict = Depends(admin)):
    accounts.logout_other_devices(u["token"])
    return {"ok": True}


@app.get("/api/whoami")
def whoami(request: Request, u: dict = Depends(user)):
    own = accounts.owner()
    me = {"role": u["role"], "setup": own is None, "is_local": is_local(request),
          "google": accounts.google_status()}
    if u["role"] == "admin" and own:
        me["owner"] = own
    elif own:
        me["creator"] = own.get("given_name") or own.get("name") or ""
    return me


def _page(title: str, message: str, back: str = "/") -> HTMLResponse:
    return HTMLResponse(
        f"""<!DOCTYPE html><meta charset="utf-8"><title>Atlas</title>
<body style="background:#05080f;color:#e2ecf7;font-family:Segoe UI,sans-serif;display:flex;
align-items:center;justify-content:center;height:100vh;margin:0;text-align:center">
<div><img src="/assets/logo_emblem.png" style="width:90px;background:#fff;border-radius:50%;padding:8px">
<h2>{html.escape(title)}</h2><p style="max-width:460px">{message}</p>
<a href="{back}" style="color:#38bdf8">Retour à Atlas</a></div></body>""")


@app.get("/oauth/google/start")
def google_start(request: Request):
    if not is_local(request):
        return _page("Connexion Google", "La connexion Google se fait <b>sur le PC</b> où tourne "
                     "Atlas. Pour ton téléphone, utilise le code de liaison à 6 chiffres.")
    if not accounts.client_file():
        return _page("Google n'est pas encore configuré",
                     "Il manque le fichier <code>google_client.json</code> dans le dossier "
                     "<code>data</code> d'Atlas. Suis la partie « Connecter ton compte Google » du README.")
    return RedirectResponse(accounts.google_login_url(f"http://localhost:{config.PORT}/oauth/google"))


@app.get("/oauth/google")
def google_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    if not is_local(request):
        raise HTTPException(403)
    if error or not code:
        return _page("Connexion annulée", "Tu n'as pas autorisé Atlas. Tu peux réessayer quand tu veux.")
    try:
        profile = accounts.google_callback(state, code)
    except PermissionError as e:
        return _page("Accès refusé", f"Le compte <b>{html.escape(str(e))}</b> n'est pas celui du "
                     "créateur d'Atlas. Connecte-toi avec ton compte Google habituel.")
    except Exception as e:
        return _page("La connexion a échoué", html.escape(str(e)))
    token = accounts.create_session("admin", "google")
    brains.pop("admin", None)
    return HTMLResponse(f"""<!DOCTYPE html><meta charset="utf-8"><script>
localStorage.setItem("atlas_session", {token!r});
localStorage.setItem("atlas_welcome", {profile.get("given_name") or profile.get("name") or ""!r});
location.replace("/");</script>""")


@app.get("/api/version")
def version(u: dict = Depends(user)):
    return {"version": updater.current(), "latest": updater.status.get("latest"),
            "state": updater.status["state"], "message": updater.status["message"]}


@app.post("/api/update")
def update_now(u: dict = Depends(admin)):
    """Cherche et installe une mise à jour (Atlas redémarre tout seul si besoin)."""
    if updater.current() == "dev":
        return {"message": "Copie de développement : pas de mise à jour automatique."}
    threading.Thread(target=updater.check_and_update, kwargs={"busy": lambda: Brain.lock.locked()},
                     daemon=True).start()
    return {"message": "Recherche d'une mise à jour… Si elle existe, Atlas redémarre dans une minute."}


@app.post("/api/shutdown")
def shutdown(request: Request, u: dict = Depends(admin)):
    """Éteint Atlas : depuis le PC, ou depuis le téléphone lié (administrateur)."""
    try:
        from .creations import stop_forge
        stop_forge()
    except Exception:
        pass
    threading.Timer(0.5, os._exit, args=(0,)).start()
    return {"ok": True}


@app.post("/api/google/disconnect")
def google_disconnect(u: dict = Depends(admin)):
    accounts.google_disconnect()
    return {"ok": True}


# --- Fichiers ----------------------------------------------------------------
@app.get("/files/invites/{name}")
def guest_file(name: str, download: bool = False, u: dict = Depends(user_query)):
    p = config.OUTPUT_DIR / GUEST_SUBDIR / Path(name).name
    if not p.is_file():
        raise HTTPException(404, "Fichier introuvable")
    return FileResponse(p, filename=p.name if download else None)


@app.get("/files/{name}")
def created_file(name: str, download: bool = False, u: dict = Depends(user_query)):
    if u["role"] != "admin":
        raise HTTPException(403, "Réservé à l'administrateur")
    p = config.OUTPUT_DIR / Path(name).name
    if not p.is_file():
        raise HTTPException(404, "Fichier introuvable")
    return FileResponse(p, filename=p.name if download else None)


@app.get("/uploads/{name}")
def uploaded_file(name: str, u: dict = Depends(user_query)):
    p = attachments.find(name)  # noms avec une partie aléatoire : impossibles à deviner
    if not p:
        raise HTTPException(404, "Fichier introuvable")
    return FileResponse(p)


@app.post("/api/upload")
async def upload(file: UploadFile = File(...), u: dict = Depends(user)):
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Fichier trop gros (40 Mo maximum)")
    return attachments.save_upload(file.filename, data)


# --- Discussion --------------------------------------------------------------
@app.get("/api/status")
def status(u: dict = Depends(user)):
    b = brain_for(u)
    return {
        "mode": b.forced_engine or config.MODE,
        "engine": b.choose_engine(),
        "claude_model": config.CLAUDE_MODEL,
        "claude_fast_model": config.CLAUDE_FAST_MODEL,
        "claude_top_model": config.CLAUDE_TOP_MODEL,
        "local_model": entrainement.modele_local(),
        "mistral_model": config.MISTRAL_MODEL if config.MISTRAL_API_KEY else config.MISTRAL_LOCAL_MODEL + " (sur ce PC)",
        "mistral_ready": bool(config.MISTRAL_API_KEY or config.MISTRAL_LOCAL_MODEL),
        "chain": b.chain(),
        "claude_ready": config.has_claude_credentials(),
        "conversation_id": b.conv["id"],
        "role": u["role"],
        "deezer_profile": config.DEEZER_PROFILE if u["role"] == "admin" else "",
    }


@app.post("/api/chat")
def chat(body: ChatIn, u: dict = Depends(user)):
    text = body.text.strip()
    if not text and not body.attachments:
        raise HTTPException(400, "Message vide")
    return brain_for(u).ask(text, body.attachments, body.voice)


def _stream(work) -> StreamingResponse:
    """Réponse en direct : une ligne JSON par morceau de texte, puis la réponse complète.
    work(on_event) lance le cerveau ; on_event("delta", texte) ou on_event("reset")."""
    q: queue.Queue = queue.Queue()

    def run():
        try:
            reply = work(lambda kind, text="": q.put({"t": kind, "text": text}))
        except Exception as e:  # le cerveau rattrape déjà presque tout
            reply = {"text": f"Erreur : {e}", "error": True, "actions": [], "files": []}
        q.put({"t": "done", "reply": jsonable_encoder(reply)})

    threading.Thread(target=run, daemon=True, name="atlas-flux").start()

    def lines():
        while True:
            m = q.get()
            yield json.dumps(m, ensure_ascii=False) + "\n"
            if m["t"] == "done":
                break

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/chat-stream")
def chat_stream(body: ChatIn, u: dict = Depends(user)):
    text = body.text.strip()
    if not text and not body.attachments:
        raise HTTPException(400, "Message vide")
    b = brain_for(u)
    return _stream(lambda ev: b.ask(text, body.attachments, body.voice, on_event=ev))


@app.post("/api/confirm")
def confirm(body: ConfirmIn, u: dict = Depends(user)):
    return brain_for(u).confirm(body.id, body.approved)


class MistralKeyIn(BaseModel):
    key: str


@app.post("/api/mistral-key")
def set_mistral_key(body: MistralKeyIn, u: dict = Depends(admin)):
    """Enregistre la clé Mistral dans .env (sans avoir à ouvrir le fichier)."""
    key = body.key.strip()
    if key and (len(key) < 20 or any(c.isspace() for c in key)):
        raise HTTPException(400, "Cette clé ne ressemble pas à une clé Mistral.")
    env = config.ROOT / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    lines = [l for l in lines if not l.strip().startswith("MISTRAL_API_KEY=")]
    lines.append(f"MISTRAL_API_KEY={key}")
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    config.MISTRAL_API_KEY = key
    return {"ok": True, "mistral_ready": bool(key)}


class VoixIn(BaseModel):
    mot_actif: bool | None = None
    raccourci: bool | None = None


@app.get("/api/voix")
def voix_statut(u: dict = Depends(local_admin)):
    return voix.statut()


@app.post("/api/voix")
def voix_regler(body: VoixIn, u: dict = Depends(local_admin)):
    """Commande vocale du PC : écoute du mot « Atlas » et raccourci Ctrl + Espace."""
    return voix.regler(body.mot_actif, body.raccourci)


class DeezerProfileIn(BaseModel):
    profile: str


@app.post("/api/deezer-profile")
def set_deezer_profile(body: DeezerProfileIn, u: dict = Depends(admin)):
    """Enregistre le profil Deezer public dans .env (pour lancer ses playlists à la voix)."""
    from . import tools
    uid, nom = "", ""
    if body.profile.strip():
        try:
            uid, nom = tools.deezer_profile_id(body.profile)
        except ValueError as e:
            raise HTTPException(400, str(e))
    env = config.ROOT / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    lines = [l for l in lines if not l.strip().startswith("ATLAS_DEEZER_PROFILE=")]
    lines.append(f"ATLAS_DEEZER_PROFILE={uid}")
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    config.DEEZER_PROFILE = uid
    return {"ok": True, "id": uid, "name": nom}


class PhoneChatIn(BaseModel):
    text: str
    history: list[tuple[bool, str]] = []   # la conversation du téléphone : (toi ?, texte)
    voice: bool = False
    engine: str = "auto"                   # modèle choisi dans l'appli : auto, local (qwen2.5) ou mistral


phone_brains: dict[str, Brain] = {}


@app.post("/api/phone-chat")
def phone_chat(body: PhoneChatIn, u: dict = Depends(user)):
    """Question simple envoyée par l'appli du téléphone : réponse des modèles gratuits du PC
    (qwen2.5, puis Mistral, puis Claude en dernier recours). La conversation reste celle du
    téléphone : rien n'est ajouté à l'historique du PC."""
    key = u["user"] + ":telephone"
    b = phone_brains.get(key)
    if b is None or b.role != u["role"]:
        b = phone_brains[key] = Brain(key, u["role"])
        b.ephemeral = True
    with Brain.lock:
        b.forced_engine = body.engine if body.engine in ("local", "mistral") else None
        b.new_conversation()
        for mine, text in body.history[-20:]:
            if text.strip():
                b.transcript.append(("user" if mine else "assistant", text))
    return b.ask(body.text.strip() or "Bonjour", [], body.voice)


@app.post("/api/retry")
def retry(body: EngineIn, u: dict = Depends(user)):
    """Refait la dernière réponse avec le cerveau choisi (bouton « Demander à Claude »)."""
    if body.engine not in ("claude", "mistral", "local"):
        raise HTTPException(400, "Choix possibles : claude, mistral, local")
    return brain_for(u).redo(body.engine)


# --- Dark Atlas : modèles locaux sans filtre, en navigation privée (créateur seulement) ---
from . import dark  # noqa: E402
dark.supprimer_crees()   # restes d'une session Dark Atlas fermée sans « Quitter »


class DarkChatIn(BaseModel):
    text: str = ""
    model: str
    attachments: list[str] = []
    voice: bool = False


class DarkPullIn(BaseModel):
    model: str


@app.get("/api/dark")
def dark_statut(u: dict = Depends(admin)):
    return dark.statut()


@app.post("/api/dark/pull")
def dark_pull(body: DarkPullIn, u: dict = Depends(admin)):
    try:
        dark.telecharger(body.model)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return dark.statut()


@app.post("/api/dark/chat-stream")
def dark_chat(body: DarkChatIn, u: dict = Depends(admin)):
    text = body.text.strip()
    if not text and not body.attachments:
        raise HTTPException(400, "Message vide")
    return _stream(lambda ev: dark.demander(u["user"], text[:8000], body.model, on_event=ev,
                                            fichiers=body.attachments, voix=body.voice))


@app.post("/api/dark/confirm")
def dark_confirm(body: ConfirmIn, u: dict = Depends(admin)):
    return dark.confirmer(u["user"], body.id, body.approved)


# Entraînement des modèles gratuits (Dark Atlas, et Atlas avec ?espace=atlas) sur tes exemples


class DarkKeepIn(BaseModel):
    question: str
    answer: str
    model: str = ""
    engine: str = ""


def _espace(espace: str) -> str:
    return "atlas" if espace == "atlas" else "dark"


class UseModelIn(BaseModel):
    model: str = ""


@app.post("/api/train/use")
def train_use(body: UseModelIn, u: dict = Depends(admin)):
    """Atlas utilise le modèle entraîné (ou revient au modèle d'origine avec model vide)."""
    try:
        entrainement.activer(body.model or None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return entrainement.statut("atlas")


class DarkTrainIn(BaseModel):
    base: str
    minutes: float = 60


@app.get("/api/dark/train")
def dark_train_status(espace: str = "dark", u: dict = Depends(admin)):
    return entrainement.statut(_espace(espace))


@app.post("/api/dark/train")
def dark_train(body: DarkTrainIn, u: dict = Depends(admin)):
    try:
        entrainement.demarrer(body.base, max(5.0, min(body.minutes, 600.0)))
        return entrainement.statut(entrainement.espace_de(body.base))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/dark/train/stop")
def dark_train_stop(espace: str = "dark", u: dict = Depends(admin)):
    entrainement.arreter()
    return entrainement.statut(_espace(espace))


@app.post("/api/dark/train/import")
def dark_train_import(espace: str = "dark", u: dict = Depends(admin)):
    try:
        entrainement.importer()
        return entrainement.statut(_espace(espace))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/dark/train/open-folder")
def dark_train_folder(u: dict = Depends(local_admin)):
    entrainement.ouvrir_dossier_import()
    return {"ok": True, "folder": str(entrainement.IMPORTER)}


@app.get("/api/dark/train/colab")
def dark_train_colab(base: str, minutes: float = 60, u: dict = Depends(admin)):
    try:
        data = entrainement.notebook_colab(base, max(5.0, min(minutes, 600.0)))
    except ValueError as e:
        raise HTTPException(400, str(e))
    nom = f"{'Atlas' if entrainement.espace_de(base) == 'atlas' else 'Dark_Atlas'}_{entrainement.BASES[base]['court']}.ipynb"
    return Response(data, media_type="application/x-ipynb+json",
                    headers={"Content-Disposition": f'attachment; filename="{nom}"'})


@app.get("/api/dark/examples")
def dark_examples(espace: str = "dark", u: dict = Depends(admin)):
    return {"exemples": entrainement.exemples(_espace(espace))[::-1]}


@app.post("/api/dark/examples")
def dark_keep(body: DarkKeepIn, espace: str = "dark", u: dict = Depends(admin)):
    # Les réponses de Claude ne servent pas d'exemples : les conditions d'Anthropic interdisent
    # d'utiliser ses réponses pour entraîner d'autres modèles d'IA.
    if body.engine == "claude" or "claude" in body.model.lower():
        raise HTTPException(400, "Les réponses de Claude ne peuvent pas servir à entraîner un autre modèle "
                                 "(conditions d'Anthropic). Garde plutôt des réponses des modèles gratuits, "
                                 "corrigées si besoin, ou écris toi-même la réponse idéale.")
    try:
        return entrainement.garder(body.question, body.answer, body.model, _espace(espace))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/dark/examples/{ex_id}")
def dark_example_delete(ex_id: str, espace: str = "dark", u: dict = Depends(admin)):
    entrainement.supprimer(None if ex_id == "tous" else ex_id, _espace(espace))
    return {"ok": True}


@app.post("/api/dark/forget")
def dark_forget(u: dict = Depends(admin)):
    dark.oublier(u["user"])
    return {"ok": True}


@app.post("/api/engine")
def set_engine(body: EngineIn, u: dict = Depends(user)):
    if body.engine not in ("auto", "rapide", "claude", "mistral", "local", "fable"):
        raise HTTPException(400, "Choix possibles : auto, rapide, claude, mistral, local, fable")
    b = brain_for(u)
    with Brain.lock:
        b.forced_engine = None if body.engine == "auto" else body.engine
    return status(u)


# --- Synchronisation avec le téléphone (même compte = même historique et même mémoire) ---
class SyncConvIn(BaseModel):
    id: str
    title: str = ""
    updated: float
    messages: list[dict] = []


class ProfileIn(BaseModel):
    text: str
    updated: float = 0


class SyncMemoryIn(BaseModel):
    facts: list[str]
    updated: float


@app.get("/api/sync/state")
def sync_state(u: dict = Depends(user)):
    # Les conversations des projets restent sur le PC (le téléphone les ouvre à distance)
    return {"items": [c for c in history.list_all(u["user"]) if not c.get("project")],
            "deleted": history.deleted()}


@app.get("/api/sync/conversation/{conv_id}")
def sync_get(conv_id: str, u: dict = Depends(user)):
    conv = history.load(conv_id)
    if conv is None or conv.get("owner", "admin") != u["user"]:
        raise HTTPException(404, "Conversation introuvable")
    return conv


@app.put("/api/sync/conversation")
def sync_put(body: SyncConvIn, u: dict = Depends(user)):
    if not body.id or not all(c.isalnum() or c == "-" for c in body.id):
        raise HTTPException(400, "Identifiant invalide")
    old = history.load(body.id)
    if old and old.get("owner", "admin") != u["user"]:
        raise HTTPException(403, "Conversation d'un autre compte")
    if old and old.get("updated", 0) >= body.updated:
        return {"ok": True, "kept": "pc"}
    conv = {"id": body.id, "title": body.title or history.make_title(
                next((m.get("text", "") for m in body.messages if m.get("role") == "user"), "")),
            "created": (old or {}).get("created", body.updated), "owner": u["user"],
            "updated": body.updated, "messages": body.messages}
    if not history.store(conv):
        return {"ok": True, "kept": "deleted"}
    # Si cette conversation est ouverte sur le PC, il la recharge
    with Brain.lock:
        for b in brains.values():
            if b.user == u["user"] and b.conv["id"] == body.id:
                b.load_conversation(body.id)
    return {"ok": True}


@app.post("/api/sync/memory")
def sync_memory(body: SyncMemoryIn, u: dict = Depends(admin)):
    """Mémoire d'Atlas : la version la plus récente gagne (téléphone ou PC)."""
    from .tools import MEMORY_FILE, load_memory
    pc_updated = MEMORY_FILE.stat().st_mtime if MEMORY_FILE.exists() else 0
    if body.updated > pc_updated + 1:
        facts = [f.strip() for f in body.facts if f.strip()][:500]
        MEMORY_FILE.write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8")
        os.utime(MEMORY_FILE, (body.updated, body.updated))
    return {"facts": load_memory(), "updated": MEMORY_FILE.stat().st_mtime if MEMORY_FILE.exists() else 0}


# --- Fiche profil « À propos de moi » (une par utilisateur) -------------------
@app.get("/api/profile")
def get_profile(u: dict = Depends(user)):
    from . import profile
    return profile.get(u["user"])


@app.put("/api/profile")
def put_profile(body: ProfileIn, u: dict = Depends(user)):
    from . import profile
    return profile.set(u["user"], body.text)


@app.post("/api/sync/profile")
def sync_profile(body: ProfileIn, u: dict = Depends(user)):
    """Synchro téléphone ↔ PC : la version la plus récente gagne."""
    from . import profile
    cur = profile.get(u["user"])
    if body.updated > cur["updated"] + 1:
        cur = profile.set(u["user"], body.text, body.updated)
    return cur


# --- Historique (chacun ne voit que ses conversations) ------------------------
@app.get("/api/conversations")
def conversations(u: dict = Depends(user)):
    b = brain_for(u)
    return {"current": b.conv["id"], "current_updated": b.conv.get("updated", 0),
            "items": history.list_all(u["user"])}


@app.post("/api/conversations/new")
def new_conversation(u: dict = Depends(user)):
    b = brain_for(u)
    with Brain.lock:
        b.new_conversation()
    return {"id": b.conv["id"]}


@app.get("/api/conversations/current")
def current_conversation(u: dict = Depends(user)):
    return brain_for(u).conv


@app.post("/api/conversations/{conv_id}/open")
def open_conversation(conv_id: str, u: dict = Depends(user)):
    b = brain_for(u)
    with Brain.lock:
        conv = b.load_conversation(conv_id)
    if conv is None:
        raise HTTPException(404, "Conversation introuvable")
    return conv


# --- Dépenses de l'API Claude (estimation) ---------------------------------------
from . import depenses  # noqa: E402


@app.get("/api/depenses")
def get_depenses(u: dict = Depends(admin)):
    return depenses.resume()


class DepensesTelIn(BaseModel):
    mois: str
    usd: float = 0.0
    messages: int = 0
    par_modele: dict[str, float] = {}


@app.post("/api/depenses/telephone")
def post_depenses(body: DepensesTelIn, u: dict = Depends(admin)):
    depenses.telephone(body.mois, body.usd, body.messages, body.par_modele)
    return {"ok": True}


class RenameIn(BaseModel):
    title: str


@app.post("/api/conversations/{conv_id}/rename")
def rename_conversation(conv_id: str, body: RenameIn, u: dict = Depends(user)):
    title = " ".join(body.title.split())[:80]
    if not title:
        raise HTTPException(400, "Le nom ne peut pas être vide")
    with Brain.lock:
        conv = history.load(conv_id)
        if conv is None or conv.get("owner", "admin") != u["user"]:
            raise HTTPException(404, "Conversation introuvable")
        conv["title"] = title
        history.save(conv)                 # nouvelle date : le téléphone récupère le nouveau nom
        for b in brains.values():          # conversation ouverte : on garde le nom en mémoire aussi
            if b.user == u["user"] and b.conv.get("id") == conv_id:
                b.conv["title"] = title
                b.conv["updated"] = conv["updated"]
    return {"ok": True, "title": title}


@app.delete("/api/conversations/{conv_id}")
def delete_conversation(conv_id: str, u: dict = Depends(user)):
    b = brain_for(u)
    with Brain.lock:
        conv = history.load(conv_id)
        if conv and conv.get("owner", "admin") == u["user"]:
            history.delete(conv_id)
        if b.conv["id"] == conv_id:
            b.new_conversation()
    return {"ok": True, "current": b.conv["id"]}


# --- Projets et Atlas Code ------------------------------------------------------
from . import projects  # noqa: E402


class ProjectIn(BaseModel):
    name: str = ""
    instructions: str = ""
    kind: str = "chat"


class ProjectEdit(BaseModel):
    name: str | None = None
    instructions: str | None = None


def own_project(pid: str, u: dict) -> dict:
    p = projects.get(pid)
    if not p or p.get("owner") != u["user"]:
        raise HTTPException(404, "Projet introuvable")
    if p.get("kind") == "code" and u["role"] != "admin":
        raise HTTPException(403, "Atlas Code est réservé à l'administrateur")
    return p


def project_view(p: dict, u: dict) -> dict:
    convs = [c for c in history.list_all(u["user"]) if c.get("project") == p["id"]]
    return {**p, "files": projects.files(p["id"]), "conversations": convs}


@app.get("/api/projects")
def list_projects(kind: str = "chat", u: dict = Depends(user)):
    if kind == "code" and u["role"] != "admin":
        return []
    counts: dict[str, int] = {}
    for c in history.list_all(u["user"]):
        if c.get("project"):
            counts[c["project"]] = counts.get(c["project"], 0) + 1
    return [{**p, "conversations": counts.get(p["id"], 0), "files": len(projects.files(p["id"]))}
            for p in projects.list_all(u["user"], kind)]


@app.post("/api/projects")
def create_project(body: ProjectIn, u: dict = Depends(user)):
    if body.kind == "code" and u["role"] != "admin":
        raise HTTPException(403, "Atlas Code est réservé à l'administrateur")
    return projects.create(u["user"], body.name, body.instructions, body.kind)


@app.get("/api/projects/{pid}")
def get_project(pid: str, u: dict = Depends(user)):
    return project_view(own_project(pid, u), u)


@app.put("/api/projects/{pid}")
def edit_project(pid: str, body: ProjectEdit, u: dict = Depends(user)):
    own_project(pid, u)
    return project_view(projects.update(pid, body.name, body.instructions), u)


@app.delete("/api/projects/{pid}")
def delete_project(pid: str, u: dict = Depends(user)):
    own_project(pid, u)
    b = brain_for(u)
    with Brain.lock:
        for c in history.list_all(u["user"]):
            if c.get("project") == pid:
                history.delete(c["id"])
        if b.conv.get("project") == pid:
            b.new_conversation()
        projects.delete(pid)
    return {"ok": True}


@app.post("/api/projects/{pid}/files")
async def add_project_file(pid: str, file: UploadFile = File(...), u: dict = Depends(user)):
    own_project(pid, u)
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Fichier trop gros (40 Mo maximum)")
    return projects.add_file(pid, file.filename, data)


@app.delete("/api/projects/{pid}/files/{name}")
def remove_project_file(pid: str, name: str, u: dict = Depends(user)):
    own_project(pid, u)
    projects.remove_file(pid, name)
    return {"ok": True}


@app.post("/api/projects/{pid}/new")
def new_project_conversation(pid: str, u: dict = Depends(user)):
    own_project(pid, u)
    b = brain_for(u)
    with Brain.lock:
        b.new_conversation(project=pid)
    return {"id": b.conv["id"], "project": pid}


@app.post("/api/projects/{pid}/open-folder")
def open_project_folder(pid: str, u: dict = Depends(admin)):
    p = own_project(pid, u)
    if not p.get("folder"):
        raise HTTPException(400, "Ce projet n'a pas de dossier")
    from .tools import _start
    _start(p["folder"])
    return {"ok": True}


# Le téléphone discute dans un projet ou Atlas Code : c'est le PC qui répond
class RemoteIn(BaseModel):
    text: str = ""
    conversation_id: str = ""
    project: str = ""


remote_brains: dict[str, Brain] = {}


def remote_brain(u: dict) -> Brain:
    key = u["user"] + ":distant"
    if key not in remote_brains:
        remote_brains[key] = Brain(user=u["user"], role=u["role"])
    return remote_brains[key]


@app.post("/api/remote/chat")
def remote_chat(body: RemoteIn, u: dict = Depends(user)):
    b = remote_brain(u)
    with Brain.lock:
        if body.conversation_id:
            if b.conv["id"] != body.conversation_id and b.load_conversation(body.conversation_id) is None:
                raise HTTPException(404, "Conversation introuvable")
        elif body.project:
            own_project(body.project, u)
            b.new_conversation(project=body.project)
    reply = b.ask(body.text.strip() or "Bonjour")
    reply["conversation_id"] = b.conv["id"]
    return reply


class RemoteConfirmIn(BaseModel):
    id: str
    approved: bool


@app.post("/api/remote/confirm")
def remote_confirm(body: RemoteConfirmIn, u: dict = Depends(user)):
    b = remote_brain(u)
    reply = b.confirm(body.id, body.approved)
    reply["conversation_id"] = b.conv["id"]
    return reply


@app.post("/api/reset")
def reset(u: dict = Depends(user)):
    return new_conversation(u)


@app.get("/api/events")
def events(since: int = 0, u: dict = Depends(user)):
    # Les rappels appartiennent à l'administrateur
    return events_since(since) if u["role"] == "admin" else []
