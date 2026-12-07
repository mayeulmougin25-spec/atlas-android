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
import logging
import wave
from pathlib import Path

OPUS_SILENCE = b"\xf8\xff\xfe"
DAVE_MARKER = b"\xfa\xfa"
END_SILENCE = 1.0          # secondes sans paquet = fin de phrase
LOG_MINUTES = 30           # Atlas se souvient de la conversation du salon sur 30 minutes
LOG_LINES = 150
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
    _patch_dave_transitions()
    _patch_decoder()


_patched = set()


def _patch_dave_transitions():
    """discord.py 2.7.1 traite les messages de chiffrement (DAVE) mais n'active jamais les nouvelles clés :
    avec davey 0.2, il faut appeler prepare_transition puis execute_transition. Sans ça, la session reste
    « pas prête » pour toujours et Atlas ne peut rien déchiffrer de ce qu'il entend."""
    if "dave" in _patched:
        return
    import struct
    import discord.gateway as gw
    import discord.voice_state as vsm
    WS = gw.DiscordVoiceWebSocket
    orig_bin = WS.received_binary_message
    orig_msg = WS.received_message
    orig_exec = vsm.VoiceConnectionState._execute_transition

    async def received_binary_message(self, msg: bytes) -> None:
        state = self._connection
        sess = state.dave_session
        op = msg[2]
        if sess is None or op not in (WS.MLS_ANNOUNCE_COMMIT_TRANSITION, WS.MLS_WELCOME):
            return await orig_bin(self, msg)
        self.seq_ack = struct.unpack_from(">H", msg, 0)[0]
        tid = struct.unpack_from(">H", msg, 3)[0]
        try:
            if op == WS.MLS_WELCOME:
                sess.process_welcome(msg[5:])
                prepare = True
            else:
                prepare = sess.process_commit(msg[5:]) is not False
            if prepare:
                sess.prepare_transition(tid, state.dave_protocol_version)
            if tid == 0:
                sess.execute_transition(0)
            else:
                state.dave_pending_transitions[tid] = state.dave_protocol_version
                await self.send_transition_ready(tid)
        except Exception:
            await state._recover_from_invalid_commit(tid)

    async def received_message(self, msg) -> None:
        if msg.get("op") == WS.DAVE_PREPARE_TRANSITION and self._connection.dave_session is not None:
            d = msg.get("d") or {}
            try:
                self._connection.dave_session.prepare_transition(int(d["transition_id"]), int(d["protocol_version"]))
            except Exception:
                pass
        return await orig_msg(self, msg)

    async def _execute_transition(self, transition_id: int) -> None:
        if self.dave_session is not None:
            try:
                self.dave_session.execute_transition(transition_id)
            except Exception:
                pass
        return await orig_exec(self, transition_id)

    WS.received_binary_message = received_binary_message
    WS.received_message = received_message
    vsm.VoiceConnectionState._execute_transition = _execute_transition
    _patched.add("dave")


def _patch_decoder():
    """Un paquet illisible ne doit pas arrêter toute l'écoute : on le remplace par 20 ms de silence."""
    if "decoder" in _patched:
        return
    import discord.opus
    from discord.ext.voice_recv import opus as vro
    orig = vro.PacketDecoder._decode_packet

    def _decode_packet(self, packet):
        try:
            return orig(self, packet)
        except discord.opus.OpusError:
            return packet, b"\x00" * 3840
    vro.PacketDecoder._decode_packet = _decode_packet
    _patched.add("decoder")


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
    """PCM Discord (48 kHz, stéréo, int16) -> mono 16 kHz float32 pour Whisper.
    Rééchantillonnage propre (filtre anti-repliement de FFmpeg/PyAV), puis volume normalisé."""
    import numpy as np
    pcm = pcm[: len(pcm) // 4 * 4]
    try:
        from faster_whisper import decode_audio
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(48000); w.writeframes(pcm)
        buf.seek(0)
        a = decode_audio(buf, sampling_rate=16000).astype(np.float32)
    except Exception:
        a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        a = a[: len(a) // 6 * 6].reshape(-1, 3, 2).mean(axis=(1, 2)) / 32768.0   # secours simple
    peak = float(np.abs(a).max()) if len(a) else 0.0
    if 0.003 < peak < 0.7:                      # voix trop faible : on la remonte (sans saturer)
        a = a * min(0.7 / peak, 8.0)
    return a


def wav_to_pcm(data: bytes) -> bytes:
    with wave.open(io.BytesIO(data)) as w:
        if w.getframerate() != 48000 or w.getnchannels() != 2 or w.getsampwidth() != 2:
            raise RuntimeError("format audio inattendu pour Discord")
        return w.readframes(w.getnframes())


def new_stats() -> dict:
    return {"rtp": 0, "silence": 0, "dave_off": 0, "dave_ok": 0, "dave_fail": 0, "unknown_ssrc": 0,
            "dave_error": "", "audio": 0, "utterances": 0, "too_short": 0, "heard": [], "answered": 0,
            "not_called": 0, "empty": 0, "error": "", "lib_error": ""}


def dave_decryptor(vc, decrypt_rtp, stats: dict | None = None):
    """Ajoute le déchiffrement de bout en bout (DAVE) à celui de voice_recv."""
    import davey
    st = stats if stats is not None else new_stats()

    def decrypt(packet):
        data = decrypt_rtp(packet)
        st["rtp"] += 1
        if data == OPUS_SILENCE:
            st["silence"] += 1
            return data
        sess = getattr(getattr(vc, "_connection", None), "dave_session", None)
        if not sess or not getattr(sess, "ready", False):
            st["dave_off"] += 1
            # Encore chiffré alors que les clés ne sont pas prêtes : illisible, on met du silence
            return OPUS_SILENCE if (sess and data.endswith(DAVE_MARKER)) else data
        uid = vc._get_id_from_ssrc(packet.ssrc)
        if uid is None:
            st["unknown_ssrc"] += 1
            return OPUS_SILENCE if data.endswith(DAVE_MARKER) else data
        try:
            out = sess.decrypt(uid, davey.MediaType.audio, data)
            st["dave_ok"] += 1
            return out
        except Exception as e:
            st["dave_fail"] += 1
            st["dave_error"] = f"{type(e).__name__}: {e}"[:200]
            return OPUS_SILENCE if data.endswith(DAVE_MARKER) else data
    return decrypt


class _LibErrors(logging.Handler):
    """Récupère les erreurs de l'extension d'écoute (sinon invisibles)."""
    def __init__(self, stats):
        super().__init__(logging.WARNING)
        self.stats = stats

    def emit(self, record):
        try:
            msg = record.getMessage()
            if record.exc_info:
                msg += f" ({record.exc_info[0].__name__}: {record.exc_info[1]})"
            self.stats["lib_error"] = msg[:300]
        except Exception:
            pass


class Speaker:
    """Ce qu'une personne est en train de dire."""
    def __init__(self):
        self.chunks: list[bytes] = []
        self.first = 0.0
        self.last = 0.0


# ---------------------------------------------------------------- session vocale
class VoiceSession:
    """Atlas dans un salon vocal : il transcrit TOUT ce qui se dit (pour suivre la conversation)
    et ne répond que quand on l'appelle (ou à tout, s'il est seul avec quelqu'un)."""
    def __init__(self, bot, vc, text_channel, answer):
        self.bot = bot
        self.vc = vc
        self.text_channel = text_channel
        self.answer = answer          # fonction(member, texte, contexte) -> (ok, réponse), dans un thread
        self.loop = asyncio.get_running_loop()
        self.hear_queue: asyncio.Queue = asyncio.Queue(maxsize=40)   # phrases à transcrire
        self.ask_queue: asyncio.Queue = asyncio.Queue(maxsize=3)     # questions pour Atlas
        self.speakers: dict[int, Speaker] = {}
        self.members: dict[int, object] = {}
        self.log: list[tuple[float, str, str]] = []                  # (heure, qui, texte) : la conversation
        self.lock = threading.Lock()
        self.closed = False
        self.tasks: list[asyncio.Task] = []
        self.stats = new_stats()
        self.started = time.time()

    # appelé par voice_recv (thread de réception), un paquet de 20 ms à la fois
    def on_audio(self, user, data):
        if user is None or getattr(user, "bot", False) or self.closed:
            return
        pcm = getattr(data, "pcm", None)
        if not pcm:
            return
        self.stats["audio"] += 1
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
        """Repère la fin des phrases de chacun (plus de paquets depuis END_SILENCE)."""
        while not self.closed:
            await asyncio.sleep(0.1)
            now = time.monotonic()
            done = []
            with self.lock:
                for uid, sp in list(self.speakers.items()):
                    seconds = sum(len(c) for c in sp.chunks) / (48000 * 4)   # 48 kHz, stéréo, 16 bits
                    if now - sp.last > END_SILENCE or seconds > MAX_SPEECH:
                        done.append((self.members[uid], b"".join(sp.chunks), seconds, time.time()))
                        del self.speakers[uid]
            for member, pcm, length, when in done:
                if length < MIN_SPEECH:
                    self.stats["too_short"] += 1
                    continue
                if self.hear_queue.full():          # trop en retard : on lâche la plus ancienne phrase
                    self.hear_queue.get_nowait()
                    self.stats["dropped"] = self.stats.get("dropped", 0) + 1
                self.stats["utterances"] += 1
                self.hear_queue.put_nowait((member, pcm, when))

    def humans(self):
        return [m for m in (self.vc.channel.members if self.vc.channel else []) if not m.bot]

    def remember(self, who: str, text: str, when: float | None = None):
        self.log.append((when or time.time(), who, text))
        cutoff = time.time() - LOG_MINUTES * 60
        self.log = [x for x in self.log if x[0] >= cutoff][-LOG_LINES:]

    def context(self, limit: int = 6000) -> str:
        """La conversation récente, en texte, de la plus ancienne à la plus récente phrase."""
        lines = [f"[{time.strftime('%H:%M', time.localtime(t))}] {who} : {text}" for t, who, text in self.log]
        out, size = [], 0
        for line in reversed(lines):
            size += len(line) + 1
            if size > limit:
                break
            out.append(line)
        return "\n".join(reversed(out))

    def whisper_hints(self) -> tuple[str, str]:
        """Indices pour Whisper : le contexte (qui parle, de quoi) l'aide beaucoup à bien comprendre."""
        names = [m.display_name for m in self.humans()]
        recent = " ".join(text for _, _, text in self.log[-4:])[-400:]
        prompt = (f"Discussion entre amis sur Discord, en français, avec {', '.join(names) or 'des amis'} "
                  f"et Atlas, un assistant vocal. {recent}").strip()
        return prompt, " ".join(["Atlas"] + names)

    async def transcriber(self):
        """Transcrit chaque phrase, la garde dans la conversation, et repère celles pour Atlas."""
        from . import ears
        while not self.closed:
            member, pcm, when = await self.hear_queue.get()
            try:
                audio = pcm48_to_whisper(pcm)
                prompt, hot = self.whisper_hints()
                text = (await asyncio.to_thread(ears.transcribe, audio, prompt, hot)).strip()
                if not text:
                    self.stats["empty"] += 1
                    continue
                self.stats["heard"] = (self.stats["heard"] + [f"{member.display_name} : {text}"])[-4:]
                self.remember(member.display_name, text, when)
                if len(self.humans()) > 1 and not WAKE.search(text):
                    self.stats["not_called"] += 1      # pas pour lui : il le retient sans répondre
                    continue
                if self.ask_queue.full():
                    self.ask_queue.get_nowait()
                self.ask_queue.put_nowait((member, text))
            except Exception as e:
                self.stats["error"] = f"{type(e).__name__}: {e}"[:300]

    async def responder(self):
        while not self.closed:
            member, text = await self.ask_queue.get()
            try:
                self.stats["answered"] += 1
                if LEAVE.search(text):
                    await self.say("Ok, je vous laisse. À plus !")
                    await self.close()
                    return
                ok, reply = await asyncio.to_thread(self.answer, member, text, self.context())
                self.remember("Atlas", reply)
                if self.text_channel is not None:
                    try:
                        await self.text_channel.send(f"🎙️ **{member.display_name}** : {text}\n🤖 **Atlas** : {reply}"[:1990])
                    except Exception:
                        pass
                await self.say(reply)
            except Exception as e:
                self.stats["error"] = f"{type(e).__name__}: {e}"[:300]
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

    async def close(self):
        if self.closed:
            return
        self.closed = True
        for t in self.tasks:
            if t is not asyncio.current_task():
                t.cancel()
        self.log.clear()                           # rien n'est gardé une fois parti
        h = getattr(self, "log_handler", None)
        if h:
            logging.getLogger("discord.ext.voice_recv").removeHandler(h)
        _sessions.pop(self.vc.guild.id, None)
        try:
            self.vc.stop_listening()
        except Exception:
            pass
        try:
            await self.vc.disconnect(force=True)
        except Exception:
            pass

    def start(self):
        self.tasks = [asyncio.create_task(self.watch()), asyncio.create_task(self.transcriber()),
                      asyncio.create_task(self.responder())]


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
    vc._reader.decryptor.decrypt_rtp = dave_decryptor(vc, vc._reader.decryptor.decrypt_rtp, s.stats)
    handler = _LibErrors(s.stats)
    logging.getLogger("discord.ext.voice_recv").addHandler(handler)
    s.log_handler = handler
    s.start()
    _sessions[member.guild.id] = s
    alone = len([m for m in voice.channel.members if not m.bot]) <= 1
    await s.say("Salut, c'est Atlas ! Je t'écoute." if alone else
                "Salut tout le monde, c'est Atlas ! Je suis la conversation pour pouvoir vous aider. "
                "Dites Atlas quand vous voulez me parler.")
    return (f"Je suis dans **{voice.channel.name}** 🎧 " +
            ("Parle-moi normalement." if alone else "À plusieurs, commencez vos phrases par « Atlas ».") +
            " J'écoute toute la conversation du salon pour pouvoir en tenir compte quand on me pose une question "
            "(rien n'est enregistré : j'oublie tout quand je pars). "
            "Dis « !quitter » (ou « Atlas, quitte le vocal ») pour que je parte.")


def _ears_model() -> str:
    from . import ears
    return ears.model_name()


def diagnostic(guild) -> str:
    """Ce qu'Atlas reçoit vraiment en vocal (pour comprendre quand il ne réagit pas)."""
    s = _sessions.get(guild.id) if guild else None
    if not s or s.closed:
        return "Je ne suis pas en vocal. Tape `!vocal` (en étant toi-même en vocal), parle-moi, puis `!diag`."
    st, vc = s.stats, s.vc
    sess = getattr(getattr(vc, "_connection", None), "dave_session", None)
    reader = getattr(vc, "_reader", None)
    humans = [m.display_name for m in vc.channel.members if not m.bot] if vc.channel else []
    lines = [
        f"**Diagnostic vocal** (depuis {int(time.time() - s.started)} s, salon « {vc.channel.name if vc.channel else '?'} »)",
        f"• Personnes : {', '.join(humans) or 'aucune'} → " + ("je réponds à tout" if len(humans) <= 1 else "il faut dire « Atlas »"),
        f"• Chiffrement : mode `{getattr(vc, 'mode', '?')}`, DAVE " + (
            f"actif (v{getattr(sess, 'protocol_version', '?')}, prêt : {getattr(sess, 'ready', '?')})" if sess else "inactif"),
        f"• Paquets reçus : {st['rtp']} (silences {st['silence']}) · DAVE ok {st['dave_ok']} / échecs {st['dave_fail']}"
        f" / sans DAVE {st['dave_off']} / inconnus {st['unknown_ssrc']}",
        f"• Correspondances voix→personne : {len(getattr(vc, '_ssrc_to_id', {}))} · écoute active : "
        f"{bool(reader and reader.is_listening())}",
        f"• Son décodé : {st['audio']} morceaux · phrases : {st['utterances']} (trop courtes {st['too_short']})",
        f"• Compris : {len(s.log)} phrases en mémoire · vides {st['empty']} · pas pour moi {st['not_called']}"
        f" · réponses {st['answered']} · en attente {s.hear_queue.qsize()} · abandonnées (retard) {st.get('dropped', 0)}",
        f"• Modèle de voix : {_ears_model()}",
    ]
    if st["heard"]:
        lines.append("• Dernières phrases comprises : " + " | ".join(f"« {h} »" for h in st["heard"]))
    for k, label in (("dave_error", "Erreur DAVE"), ("lib_error", "Erreur écoute"), ("error", "Erreur")):
        if st[k]:
            lines.append(f"• {label} : `{st[k]}`")
    if reader and getattr(reader, "error", None):
        lines.append(f"• Le lecteur audio s'est arrêté : `{reader.error}`")
    return "\n".join(lines)[:1990]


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
