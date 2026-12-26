"""Dark Atlas : discussion privée avec des modèles locaux sans filtre (Ollama, sur ce PC).

- Réservé à l'administrateur (le compte du créateur).
- Navigation privée : rien n'est enregistré (pas d'historique, pas de mémoire, pas de
  synchronisation avec le téléphone). La conversation n'existe qu'en mémoire vive et
  disparaît quand on quitte Dark Atlas ou qu'on relance Atlas.
- Jamais Claude : uniquement le modèle local choisi. Tous les outils d'Atlas restent disponibles
  (sauf la mémoire), avec la même demande de confirmation pour les actions sensibles.
"""

import json
import re
import threading
from pathlib import Path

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
    for mid, info in entrainement.perso_de("dark").items():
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


# Fichiers créés en Dark Atlas (images, documents) : supprimés en quittant, sauf ceux que tu as
# téléchargés (le téléchargement en garde une copie dans ton dossier Téléchargements).
# La liste est gardée sur le disque pour les supprimer aussi si Atlas a été fermé avant.
def _fichier_crees():
    from .config import DATA_DIR
    return DATA_DIR / "dark_a_supprimer.json"


def _crees() -> list[str]:
    try:
        return json.loads(_fichier_crees().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _noter_crees(noms: list[str]):
    if noms:
        with _lock:
            _fichier_crees().write_text(json.dumps(sorted(set(_crees() + noms))), encoding="utf-8")


def supprimer_crees():
    from .config import OUTPUT_DIR
    noms = _crees()
    for nom in noms:
        try:
            (OUTPUT_DIR / Path(nom).name).unlink(missing_ok=True)
        except OSError:
            pass
    _fichier_crees().unlink(missing_ok=True)


def oublier(user: str):
    """Quitter Dark Atlas : la conversation, les fichiers envoyés et les fichiers créés pendant
    la session disparaissent (sauf les copies que tu as téléchargées)."""
    from . import attachments
    supprimer_crees()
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
    if not fichiers and demande_image(texte):
        return _marquer(_image(b, texte, mid, on_event), mid, texte)
    rep = b.ask(texte, fichiers, voix, on_event=on_event)
    return _marquer(rep, mid, texte)


# --------------------------------------------------------------------------- #
#  Images : Atlas lance lui-même Stable Diffusion (les petits modèles inventent
#  souvent de faux liens d'images au lieu d'utiliser l'outil)
# --------------------------------------------------------------------------- #
_VERBE = re.compile(r"\b(g[ée]n[èe]re\w*|dessine\w*|cr[ée]e\w*|fai[st]\w*|faire|montre\w*|imagine\w*|produi\w*)\b", re.I)
_OBJET = re.compile(r"\b(images?|dessins?|photos?|illustrations?|portraits?|fonds? d'[ée]cran|wallpapers?|"
                    r"logos?|affiches?|posters?|avatars?)\b", re.I)
_SEUL = re.compile(r"^\s*(peux-tu\s+|tu peux\s+|stp\s+)?(dessine\w*|g[ée]n[èée]re\w*|image d[e'u])", re.I)
# « génère-moi un mot de passe » : pas une image
_PAS_IMAGE = re.compile(r"\b(textes?|mots? de passe|listes?|codes?|histoires?|phrases?|po[èe]mes?|id[ée]es?|noms?|"
                        r"r[ée]sum[ée]s?|blagues?|lettres?|e-?mails?|messages?|scripts?|tableaux?|documents?|"
                        r"chansons?|paroles|questions?|nombres?|chiffres?|playlists?|rapports?|cv|quiz)\b", re.I)

PROMPT_SD = (
    "You write prompts for Stable Diffusion. Turn the user's request into ONE detailed English prompt "
    "(subject, style, lighting, framing, quality keywords), comma-separated. Reply with the prompt only: "
    "no quotes, no explanation, no other language."
)


def demande_image(texte: str) -> bool:
    if _VERBE.search(texte) and _OBJET.search(texte):
        return True
    return bool(_SEUL.search(texte)) and (texte.lower().lstrip().startswith("dessine")
                                          or not _PAS_IMAGE.search(texte))


def _image(b, texte: str, mid: str, on_event=None) -> dict:
    from .brain import Brain, _strip_cjk
    from .tools import CURRENT, describe_call, run_tool, take_produced

    def ev(kind, t=""):
        if on_event:
            on_event(kind, t)

    with Brain.lock:
        ev("delta", "Je prépare l'image avec Stable Diffusion… (ça peut prendre quelques minutes)")
        try:
            r = _client().chat(model=mid, keep_alive=GARDER, options={"temperature": 0.4},
                               messages=[{"role": "system", "content": PROMPT_SD},
                                         {"role": "user", "content": texte}])
            prompt = _strip_cjk(r.message.content or "").strip().strip('"«»').strip()
        except Exception:
            prompt = ""
        prompt = prompt.splitlines()[0][:900] if prompt else texte
        # Qwen libère la mémoire avant que Stable Diffusion charge son propre modèle
        try:
            _client().generate(model=mid, prompt="", keep_alive=0)
        except Exception:
            pass
        CURRENT["role"] = "admin"
        take_produced()
        out = run_tool("generate_image", {"prompt": prompt})
        files = take_produced()
        ev("reset")
        if files:
            texte_rep = f"Voilà ton image.\n\n*Description utilisée : {prompt}*"
        else:
            texte_rep = "Je n'ai pas pu créer l'image. " + out.text.removeprefix("Erreur : ").replace(
                "Explique à l'utilisateur de ", "Il faut ")
        action = describe_call("generate_image", {"prompt": prompt})
        # la conversation privée garde la trace (pour la suite de la discussion)
        b.transcript.append(("user", texte))
        b.transcript.append(("assistant", texte_rep + "".join(f"\n[Fichier créé : {f['name']}]" for f in files)))
        b.native_engine = None
        b._remember("user", texte)
        b._remember("assistant", texte_rep, files=files, actions=[action], engine="local")
    return {"text": texte_rep, "actions": [action], "files": files, **({} if files else {"error": True})}


def confirmer(user: str, confirm_id: str, ok: bool) -> dict:
    b = _cerveaux.get(user)
    if not b:
        return {"text": "Cette demande de confirmation a expiré.", "actions": [], "files": []}
    return _marquer(b.confirm(confirm_id, ok), b.local_model or "", "")


_FAUSSE_IMAGE = re.compile(r"!\[[^\]]*\]\((https?://[^)\s]+)\)")


def _marquer(rep: dict, mid: str, question: str) -> dict:
    rep = {**rep, "engine": "dark", "model": mid}
    _noter_crees([f["name"] for f in rep.get("files") or [] if f.get("url", "").startswith("/files/")])
    texte = rep.get("text") or ""
    if _FAUSSE_IMAGE.search(texte) and not rep.get("files"):
        # image « inventée » par le modèle : le lien ne mène à rien
        rep["text"] = (_FAUSSE_IMAGE.sub("", texte).strip() +
                       "\n\n*(Le modèle a inventé un lien d'image. Pour une vraie image, demande "
                       "« génère une image de … ».)*")
    if question and not rep.get("confirm"):
        rep["question"] = question
    return rep
