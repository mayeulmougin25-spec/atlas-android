"""Dark Atlas : discussion privée avec des modèles locaux sans filtre (Ollama, sur ce PC).

- Réservé à l'administrateur (le compte du créateur).
- Navigation privée : rien n'est enregistré (pas d'historique, pas de mémoire, pas de
  synchronisation avec le téléphone). La conversation n'existe qu'en mémoire vive et
  disparaît quand on quitte Dark Atlas ou qu'on relance Atlas.
- Jamais Claude : uniquement le modèle local choisi. Tous les outils d'Atlas restent disponibles
  (sauf la mémoire), avec la même demande de confirmation pour les actions sensibles.
"""

import threading

import ollama

from . import config

# Les deux familles de modèles « non censurés » :
MODELES = [
    {"id": "dolphin3", "nom": "Dolphin 3",
     "desc": "Réentraîné sans les refus (8B, ~4,9 Go)"},
    {"id": "huihui_ai/qwen2.5-abliterate:7b", "nom": "Qwen 2.5 abliterated",
     "desc": "Mécanisme de refus retiré (7B, ~4,7 Go)"},
]


def modeles() -> list[dict]:
    """Les modèles de base + ceux que tu as entraînés (« … · perso »)."""
    from . import entrainement
    out = list(MODELES)
    for mid, info in entrainement.perso().items():
        out.append({"id": mid, "nom": info.get("nom", mid), "perso": True,
                    "desc": f"Entraîné sur {info.get('exemples', '?')} de tes exemples"})
    return out


def ids() -> set[str]:
    return {m["id"] for m in modeles()}

CONSIGNE = (   # consigne courte utilisée pour l'entraînement
    "Tu es Dark Atlas, le mode privé d'Atlas, l'assistant personnel de ton créateur. "
    "Tu parles français et tu le tutoies. Réponds de façon directe et franche, sans morale "
    "ni avertissements inutiles. Si tu ne sais pas quelque chose, dis-le au lieu d'inventer."
)
GARDER = "10m"           # libère la mémoire 10 minutes après la dernière question

_cerveaux: dict = {}                         # par utilisateur, en mémoire vive seulement
_envois: dict[str, list[str]] = {}           # fichiers envoyés pendant la session privée
OUTILS_RETIRES = ("remember", "forget")      # la mémoire d'Atlas n'est pas modifiée en privé
CONSIGNE_PRIVEE = (
    "\n\nMODE DARK ATLAS (navigation privée) : rien de cette conversation n'est enregistré et "
    "tu ne mémorises rien. Tu tournes sur un modèle local sans filtre. Réponds de façon directe "
    "et franche, sans morale ni avertissements inutiles. Si tu ne sais pas quelque chose, dis-le "
    "au lieu d'inventer. Réponds TOUJOURS en français, jamais en chinois ni en anglais. Pour agir "
    "(créer une image, ouvrir une appli…), appelle directement l'outil au lieu de dire que tu vas le faire."
)
_lock = threading.Lock()
telechargements: dict[str, dict] = {}        # id -> {"etat", "pourcent", "message"}


def _client() -> ollama.Client:
    return ollama.Client(host=config.OLLAMA_HOST)


def _installes() -> set[str]:
    try:
        noms = {m.model for m in _client().list().models}
    except Exception:
        return set()
    out = set()
    for mid in ids():
        complet = mid if ":" in mid else mid + ":latest"
        if complet in noms or mid in noms:
            out.add(mid)
    return out


def statut() -> dict:
    from . import entrainement
    installes = _installes()
    try:
        _client().list()
        ollama_ok = True
    except Exception:
        ollama_ok = False
    return {"ollama": ollama_ok, "entrainement": entrainement.en_cours(),
            "modeles": [{**m, "installe": m["id"] in installes,
                         "telechargement": telechargements.get(m["id"])} for m in modeles()]}


def telecharger(mid: str):
    """Télécharge un modèle en arrière-plan (« ollama pull »), avec la progression."""
    if mid not in {m["id"] for m in MODELES}:
        raise ValueError("modèle inconnu")
    if (telechargements.get(mid) or {}).get("etat") == "en cours":
        return

    def run():
        t = telechargements[mid] = {"etat": "en cours", "pourcent": 0, "message": "Démarrage…"}
        try:
            for p in _client().pull(mid, stream=True):
                if p.total and p.completed:
                    t["pourcent"] = int(p.completed * 100 / p.total)
                t["message"] = p.status or ""
            t.update(etat="fini", pourcent=100, message="Installé")
        except Exception as e:
            t.update(etat="erreur", message=f"Téléchargement impossible : {str(e)[:200]}")

    threading.Thread(target=run, daemon=True, name="atlas-dark-pull").start()


def _cerveau(user: str, mid: str):
    """Le cerveau d'Atlas, en version privée : modèle local sans filtre, jamais Claude,
    rien d'enregistré, pas d'outil de mémoire. Tous les autres outils restent disponibles."""
    from .brain import Brain
    b = _cerveaux.get(user)
    if b is None:
        b = Brain(user=user, role="admin")
        b.ephemeral = True                    # pas d'historique, pas de synchro avec le téléphone
        b.allow_paid = False                  # jamais Claude
        b.forced_engine = "local"             # pas de cerveau de secours
        b.excluded_tools = set(OUTILS_RETIRES)
        b.local_keep_alive = GARDER
        b.extra_prompt = CONSIGNE_PRIVEE
        _cerveaux[user] = b
    if b.local_model != mid:
        b.local_model = mid
        b.tools_unsupported = False
    return b


def oublier(user: str):
    """Quitter Dark Atlas : la conversation et les fichiers envoyés pendant la session disparaissent."""
    from . import attachments
    with _lock:
        _cerveaux.pop(user, None)
        envoyes = _envois.pop(user, [])
    for fid in envoyes:
        try:
            f = attachments.find(fid)
            if f:
                f.unlink(missing_ok=True)
        except Exception:
            pass


def demander(user: str, texte: str, mid: str, on_event=None, fichiers: list[str] | None = None,
             voix: bool = False) -> dict:
    """Envoie la demande au cerveau privé, en direct (on_event("delta", morceau))."""
    from . import entrainement
    if mid not in ids():
        return {"text": "Modèle inconnu.", "error": True, "actions": [], "files": []}
    if entrainement.en_cours():
        return {"text": "Un entraînement est en cours : arrête-le (bouton « Entraîner ») pour discuter.",
                "error": True, "actions": [], "files": [], "engine": "dark"}
    with _lock:
        b = _cerveau(user, mid)
        _envois.setdefault(user, []).extend(fichiers or [])
    rep = b.ask(texte, fichiers, voix, on_event=on_event)
    return _marquer(rep, mid, texte)


def confirmer(user: str, confirm_id: str, ok: bool) -> dict:
    b = _cerveaux.get(user)
    if not b:
        return {"text": "Cette demande de confirmation a expiré.", "actions": [], "files": []}
    return _marquer(b.confirm(confirm_id, ok), b.local_model or "", "")


def _marquer(rep: dict, mid: str, question: str) -> dict:
    rep = {**rep, "engine": "dark", "model": mid}
    if question and not rep.get("confirm"):
        rep["question"] = question
    return rep
