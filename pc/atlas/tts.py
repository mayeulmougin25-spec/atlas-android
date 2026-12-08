"""Voix de secours : le PC fabrique lui-même l'audio avec la synthèse vocale de Windows
(quand la voix du navigateur Edge reste muette)."""
import os
import subprocess
import tempfile
import threading
from pathlib import Path

MAX_CHARS = 3000

_SCRIPT = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'fr*' } | Select-Object -First 1
if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }
$s.Rate = 1
if ($args[2] -eq 'discord') {
  $fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(48000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Stereo)
  $s.SetOutputToWaveFile($args[1], $fmt)
} else { $s.SetOutputToWaveFile($args[1]) }
$s.Speak([IO.File]::ReadAllText($args[0], [Text.Encoding]::UTF8))
$s.Dispose()
"""


# Version « toujours ouverte » : PowerShell met 1 à 2 secondes à démarrer et à charger la voix.
# On le lance une fois et on lui envoie ensuite chaque phrase (une ligne : texte|sortie|format).
_SERVEUR = r"""
[Console]::InputEncoding = [Text.Encoding]::UTF8
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'fr*' } | Select-Object -First 1
if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }
$s.Rate = 1
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(48000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Stereo)
[Console]::Out.WriteLine('PRET'); [Console]::Out.Flush()
while ($null -ne ($ligne = [Console]::In.ReadLine())) {
  try {
    $p = $ligne.Split('|')
    if ($p[2] -eq 'discord') { $s.SetOutputToWaveFile($p[1], $fmt) } else { $s.SetOutputToWaveFile($p[1]) }
    $s.Speak([IO.File]::ReadAllText($p[0], [Text.Encoding]::UTF8))
    $s.SetOutputToNull()
    [Console]::Out.WriteLine('OK')
  } catch {
    try { $s.SetOutputToNull() } catch {}
    [Console]::Out.WriteLine('ERREUR ' + $_.Exception.Message)
  }
  [Console]::Out.Flush()
}
"""

_proc: subprocess.Popen | None = None
_proc_lock = threading.Lock()
_dossier = Path(tempfile.gettempdir()) / "atlas_tts"


def available() -> bool:
    return os.name == "nt"


def _lire_ligne(proc: subprocess.Popen, timeout: float) -> str | None:
    """Lit une ligne de PowerShell, ou None si rien n'arrive à temps."""
    out: list[str] = []
    t = threading.Thread(target=lambda: out.append(proc.stdout.readline()), daemon=True)
    t.start()
    t.join(timeout)
    return out[0].strip() if out else None


def _serveur() -> subprocess.Popen:
    global _proc
    if _proc and _proc.poll() is None:
        return _proc
    _dossier.mkdir(parents=True, exist_ok=True)
    script = _dossier / "serveur.ps1"
    script.write_text(_SERVEUR, encoding="utf-8-sig")
    _proc = subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if _lire_ligne(_proc, 30) != "PRET":
        _arreter()
        raise RuntimeError("la voix de Windows n'a pas démarré")
    return _proc


def _arreter():
    global _proc
    if _proc:
        try:
            _proc.kill()
        except Exception:
            pass
    _proc = None


def _rapide(text: str, discord: bool) -> bytes:
    with _proc_lock:
        proc = _serveur()
        n = threading.get_ident()
        src, out = _dossier / f"texte_{n}.txt", _dossier / f"voix_{n}.wav"
        src.write_text(text, encoding="utf-8")
        out.unlink(missing_ok=True)
        proc.stdin.write(f"{src}|{out}|{'discord' if discord else 'normal'}\n")
        proc.stdin.flush()
        rep = _lire_ligne(proc, 90)
        if rep != "OK" or not out.exists() or out.stat().st_size < 100:
            if rep is None:          # bloqué : on repartira d'un PowerShell neuf
                _arreter()
            raise RuntimeError(rep or "pas de réponse")
        data = out.read_bytes()
        out.unlink(missing_ok=True)
        return data


def prechauffer():
    """Lance la voix en arrière-plan pour que la première réponse parlée soit immédiate."""
    if available():
        threading.Thread(target=lambda: _essayer(_serveur), daemon=True, name="atlas-tts").start()


def _essayer(f):
    try:
        with _proc_lock:
            f()
    except Exception:
        pass


def synthesize(text: str, discord: bool = False) -> bytes:
    """Renvoie un fichier WAV (octets) qui lit le texte en français.
    discord=True : format de Discord (48 kHz, stéréo, 16 bits)."""
    if not available():
        raise RuntimeError("La voix du PC n'existe que sous Windows")
    text = (text or "").strip()[:MAX_CHARS] or "…"
    try:
        return _rapide(text, discord)
    except Exception:
        pass   # en cas de souci, on revient à l'ancienne méthode (un PowerShell par phrase)
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "voix.ps1").write_text(_SCRIPT, encoding="utf-8-sig")
        (d / "texte.txt").write_text(text, encoding="utf-8")
        out = d / "voix.wav"
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(d / "voix.ps1"),
             str(d / "texte.txt"), str(out), "discord" if discord else "normal"],
            capture_output=True, text=True, timeout=90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not out.exists() or out.stat().st_size < 100:
            raise RuntimeError("Synthèse vocale Windows impossible : " + (r.stderr or r.stdout or "").strip()[:300])
        return out.read_bytes()
