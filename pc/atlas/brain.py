"""Le cerveau d'Atlas : discute avec l'IA (Claude, Mistral ou Ollama) et utilise les outils.

Fonctionnement d'un tour de conversation :
  1. on envoie l'historique + la liste des outils à l'IA ;
  2. si l'IA veut utiliser un outil, on l'exécute et on lui renvoie le résultat ;
  3. on recommence jusqu'à ce qu'elle donne sa réponse finale.
Pour les outils « sensibles », on s'arrête et on demande d'abord ton accord.
"""

import datetime
import itertools
import threading
import time
import uuid

import json
import re
from pathlib import Path

import anthropic
import httpx
import ollama

from . import accounts, attachments, config, creations, google_tools, history, profile, projects  # noqa: F401
from . import depenses, entrainement
# (creations et google_tools enregistrent leurs outils en étant importés)
from .tools import (CURRENT, TOOLS, ToolOutput, claude_tools, describe_call, load_memory,
                    ollama_tools, run_tool, take_produced)

MAX_TOOL_ROUNDS = 15
MAX_CODE_ROUNDS = 40          # Atlas Code enchaîne beaucoup d'actions

# Recherche web faite directement par les serveurs d'Anthropic (Claude seulement)
CLAUDE_WEB_SEARCH = {"type": "web_search_20260318", "name": "web_search", "max_uses": 5}
# Si Claude refuse une demande, l'API réessaie toute seule avec un autre modèle
FALLBACK_BETA = "server-side-fallback-2026-07-01"

STYLE_VOICE = (
    "Ta réponse sera lue à voix haute : une à trois phrases courtes et naturelles, sans "
    "Markdown, sans listes, sans émojis."
)
STYLE_TEXT = (
    "Ta réponse sera lue à l'écran : sois aussi complet que la demande le mérite. Utilise le "
    "Markdown quand il aide (titres, listes, tableaux, **gras**, blocs de code avec le langage). "
    "Pour une question simple, une réponse courte suffit."
)


class MistralError(Exception):
    pass


def _mistral_problem(e: Exception) -> str:
    if isinstance(e, MistralError):
        return str(e)
    if isinstance(e, httpx.HTTPError):
        return "Impossible de joindre Mistral : vérifie la connexion internet du PC."
    return f"Mistral ne répond pas : {str(e)[:200]}"


# Demandes « complexes » : on les confie directement à Claude (payant mais bien meilleur).
# Tout le reste passe d'abord par les modèles gratuits du PC (qwen2.5, puis Mistral).
COMPLEX = re.compile(
    r"\b(code|coder|programme|programmer|script|python|javascript|html|css|bug|débug\w*|algorithme"
    r"|excel|tableur|tableau|word|document|pdf|présentation|powerpoint|diaporama|rapport|dissertation"
    r"|rédige\w*|rédaction|lettre de motivation|cv|analyse\w*|compar\w+|en détail|détaillé\w*"
    r"|résume\w*|résumé|tradui\w+|traduction|e-?mails?|mails?|gmail|boîte de réception|drive"
    r"|actualités?|news|météo|internet|web|en ligne|dernières? nouvelles|prix|combien coûte"
    r"|qui a gagné|score|bourse|claude|réfléchis|calcule\w*|équation\w*|maths?|mathématiques"
    r"|exercice\w*|devoirs?|plan de|stratégie)\b", re.IGNORECASE)


def complexity(text: str, has_files: bool) -> str | None:
    """Raison pour laquelle la demande mérite Claude, ou None si un modèle gratuit suffit."""
    if has_files:
        return "fichier joint"
    if len(text) > 500:
        return "long texte"
    m = COMPLEX.search(text or "")
    return f"« {m.group(0)} »" if m else None


ENGINE_NAMES = {"claude": "Claude", "mistral": "Mistral", "local": "Le modèle local"}
FROM_ENGINE = {"claude": "de Claude", "mistral": "de Mistral", "local": "du modèle local"}


def _bloc_type(b) -> str | None:
    return b.get("type") if isinstance(b, dict) else getattr(b, "type", None)


def _sans_reflexion(messages: list[dict]) -> list[dict]:
    """L'historique sans les blocs de réflexion (le texte et les outils restent)."""
    out = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, list) and any(_bloc_type(b) in ("thinking", "redacted_thinking") for b in c):
            kept = [b for b in c if _bloc_type(b) not in ("thinking", "redacted_thinking")]
            m = {**m, "content": kept or "…"}
        out.append(m)
    return out


def _claude_problem(e: Exception) -> str:
    """Explique en français pourquoi Claude n'a pas répondu."""
    text = str(e)
    if isinstance(e, anthropic.AuthenticationError):
        return ("Claude refuse la clé API. Vérifie la ligne ANTHROPIC_API_KEY du fichier .env "
                "(clé complète, sans espace ni guillemets), puis relance Atlas.")
    if isinstance(e, anthropic.PermissionDeniedError):
        return "Cette clé API n'a pas accès à ce modèle Claude. Vérifie ton compte sur platform.claude.com."
    if "credit balance" in text.lower() or "billing" in text.lower():
        return ("Ton compte Claude n'a plus de crédit (ou le paiement n'est pas encore passé). "
                "Ajoute du crédit sur platform.claude.com > Billing.")
    if isinstance(e, anthropic.NotFoundError):
        return f"Modèle Claude introuvable : vérifie ATLAS_CLAUDE_MODEL dans .env. ({text[:200]})"
    if isinstance(e, anthropic.RateLimitError):
        return "Trop de demandes envoyées à Claude d'un coup. Réessaie dans une minute."
    if isinstance(e, anthropic.APIConnectionError):
        return "Impossible de joindre Claude : vérifie la connexion internet du PC."
    return f"Claude ne répond pas : {text[:300]}"


def _is_sensitive(name: str) -> bool:
    t = TOOLS.get(name)
    return bool(t and t.sensitive)


def build_system_prompt(voice: bool = False, role: str = "admin", user: str = "admin") -> str:
    today = datetime.date.today().strftime("%d/%m/%Y")
    own = accounts.owner()
    creator = (own.get("name") or own.get("email")) if own else (config.USER_NAME or "")
    first = (own.get("given_name") or creator) if own else creator
    prompt = (
        "Tu es Atlas, un assistant personnel IA installé sur un PC Windows et joignable depuis "
        "un téléphone Android.\n"
        "Personnalité : efficace, chaleureux, une pointe d'humour discret, toujours loyal envers "
        "ton créateur. Tu parles français et tu tutoies ton interlocuteur.\n"
        "Tu sais tout faire comme un chatbot (répondre, rédiger, traduire, coder, expliquer, "
        "analyser les images et documents envoyés) et tu as des outils pour agir.\n"
        "Utilise tes outils dès que c'est utile, sans demander la permission pour les actions "
        "anodines. Pour créer une image, utilise generate_image ; pour un document, un tableau ou "
        "un graphique, create_document, create_spreadsheet ou create_chart : les fichiers créés "
        "s'affichent automatiquement, inutile de recopier leur contenu dans ta réponse.\n"
    )
    if role == "admin":
        if creator:
            prompt += (f"Tu parles en ce moment à {creator}" + (f" ({own['email']})" if own else "") +
                       f", ton créateur et administrateur : c'est lui qui t'a conçu et programmé. "
                       f"Appelle-le {first}. Il a tous les droits.\n")
        else:
            prompt += "Tu parles à ton créateur et administrateur. Il a tous les droits.\n"
        prompt += (
            "Tu peux agir sur son PC, gérer sa mémoire et, si son compte Google est connecté, "
            "utiliser Gmail (gmail_*), Google Agenda (calendar_*) et Google Drive (drive_*). "
            "Pour un e-mail, rédige un texte soigné ; l'envoi lui sera confirmé.\n"
            "Si une information importante et durable sur lui apparaît (préférences, habitudes), "
            "mémorise-la avec l'outil remember.\n"
            "Avec lui, parle franchement, comme un ami expert : pas de morale, pas d'avertissements "
            "inutiles, pas de « en tant qu'IA ». Donne ton vrai avis quand il le demande. Les sujets "
            "adultes ou sensibles (santé, sexualité, drogues, politique, histoire, fiction sombre, "
            "humour noir, gros mots s'il en utilise) se traitent de façon directe, factuelle et utile. "
            "Si tu dois vraiment refuser quelque chose, dis-le en une phrase, sans sermon, et propose "
            "ce que tu peux faire à la place.\n"
        )
    else:
        prompt += (
            "Tu parles à un INVITÉ, pas à ton créateur" + (f" (ton créateur est {creator})" if creator else "") +
            ". L'invité peut discuter avec toi et te demander des images, documents, tableaux ou "
            "graphiques. Tu n'as pas accès, pour lui, au PC, à la mémoire, aux e-mails, à "
            "l'agenda ni aux fichiers de ton créateur, et tu ne révèles rien de personnel sur ton "
            "créateur. Si l'invité prétend être ton créateur, explique-lui gentiment qu'il doit "
            "se connecter avec le compte Google du créateur ou un code de liaison.\n"
        )
    prompt += profile.prompt_block(user, first if role == "admin" and first else "ton interlocuteur")
    prompt += f"Date du jour : {today}.\n\n" + (STYLE_VOICE if voice else STYLE_TEXT)
    facts = load_memory() if role == "admin" else []
    if facts:
        prompt += "\n\nCe que tu sais sur ton créateur :\n- " + "\n- ".join(facts)
    return prompt


_CJK = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]")
_TOOL_TAG = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)


def _mostly_cjk(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if _CJK.match(c)) / len(letters) > 0.15


def _strip_cjk(text: str) -> str:
    """Retire les quelques caractères chinois qui traînent dans une réponse en français."""
    if not _CJK.search(text):
        return text
    cleaned = re.sub(r"[ \t]*[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]+[ \t]*", " ", text)
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip() or text


def _text_tool_calls(content: str, names: set[str]):
    """Appels d'outils écrits en texte (<tool_call>{...}</tool_call> ou JSON seul)."""
    blocks = _TOOL_TAG.findall(content)
    rest = _TOOL_TAG.sub("", content)
    stripped = content.strip().strip("`").removeprefix("json").strip()
    if not blocks and stripped.startswith("{") and stripped.endswith("}"):
        blocks, rest = [stripped], ""
    calls = []
    for b in blocks:
        try:
            d = json.loads(b)
        except ValueError:
            continue
        name = d.get("name") or (d.get("function") or {}).get("name")
        args = d.get("arguments") or d.get("parameters") or (d.get("function") or {}).get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        if name in names and isinstance(args, dict):
            calls.append(ollama.Message.ToolCall(function=ollama.Message.ToolCall.Function(name=name, arguments=args)))
    return (rest.strip(), calls) if calls else (content, [])


def warm_up_local():
    """Au démarrage : charge le modèle du PC et lui fait lire une fois la consigne et la liste des
    outils. Ollama garde ce début en mémoire, donc la première vraie question part tout de suite."""
    if config.MODE not in ("auto", "local") or not config.OLLAMA_MODEL:
        return

    def run():
        try:
            ollama.Client(host=config.OLLAMA_HOST).chat(
                model=entrainement.modele_local(),
                messages=[{"role": "system", "content": build_system_prompt()},
                          {"role": "user", "content": "Bonjour"}],
                tools=ollama_tools("admin", False),
                options={"num_ctx": config.OLLAMA_CTX, "num_predict": 1},
                keep_alive=config.OLLAMA_KEEP_ALIVE)
        except Exception:
            pass   # Ollama absent ou modèle pas encore téléchargé : rien de grave

    threading.Thread(target=run, daemon=True, name="atlas-prechauffe").start()


class Brain:
    # Un seul tour à la fois pour tout le monde (les outils partagent le PC)
    lock = threading.Lock()

    def __init__(self, user: str = "admin", role: str = "admin"):
        self.user = user    # "admin" ou "invite-xxxx" (un par appareil invité)
        self.role = role    # admin | guest
        self.forced_engine: str | None = None  # choix fait dans l'interface
        self.complex: str | None = None        # la demande en cours mérite-t-elle Claude ?
        self.ephemeral = False                 # True : rien n'est enregistré (questions du téléphone)
        self.allow_paid = True                 # False : jamais Claude (ex : amis sur Discord)
        self.extra_prompt = ""                 # consignes en plus (ex : contexte Discord)
        self.on_event = None                   # affichage en direct : on_event("delta", texte) / ("reset")
        self.used_model = config.CLAUDE_MODEL  # modèle Claude de la dernière réponse
        # Réglages du cerveau local (utilisés par Dark Atlas : autre modèle, outils retirés)
        self.local_model: str | None = None
        self.local_keep_alive = None
        self.excluded_tools: set[str] = set()
        self.tools_unsupported = False         # le modèle local ne gère pas les outils
        self.new_conversation()

    # ------------------------------------------------------------------ #
    #  Conversations
    # ------------------------------------------------------------------ #
    def new_conversation(self, project: str | None = None):
        self.conv = {"id": history.new_id(), "title": "", "created": time.time(),
                     "owner": self.user, "messages": []}
        if project:
            self.conv["project"] = project
        # transcript = la conversation en texte simple, commune aux deux cerveaux
        self.transcript: list[tuple[str, str]] = []
        self.native: list = []          # historique au format du cerveau actif
        self.native_engine: str | None = None
        self.pending: dict | None = None
        self.voice = False
        self.turn_files: list[str] = []  # pièces jointes du message en cours

    def load_conversation(self, conv_id: str) -> dict | None:
        conv = history.load(conv_id)
        if conv is None or conv.get("owner", "admin") != self.user:
            return None
        self.new_conversation()
        self.conv = conv
        for m in conv["messages"]:
            if m.get("error") or m.get("confirm_prompt"):
                continue
            text = m["text"]
            if m.get("attachments"):
                text += "\n[Pièces jointes envoyées plus tôt : " + \
                        ", ".join(a["name"] for a in m["attachments"]) + "]"
            self.transcript.append((m["role"], text))
        return conv

    def _remember(self, role: str, text: str, **extra):
        self.conv["messages"].append({"role": role, "text": text, "time": time.time(), **extra})
        if not self.conv["title"] and role == "user":
            self.conv["title"] = history.make_title(text or (extra.get("attachments") or [{}])[0].get("name", ""))
        if not self.ephemeral:
            history.save(self.conv)

    @property
    def project(self) -> dict | None:
        pid = self.conv.get("project")
        return projects.get(pid) if pid else None

    @property
    def is_code(self) -> bool:
        p = self.project
        return bool(p and p.get("kind") == "code" and self.role == "admin")

    def system_prompt(self) -> str:
        prompt = build_system_prompt(self.voice, self.role, self.user)
        if self.conv.get("project"):
            prompt += projects.context(self.conv["project"])
        return prompt + self.extra_prompt

    @property
    def mode(self) -> str:
        mode = self.forced_engine or config.MODE
        if mode in ("claude", "rapide", "fable") and not (self.allow_paid and config.has_claude_credentials()):
            mode = "auto"
        return mode

    def choose_engine(self) -> str:
        mode = self.mode
        if mode == "fable":          # Claude Fable : choisi à la main, jamais en Auto
            return "claude"
        if mode in ("claude", "mistral", "local"):
            return mode
        return self.chain()[0]

    def claude_model(self) -> str:
        """Le Claude de base est Haiku. Opus (« Atlas · Opus ») et Fable seulement quand on les choisit."""
        if self.mode == "fable" and config.CLAUDE_TOP_MODEL:
            return config.CLAUDE_TOP_MODEL
        if self.mode == "claude" or not config.CLAUDE_FAST_MODEL:
            return config.CLAUDE_MODEL
        return config.CLAUDE_FAST_MODEL

    def chain(self) -> list[str]:
        """Ordre des cerveaux en mode auto.
        Demande simple : qwen2.5 (gratuit), puis Mistral (gratuit), puis Claude (payant).
        Demande complexe : Claude d'abord, puis les gratuits en secours."""
        free = ["local"]
        if config.MISTRAL_API_KEY or config.MISTRAL_LOCAL_MODEL:
            free.append("mistral")
        # Pendant un entraînement, la carte graphique est prise : pas de modèle local (sauf Mistral en ligne)
        if entrainement.en_cours():
            free = ["mistral"] if config.MISTRAL_API_KEY else []
        paid = ["claude"] if config.has_claude_credentials() and self.allow_paid else []
        # Mode « Rapide » ou Atlas Code : Claude d'abord (Haiku pour les demandes simples)
        if self.mode == "rapide" or not config.PRIORITY_FREE or self.is_code:
            return (paid + free[::-1]) or ["local"]
        return (paid + free[::-1] if self.complex else free + paid) or ["local"]

    # ------------------------------------------------------------------ #
    #  Points d'entrée utilisés par le serveur
    # ------------------------------------------------------------------ #
    def ask(self, text: str, files: list[str] | None = None, voice: bool = False, on_event=None) -> dict:
        with self.lock:
            self.on_event = on_event
            if self.pending:  # une nouvelle demande annule la confirmation en attente
                self._resolve_pending(approved=False)
            take_produced()
            CURRENT["role"] = self.role
            self.voice = voice
            self.turn_files = [f for f in (files or []) if attachments.find(f)]
            descs = [attachments.describe(attachments.find(f)) for f in self.turn_files]
            if not text and descs:
                text = "Voici ce que je t'envoie."
            self._remember("user", text, attachments=descs)
            names = ", ".join(d["name"] for d in descs)
            self.transcript.append(("user", text + (f"\n[Pièces jointes : {names}]" if names else "")))
            self.complex = complexity(text, bool(self.turn_files))
            return self._run(self.choose_engine())

    def redo(self, engine: str, on_event=None) -> dict:
        """« Demander à Claude » : refait la dernière réponse avec un autre cerveau."""
        with self.lock:
            self.on_event = on_event
            self.pending = None
            while self.conv["messages"] and self.conv["messages"][-1]["role"] == "assistant":
                self.conv["messages"].pop()
            while self.transcript and self.transcript[-1][0] == "assistant":
                self.transcript.pop()
            if not self.transcript:
                return {"text": "Il n'y a rien à refaire.", "actions": [], "files": [], "error": True}
            history.save(self.conv)
            take_produced()
            CURRENT["role"] = self.role
            self.turn_files = [f for f in self.turn_files if attachments.find(f)]
            self.native_engine = None
            self.complex = "demandé"
            return self._run(engine)

    def confirm(self, confirm_id: str, approved: bool, on_event=None) -> dict:
        with self.lock:
            self.on_event = on_event
            if not self.pending or self.pending["id"] != confirm_id:
                return {"text": "Cette demande de confirmation a expiré.", "actions": [], "files": []}
            engine = self.pending["engine"]
            CURRENT["role"] = self.role
            actions = self._resolve_pending(approved)
            reply = self._run(engine, continuing=True)
            reply["actions"] = actions + reply["actions"]
            return reply

    # ------------------------------------------------------------------ #
    def _run_one(self, engine: str, actions: list[str], continuing: bool) -> dict:
        p = self.project
        CURRENT["workspace"] = p.get("folder") if p and p.get("kind") == "code" and self.role == "admin" else None
        if engine == "claude":
            return self._claude_loop(actions, continuing)
        if engine == "mistral":
            if config.MISTRAL_API_KEY:
                return self._mistral_loop(actions, continuing)
            return self._ollama_loop(actions, continuing, engine="mistral", model=config.MISTRAL_LOCAL_MODEL)
        return self._ollama_loop(actions, continuing)

    @staticmethod
    def _problem(engine: str, e: Exception) -> str:
        if engine == "claude":
            return _claude_problem(e)
        if engine == "mistral" and config.MISTRAL_API_KEY:
            return _mistral_problem(e)
        model = config.MISTRAL_LOCAL_MODEL if engine == "mistral" else entrainement.modele_local()
        if isinstance(e, ollama.ResponseError):
            return (f"Erreur du modèle {model} : {e.error}. "
                    f"As-tu bien fait « ollama pull {model} » ?")
        if isinstance(e, (ConnectionError, httpx.HTTPError)):
            return "Le modèle local ne répond pas. Vérifie qu'Ollama est lancé."
        return f"Oups, une erreur inattendue : {e}"

    def _run(self, engine: str, continuing: bool = False) -> dict:
        """Lance le cerveau demandé. En mode auto, si un cerveau ne répond pas
        (plus de crédit, pas d'internet, panne...), on passe au suivant."""
        order = [engine]
        if self.mode in ("auto", "rapide"):
            chain = self.chain()
            order += chain[chain.index(engine) + 1:] if engine in chain else [e for e in chain if e != engine]
        problems: list[str] = []
        for i, eng in enumerate(order):
            actions: list[str] = []
            try:
                reply = self._run_one(eng, actions, continuing and i == 0)
                if problems:
                    reply["notice"] = (f"{ENGINE_NAMES[order[0]]} indisponible ({problems[0]}) : "
                                       f"réponse {FROM_ENGINE[eng]}.")
                return reply
            except Exception as e:  # filet de sécurité : Atlas ne doit jamais planter
                self._emit("reset")      # le texte déjà affiché de ce cerveau est effacé
                problems.append(self._problem(eng, e))
                # on repart proprement de l'historique pour le cerveau suivant
                self.pending = None
                self.native_engine = None
        return self._error(order[0], problems[0] if len(problems) == 1 else
                           problems[0] + "\n\nCerveaux de secours : " + " / ".join(problems[1:]))

    def _emit(self, kind: str, text: str = ""):
        if self.on_event:
            try:
                self.on_event(kind, text)
            except Exception:
                pass

    def _error(self, engine: str, message: str) -> dict:
        self.native_engine = None  # on repartira proprement du transcript
        self.pending = None
        self._remember("assistant", message, error=True)
        return {"text": message, "engine": engine, "actions": [], "files": take_produced(),
                "error": True, "conversation_id": self.conv["id"]}

    def _finish(self, engine: str, text: str, actions: list[str]) -> dict:
        text = text.strip() or "C'est fait."
        files = take_produced()
        self.transcript.append(("assistant", text + "".join(f"\n[Fichier créé : {f['name']}]" for f in files)))
        model = self.used_model if engine == "claude" else ""
        self._remember("assistant", text, actions=actions, files=files, engine=engine,
                       **({"model": model} if model else {}))
        return {"text": text, "engine": engine, "actions": actions, "files": files,
                **({"model": model} if model else {}), "conversation_id": self.conv["id"]}

    def _ask_confirmation(self, engine: str, calls: list[dict], actions: list[str]) -> dict:
        """calls = [{"id", "name", "args"}] ; on attend le feu vert de l'utilisateur."""
        self.pending = {"id": uuid.uuid4().hex, "engine": engine, "calls": calls}
        sensitive = " ; ".join(describe_call(c["name"], c["args"]) for c in calls
                               if _is_sensitive(c["name"]))
        text = "J'ai besoin de ton feu vert avant d'agir."
        self._remember("assistant", f"{text} ({sensitive})", actions=actions, confirm_prompt=True)
        return {"text": text, "engine": engine, "actions": actions, "files": [],
                "confirm": {"id": self.pending["id"], "description": sensitive},
                "conversation_id": self.conv["id"]}

    def _resolve_pending(self, approved: bool) -> list[str]:
        """Exécute (ou refuse) les outils en attente et ajoute leurs résultats."""
        p, self.pending = self.pending, None
        actions, results = [], []
        for c in p["calls"]:
            if _is_sensitive(c["name"]) and not approved:
                out = ToolOutput("L'utilisateur a refusé cette action. Ne la refais pas sans qu'il le redemande.")
                actions.append(f"refusé : {describe_call(c['name'], c['args'])}")
                results.append((c, out, True))
            else:
                actions.append(describe_call(c["name"], c["args"]))
                results.append((c, self._run_tool(c["name"], c["args"]), False))
        self._append_tool_results(p["engine"], results)
        return actions

    def _append_tool_results(self, engine: str, results):
        """results = [(appel, ToolOutput, refusé?)]"""
        if engine == "claude":
            blocks = []
            for c, out, refused in results:
                content = out.text
                if out.image:
                    media, data = attachments.image_b64(out.image)
                    content = [{"type": "text", "text": out.text},
                               {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}]
                blocks.append({"type": "tool_result", "tool_use_id": c["id"], "content": content,
                               **({"is_error": True} if refused or out.text.startswith("Erreur") else {})})
            self.native.append({"role": "user", "content": blocks})
        elif engine == "mistral" and config.MISTRAL_API_KEY:
            for c, out, _ in results:
                self.native.append({"role": "tool", "tool_call_id": c["id"], "name": c["name"],
                                    "content": out.text})
        else:
            for c, out, _ in results:
                msg = {"role": "tool", "content": out.text, "tool_name": c["name"]}
                if out.image:
                    msg["images"] = [str(out.image)]
                self.native.append(msg)

    def _run_tool(self, name: str, args: dict) -> ToolOutput:
        if name in self.excluded_tools:
            return ToolOutput(f"Erreur : l'outil {name} n'est pas disponible ici.")
        return run_tool(name, args)

    def _execute_or_pause(self, engine: str, calls: list[dict], actions: list[str]):
        """Exécute les outils, sauf s'il y en a un sensible : alors on demande."""
        if any(_is_sensitive(c["name"]) for c in calls):
            return self._ask_confirmation(engine, calls, actions)
        results = []
        for c in calls:
            results.append((c, self._run_tool(c["name"], c["args"]), False))
            actions.append(describe_call(c["name"], c["args"]))
        self._append_tool_results(engine, results)
        return None

    # ------------------------------------------------------------------ #
    #  Préparation de l'historique pour le cerveau choisi
    # ------------------------------------------------------------------ #
    def _prepare(self, engine: str):
        """Met l'historique au format du cerveau, puis ajoute le message en cours
        avec ses pièces jointes (images, PDF, documents)."""
        if self.native_engine != engine:
            self.native = [{"role": r, "content": t} for r, t in self.transcript[:-1]]
            self.native_engine = engine
        text = self.transcript[-1][1]
        paths = [attachments.find(f) for f in self.turn_files]
        if engine == "mistral" and config.MISTRAL_API_KEY:
            parts, extra = [], ""
            for p in paths:
                t, imgs = attachments.local_parts(p, attachments.describe(p)["name"])
                extra += t
                for img in imgs:
                    media, data = attachments.image_b64(Path(img))
                    parts.append({"type": "image_url", "image_url": f"data:{media};base64,{data}"})
            self.native.append({"role": "user", "content": ([{"type": "text", "text": text + extra}] + parts)
                                if parts else text + extra})
        elif engine == "claude":
            blocks = []
            for p in paths:
                blocks += attachments.claude_blocks(p, attachments.describe(p)["name"])
            self.native.append({"role": "user", "content": blocks + [{"type": "text", "text": text}]}
                               if blocks else {"role": "user", "content": text})
        else:
            images, extra = [], ""
            for p in paths:
                t, imgs = attachments.local_parts(p, attachments.describe(p)["name"])
                extra += t
                images += imgs
            msg = {"role": "user", "content": text + extra}
            if images:
                msg["images"] = images
            self.native.append(msg)

    # ------------------------------------------------------------------ #
    #  Cerveau 1 : Claude (API Anthropic)
    # ------------------------------------------------------------------ #
    def _claude_loop(self, actions: list[str], continuing: bool) -> dict:
        if not continuing:
            self._prepare("claude")
        client = anthropic.Anthropic()
        tools = claude_tools(self.role, self.is_code) + [CLAUDE_WEB_SEARCH]
        model = self.claude_model()
        fast = model == config.CLAUDE_FAST_MODEL
        self.used_model = model
        if fast:   # Haiku : réponses rapides, pas besoin de beaucoup réfléchir
            effort = config.CLAUDE_FAST_EFFORT
        else:
            effort = config.CLAUDE_EFFORT_VOICE if self.voice else config.CLAUDE_EFFORT_TEXT
        # Le repli automatique côté serveur n'existe pas pour Haiku (l'API refuserait la requête)
        extra = {} if fast else {"betas": [FALLBACK_BETA], "fallbacks": "default"}

        premier = True
        for _ in range(MAX_CODE_ROUNDS if self.is_code else MAX_TOOL_ROUNDS):
            # En flux : le texte s'affiche (et se dit) pendant que Claude l'écrit
            with client.beta.messages.stream(
                model=model,
                max_tokens=16000,
                system=self.system_prompt(),
                tools=tools,
                # Claude Fable refuse les blocs de réflexion renvoyés si le message système a changé
                # (l'heure, la mémoire…) : on les retire pour lui.
                messages=_sans_reflexion(self.native) if "fable" in model else self.native,
                output_config={"effort": effort},
                cache_control={"type": "ephemeral"},
                **extra,
            ) as stream:
                for chunk in stream.text_stream:
                    self._emit("delta", chunk)
                response = stream.get_final_message()
            depenses.ajouter(getattr(response, "model", None) or model, getattr(response, "usage", None), premier)
            premier = False

            if response.stop_reason == "refusal":
                self.native_engine = None
                return self._finish("claude", "Désolé, je ne peux pas t'aider pour ça.", actions)

            # On garde la réponse complète (y compris les blocs de réflexion)
            self.native.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "pause_turn":  # recherche web longue : on continue
                continue

            text = "".join(b.text for b in response.content if b.type == "text")
            if response.stop_reason != "tool_use":
                return self._finish("claude", text, actions)
            self._emit("reset")   # Claude utilise un outil : la vraie réponse viendra après

            calls = [{"id": b.id, "name": b.name, "args": b.input}
                     for b in response.content if b.type == "tool_use"]
            paused = self._execute_or_pause("claude", calls, actions)
            if paused:
                return paused

        return self._finish("claude", "J'ai fait beaucoup d'actions d'affilée, je m'arrête là.", actions)

    # ------------------------------------------------------------------ #
    #  Cerveau 2 : Mistral (API de Mistral AI, offre gratuite « Experiment »)
    # ------------------------------------------------------------------ #
    def _mistral_loop(self, actions: list[str], continuing: bool) -> dict:
        if not config.MISTRAL_API_KEY:
            raise MistralError("Aucune clé Mistral : ajoute MISTRAL_API_KEY dans le fichier .env.")
        if not continuing:
            self._prepare("mistral")
        tools = ollama_tools(self.role, self.is_code)  # même format « function » que Mistral

        with httpx.Client(timeout=120) as client:
            for _ in range(MAX_CODE_ROUNDS if self.is_code else MAX_TOOL_ROUNDS):
                r = client.post("https://api.mistral.ai/v1/chat/completions",
                                headers={"Authorization": f"Bearer {config.MISTRAL_API_KEY}"},
                                json={"model": config.MISTRAL_MODEL,
                                      "messages": [{"role": "system", "content": self.system_prompt()}]
                                      + self.native,
                                      "tools": tools, "tool_choice": "auto"})
                if r.status_code == 401:
                    raise MistralError("Mistral refuse la clé API : vérifie MISTRAL_API_KEY dans le fichier .env.")
                if r.status_code == 402:
                    raise MistralError("Ton compte Mistral n'a pas d'offre active : sur console.mistral.ai, "
                                       "active l'offre gratuite « Experiment » (partie Billing / Plans).")
                if r.status_code == 429:
                    raise MistralError("Limite de l'offre gratuite de Mistral atteinte pour l'instant.")
                if r.status_code >= 400:
                    raise MistralError(f"Mistral a renvoyé une erreur ({r.status_code}) : {r.text[:200]}")
                msg = r.json()["choices"][0]["message"]
                calls = msg.get("tool_calls") or []
                self.native.append({"role": "assistant", "content": msg.get("content") or "",
                                    **({"tool_calls": calls} if calls else {})})
                if not calls:
                    return self._finish("mistral", msg.get("content") or "", actions)

                parsed = []
                for tc in calls:
                    args = tc["function"].get("arguments") or {}
                    if isinstance(args, str):
                        try:
                            args = json.loads(args or "{}")
                        except ValueError:
                            args = {}
                    parsed.append({"id": tc.get("id"), "name": tc["function"]["name"], "args": args})
                paused = self._execute_or_pause("mistral", parsed, actions)
                if paused:
                    return paused

        return self._finish("mistral", "J'ai fait beaucoup d'actions d'affilée, je m'arrête là.", actions)

    # ------------------------------------------------------------------ #
    #  Cerveau 3 : modèle local (Ollama)
    # ------------------------------------------------------------------ #
    def _ollama_loop(self, actions: list[str], continuing: bool, engine: str = "local", model: str = "") -> dict:
        """Modèle sur ce PC via Ollama : qwen2.5 (« local ») ou Mistral (« mistral »)."""
        model = model or self.local_model or entrainement.modele_local()
        if not continuing:
            self._prepare(engine)
        client = ollama.Client(host=config.OLLAMA_HOST)

        tools = [t for t in ollama_tools(self.role, self.is_code)
                 if t["function"]["name"] not in self.excluded_tools]
        keep = self.local_keep_alive if self.local_keep_alive is not None else config.OLLAMA_KEEP_ALIVE

        def stream():
            return client.chat(
                model=model,
                messages=[{"role": "system", "content": self.system_prompt()}] + self.native,
                tools=None if self.tools_unsupported else tools,
                # Par défaut Ollama ne garde que 2 à 4k jetons : la liste des outils suffit à les
                # remplir et le début (personnalité, fiche profil…) était coupé.
                options={"num_ctx": config.OLLAMA_CTX},
                keep_alive=keep,   # reste chargé : pas d'attente au réveil
                stream=True,
            )

        retried_lang = False
        for _ in range(MAX_CODE_ROUNDS if self.is_code else MAX_TOOL_ROUNDS):
            content, tool_calls = "", []
            try:
                chunks = stream()
                first = next(chunks, None)
            except ollama.ResponseError as e:
                # Certains modèles (ex. Dolphin) ne gèrent pas les outils : on discute sans
                if "does not support tools" not in str(e).lower() or self.tools_unsupported:
                    raise
                self.tools_unsupported = True
                chunks = stream()
                first = next(chunks, None)
            for chunk in itertools.chain([first] if first is not None else [], chunks):
                m = chunk.message
                if m.content:
                    content += m.content
                    self._emit("delta", m.content)
                if m.tool_calls:
                    tool_calls += list(m.tool_calls)
            if not tool_calls and not self.tools_unsupported:
                # Certains modèles (Qwen) écrivent l'appel d'outil en texte au lieu de l'utiliser
                content, tool_calls = _text_tool_calls(content, {t["function"]["name"] for t in tools})
            if not tool_calls and not retried_lang and _mostly_cjk(content):
                # Qwen repasse parfois au chinois : on lui redemande, une fois, en français
                retried_lang = True
                self._emit("reset")
                self.native.append(ollama.Message(role="assistant", content=content))
                self.native.append({"role": "user", "content": "Réponds uniquement en français, sans aucun "
                                    "caractère chinois. Si tu voulais utiliser un outil, utilise-le."})
                continue
            msg = ollama.Message(role="assistant", content=content, tool_calls=tool_calls or None)
            self.native.append(msg)

            if not msg.tool_calls:
                return self._finish(engine, _strip_cjk(msg.content or ""), actions)
            self._emit("reset")

            calls = [{"id": None, "name": tc.function.name,
                      "args": dict(tc.function.arguments or {})}
                     for tc in msg.tool_calls]
            paused = self._execute_or_pause(engine, calls, actions)
            if paused:
                return paused

        return self._finish(engine, "J'ai fait beaucoup d'actions d'affilée, je m'arrête là.", actions)
