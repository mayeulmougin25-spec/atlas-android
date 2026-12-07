"""Voix de secours : le PC fabrique lui-même l'audio avec la synthèse vocale de Windows
(quand la voix du navigateur Edge reste muette)."""
import os
import subprocess
import tempfile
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


def available() -> bool:
    return os.name == "nt"


def synthesize(text: str, discord: bool = False) -> bytes:
    """Renvoie un fichier WAV (octets) qui lit le texte en français.
    discord=True : format de Discord (48 kHz, stéréo, 16 bits)."""
    if not available():
        raise RuntimeError("La voix du PC n'existe que sous Windows")
    text = (text or "").strip()[:MAX_CHARS] or "…"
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
