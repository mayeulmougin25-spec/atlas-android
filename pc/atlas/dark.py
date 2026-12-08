"""Dark Atlas : discussion privée avec des modèles locaux sans filtre (Ollama, sur ce PC).

- Réservé à l'administrateur (le compte du créateur).
- Navigation privée : rien n'est enregistré (pas d'historique, pas de mémoire, pas de
  synchronisation avec le téléphone). La conversation n'existe qu'en mémoire vive et
  disparaît quand on quitte Dark Atlas ou qu'on relance Atlas.
- Ni Claude ni les outils d'Atlas : le modèle local discute, il n'agit pas sur le PC.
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

CONSIGNE = (
    "Tu es Dark Atlas, le mode privé d'Atlas, l'assistant personnel de ton créateur. "
    "Tu parles français et tu le tutoies. Réponds de façon directe et franche, sans morale "
    "ni avertissements inutiles. Si tu ne sais pas quelque chose, dis-le au lieu d'inventer."
)
MAX_TOURS = 30           # on oublie le début des très longues conversations
CTX = 8192
GARDER = "10m"           # libère la mémoire 10 minutes après la dernière question

_conversations: dict[str, list[dict]] = {}   # par utilisateur, en mémoire vive seulement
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


def oublier(user: str):
    with _lock:
        _conversations.pop(user, None)


def demander(user: str, texte: str, mid: str, on_event=None) -> dict:
    """Envoie la question au modèle local, en direct (on_event("delta", morceau))."""
    from . import entrainement
    if mid not in ids():
        return {"text": "Modèle inconnu.", "error": True, "actions": [], "files": []}
    if entrainement.en_cours():
        return {"text": "Un entraînement est en cours : arrête-le (bouton « Entraîner ») pour discuter.",
                "error": True, "actions": [], "files": [], "engine": "dark"}
    with _lock:
        msgs = _conversations.setdefault(user, [])
        msgs.append({"role": "user", "content": texte})
        del msgs[:-MAX_TOURS * 2]
        historique = list(msgs)
    contenu = ""
    try:
        for chunk in _client().chat(
                model=mid, stream=True, keep_alive=GARDER, options={"num_ctx": CTX},
                messages=[{"role": "system", "content": CONSIGNE}] + historique):
            morceau = chunk.message.content or ""
            if morceau:
                contenu += morceau
                if on_event:
                    on_event("delta", morceau)
    except ollama.ResponseError as e:
        with _lock:
            if msgs and msgs[-1]["role"] == "user":
                msgs.pop()
        if on_event:
            on_event("reset")
        manque = "not found" in str(e).lower()
        return {"text": ("Ce modèle n'est pas encore installé : télécharge-le en haut de Dark Atlas."
                         if manque else f"Erreur du modèle : {e.error}"),
                "error": True, "actions": [], "files": [], "engine": "dark"}
    except Exception as e:
        with _lock:
            if msgs and msgs[-1]["role"] == "user":
                msgs.pop()
        if on_event:
            on_event("reset")
        return {"text": f"Ollama ne répond pas (est-il lancé sur ce PC ?) : {str(e)[:200]}",
                "error": True, "actions": [], "files": [], "engine": "dark"}
    contenu = contenu.strip() or "…"
    with _lock:
        msgs.append({"role": "assistant", "content": contenu})
    return {"text": contenu, "engine": "dark", "model": mid, "question": texte, "actions": [], "files": []}
