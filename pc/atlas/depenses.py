"""Compteur des dépenses de l'API Claude (estimation, en dollars).

Chaque réponse de Claude est chiffrée avec les jetons réellement utilisés (usage renvoyé
par l'API) et le prix public du modèle qui a répondu. Les dépenses du téléphone sont
envoyées par l'appli à la synchronisation. Le montant exact reste celui de la facture
sur console.anthropic.com.
"""

import json
import threading
import time

from .config import DATA_DIR

FICHIER = DATA_DIR / "depenses.json"
_verrou = threading.Lock()

# Prix en dollars par million de jetons : (entrée, sortie, lecture du cache)
PRIX = [
    ("fable", (8.0, 40.0, 0.20)),
    ("mythos", (8.0, 40.0, 0.20)),
    ("opus-5-6", (4.0, 20.0, 0.20)),
    ("opus-5-5", (4.0, 20.0, 0.20)),
    ("opus", (5.0, 25.0, 0.50)),
    ("sonnet-4", (3.0, 15.0, 0.30)),
    ("sonnet", (2.0, 10.0, 0.10)),
    ("haiku-5", (0.10, 0.50, 0.01)),
    ("haiku", (1.0, 5.0, 0.10)),
]
RECHERCHE_WEB = 0.01     # dollar par recherche sur internet
ECRITURE_CACHE = 1.25    # mise en cache : 1,25 x le prix d'entrée


def prix(modele: str) -> tuple[float, float, float]:
    m = (modele or "").lower()
    for cle, p in PRIX:
        if cle in m:
            return p
    return 4.0, 20.0, 0.40


def _champ(obj, nom):
    if obj is None:
        return 0
    v = obj.get(nom) if isinstance(obj, dict) else getattr(obj, nom, None)
    return v or 0


def cout(modele: str, usage) -> float:
    entree, sortie, lecture = prix(modele)
    total = (_champ(usage, "input_tokens") * entree
             + _champ(usage, "cache_creation_input_tokens") * entree * ECRITURE_CACHE
             + _champ(usage, "cache_read_input_tokens") * lecture
             + _champ(usage, "output_tokens") * sortie) / 1_000_000
    outils = usage.get("server_tool_use") if isinstance(usage, dict) else getattr(usage, "server_tool_use", None)
    return total + _champ(outils, "web_search_requests") * RECHERCHE_WEB


def _mois() -> str:
    return time.strftime("%Y-%m")


def _lire() -> dict:
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _ecrire(d: dict):
    FICHIER.parent.mkdir(parents=True, exist_ok=True)
    FICHIER.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def ajouter(modele: str, usage, nouveau_message: bool = True):
    """Compte une réponse de Claude faite par le PC. Ne plante jamais."""
    try:
        montant = cout(modele, usage)
        with _verrou:
            d = _lire()
            pc = d.setdefault(_mois(), {}).setdefault("pc", {"usd": 0.0, "messages": 0, "par_modele": {}})
            pc["usd"] += montant
            if nouveau_message:
                pc["messages"] += 1
            pc["par_modele"][modele] = pc["par_modele"].get(modele, 0.0) + montant
            _ecrire(d)
    except Exception:
        pass


def telephone(mois: str, usd: float, messages: int, par_modele: dict):
    """Totaux du mois envoyés par l'appli du téléphone (elle garde son propre compte)."""
    if len(mois) != 7 or mois[4] != "-":
        return
    with _verrou:
        d = _lire()
        d.setdefault(mois, {})["telephone"] = {
            "usd": max(0.0, float(usd)), "messages": max(0, int(messages)),
            "par_modele": {str(k)[:60]: float(v) for k, v in list(par_modele.items())[:20]}}
        _ecrire(d)


def resume() -> dict:
    d = _lire()
    mois = _mois()
    annee, m = int(mois[:4]), int(mois[5:])
    precedent = f"{annee - 1}-12" if m == 1 else f"{annee}-{m - 1:02d}"

    def bilan(cle):
        x = d.get(cle, {})
        vide = {"usd": 0.0, "messages": 0, "par_modele": {}}
        pc, tel = x.get("pc", vide), x.get("telephone", vide)
        modeles: dict[str, float] = {}
        for src in (pc, tel):
            for k, v in src.get("par_modele", {}).items():
                modeles[k] = modeles.get(k, 0.0) + v
        return {"mois": cle, "pc": pc, "telephone": tel, "total": pc["usd"] + tel["usd"],
                "messages": pc["messages"] + tel["messages"],
                "par_modele": dict(sorted(modeles.items(), key=lambda kv: -kv[1]))}

    return {"ce_mois": bilan(mois), "mois_precedent": bilan(precedent)}
