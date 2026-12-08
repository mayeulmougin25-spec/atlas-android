"""Lance Atlas.

  python main.py         -> avec la fenêtre noire (pour voir les messages)
  pythonw main.py --app  -> en arrière-plan, comme une vraie application (icône « Atlas AI »)
  --sans-fenetre         -> sans ouvrir la fenêtre (lancé depuis le téléphone)
"""

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

APP_MODE = "--app" in sys.argv
NO_WINDOW = "--sans-fenetre" in sys.argv
AFTER_UPDATE = "--apres-maj" in sys.argv
if APP_MODE or sys.stdout is None:
    # Pas de fenêtre noire : les messages vont dans data/atlas.log
    _log = Path(__file__).resolve().parent / "data"
    _log.mkdir(exist_ok=True)
    sys.stdout = sys.stderr = open(_log / "atlas.log", "a", encoding="utf-8", buffering=1)

import uvicorn  # noqa: E402

from atlas import accounts, config


def local_ip() -> str:
    """Adresse de ce PC sur le Wi-Fi (pour s'y connecter depuis le téléphone)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def open_window(url: str):
    """Ouvre Atlas dans sa propre fenêtre (Edge ou Chrome en mode application)."""
    if os.name == "nt":
        candidates = [
            shutil.which("msedge"),
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            shutil.which("chrome"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        ]
        for exe in candidates:
            if exe and Path(exe).exists():
                subprocess.Popen([exe, f"--app={url}", "--disable-pinch", "--window-size=1200,850"])
                return
    webbrowser.open(url)


VEILLEUR_PORT = int(os.getenv("ATLAS_VEILLEUR_PORT", "8766"))


def ensure_veilleur():
    """Le veilleur permet de lancer Atlas depuis le téléphone. Il démarre avec Windows."""
    if os.name != "nt" or os.getenv("ATLAS_VEILLEUR", "1") == "0":
        return
    root = Path(__file__).resolve().parent
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    pythonw = pythonw if pythonw.exists() else exe
    # 1) Raccourci dans le dossier Démarrage de Windows (une seule fois)
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"
    lnk = startup / "Atlas veilleur.lnk"
    if startup.is_dir() and not lnk.exists():
        ps = ("$s=New-Object -ComObject WScript.Shell; $l=$s.CreateShortcut('{lnk}'); "
              "$l.TargetPath='{exe}'; $l.Arguments='veilleur.py --silencieux'; $l.WorkingDirectory='{root}'; "
              "$l.Description='Permet de lancer Atlas depuis le téléphone'; $l.Save()").format(
            lnk=str(lnk).replace("'", "''"), exe=str(pythonw).replace("'", "''"), root=str(root).replace("'", "''"))
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    # 2) Le lancer maintenant s'il ne tourne pas déjà
    try:
        with socket.create_connection(("127.0.0.1", VEILLEUR_PORT), timeout=0.5):
            return
    except OSError:
        pass
    subprocess.Popen([str(pythonw), "veilleur.py", "--silencieux"], cwd=str(root),
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def already_running() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", config.PORT), timeout=0.5):
            return True
    except OSError:
        return False


def main():
    code = config.get_access_code()
    ip = local_ip()
    own = accounts.owner()
    if AFTER_UPDATE:  # redémarrage après mise à jour : on attend que l'ancien Atlas soit parti
        for _ in range(60):
            if not already_running():
                break
            time.sleep(0.5)
    if already_running():  # Atlas tourne déjà : on ouvre juste sa fenêtre
        if not NO_WINDOW:
            open_window(f"http://localhost:{config.PORT}/")
        return
    try:
        ensure_veilleur()
    except Exception as e:  # le veilleur est un bonus : Atlas marche sans
        print("Veilleur non lancé :", e)
    # Sur le PC : connexion Google (ou le code tant qu'aucun propriétaire n'est enregistré)
    pc_url = f"http://localhost:{config.PORT}/" + ("" if own else f"#code={code}")
    phone_url = f"http://{ip}:{config.PORT}/"
    google = (f"connecté ({own['email']}) — administrateur" if own and accounts.TOKEN_FILE.exists()
              else f"propriétaire : {own['email']} (Google à reconnecter)" if own
              else "pas encore connecté (bouton Google dans Atlas, sur ce PC)")

    if config.MODE == "local":
        brain = f"local ({config.OLLAMA_MODEL})"
    elif config.has_claude_credentials():
        brain = f"Claude ({config.CLAUDE_MODEL})" + \
            (f", secours : local ({config.OLLAMA_MODEL})" if config.MODE == "auto" else "")
    else:
        brain = f"local ({config.OLLAMA_MODEL}) — aucune clé Claude trouvée"

    print(f"""
    ╔══════════════════════════════════════════════╗
    ║              A T L A S   A I                 ║
    ╚══════════════════════════════════════════════╝
      Cerveau    : {brain}
      Sur ce PC  : {pc_url}
      Téléphone  : {phone_url}
                   (même Wi-Fi que le PC)
      Google     : {google}
      Code accès : {code}   (invités ; toi, lie ton téléphone avec
                   le code à 6 chiffres : menu de ta photo > Lier un appareil)

      Pour arrêter Atlas : menu de ton profil > « Éteindre Atlas » (ou Ctrl + C ici).
    """)

    if not NO_WINDOW:
        threading.Timer(1.5, open_window, args=(pc_url,)).start()
    uvicorn.run("atlas.server:app", host=config.HOST, port=config.PORT, log_level="warning")


if __name__ == "__main__":
    main()
