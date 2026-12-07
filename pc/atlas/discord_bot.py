"""Atlas sur Discord : un bot qui tourne sur le PC et répond aux amis du créateur.

- Il répond quand on le mentionne (@Atlas), quand on répond à un de ses messages, ou en message privé.
- Chaque personne a sa propre conversation, en tant qu'INVITÉ (aucun accès au PC ni aux données du créateur).
- Par défaut, seulement les cerveaux gratuits (qwen2.5 / Mistral) : Claude coûte de l'argent au créateur.
- Limite de messages par personne et par jour.
"""
import asyncio
import datetime
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config
from .config import DATA_DIR, OUTPUT_DIR

SETTINGS_FILE = DATA_DIR / "discord.json"
DEFAULTS = {"enabled": True, "allow_claude": False, "daily_limit": 30}
IDLE_RESET = 45 * 60          # nouvelle conversation après 45 min sans message
PERMISSIONS = 274878024768    # lire/envoyer des messages, fichiers, liens, historique, réactions

state = {"status": "off", "message": "", "bot_name": "", "app_id": "", "servers": 0}
_thread: threading.Thread | None = None
_client = None
_loop: asyncio.AbstractEventLoop | None = None
_lock = threading.Lock()


# ---------------------------------------------------------------- réglages
def token() -> str:
    return os.getenv("DISCORD_BOT_TOKEN", "").strip()


def settings() -> dict:
    try:
        return {**DEFAULTS, **json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))}
    except Exception:
        return dict(DEFAULTS)


def save_settings(**changes) -> dict:
    s = {**settings(), **{k: v for k, v in changes.items() if k in DEFAULTS and v is not None}}
    s["daily_limit"] = max(1, min(int(s["daily_limit"]), 1000))
    SETTINGS_FILE.write_text(json.dumps(s, indent=1), encoding="utf-8")
    return s


def set_token(value: str):
    value = value.strip()
    env = config.ROOT / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    lines = [l for l in lines if not l.strip().startswith("DISCORD_BOT_TOKEN=")]
    lines.append(f"DISCORD_BOT_TOKEN={value}")
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ["DISCORD_BOT_TOKEN"] = value


def invite_url() -> str:
    return (f"https://discord.com/oauth2/authorize?client_id={state['app_id']}"
            f"&scope=bot&permissions={PERMISSIONS}") if state["app_id"] else ""


def status() -> dict:
    return {**state, **settings(), "has_token": bool(token()), "invite": invite_url()}


# ---------------------------------------------------------------- installation
def installed() -> bool:
    try:
        import discord  # noqa: F401
        return True
    except ImportError:
        return False


def _install():
    py = Path(sys.executable)
    py = py.with_name("python.exe") if py.with_name("python.exe").exists() else py
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run([str(py), "-m", "pip", "install", "-q", "discord.py>=2.4"],
                       capture_output=True, text=True, timeout=900, creationflags=flags)
    if r.returncode != 0:
        # Pas de version compilée pour ce Python : on installe la version 100 % Python (sans compilateur)
        env = {**os.environ, **{k: "1" for k in ("AIOHTTP_NO_EXTENSIONS", "MULTIDICT_NO_EXTENSIONS",
                                                  "YARL_NO_EXTENSIONS", "FROZENLIST_NO_EXTENSIONS",
                                                  "PROPCACHE_NO_EXTENSIONS")}}
        r = subprocess.run([str(py), "-m", "pip", "install", "-q", "discord.py>=2.4"],
                           capture_output=True, text=True, timeout=900, creationflags=flags, env=env)
    if r.returncode != 0 or not installed():
        lines = [l for l in (r.stderr or r.stdout).splitlines() if l.strip()]
        raise RuntimeError(f"installation de discord.py impossible avec Python {sys.version.split()[0]} ("
                           + (lines[-1][:200] if lines else "pip") + ")")


# ---------------------------------------------------------------- conversations
class Friend:
    """Une personne sur Discord = un invité d'Atlas, avec sa conversation."""
    def __init__(self, uid: int):
        from .brain import Brain
        self.brain = Brain(user=f"discord-{uid}", role="guest")
        self.brain.ephemeral = True
        self.last = 0.0
        self.day = ""
        self.count = 0


_friends: dict[int, Friend] = {}


def _friend(uid: int) -> Friend:
    f = _friends.get(uid)
    if f is None:
        f = _friends[uid] = Friend(uid)
    if time.time() - f.last > IDLE_RESET:
        f.brain.new_conversation()
        f.brain.ephemeral = True
    return f


def _answer(f: Friend, name: str, place: str, text: str, uploads: list[str]) -> dict:
    s = settings()
    b = f.brain
    b.allow_paid = bool(s["allow_claude"])
    b.extra_prompt = (
        f"\n\nTu es en ce moment sur Discord ({place}). Tu parles à « {name} », un ami de ton créateur, "
        "qui teste Atlas. Réponds comme dans une discussion Discord : naturel, plutôt court, Markdown simple "
        "autorisé (gras, listes, blocs de code), pas de titres. Plusieurs personnes peuvent lire la réponse.")
    r = b.ask(text, uploads)
    if r.get("confirm"):                  # un invité n'a pas d'action sensible : on refuse par sécurité
        r = b.confirm(r["confirm"]["id"], False)
    return r


def _file_path(item: dict) -> Path | None:
    url = item.get("url", "")
    if url.startswith("/files/invites/"):
        p = OUTPUT_DIR / "Invites" / Path(url).name
    elif url.startswith("/files/"):
        p = OUTPUT_DIR / Path(url).name
    else:
        return None
    return p if p.is_file() and p.stat().st_size < 24 * 1024 * 1024 else None


def split_message(text: str, size: int = 1900) -> list[str]:
    parts, cur = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > size:
            if cur:
                parts.append(cur); cur = ""
            parts.append(line[:size]); line = line[size:]
        if len(cur) + len(line) > size:
            parts.append(cur); cur = ""
        cur += line
    if cur.strip():
        parts.append(cur)
    return parts or ["…"]


# ---------------------------------------------------------------- le bot
def _run_bot():
    global _client, _loop
    try:
        if not installed():
            state.update(status="installing", message="J'installe le module Discord (une seule fois)…")
            _install()
        import discord
        from . import attachments

        intents = discord.Intents.default()
        intents.message_content = True
        client = discord.Client(intents=intents)
        _client = client

        @client.event
        async def on_ready():
            info = await client.application_info()
            state.update(status="online", message="", bot_name=str(client.user), app_id=str(info.id),
                         servers=len(client.guilds))

        @client.event
        async def on_guild_join(guild):
            state["servers"] = len(client.guilds)

        @client.event
        async def on_message(msg: "discord.Message"):
            if msg.author.bot or not settings()["enabled"]:
                return
            state["last_seen"] = time.strftime("%H:%M:%S")
            private = msg.guild is None
            mentioned = client.user in msg.mentions
            # On a pu mentionner le rôle « Atlas » créé par Discord au lieu du bot lui-même
            my_roles = [r for r in (msg.guild.me.roles if msg.guild else []) if r.managed or r.name == client.user.name]
            role_hit = [r for r in getattr(msg, "role_mentions", []) if r in my_roles]
            mentioned = mentioned or bool(role_hit)
            replying = False
            if msg.reference and msg.reference.resolved and isinstance(msg.reference.resolved, discord.Message):
                replying = msg.reference.resolved.author.id == client.user.id
            if not (private or mentioned or replying):
                return
            text = msg.content.replace(f"<@{client.user.id}>", "").replace(f"<@!{client.user.id}>", "")
            for r in role_hit:
                text = text.replace(f"<@&{r.id}>", "")
            text = text.strip()
            f = _friend(msg.author.id)

            if text.lower() in ("!nouveau", "!new", "!reset"):
                f.brain.new_conversation(); f.brain.ephemeral = True; f.last = time.time()
                return await msg.reply("C'est noté, on repart de zéro. 🧹", mention_author=False)
            if text.lower() in ("!aide", "!help"):
                return await msg.reply(
                    "Je suis **Atlas**, l'assistant créé par mon créateur. Mentionne-moi ou écris-moi en privé.\n"
                    "• `!nouveau` : nouvelle conversation\n• Envoie une image ou un document pour que je l'analyse\n"
                    "• Demande-moi une image, un document, un tableau…", mention_author=False)

            today = datetime.date.today().isoformat()
            if f.day != today:
                f.day, f.count = today, 0
            limit = settings()["daily_limit"]
            if f.count >= limit:
                return await msg.reply(f"Tu as atteint la limite de {limit} messages pour aujourd'hui. "
                                       "Reviens demain ! 😉", mention_author=False)
            f.count += 1
            f.last = time.time()

            uploads = []
            for a in msg.attachments[:4]:
                if a.size <= 15 * 1024 * 1024:
                    uploads.append(attachments.save_upload(a.filename, await a.read())["id"])
            if not text and not uploads:
                text = "Salut !"
            place = "en message privé" if private else f"sur le serveur « {msg.guild.name} », salon #{msg.channel}"
            async with msg.channel.typing():
                try:
                    r = await asyncio.to_thread(_answer, f, msg.author.display_name, place, text, uploads)
                except Exception as e:
                    r = {"text": f"Oups, j'ai eu un problème : {e}", "files": []}
            files = [p for p in (_file_path(x) for x in r.get("files") or []) if p][:10]
            chunks = split_message(r.get("text") or "…")
            for i, chunk in enumerate(chunks):
                last = i == len(chunks) - 1
                kw = {"files": [discord.File(str(p)) for p in files]} if last and files else {}
                if i == 0:
                    await msg.reply(chunk, mention_author=False, **kw)
                else:
                    await msg.channel.send(chunk, **kw)

        _loop = asyncio.new_event_loop()
        asyncio.set_event_loop(_loop)
        state.update(status="connecting", message="Connexion à Discord…")
        _loop.run_until_complete(client.start(token()))
        state.update(status="off", message="")
    except Exception as e:
        name = type(e).__name__
        if name == "LoginFailure":
            msg = "Discord refuse le jeton du bot : recopie-le depuis le portail développeur (Bot > Reset Token)."
        elif name == "PrivilegedIntentsRequired":
            msg = ("Active « Message Content Intent » dans le portail développeur Discord "
                   "(onglet Bot), puis redémarre le bot.")
        else:
            msg = f"Le bot Discord s'est arrêté : {e}"
        state.update(status="error", message=msg)
    finally:
        _client = None


def start() -> dict:
    global _thread
    with _lock:
        if not token():
            state.update(status="off", message="Aucun jeton de bot enregistré.")
            return status()
        if _thread and _thread.is_alive():
            return status()
        _thread = threading.Thread(target=_run_bot, daemon=True, name="atlas-discord")
        _thread.start()
        time.sleep(0.2)
        return status()


def stop():
    c, loop = _client, _loop
    if c and loop and loop.is_running():
        asyncio.run_coroutine_threadsafe(c.close(), loop)
    if _thread:
        _thread.join(timeout=10)
    state.update(status="off", message="", servers=0)


def restart() -> dict:
    stop()
    return start()


def start_if_configured():
    if token() and settings()["enabled"]:
        start()
