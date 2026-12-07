"""Le « veilleur » d'Atlas : un tout petit programme qui démarre avec Windows.

Il ne fait qu'une chose : attendre que ton téléphone lui demande de lancer
Atlas. Il ne consomme presque rien (quelques Mo de mémoire, 0 % de processeur).

  GET  /etat    -> {"atlas": true/false}   (Atlas est-il lancé ?)
  POST /lancer  -> lance Atlas (réservé à l'administrateur : téléphone lié)
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
(ROOT / "data").mkdir(exist_ok=True)
if sys.stdout is None or "--silencieux" in sys.argv:
    sys.stdout = sys.stderr = open(ROOT / "data" / "veilleur.log", "a", encoding="utf-8", buffering=1)

sys.path.insert(0, str(ROOT))
from atlas import accounts, config  # noqa: E402

PORT = int(os.getenv("ATLAS_VEILLEUR_PORT", "8766"))
_last_launch = 0.0


def atlas_running() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", config.PORT), timeout=0.5):
            return True
    except OSError:
        return False


def launch_atlas():
    """Lance Atlas en arrière-plan, sans ouvrir de fenêtre sur le PC."""
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(pythonw if pythonw.exists() else exe), "main.py", "--app", "--sans-fenetre"],
                     cwd=str(ROOT), creationflags=flags, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(time.strftime("%d/%m %H:%M:%S"), self.address_string(), fmt % args)

    def _json(self, code: int, data: dict):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] == "/etat":
            return self._json(200, {"atlas": atlas_running(), "veilleur": True})
        self._json(404, {"detail": "inconnu"})

    def do_POST(self):
        global _last_launch
        if self.path.split("?")[0] == "/quitter" and self.client_address[0] == "127.0.0.1":
            self._json(200, {"ok": True})       # mise à jour : Atlas relance le nouveau veilleur
            threading.Timer(0.5, os._exit, args=(0,)).start()
            return
        if self.path.split("?")[0] != "/lancer":
            return self._json(404, {"detail": "inconnu"})
        s = accounts.get_session(self.headers.get("X-Atlas-Session", ""))
        if not s or s.get("role") != "admin":
            return self._json(401, {"detail": "Téléphone non lié (administrateur seulement)"})
        if atlas_running():
            return self._json(200, {"ok": True, "deja": True})
        if time.time() - _last_launch > 20:     # pas deux lancements d'affilée
            _last_launch = time.time()
            launch_atlas()
        return self._json(200, {"ok": True, "deja": False})


def keep_awake_on_power():
    """Tant que le PC est branché, Windows ne se met pas en veille tout seul :
    le téléphone peut donc le joindre à tout moment. Sur batterie, rien ne change.
    (Fermer le capot reste géré par les options d'alimentation de Windows.)"""
    if os.name != "nt" or os.getenv("ATLAS_ANTI_VEILLE", "1") != "1":
        return
    import ctypes

    class _Power(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]

    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001

    def loop():
        awake = None
        while True:
            st = _Power()
            plugged = bool(ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st))) and st.ACLineStatus == 1
            if plugged != awake:
                flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if plugged else 0)
                ctypes.windll.kernel32.SetThreadExecutionState(flags)
                awake = plugged
                print(time.strftime("%d/%m %H:%M:%S"), "Anti-veille", "actif (branché)" if plugged else "inactif (batterie)")
            time.sleep(60)

    threading.Thread(target=loop, daemon=True).start()


def main():
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError:
        print("Le veilleur tourne déjà.")
        return
    print(time.strftime("%d/%m %H:%M:%S"), f"Veilleur prêt sur le port {PORT}")
    keep_awake_on_power()
    srv.serve_forever()


if __name__ == "__main__":
    main()
