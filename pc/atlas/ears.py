"""Les oreilles d'Atlas sur le PC : le micro est écouté directement par Atlas (Python)
et ta voix est transcrite sur ce PC avec Whisper (gratuit, sans internet une fois installé).

Ça remplace la reconnaissance vocale d'Edge, qui ne marche pas sur tous les PC.
La première fois, Atlas installe les modules nécessaires puis télécharge le modèle
de voix (environ 460 Mo pour « small »), une seule fois.
"""

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

RATE = 16000
BLOCK = 1600                       # 100 ms
MODEL_NAME = os.getenv("ATLAS_WHISPER_MODEL", "")   # forcé par .env (sinon : réglage de l'interface)
DEVICE = os.getenv("ATLAS_WHISPER_DEVICE", "cpu")
# 1 = transcription rapide (recommandé) ; 5 = un peu plus précise mais 2 à 3 fois plus lente
BEAM = max(1, int(os.getenv("ATLAS_WHISPER_BEAM", "1") or 1))
# Qualité de la reconnaissance : plus le modèle est gros, mieux il comprend, mais plus il est lent
MODELS = {
    "small": {"label": "Rapide", "size": "~460 Mo"},
    "medium": {"label": "Précise", "size": "~1,5 Go"},
    "large-v3-turbo": {"label": "Maximale", "size": "~1,6 Go"},
}
DEFAULT_MODEL = "small"
_transcribe_lock = threading.Lock()


def _settings_file():
    from .config import DATA_DIR
    return DATA_DIR / "oreilles.json"


def model_name() -> str:
    if MODEL_NAME:
        return MODEL_NAME
    try:
        import json
        m = json.loads(_settings_file().read_text(encoding="utf-8")).get("model")
        return m if m in MODELS else DEFAULT_MODEL
    except Exception:
        return DEFAULT_MODEL


def set_model(name: str):
    """Change de modèle de voix (téléchargé la première fois) et le recharge."""
    global _model
    import json
    if name not in MODELS:
        raise ValueError("modèle inconnu")
    _settings_file().write_text(json.dumps({"model": name}), encoding="utf-8")
    if _model is not None or state["status"] in ("ready", "error"):
        with _prepare_lock:
            _model = None
            state.update(status="absent", message="")
        prepare()

state = {"status": "absent", "message": "", "level": 0.0, "listening": False}
_model = None
_listen_lock = threading.Lock()
_prepare_lock = threading.Lock()
_cancel = threading.Event()

# Phrases que Whisper « entend » parfois dans le silence ou le bruit
_GHOSTS = re.compile(r"sous-titr|amara\.org|merci d'avoir regardé|abonnez-vous|n'oubliez pas de vous abonner|"
                     r"^\W*(merci|musique|\.\.\.)\W*$", re.I)


def installed() -> bool:
    try:
        import faster_whisper  # noqa: F401
        import sounddevice  # noqa: F401
        return True
    except Exception:
        return False


def _has_onnx() -> bool:
    try:
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def ready() -> bool:
    return state["status"] == "ready"


def prepare():
    """Installe (si besoin) et charge la reconnaissance vocale, en arrière-plan."""
    if state["status"] in ("installing", "loading", "ready"):
        return
    threading.Thread(target=_prepare, daemon=True).start()


def _prepare():
    global _model
    with _prepare_lock:
        if ready():
            return
        try:
            if not installed():
                state.update(status="installing", message="J'installe la reconnaissance vocale (une seule fois, quelques minutes)…")
                py = Path(sys.executable)
                py = py.with_name("python.exe") if py.with_name("python.exe").exists() else py

                def pip(*args):
                    return subprocess.run([str(py), "-m", "pip", "install", "-q", *args],
                                          capture_output=True, text=True, timeout=1800,
                                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                # Modules déjà compilés seulement (rien à fabriquer sur le PC)
                r = pip("--only-binary=:all:", "ctranslate2", "tokenizers", "huggingface-hub", "tqdm", "av",
                        "numpy", "sounddevice")
                if r.returncode == 0:
                    r = pip("--no-deps", "faster-whisper")
                pip("--only-binary=:all:", "onnxruntime")   # facultatif : n'existe pas pour tous les Python
                if r.returncode != 0 or not installed():
                    lines = [l for l in (r.stderr or r.stdout).splitlines() if l.strip()]
                    raise RuntimeError(f"installation impossible avec Python {sys.version.split()[0]} ("
                                       + (lines[-1][:200] if lines else "pip") + ")")
            name = model_name()
            size = MODELS.get(name, {}).get("size", "")
            state.update(status="loading", message=f"Je télécharge et charge le modèle de voix « {name} » "
                                                   f"(la première fois, {size})…")
            from faster_whisper import WhisperModel
            _model = WhisperModel(name, device=DEVICE, compute_type="int8",
                                  cpu_threads=max(1, (os.cpu_count() or 2) - 1))
            state["model"] = name
            state.update(status="ready", message="")
        except Exception as e:
            state.update(status="error", message=f"La reconnaissance vocale n'a pas pu démarrer : {e}. "
                                                  "Reclique sur le micro pour réessayer.")


def cancel():
    _cancel.set()


def listen(max_wait: float = 8.0, max_len: float = 20.0) -> dict:
    """Attend une phrase au micro et la renvoie en texte. {"text": ""} si personne n'a parlé."""
    if not ready():
        return {"text": "", "error": state["message"] or "La reconnaissance vocale n'est pas prête."}
    if not _listen_lock.acquire(timeout=2):
        return {"text": "", "busy": True}
    _cancel.clear()
    state["listening"] = True
    try:
        audio = _record(max_wait, max_len)
        if audio is None:
            return {"text": ""}
        return {"text": transcribe(audio)}
    except Exception as e:
        name = e.__class__.__name__
        if "PortAudio" in name or "sounddevice" in str(type(e)):
            return {"text": "", "error": "Je n'arrive pas à utiliser le micro du PC. Vérifie qu'il est branché, et dans Windows : "
                                         "Paramètres > Confidentialité et sécurité > Microphone > « Autoriser les applications "
                                         f"de bureau à accéder au micro ». ({e})"}
        return {"text": "", "error": f"Erreur d'écoute : {name} {e}"}
    finally:
        state["listening"] = False
        state["level"] = 0.0
        _listen_lock.release()


def _record(max_wait: float, max_len: float):
    import numpy as np
    import sounddevice as sd

    blocks, pre = [], []
    started = False
    silence = 0.0
    floor = None
    t0 = time.time()
    with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK) as stream:
        while True:
            if _cancel.is_set():
                return None
            data, _ = stream.read(BLOCK)
            chunk = data[:, 0].copy()
            rms = float(np.sqrt(np.mean(chunk ** 2)) + 1e-9)
            state["level"] = min(1.0, rms * 12)
            done, started, silence, floor = step(rms, started, silence, floor)
            if started:
                if not blocks:
                    blocks.extend(pre)                       # le tout début du mot
                blocks.append(chunk)
                if done or len(blocks) * BLOCK / RATE >= max_len:
                    return np.concatenate(blocks)
            else:
                pre = (pre + [chunk])[-4:]
                if time.time() - t0 > max_wait:
                    return None


def step(rms: float, started: bool, silence: float, floor):
    """Détection de la voix, bloc par bloc (100 ms). Renvoie (fini, commencé, silence, bruit de fond)."""
    floor = rms if floor is None else (floor * 0.95 + rms * 0.05 if not started else floor)
    threshold = max(floor * 3.0, 0.012)
    if not started:
        return False, rms > threshold, 0.0, floor
    silence = silence + 0.1 if rms < threshold * 0.7 else 0.0
    return silence >= 0.9, True, silence, floor


def _supports_hotwords() -> bool:
    import inspect
    from faster_whisper import WhisperModel
    return "hotwords" in inspect.signature(WhisperModel.transcribe).parameters


def transcribe(audio, prompt: str | None = None, hotwords: str | None = None) -> str:
    """Texte prononcé dans `audio` (16 kHz, mono). `prompt` : contexte qui aide Whisper (sujet, noms…)."""
    with _transcribe_lock:
        segments, _ = _model.transcribe(
            audio, language="fr", beam_size=BEAM, best_of=BEAM, vad_filter=_has_onnx(),
            condition_on_previous_text=False, initial_prompt=prompt or None,
            no_speech_threshold=0.6, log_prob_threshold=-1.0, compression_ratio_threshold=2.4,
            **({"hotwords": hotwords} if hotwords and _supports_hotwords() else {}))
        text = " ".join(s.text.strip() for s in segments if getattr(s, "no_speech_prob", 0) < 0.8).strip()
    return "" if _GHOSTS.search(text) else text


def status() -> dict:
    return {**state, "installed": state["status"] != "absent" or installed(), "model": model_name(),
            "models": MODELS, "forced": bool(MODEL_NAME)}


def start_if_installed():
    """Au démarrage d'Atlas : on charge le modèle tout de suite s'il est déjà installé."""
    if os.name == "nt" and installed():
        prepare()
