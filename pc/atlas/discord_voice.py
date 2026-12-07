"""Atlas dans un salon vocal Discord : il écoute, comprend (Whisper, sur le PC) et répond à voix haute.

- « !vocal » (ou « @Atlas viens en vocal ») : Atlas rejoint le salon vocal de la personne.
- « !quitter » : il s'en va. Il part tout seul quand il n'y a plus personne.
- Seul avec quelqu'un : il répond à tout. À plusieurs : seulement quand on dit « Atlas ».

Discord chiffre la voix de bout en bout (protocole DAVE) : discord.py sait chiffrer ce qu'Atlas dit,
et on déchiffre ici ce qu'il entend avec la même bibliothèque (davey).
"""
import asyncio
import io
import os
import re
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

OPUS_SILENCE = b"\xf8\xff\xfe"
DAVE_MARKER = b"\xfa\xfa"
END_SILENCE = 0.8          # secondes sans paquet = fin de phrase
MIN_SPEECH = 0.45          # en dessous : bruit, toux…
MAX_SPEECH = 20.0
WAKE = re.compile(r"\b(atlas+e?|atlass?e|attlas)\b", re.I)
JOIN = re.compile(r"^!(vocal|voc|join)\b|\b(viens|venir|rejoins|rejoint|rejoindre|connecte[- ]toi)\b.{0,30}\bvoca", re.I)
LEAVE = re.compile(r"^!(quitter|quit|leave|stop)\b|\b(quitte|sors|pars|d[ée]co(nnecte)?[- ]toi)\b.{0,25}\bvoca", re.I)

_sessions: dict[int, "VoiceSession"] = {}
_whisper_lock = threading.Lock()


# ---------------------------------------------------------------- installation
def installed() -> bool:
    try:
        import davey  # noqa: F401
        import nacl  # noqa: F401
        from discord.ext import voice_recv  # noqa: F401
        return True
    except ImportError:
        return False


def install():
    py = Path(sys.executable)
    py = py.with_name("python.exe") if py.with_name("python.exe").exists() else py
    r = subprocess.run([str(py), "-m", "pip", "install", "-q", "discord.py[voice]>=2.7", "discord-ext-voice-recv"],
                       capture_output=True, text=True, timeout=900,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0 or not installed():
        lines = [l for l in (r.stderr or r.stdout).splitlines() if l.strip()]
        raise RuntimeError(f"installation du vocal impossible avec Python {sys.version.split()[0]} ("
                           + (lines[-1][:200] if lines else "pip") + ")")


def activate():
    """discord.py vérifie PyNaCl et davey une seule fois, quand il est chargé. S'ils ont été installés
    après (pendant qu'Atlas tournait), on lui signale qu'ils sont maintenant là, sans redémarrer."""
    import davey
    import nacl.secret
    import nacl.utils
    import discord.gateway as gw
    import discord.voice_client as vcm
    import discord.voice_state as vsm
    vcm.nacl = nacl
    vcm.has_nacl = True
    vcm.has_dave = True
    vsm.davey = davey
    vsm.has_dave = True
    gw.davey = davey


async def _ears_ready(notify) -> bool:
    from . import ears
    if ears.ready():
        return True
    await notify("J'allume mes oreilles (la première fois, ça peut prendre quelques minutes)… 👂")
    ears.prepare()
    for _ in range(1800):
        if ears.ready():
            return True
        if ears.state.get("status") == "error":
            await notify(ears.state.get("message") or "La reconnaissance vocale n'a pas pu démarrer.")
            return False
        await asyncio.sleep(1)
    return False


# ---------------------------------------------------------------- audio
def pcm48_to_whisper(pcm: bytes):
    """PCM Discord (48 kHz, stéréo, int16) -> mono 16 kHz float32 pour Whisper."""
    import numpy as np
    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    a = a[: len(a) // 6 * 6].reshape(-1, 3, 2).mean(axis=(1, 2))   # stéréo -> mono, 48k -> 16k
    return a / 32768.0


def wav_to_pcm(data: bytes) -> bytes:
    with wave.open(io.BytesIO(data)) as w:
        if w.getframerate() != 48000 or w.getnchannels() != 2 or w.getsampwidth() != 2:
            raise RuntimeError("format audio inattendu pour Discord")
        return w.readframes(w.getnframes())


def dave_decryptor(vc, decrypt_rtp):
    """Ajoute le déchiffrement de bout en bout (DAVE) à celui de voice_recv."""
    import davey

    def decrypt(packet):
        data = decrypt_rtp(packet)
        sess = getattr(getattr(vc, "_connection", None), "dave_session", None)
        if not sess or not getattr(sess, "ready", False) or data == OPUS_SILENCE:
            return data
        uid = vc._get_id_from_ssrc(packet.ssrc)
        if uid is None:
            return OPUS_SILENCE if data.endswith(DAVE_MARKER) else data
        try:
            return sess.decrypt(uid, davey.MediaType.audio, data)
        except Exception:
            return OPUS_SILENCE if data.endswith(DAVE_MARKER) else data
    return decrypt


class Speaker:
    """Ce qu'une personne est en train de dire."""
    def __init__(self):
        self.chunks: list[bytes] = []
        self.first = 0.0
        self.last = 0.0


# ---------------------------------------------------------------- session vocale
class VoiceSession:
    def __init__(self, bot, vc, text_channel, answer):
        self.bot = bot                # module discord_bot (amis, limites…)
        self.vc = vc
        self.text_channel = text_channel
        self.answer = answer          # fonction(member, texte) -> réponse (dans un thread)
        self.loop = asyncio.get_running_loop()
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=3)
        self.speakers: dict[int, Speaker] = {}
        self.members: dict[int, object] = {}
        self.lock = threading.Lock()
        self.closed = False
        self.tasks: list[asyncio.Task] = []

    # appelé par voice_recv (thread de réception), un paquet de 20 ms à la fois
    def on_audio(self, user, data):
        if user is None or getattr(user, "bot", False) or self.closed:
            return
        if self.vc.is_playing():       # Atlas parle : on n'empile pas ce qu'on dit en même temps
            return
        pcm = getattr(data, "pcm", None)
        if not pcm:
            return
        now = time.monotonic()
        with self.lock:
            sp = self.speakers.get(user.id)
            if sp is None:
                sp = self.speakers[user.id] = Speaker()
                sp.first = now
            sp.chunks.append(pcm)
            sp.last = now
            self.members[user.id] = user

    async def watch(self):
        """Repère la fin des phrases (plus de paquets depuis END_SILENCE)."""
        while not self.closed:
            await asyncio.sleep(0.1)
            now = time.monotonic()
            done = []
            with self.lock:
                for uid, sp in list(self.speakers.items()):
                    seconds = sum(len(c) for c in sp.chunks) / (48000 * 4)   # 48 kHz, stéréo, 16 bits
                    if now - sp.last > END_SILENCE or seconds > MAX_SPEECH:
                        done.append((self.members[uid], b"".join(sp.chunks), seconds))
                        del self.speakers[uid]
            for member, pcm, length in done:
                if length >= MIN_SPEECH and not self.queue.full():
                    self.queue.put_nowait((member, pcm))

    async def work(self):
        from . import ears, tts
        while not self.closed:
            member, pcm = await self.queue.get()
            try:
                audio = pcm48_to_whisper(pcm)

                def hear():
                    with _whisper_lock:
                        return ears.transcribe(audio)
                text = (await asyncio.to_thread(hear)).strip()
                if not text:
                    continue
                humans = [m for m in self.vc.channel.members if not m.bot]
                if len(humans) > 1 and not WAKE.search(text):
                    continue                       # à plusieurs : seulement quand on l'appelle
                if LEAVE.search(text):
                    await self.say("Ok, je vous laisse. À plus !")
                    await self.close()
                    return
                ok, reply = await asyncio.to_thread(self.answer, member, text)
                if self.text_channel is not None:
                    try:
                        await self.text_channel.send(f"🎙️ **{member.display_name}** : {text}\n🤖 **Atlas** : {reply}"[:1990])
                    except Exception:
                        pass
                await self.say(reply)
            except Exception as e:
                if self.text_channel is not None:
                    try:
                        await self.text_channel.send(f"⚠️ Problème en vocal : {e}"[:1990])
                    except Exception:
                        pass

    async def say(self, text: str):
        import discord
        from . import tts
        text = re.sub(r"[*_`#>|~]", "", text or "").strip()
        if not text or not self.vc.is_connected():
            return
        wav = await asyncio.to_thread(tts.synthesize, text[:1500], True)
        pcm = wav_to_pcm(wav)
        finished = asyncio.Event()
        while self.vc.is_playing():
            await asyncio.sleep(0.1)
        self.vc.play(discord.PCMAudio(io.BytesIO(pcm)),
                     after=lambda e: self.loop.call_soon_threadsafe(finished.set))
        await finished.wait()
        with self.lock:                            # on oublie ce qui a été capté pendant qu'il parlait
            self.speakers.clear()

    async def close(self):
        if self.closed:
            return
        self.closed = True
        for t in self.tasks:
            t.cancel()
        _sessions.pop(self.vc.guild.id, None)
        try:
            self.vc.stop_listening()
        except Exception:
            pass
        try:
            await self.vc.disconnect(force=True)
        except Exception:
            pass


async def join(member, text_channel, answer) -> str:
    """Fait venir Atlas dans le salon vocal de `member`. Renvoie un message pour le salon écrit."""
    from . import tts
    voice = getattr(member, "voice", None)
    if not voice or not voice.channel:
        return "Rejoins d'abord un salon vocal, puis redis-moi « !vocal ». 🎧"
    if not tts.available():
        return "Je ne peux parler en vocal que si Atlas tourne sur un PC Windows."
    old = _sessions.get(member.guild.id)
    if old and not old.closed:
        if old.vc.channel.id == voice.channel.id:
            return "Je suis déjà là ! 🎧"
        await old.close()

    async def notify(msg):
        await text_channel.send(msg)

    if not installed():
        await notify("J'installe de quoi parler en vocal (une seule fois)…")
        await asyncio.to_thread(install)
    if not await _ears_ready(notify):
        return "Je n'ai pas pu allumer mes oreilles, réessaie dans un moment."

    activate()
    from discord.ext import voice_recv
    vc = await voice.channel.connect(cls=voice_recv.VoiceRecvClient, timeout=30, self_deaf=False)
    s = VoiceSession(None, vc, text_channel, answer)
    vc.listen(voice_recv.BasicSink(s.on_audio))
    vc._reader.decryptor.decrypt_rtp = dave_decryptor(vc, vc._reader.decryptor.decrypt_rtp)
    s.tasks = [asyncio.create_task(s.watch()), asyncio.create_task(s.work())]
    _sessions[member.guild.id] = s
    alone = len([m for m in voice.channel.members if not m.bot]) <= 1
    await s.say("Salut, c'est Atlas ! Je t'écoute." if alone else
                "Salut tout le monde, c'est Atlas ! Dites Atlas quand vous voulez me parler.")
    return (f"Je suis dans **{voice.channel.name}** 🎧 " +
            ("Parle-moi normalement." if alone else "À plusieurs, commencez vos phrases par « Atlas ».") +
            " Dis « !quitter » (ou « Atlas, quitte le vocal ») pour que je parte.")


async def leave(guild) -> str:
    s = _sessions.get(guild.id)
    if not s:
        return "Je ne suis dans aucun salon vocal."
    await s.close()
    return "J'ai quitté le vocal. 👋"


async def on_voice_state_update(member, before, after):
    """Atlas part tout seul quand il n'y a plus personne avec lui."""
    s = _sessions.get(member.guild.id)
    if s and not s.closed and s.vc.channel and not [m for m in s.vc.channel.members if not m.bot]:
        await s.close()


async def close_all():
    for s in list(_sessions.values()):
        await s.close()
