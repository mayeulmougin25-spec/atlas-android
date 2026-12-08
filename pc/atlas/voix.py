"""Commande vocale du PC, même quand la fenêtre d'Atlas est fermée.

- « Atlas » : le mot d'activation est guetté en arrière-plan par Vosk (léger, sans internet),
  puis ta demande est transcrite par Whisper (les « oreilles » d'Atlas, voir ears.py).
- Ctrl + Espace : parler à Atlas depuis n'importe quelle appli ou jeu.
- Une petite bulle en bas de l'écran montre « Je t'écoute… » puis la réponse, qu'Atlas lit à voix haute.
Les réglages sont gardés dans data/voix.json.
"""

import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import config, ears, tts
from .config import DATA_DIR

IS_WINDOWS = os.name == "nt"
FICHIER = DATA_DIR / "voix.json"
MODELES = DATA_DIR / "modeles"
VOSK_NOM = "vosk-model-small-fr-0.22"
VOSK_URL = f"https://alphacephei.com/vosk/models/{VOSK_NOM}.zip"
CONF_MIN = 0.92
RATE = 16000

# « atlas » + des mots courants qui « absorbent » les autres paroles (sinon tout ressemble à « atlas »)
GRAMMAR = json.dumps(sorted(set([
    "atlas", "ok atlas", "[unk]",
    "à", "la", "le", "les", "las", "là", "a", "as", "un", "une", "de", "des", "du", "et", "est",
    "il", "elle", "on", "je", "tu", "nous", "vous", "ils", "ça", "ce", "qui", "que", "quoi",
    "pas", "plus", "oui", "non", "bon", "bah", "alors", "voilà", "salut", "merci", "attends",
    "allez", "classe", "glace", "place", "tasse", "atlantique", "atelier", "attaque",
    "à la", "allô", "hélas", "lasse", "tas", "ta", "tes", "toi", "moi", "là-bas", "matelas",
    "palace", "atlas ok", "chat", "va", "fait", "faire", "dit", "dire", "vois", "voir", "bien",
    "très", "trop", "aussi", "mais", "donc", "car", "avec", "pour", "dans", "sur", "comme",
])), ensure_ascii=False)

etat = {
    "phase": "repos",          # repos | prepare | ecoute | reflechit | parle
    "mot": "off",              # off | installation | pret | erreur  (écoute du mot « Atlas »)
    "message": "",             # message pour l'utilisateur (installation, erreur…)
    "entendu": "",
    "reponse": "",
    "raccourci_ok": None,      # Ctrl + Espace enregistré auprès de Windows ?
}
_reglages = {"mot_actif": False, "raccourci": True}
_session_lock = threading.Lock()
_stop_parole = threading.Event()
_vosk_model = None
_bulle = None


# --------------------------------------------------------------------------- #
#  Réglages
# --------------------------------------------------------------------------- #
def _charger():
    try:
        _reglages.update(json.loads(FICHIER.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass


def _sauver():
    FICHIER.write_text(json.dumps(_reglages), encoding="utf-8")


def statut() -> dict:
    return {**etat, **_reglages, "windows": IS_WINDOWS}


def regler(mot_actif: bool | None = None, raccourci: bool | None = None) -> dict:
    if mot_actif is not None:
        _reglages["mot_actif"] = bool(mot_actif)
        etat["mot"] = "off" if not mot_actif else etat["mot"] if etat["mot"] == "pret" else "installation"
        _demarrage_windows(bool(mot_actif))
    if raccourci is not None:
        _reglages["raccourci"] = bool(raccourci)
        if _bulle:
            _bulle.raccourci(bool(raccourci))
    _sauver()
    return statut()


def _demarrage_windows(actif: bool):
    """Pour que « Atlas » marche dès l'allumage du PC : Atlas démarre sans fenêtre avec Windows."""
    if not IS_WINDOWS:
        return
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"
    lnk = startup / "Atlas AI (voix).lnk"
    if not startup.is_dir():
        return
    if not actif:
        lnk.unlink(missing_ok=True)
        return
    if lnk.exists():
        return
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    q = lambda s: str(s).replace("'", "''")  # noqa: E731
    ps = (f"$s=New-Object -ComObject WScript.Shell; $l=$s.CreateShortcut('{q(lnk)}'); $l.TargetPath='{q(pyw)}'; "
          f"$l.Arguments='main.py --app --sans-fenetre'; $l.WorkingDirectory='{q(config.ROOT)}'; "
          f"$l.Description='Atlas écoute « Atlas » et Ctrl + Espace'; $l.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


# --------------------------------------------------------------------------- #
#  Une demande vocale complète : écouter -> réfléchir -> répondre à voix haute
# --------------------------------------------------------------------------- #
def declencher(source: str = "raccourci"):
    """Appelé par Ctrl + Espace ou par le mot « Atlas »."""
    phase = etat["phase"]
    if phase == "ecoute" and source == "raccourci":      # 2e appui : on annule
        ears.cancel()
        return
    if phase in ("reflechit", "prepare"):
        return
    if phase == "parle":                                   # on coupe la parole et on réécoute
        _stop_parole.set()
        libre = _session_lock.acquire(timeout=3)
    else:
        libre = _session_lock.acquire(blocking=False)
    if not libre:
        return
    threading.Thread(target=_session, daemon=True, name="atlas-voix").start()


def _afficher(phase: str, message: str = "", entendu: str | None = None, reponse: str | None = None):
    etat.update(phase=phase, message=message)
    if entendu is not None:
        etat["entendu"] = entendu
    if reponse is not None:
        etat["reponse"] = reponse
    if _bulle:
        _bulle.montrer()


def _cacher_apres(secondes: float):
    if _bulle:
        _bulle.cacher_dans(secondes)


def _session():
    try:
        if not ears.ready():
            ears.prepare()
            _afficher("prepare", ears.state.get("message") or "Je prépare la reconnaissance vocale…", "", "")
            t0 = time.time()
            while not ears.ready() and ears.state.get("status") != "error" and time.time() - t0 < 1800:
                etat["message"] = ears.state.get("message") or etat["message"]
                if _bulle:
                    _bulle.montrer()
                time.sleep(1)
            if not ears.ready():
                _afficher("repos", ears.state.get("message") or "La reconnaissance vocale n'a pas pu démarrer.", "", "")
                _cacher_apres(8)
                return
        texte = _ecouter("Je t'écoute…")
        if texte is None:
            return
        _afficher("reflechit", "Réflexion…", texte, "")
        from .server import brain_for                    # ici pour éviter une importation circulaire
        b = brain_for({"user": "admin", "role": "admin"})
        parole = _Parole()

        def en_direct(kind: str, morceau: str = ""):
            """La réponse s'affiche dans la bulle et Atlas parle dès la première phrase."""
            if kind == "reset":
                parole.oublier()
                etat["reponse"] = ""
            elif kind == "delta":
                etat["phase"], etat["message"] = "parle", ""
                etat["reponse"] += morceau
                parole.ajouter(morceau)
            if _bulle:
                _bulle.montrer()

        etat["reponse"] = ""
        rep = b.ask(texte, None, True, on_event=en_direct)
        parole.finir()                                     # on attend la fin des phrases déjà lancées
        en_direct_ok = parole.a_parle and not rep.get("confirm") and not rep.get("error")
        for _ in range(3):                                 # actions sensibles : « Je confirme ? »
            conf = rep.get("confirm")
            if not conf:
                break
            _afficher("parle", "", None, rep.get("text", "") + " Je confirme ?")
            _parler(rep.get("text", "") + " Je confirme ?")
            oui = _ecouter("Oui ou non ?")
            ok = bool(oui and re.search(r"\b(oui|ouais|ok|okay|vas-y|confirme|d'accord|carrément)\b", oui, re.I))
            _afficher("reflechit", "Réflexion…", oui or "", "")
            rep = b.confirm(conf["id"], ok)
            en_direct_ok = False
        reponse = (rep.get("text") or "").strip() or "C'est fait."
        _afficher("parle", "", None, reponse)
        if not en_direct_ok:
            _parler(reponse)          # réponse qui n'est pas arrivée en direct
        _afficher("repos", "")
        _cacher_apres(7)
    except Exception as e:
        _afficher("repos", f"Oups : {e}", None, "")
        _cacher_apres(8)
    finally:
        _session_lock.release()


def _ecouter(invite: str) -> str | None:
    _afficher("ecoute", invite, "" if invite.startswith("Je t") else None, "" if invite.startswith("Je t") else None)
    _bip()
    r = ears.listen(max_wait=7, max_len=25)
    if r.get("error"):
        _afficher("repos", r["error"])
        _cacher_apres(8)
        return None
    texte = (r.get("text") or "").strip()
    if not texte:
        _afficher("repos", "Je n'ai rien entendu.")
        _cacher_apres(2)
        return None
    return texte


def _bip():
    if IS_WINDOWS:
        try:
            import winsound
            winsound.Beep(880, 90)
        except Exception:
            pass


def _nettoyer(texte: str) -> str:
    t = re.sub(r"```.*?```", " (voir le code dans Atlas) ", texte, flags=re.S)
    t = re.sub(r"[*_#`>|]+", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


class _Parole:
    """Dit la réponse phrase par phrase pendant qu'elle arrive (au lieu d'attendre la fin)."""
    FIN = re.compile(r"[.!?…:;]\s+|\n+")

    def __init__(self):
        self.tampon = ""
        self.a_parle = False        # au moins une phrase est partie en direct
        self.file: queue.Queue = queue.Queue()
        _stop_parole.clear()
        self.fil = threading.Thread(target=self._boucle, daemon=True, name="atlas-parole")
        self.fil.start()

    def ajouter(self, morceau: str):
        self.tampon += morceau
        while True:
            # une phrase complète d'au moins 25 caractères (évite de hacher « Ok. » etc.)
            m = next((m for m in self.FIN.finditer(self.tampon) if m.end() >= 25), None)
            if not m:
                return
            phrase, self.tampon = self.tampon[:m.end()], self.tampon[m.end():]
            self._dire(phrase)

    def oublier(self):
        """Le cerveau repart de zéro (outil utilisé, cerveau de secours) : la vraie réponse suit."""
        self.tampon = ""
        self.a_parle = False

    def _dire(self, phrase: str):
        phrase = _nettoyer(phrase)
        if phrase:
            self.a_parle = True
            self.file.put(phrase)

    def finir(self):
        if self.a_parle:
            self._dire(self.tampon)
        self.tampon = ""
        self.file.put(None)
        self.fil.join()

    def _boucle(self):
        while (phrase := self.file.get()) is not None:
            if not _stop_parole.is_set():
                _parler(phrase, nettoye=True, remise=False)


def _parler(texte: str, nettoye: bool = False, remise: bool = True):
    """Lit la réponse à voix haute (voix de Windows). Ctrl + Espace coupe la parole."""
    if remise:
        _stop_parole.clear()
    if not IS_WINDOWS or not tts.available():
        return
    import wave
    import winsound
    try:
        audio = tts.synthesize((texte if nettoye else _nettoyer(texte))[:tts.MAX_CHARS])
    except Exception:
        return
    chemin = Path(tempfile.gettempdir()) / "atlas_voix.wav"
    chemin.write_bytes(audio)
    try:
        with wave.open(str(chemin)) as w:
            duree = w.getnframes() / float(w.getframerate() or 1)
    except Exception:
        duree = 10.0
    winsound.PlaySound(str(chemin), winsound.SND_FILENAME | winsound.SND_ASYNC)
    fin = time.time() + duree + 0.3
    while time.time() < fin:
        if _stop_parole.is_set():
            winsound.PlaySound(None, 0)
            break
        time.sleep(0.1)


# --------------------------------------------------------------------------- #
#  Le mot « Atlas » (Vosk, en arrière-plan)
# --------------------------------------------------------------------------- #
def _python() -> Path:
    py = Path(sys.executable)
    return py.with_name("python.exe") if py.with_name("python.exe").exists() else py


def _preparer_mot():
    """Installe Vosk et son petit modèle français (~40 Mo), une seule fois."""
    global _vosk_model
    if _vosk_model is not None:
        return
    etat.update(mot="installation", message="J'installe l'écoute du mot « Atlas » (une seule fois)…")
    if not ears.installed():                    # sounddevice et numpy viennent avec les oreilles
        ears.prepare()
        while not ears.installed() and ears.state.get("status") != "error":
            time.sleep(2)
    try:
        import vosk as _v  # noqa: F401
    except ImportError:
        r = subprocess.run([str(_python()), "-m", "pip", "install", "-q", "--only-binary=:all:", "vosk"],
                           capture_output=True, text=True, timeout=900,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            raise RuntimeError("installation de Vosk impossible : " + (r.stderr or r.stdout).strip()[-200:])
        import importlib
        importlib.invalidate_caches()
    dossier = MODELES / VOSK_NOM
    if not (dossier / "am").exists() and not (dossier / "conf").exists():
        etat["message"] = "Je télécharge le petit modèle de voix pour « Atlas » (~40 Mo)…"
        MODELES.mkdir(parents=True, exist_ok=True)
        zpath = MODELES / (VOSK_NOM + ".zip")
        req = urllib.request.Request(VOSK_URL, headers={"User-Agent": "Atlas"})
        with urllib.request.urlopen(req, timeout=300) as r, open(zpath, "wb") as f:
            while chunk := r.read(1 << 16):
                f.write(chunk)
        with zipfile.ZipFile(zpath) as z:
            for name in z.namelist():
                if name.startswith("/") or ".." in Path(name).parts:
                    raise ValueError("archive invalide")
            z.extractall(MODELES)
        zpath.unlink(missing_ok=True)
    import vosk
    vosk.SetLogLevel(-1)
    _vosk_model = vosk.Model(str(dossier))
    etat.update(mot="pret", message="")


def _reveil(resultat: str) -> bool:
    try:
        mots = json.loads(resultat).get("result", [])
    except ValueError:
        return False
    return any(m.get("word") == "atlas" and m.get("conf", 0) >= CONF_MIN for m in mots)


def _occupe() -> bool:
    return etat["phase"] != "repos" or ears.state.get("listening") or _session_lock.locked()


def _boucle_mot():
    while True:
        if not _reglages["mot_actif"]:
            time.sleep(1)
            continue
        try:
            _preparer_mot()
        except Exception as e:
            etat.update(mot="erreur", message=f"L'écoute du mot « Atlas » n'a pas pu démarrer : {e}")
            time.sleep(60)
            continue
        if _occupe():
            time.sleep(0.3)
            continue
        try:
            import sounddevice as sd
            import vosk
            rec = vosk.KaldiRecognizer(_vosk_model, RATE, GRAMMAR)
            rec.SetWords(True)
            with sd.RawInputStream(samplerate=RATE, blocksize=3200, dtype="int16", channels=1) as flux:
                while _reglages["mot_actif"] and not _occupe():
                    data, _ = flux.read(3200)
                    if rec.AcceptWaveform(bytes(data)) and _reveil(rec.Result()):
                        break
                else:
                    continue
            declencher("mot")
            time.sleep(0.5)
        except Exception as e:
            etat.update(mot="erreur", message=f"Micro indisponible pour « Atlas » : {e}")
            time.sleep(5)


# --------------------------------------------------------------------------- #
#  Démarrage (appelé par server.py)
# --------------------------------------------------------------------------- #
def demarrer():
    if not IS_WINDOWS:
        return
    _charger()
    tts.prechauffer()        # la voix de Windows est prête avant la première réponse
    if _reglages["mot_actif"]:
        etat["mot"] = "installation"
    threading.Thread(target=_boucle_mot, daemon=True, name="atlas-mot").start()
    global _bulle
    try:
        from .bulle import Bulle
        _bulle = Bulle(etat, niveau=lambda: ears.state.get("level", 0.0), au_raccourci=declencher,
                       raccourci_actif=_reglages["raccourci"])
        _bulle.lancer()
    except Exception as e:
        print("Bulle vocale indisponible :", e)
        _bulle = None
