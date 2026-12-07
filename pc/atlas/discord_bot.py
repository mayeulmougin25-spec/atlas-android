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
COMMANDS = {"!aide", "!help", "!nouveau", "!new", "!reset", "!vocal", "!voc", "!join", "!quitter", "!quit", "!leave", "!diag"}
IDLE_RESET = 45 * 60          # nouvelle conversation après 45 min sans message
PERMISSIONS = 274881170496    # messages, fichiers, liens, historique, réactions + vocal (se connecter, parler)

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


def _answer(f: Friend, name: str, place: str, text: str, uploads: list[str], voice: bool = False,
            context: str = "") -> dict:
    s = settings()
    b = f.brain
    b.allow_paid = bool(s["allow_claude"])
    if voice:
        b.extra_prompt = (
            f"\n\nTu es en ce moment dans un salon VOCAL Discord ({place}), avec des amis de ton créateur. "
            f"C'est « {name} » qui vient de parler. Ta réponse sera lue à voix haute dans le salon : "
            "une à trois phrases courtes et naturelles, comme à l'oral, sans listes, sans Markdown, sans émojis. "
            "Ce qu'il dit a été transcrit automatiquement : s'il y a une faute bizarre, devine le sens.")
        if context:
            b.extra_prompt += (
                "\n\nVoici ce qui s'est dit récemment dans le salon vocal (transcription automatique, de la plus "
                "ancienne à la plus récente phrase ; il peut y avoir des erreurs de transcription). Sers-t'en pour "
                "comprendre de quoi on parle et répondre en tenant compte de la discussion (par exemple pour "
                "résumer, trancher un débat, retrouver ce que quelqu'un a dit) :\n" + context)
    else:
        b.extra_prompt = (
            f"\n\nTu es en ce moment sur Discord ({place}). Tu parles à « {name} », un ami de ton créateur, "
            "qui teste Atlas. Réponds comme dans une discussion Discord : naturel, plutôt court, Markdown simple "
            "autorisé (gras, listes, blocs de code), pas de titres. Plusieurs personnes peuvent lire la réponse.")
    r = b.ask(text, uploads, voice)
    if r.get("confirm"):                  # un invité n'a pas d'action sensible : on refuse par sécurité
        r = b.confirm(r["confirm"]["id"], False)
    return r


def _take_turn(uid: int) -> bool:
    """Compte un message dans la limite du jour. False si la limite est atteinte."""
    f = _friend(uid)
    today = datetime.date.today().isoformat()
    if f.day != today:
        f.day, f.count = today, 0
    if f.count >= settings()["daily_limit"]:
        return False
    f.count += 1
    f.last = time.time()
    return True


def voice_answer(member, text: str, context: str = "") -> tuple[bool, str]:
    """Réponse à une phrase entendue en vocal (appelée dans un thread)."""
    if not _take_turn(member.id):
        return False, f"{member.display_name}, tu as atteint ta limite de messages pour aujourd'hui."
    place = f"serveur « {member.guild.name} », salon vocal « {member.voice.channel.name if member.voice and member.voice.channel else '?'} »"
    r = _answer(_friends[member.id], member.display_name, place, text, [], voice=True, context=context)
    return True, r.get("text") or "…"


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
        from . import discord_voice as dv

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
        async def on_voice_state_update(member, before, after):
            await dv.on_voice_state_update(member, before, after)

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
            first = (msg.content.strip().split() or [""])[0].lower()
            if not (private or mentioned or replying or first in COMMANDS):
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
                    "• `!nouveau` : nouvelle conversation\n"
                    "• `!vocal` : je viens dans ton salon vocal pour discuter à voix haute (`!quitter` pour que je parte)\n• Envoie une image ou un document pour que je l'analyse\n"
                    "• Demande-moi une image, un document, un tableau…", mention_author=False)

            if msg.guild and dv.JOIN.search(text):
                try:
                    out = await dv.join(msg.author, msg.channel, voice_answer)
                except Exception as e:
                    out = f"Je n'arrive pas à rejoindre le vocal : {e}"
                return await msg.reply(out, mention_author=False)
            if text.lower().startswith("!diag"):
                return await msg.reply(dv.diagnostic(msg.guild), mention_author=False)
            if msg.guild and dv.LEAVE.search(text):
                return await msg.reply(await dv.leave(msg.guild), mention_author=False)

            if not _take_turn(msg.author.id):
                return await msg.reply(f"Tu as atteint la limite de {settings()['daily_limit']} messages pour "
                                       "aujourd'hui. Reviens demain ! 😉", mention_author=False)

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
        from . import discord_voice
        try:
            asyncio.run_coroutine_threadsafe(discord_voice.close_all(), loop).result(timeout=5)
        except Exception:
            pass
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
