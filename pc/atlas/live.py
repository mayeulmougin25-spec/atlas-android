"""Atlas Live sur le PC : Atlas regarde ton écran (jeu, travail…) et en parle avec toi.

À chaque phrase que tu dis, une capture de l'écran est envoyée à Claude avec ta
question. Atlas peut aussi commenter de lui-même, de temps en temps, ce qui se
passe à l'écran. La conversation rejoint l'historique à la fin du Live.
"""

import base64
import datetime
import io
import os
import subprocess
import threading
import time

import anthropic

from . import accounts, config, history, profile

MAX_TURNS = 16          # tours gardés en mémoire pendant le Live (texte seul)
SILENCE = "RIEN"

_sessions: dict[str, "LiveSession"] = {}
_lock = threading.Lock()


def capture_screen() -> str:
    """Capture de l'écran principal, réduite, en JPEG base64."""
    from PIL import ImageGrab
    shot = ImageGrab.grab(all_screens=False).convert("RGB")
    if shot.width > 1366:
        shot = shot.resize((1366, round(shot.height * 1366 / shot.width)))
    buf = io.BytesIO()
    shot.save(buf, "JPEG", quality=72)
    return base64.b64encode(buf.getvalue()).decode()


def _system_prompt(user: str = "admin") -> str:
    own = accounts.owner()
    name = (own.get("given_name") or own.get("name")) if own else (config.USER_NAME or "")
    who = name or "ton créateur"
    now = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    return (
        f"Tu es Atlas, l'assistant personnel de {who} (qui t'a créé), en mode Live sur son PC. "
        "Tu vois son écran en direct : chaque message est accompagné d'une capture de l'écran à cet instant. "
        "Il peut jouer à un jeu, travailler, regarder quelque chose… et te parle à voix haute. "
        "Ta réponse sera lue à voix haute : réponds en français, comme un pote qui regarde par-dessus son épaule, "
        "en 1 à 3 phrases courtes et naturelles. Pas de listes, pas de markdown, pas d'émojis. "
        "Réagis à ce qu'il dit en t'appuyant sur ce que tu vois ; ne décris pas tout l'écran sans raison. "
        "Dans un jeu, tu peux donner des conseils, réagir aux actions, encourager ou chambrer gentiment. "
        f"Nous sommes le {now}."
    ) + profile.prompt_block(user, name or "lui")


SPONTANEOUS = (
    "(Il ne t'a rien demandé. Regarde l'écran : si quelque chose mérite une réaction (une action de jeu, "
    "une réussite, une erreur, un danger, un conseil utile, un changement depuis ton dernier commentaire), "
    "fais un commentaire très court, une phrase. Sinon, ou si tu as déjà commenté la même chose, "
    f"réponds exactement {SILENCE}.)"
)


class LiveSession:
    def __init__(self, user: str):
        self.user = user
        self.turns: list[tuple[str, str]] = []     # ("user"|"assistant", texte)
        self.started = time.time()
        self.lock = threading.Lock()

    def ask(self, text: str, spontaneous: bool = False, model: str = "") -> dict:
        if not config.has_claude_credentials():
            return {"text": "Atlas Live a besoin de Claude pour voir ton écran : ajoute ta clé Claude dans le fichier .env.",
                    "error": True}
        with self.lock:
            try:
                image = capture_screen()
            except Exception as e:
                return {"text": f"Je n'arrive pas à voir ton écran ({e.__class__.__name__}).", "error": True}
            messages = []
            for role, t in self.turns[-MAX_TURNS:]:
                if messages and messages[-1]["role"] == role:
                    messages[-1]["content"] += "\n" + t
                else:
                    messages.append({"role": role, "content": t})
            while messages and messages[0]["role"] != "user":
                messages.pop(0)
            if messages and messages[-1]["role"] == "user":
                messages.pop()
            prompt = SPONTANEOUS if spontaneous else text
            messages.append({"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image}},
                {"type": "text", "text": prompt},
            ]})
            try:
                response = anthropic.Anthropic().beta.messages.create(
                    model=model or config.CLAUDE_FAST_MODEL or config.CLAUDE_MODEL, max_tokens=1024,
                    system=_system_prompt(self.user), messages=messages,
                    output_config={"effort": "low"},
                )
            except anthropic.APIStatusError as e:
                return {"text": _explain(e), "error": True}
            except anthropic.APIConnectionError:
                return {"text": "Je n'arrive pas à joindre Claude : vérifie la connexion internet.", "error": True}
            from . import depenses
            depenses.ajouter(getattr(response, "model", None) or model or config.CLAUDE_MODEL, response.usage)
            reply = "".join(b.text for b in response.content if b.type == "text").strip()
            if spontaneous:
                if not reply or reply.strip(" .").upper() == SILENCE:
                    return {"text": ""}
                self.turns.append(("assistant", reply))
            else:
                self.turns += [("user", text), ("assistant", reply or "…")]
            return {"text": reply}

    def save(self):
        """Le Live rejoint l'historique (et donc le téléphone)."""
        if not any(r == "user" for r, _ in self.turns):
            return
        start = datetime.datetime.fromtimestamp(self.started).strftime("%d/%m %H:%M")
        conv = {"id": history.new_id(), "title": f"Atlas Live (écran) · {start}", "created": self.started,
                "owner": self.user, "messages": [
                    {"role": r, "text": t, "time": time.time(), **({"engine": "claude"} if r == "assistant" else {})}
                    for r, t in self.turns]}
        history.save(conv)


def _explain(e: "anthropic.APIStatusError") -> str:
    msg = str(e).lower()
    if "credit" in msg or "billing" in msg:
        return "Ton crédit Claude est épuisé : recharge-le sur platform.claude.com."
    if e.status_code == 429:
        return "Trop de demandes d'un coup, je fais une petite pause."
    if e.status_code >= 500:
        return "Les serveurs de Claude sont surchargés, réessaie dans un instant."
    return f"Claude a renvoyé une erreur ({e.status_code})."


def session(user: str) -> LiveSession:
    with _lock:
        if user not in _sessions:
            _sessions[user] = LiveSession(user)
        return _sessions[user]


def stop(user: str):
    with _lock:
        s = _sessions.pop(user, None)
    if s:
        s.save()


# ---------------------------------------------------------------------- #
#  Petite fenêtre toujours au premier plan
# ---------------------------------------------------------------------- #
WINDOW_TITLE = "Atlas Live"
WIDTH, HEIGHT = 380, 260


def open_window(url: str) -> bool:
    if os.name != "nt":
        return False
    import shutil
    candidates = [shutil.which("msedge"),
                  r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                  r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                  shutil.which("chrome"),
                  r"C:\Program Files\Google\Chrome\Application\chrome.exe"]
    exe = next((c for c in candidates if c and os.path.exists(c)), None)
    if not exe:
        return False
    import ctypes
    sw, sh = ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)
    x, y = sw - WIDTH - 16, sh - HEIGHT - 64
    subprocess.Popen([exe, f"--app={url}", "--disable-pinch", f"--window-size={WIDTH},{HEIGHT}", f"--window-position={x},{y}"])
    threading.Thread(target=_keep_on_top, args=(x, y), daemon=True).start()
    return True


def _keep_on_top(x: int, y: int):
    """Garde la fenêtre du Live au-dessus des autres (même pendant un jeu en fenêtre sans bordure)."""
    import ctypes
    user32 = ctypes.windll.user32
    HWND_TOPMOST, SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = -1, 0x1, 0x2, 0x10
    for _ in range(40):
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
            return
        time.sleep(0.25)
