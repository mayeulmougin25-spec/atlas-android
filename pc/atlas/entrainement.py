"""Entraînement des modèles locaux (gratuits) sur tes propres exemples : ceux de Dark Atlas,
et le modèle gratuit d'Atlas (Qwen 2.5). Chaque « espace » (dark / atlas) a ses propres exemples.

- Exemples : sous une réponse de Dark Atlas, « 👍 Garder » enregistre la question et la réponse
  (corrigée si tu veux) dans data/entrainement/exemples.jsonl. C'est la seule chose que Dark Atlas
  enregistre, et seulement quand tu cliques.
- PC avec une carte NVIDIA (8 Go ou plus) : « Entraîner » installe les outils (une seule fois),
  entraîne pendant le temps choisi, puis ajoute le nouveau modèle dans Ollama (« … · perso »).
  Pendant l'entraînement, Dark Atlas est en pause.
- Sans carte NVIDIA : Atlas prépare un notebook Google Colab (entraînement gratuit chez Google),
  puis importe le fichier .gguf que tu ramènes.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from .config import DATA_DIR, OLLAMA_HOST

DOSSIER = DATA_DIR / "entrainement"
EXEMPLES = DOSSIER / "exemples.jsonl"          # exemples de Dark Atlas
EXEMPLES_ATLAS = DOSSIER / "exemples_atlas.jsonl"   # exemples d'Atlas (mode normal)
ACTIF = DOSSIER / "actif.json"        # modèle entraîné utilisé par Atlas à la place de qwen2.5
ENV = DOSSIER / "env"                 # Python à part pour PyTorch & co (~5 Go, une seule fois)
HF = DOSSIER / "hf"                   # modèles de base téléchargés depuis Hugging Face
TRAVAIL = DOSSIER / "travail"
IMPORTER = DOSSIER / "importer"       # dépose ici le .gguf entraîné sur Colab
PERSO = DOSSIER / "perso.json"        # les modèles entraînés
SCRIPT = Path(__file__).with_name("script_entrainement.py")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

MIN_EXEMPLES = 20
VRAM_MIN_GO = 8
DUREES = [15, 30, 60, 120, 240]       # minutes proposées

# Modèle Ollama -> même modèle en version complète sur Hugging Face (pour l'entraînement)
BASES_DARK = {
    "dolphin3": {"hf": "dphn/Dolphin3.0-Llama3.1-8B", "court": "dolphin3", "nom": "Dolphin 3"},
    "huihui_ai/qwen2.5-abliterate:7b": {"hf": "huihui-ai/Qwen2.5-7B-Instruct-abliterated",
                                         "court": "qwen", "nom": "Qwen 2.5 abliterated"},
}
BASES_ATLAS = {
    "qwen2.5:7b": {"hf": "Qwen/Qwen2.5-7B-Instruct", "court": "qwen-atlas", "nom": "Qwen 2.5 (Atlas)"},
}
BASES = {**BASES_DARK, **BASES_ATLAS}

CONSIGNE_ATLAS = ("Tu es Atlas, l'assistant personnel IA de ton créateur. Tu réponds toujours en français, "
                  "de façon naturelle, claire et utile.")


def espace_de(base: str) -> str:
    return "atlas" if base in BASES_ATLAS else "dark"


def _fichier(espace: str) -> Path:
    return EXEMPLES_ATLAS if espace == "atlas" else EXEMPLES


def _consigne(espace: str) -> str:
    if espace == "atlas":
        return CONSIGNE_ATLAS
    from .dark import CONSIGNE
    return CONSIGNE


def modele_local() -> str:
    """Modèle gratuit utilisé par Atlas : le modèle entraîné s'il est activé, sinon celui du .env."""
    from .config import OLLAMA_MODEL
    try:
        m = json.loads(ACTIF.read_text(encoding="utf-8")).get("atlas") or ""
    except (OSError, ValueError):
        m = ""
    return m if m and m in perso() else OLLAMA_MODEL


def activer(modele: str | None):
    """Utilise (ou n'utilise plus, avec None) un modèle entraîné comme modèle gratuit d'Atlas."""
    if modele and perso().get(modele, {}).get("espace") != "atlas":
        raise ValueError("Ce modèle n'a pas été entraîné pour Atlas.")
    DOSSIER.mkdir(parents=True, exist_ok=True)
    ACTIF.write_text(json.dumps({"atlas": modele or ""}), encoding="utf-8")

etat = {"phase": "repos", "message": "", "pourcent": 0, "base": "", "debut": 0, "fin_prevue": 0,
        "etape": 0, "total": 0, "perte": None}
_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_stop = DOSSIER / "stop"


# --------------------------------------------------------------------------- #
#  Exemples
# --------------------------------------------------------------------------- #
def exemples(espace: str = "dark") -> list[dict]:
    f = _fichier(espace)
    if not f.exists():
        return []
    out = []
    for ligne in f.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(ligne))
        except ValueError:
            pass
    return out


def _ecrire(liste: list[dict], espace: str = "dark"):
    DOSSIER.mkdir(parents=True, exist_ok=True)
    f = _fichier(espace)
    tmp = f.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in liste), encoding="utf-8")
    os.replace(tmp, f)


def garder(question: str, reponse: str, modele: str = "", espace: str = "dark") -> dict:
    question, reponse = question.strip(), reponse.strip()
    if not question or not reponse:
        raise ValueError("Il faut une question et une réponse.")
    ex = {"id": uuid.uuid4().hex[:10], "date": time.time(), "modele": modele,
          "messages": [{"role": "user", "content": question[:8000]},
                       {"role": "assistant", "content": reponse[:8000]}]}
    with _lock:
        _ecrire(exemples(espace) + [ex], espace)
    return ex


def supprimer(ex_id: str | None, espace: str = "dark"):
    """Supprime un exemple, ou tous (ex_id=None)."""
    with _lock:
        _ecrire([] if ex_id is None else [e for e in exemples(espace) if e["id"] != ex_id], espace)


# --------------------------------------------------------------------------- #
#  Carte graphique, modèles entraînés
# --------------------------------------------------------------------------- #
_gpu_cache: dict = {}


def gpu() -> dict | None:
    """Carte NVIDIA détectée ({"nom", "vram_go"}), sinon None."""
    if "v" in _gpu_cache:
        return _gpu_cache["v"]
    info = None
    exe = shutil.which("nvidia-smi")
    if exe:
        try:
            r = subprocess.run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW)
            ligne = r.stdout.strip().splitlines()[0]
            nom, mem = [x.strip() for x in ligne.split(",")[:2]]
            info = {"nom": nom, "vram_go": round(float(mem) / 1024, 1)}
        except Exception:
            info = None
    _gpu_cache["v"] = info
    return info


def perso() -> dict:
    try:
        return json.loads(PERSO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _enregistrer_perso(nom_ollama: str, base: str, nb: int, origine: str):
    d = perso()
    d[nom_ollama] = {"nom": f"{BASES[base]['nom']} · perso", "base": base, "date": time.time(),
                     "exemples": nb, "origine": origine, "espace": espace_de(base)}
    DOSSIER.mkdir(parents=True, exist_ok=True)
    PERSO.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def nom_perso(base: str) -> str:
    return f"{espace_de(base)}-perso-{BASES[base]['court']}"


def perso_de(espace: str) -> dict:
    return {k: v for k, v in perso().items() if v.get("espace", "dark") == espace}


def en_cours() -> bool:
    return etat["phase"] not in ("repos", "fini", "erreur")


def statut(espace: str = "dark") -> dict:
    g = gpu()
    bases = BASES_ATLAS if espace == "atlas" else BASES_DARK
    return {**etat, "en_cours": en_cours(), "gpu": g, "espace": espace,
            "espace_en_cours": espace_de(etat["base"]) if etat.get("base") else "",
            "local_possible": bool(g and g["vram_go"] >= VRAM_MIN_GO),
            "vram_min": VRAM_MIN_GO, "nb_exemples": len(exemples(espace)), "min_exemples": MIN_EXEMPLES,
            "durees": DUREES, "bases": [{"id": k, "nom": v["nom"]} for k, v in bases.items()],
            "perso": perso_de(espace), "dossier_import": str(IMPORTER),
            "modele_actif": modele_local() if espace == "atlas" else "",
            "a_importer": sorted(p.name for p in IMPORTER.glob("*.gguf")) if IMPORTER.exists() else [],
            "env_installe": _python_env().exists()}


# --------------------------------------------------------------------------- #
#  Entraînement sur ce PC (carte NVIDIA)
# --------------------------------------------------------------------------- #
def _python_env() -> Path:
    return ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _python_atlas() -> str:
    exe = Path(sys.executable)
    py = exe.with_name("python.exe")          # pythonw.exe ne convient pas pour créer un venv
    return str(py if py.exists() else exe)


def _maj(**kw):
    etat.update(kw)


def _run(cmd: list[str], message: str, timeout: int = 7200):
    _maj(message=message)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(f"{message} : échec\n" + (r.stderr or r.stdout).strip()[-600:])


def _installer_env():
    """PyTorch (version carte NVIDIA) + transformers/peft/bitsandbytes, dans un Python séparé
    pour ne rien casser dans Atlas. ~5 Go à télécharger, une seule fois."""
    py = _python_env()
    if py.exists() and (ENV / "atlas_ok").exists():
        return
    _maj(phase="installation", pourcent=0)
    if not py.exists():
        try:
            _run([_python_atlas(), "-m", "venv", str(ENV)], "Création de l'environnement")
        except Exception:
            _run([_python_atlas(), "-m", "pip", "install", "-q", "virtualenv"], "Installation de virtualenv")
            _run([_python_atlas(), "-m", "virtualenv", str(ENV)], "Création de l'environnement")
    pip = [str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check"]
    _run(pip + ["--upgrade", "pip"], "Mise à jour de pip")
    _maj(pourcent=10)
    _run(pip + ["torch", "--index-url", "https://download.pytorch.org/whl/cu124"],
         "Téléchargement de PyTorch pour ta carte graphique (~2,5 Go, patience)")
    _maj(pourcent=70)
    _run(pip + ["transformers", "peft", "accelerate", "bitsandbytes", "safetensors", "sentencepiece"],
         "Installation des outils d'entraînement")
    _run([str(py), "-c", "import torch; assert torch.cuda.is_available(), 'CUDA indisponible'"],
         "Vérification de la carte graphique")
    (ENV / "atlas_ok").write_text("ok")
    _maj(pourcent=100)


def _liberer_ollama():
    """Décharge les modèles d'Ollama pour laisser toute la carte graphique à l'entraînement."""
    try:
        import ollama
        c = ollama.Client(host=OLLAMA_HOST)
        for m in c.ps().models:
            c.generate(model=m.model, prompt="", keep_alive=0)
    except Exception:
        pass


def demarrer(base: str, minutes: float) -> dict:
    if base not in BASES:
        raise ValueError("Modèle de base inconnu.")
    g = gpu()
    if not g or g["vram_go"] < VRAM_MIN_GO:
        raise ValueError(f"Il faut une carte NVIDIA avec au moins {VRAM_MIN_GO} Go pour entraîner sur ce PC. "
                         "Utilise Google Colab à la place.")
    espace = espace_de(base)
    exs = exemples(espace)
    if len(exs) < MIN_EXEMPLES:
        raise ValueError(f"Il faut au moins {MIN_EXEMPLES} exemples gardés (tu en as {len(exs)}).")
    with _lock:
        if en_cours():
            raise ValueError("Un entraînement est déjà en cours.")
        _stop.unlink(missing_ok=True)
        _maj(phase="installation", message="Préparation…", pourcent=0, base=base, debut=time.time(),
             fin_prevue=0, etape=0, total=0, perte=None)
    threading.Thread(target=_entrainer, args=(base, float(minutes), exs, _consigne(espace)),
                     daemon=True, name="atlas-entrainement").start()
    return statut()


def arreter() -> dict:
    """Arrête l'entraînement : ce qui est déjà appris est gardé (et importé dans Ollama)."""
    if en_cours():
        DOSSIER.mkdir(parents=True, exist_ok=True)
        _stop.write_text("stop")
        if etat["phase"] == "installation":
            etat["message"] = "Arrêt après l'installation…"
    return statut()


def _entrainer(base: str, minutes: float, exs: list[dict], consigne: str):
    global _proc
    sortie = TRAVAIL / BASES[base]["court"]
    try:
        _installer_env()
        if _stop.exists():
            _maj(phase="repos", message="Entraînement annulé.")
            return
        shutil.rmtree(sortie, ignore_errors=True)
        sortie.mkdir(parents=True, exist_ok=True)
        data = sortie / "exemples.jsonl"
        data.write_text("".join(json.dumps({"messages": e["messages"]}, ensure_ascii=False) + "\n"
                                for e in exs), encoding="utf-8")
        _liberer_ollama()
        prog = sortie / "progression.json"
        # le temps d'entraînement commence après le téléchargement du modèle de base
        _maj(phase="chargement", message="Téléchargement du modèle de base (~16 Go la première fois)…",
             pourcent=0)
        env = {**os.environ, "HF_HOME": str(HF), "PYTHONIOENCODING": "utf-8",
               "HF_HUB_DISABLE_TELEMETRY": "1", "TOKENIZERS_PARALLELISM": "false"}
        log = open(sortie / "journal.txt", "w", encoding="utf-8")
        # copie à part : lancé depuis le dossier d'Atlas, il tomberait sur des fichiers d'Atlas
        # qui portent le nom de modules de Python (ex. profile.py)
        script = sortie / "entrainer.py"
        shutil.copyfile(SCRIPT, script)
        _proc = subprocess.Popen(
            [str(_python_env()), str(script), "--base", BASES[base]["hf"], "--data", str(data),
             "--out", str(sortie), "--minutes", str(minutes), "--system", consigne,
             "--progress", str(prog), "--stop", str(_stop)],
            stdout=log, stderr=subprocess.STDOUT, env=env, creationflags=NO_WINDOW)
        while _proc.poll() is None:
            time.sleep(2)
            _lire_progression(prog)
        log.close()
        _lire_progression(prog)
        if _proc.returncode != 0 or not (sortie / "fusion").exists():
            fin = (sortie / "journal.txt").read_text(encoding="utf-8", errors="replace")[-500:]
            raise RuntimeError(etat.get("message") if etat["phase"] == "erreur" else
                               "l'entraînement s'est arrêté avec une erreur :\n" + fin)
        _maj(phase="import", message="Ajout du nouveau modèle dans Ollama (quelques minutes)…")
        nom = nom_perso(base)
        _creer_ollama(nom, base, sortie / "fusion", quantifier=True)
        _enregistrer_perso(nom, base, len(exs), "pc")
        shutil.rmtree(sortie / "fusion", ignore_errors=True)       # ~16 Go libérés
        shutil.rmtree(sortie / "travail", ignore_errors=True)
        _maj(phase="fini", message=_fin(base, nom))
    except Exception as e:
        _maj(phase="erreur", message=f"Entraînement impossible : {str(e)[:600]}")
    finally:
        _proc = None
        _stop.unlink(missing_ok=True)


def _lire_progression(prog: Path):
    try:
        p = json.loads(prog.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if p.get("phase") == "erreur":
        _maj(phase="erreur", message=p.get("message", ""))
        return
    upd = {k: p[k] for k in ("phase", "message", "etape", "total", "perte", "fin_prevue") if k in p}
    if p.get("phase") == "fini":
        upd["phase"] = "import"
    if p.get("total"):
        upd["pourcent"] = int(100 * p.get("etape", 0) / p["total"])
    _maj(**upd)


# --------------------------------------------------------------------------- #
#  Ajout dans Ollama (après le PC ou après Colab)
# --------------------------------------------------------------------------- #
def _ollama_exe() -> str:
    exe = shutil.which("ollama")
    if exe:
        return exe
    for p in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe",
              Path(os.environ.get("ProgramFiles", "")) / "Ollama/ollama.exe"):
        if p.exists():
            return str(p)
    raise RuntimeError("Ollama est introuvable sur ce PC.")


def _modelfile(base: str, source: Path) -> str:
    """Même façon de discuter que le modèle de base (modèle de conversation, mots d'arrêt)."""
    import ollama
    lignes = [f"FROM {source}"]
    try:
        info = ollama.Client(host=OLLAMA_HOST).show(base)
        if info.template:
            lignes.append('TEMPLATE """' + info.template.replace('"""', '\\"\\"\\"') + '"""')
        for p in (info.parameters or "").splitlines():
            p = p.strip()
            if p:
                cle, _, val = p.partition(" ")
                lignes.append(f"PARAMETER {cle} {val.strip()}")
    except Exception:
        pass   # modèle de base absent : Ollama devinera le format
    return "\n".join(lignes) + "\n"


def _creer_ollama(nom: str, base: str, source: Path, quantifier: bool):
    mf = DOSSIER / "Modelfile"
    mf.write_text(_modelfile(base, source), encoding="utf-8")
    cmd = [_ollama_exe(), "create", nom, "-f", str(mf)]
    r = subprocess.run(cmd + (["--quantize", "q4_K_M"] if quantifier else []),
                       capture_output=True, text=True, timeout=7200, creationflags=NO_WINDOW)
    if r.returncode != 0 and quantifier:
        # certaines versions d'Ollama ne savent pas compresser ce modèle : on le garde complet
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=7200, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError("Ollama n'a pas pu créer le modèle : " + (r.stderr or r.stdout).strip()[-400:])


def importer() -> dict:
    """Importe le .gguf entraîné sur Colab (déposé dans le dossier d'import)."""
    fichiers = sorted(IMPORTER.glob("*.gguf"), key=lambda p: p.stat().st_mtime) if IMPORTER.exists() else []
    if not fichiers:
        raise ValueError(f"Aucun fichier .gguf dans {IMPORTER}")
    if en_cours():
        raise ValueError("Un entraînement est en cours.")
    f = fichiers[-1]
    # le nom le plus précis gagne (« qwen-atlas » avant « qwen »)
    trouves = [b for b, v in BASES.items() if v["court"] in f.name]
    base = max(trouves, key=lambda b: len(BASES[b]["court"])) if trouves else "dolphin3"
    _maj(phase="import", message=f"Ajout de {f.name} dans Ollama…", base=base)
    try:
        nom = nom_perso(base)
        _creer_ollama(nom, base, f, quantifier=False)
        _enregistrer_perso(nom, base, len(exemples(espace_de(base))), "colab")
        _maj(phase="fini", message=_fin(base, nom) + f" Tu peux supprimer {f.name} du dossier d'import.")
    except Exception as e:
        _maj(phase="erreur", message=str(e)[:600])
    return statut()


def _fin(base: str, nom: str) -> str:
    if espace_de(base) == "atlas":
        activer(nom)      # le nouveau modèle remplace tout de suite qwen2.5 dans Atlas
        return f"Terminé ! Atlas utilise maintenant « {BASES[base]['nom']} · perso » pour ses réponses gratuites."
    return f"Terminé ! Choisis « {BASES[base]['nom']} · perso » dans Dark Atlas."


def ouvrir_dossier_import():
    IMPORTER.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(IMPORTER))  # noqa: S606 (dossier d'Atlas, ouvert dans l'Explorateur)


# --------------------------------------------------------------------------- #
#  Google Colab (sans carte NVIDIA)
# --------------------------------------------------------------------------- #
def notebook_colab(base: str, minutes: float) -> bytes:
    if base not in BASES:
        raise ValueError("Modèle de base inconnu.")
    CONSIGNE = _consigne(espace_de(base))
    exs = exemples(espace_de(base))
    if len(exs) < MIN_EXEMPLES:
        raise ValueError(f"Il faut au moins {MIN_EXEMPLES} exemples gardés (tu en as {len(exs)}).")
    b = BASES[base]
    donnees = "".join(json.dumps({"messages": e["messages"]}, ensure_ascii=False) + "\n" for e in exs)
    sortie = f"{nom_perso(base)}.gguf"

    def md(t):
        return {"cell_type": "markdown", "metadata": {}, "source": t}

    def code(t):
        return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": t}

    cellules = [
        md(f"# {'Atlas' if espace_de(base) == 'atlas' else 'Dark Atlas'} · entraînement de **{b['nom']}**\n\n"
           f"{len(exs)} exemples, environ {int(minutes)} minutes d'entraînement.\n\n"
           "1. Menu **Exécution > Modifier le type d'exécution** : choisis **GPU T4**.\n"
           "2. Menu **Exécution > Tout exécuter**.\n"
           "3. Autorise l'accès à Google Drive quand c'est demandé : le modèle y sera enregistré "
           f"dans **Mon Drive/Atlas/{sortie}** (~5 Go).\n"
           "4. Télécharge ce fichier, mets-le dans le dossier d'import affiché par Atlas, "
           "puis clique sur **Importer**.\n\n"
           "Compte environ 1 h 30 au total (installation, entraînement, conversion)."),
        code("!pip install -q -U transformers peft accelerate bitsandbytes safetensors sentencepiece"),
        code("exemples = " + json.dumps(donnees, ensure_ascii=False) + "\n"
             "open('exemples.jsonl', 'w', encoding='utf-8').write(exemples)\n"
             "script = " + json.dumps(SCRIPT.read_text(encoding="utf-8"), ensure_ascii=False) + "\n"
             "open('entrainer.py', 'w', encoding='utf-8').write(script)\n"
             "consigne = " + json.dumps(CONSIGNE, ensure_ascii=False) + "\n"
             "print(exemples.count(chr(10)), 'exemples prêts')"),
        code(f"!python entrainer.py --base {b['hf']} --data exemples.jsonl --out sortie "
             f"--minutes {int(minutes)} --system \"$consigne\""),
        code("# Conversion au format d'Ollama (GGUF), puis compression (Q4_K_M, ~5 Go)\n"
             "!git clone -q --depth 1 https://github.com/ggml-org/llama.cpp\n"
             "!pip install -q -r llama.cpp/requirements/requirements-convert_hf_to_gguf.txt\n"
             "!python llama.cpp/convert_hf_to_gguf.py sortie/fusion --outtype f16 --outfile modele-f16.gguf\n"
             "!cmake -S llama.cpp -B llama.cpp/build -DGGML_CUDA=OFF -DLLAMA_CURL=OFF > /dev/null\n"
             "!cmake --build llama.cpp/build --target llama-quantize -j 4 > /dev/null\n"
             f"!llama.cpp/build/bin/llama-quantize modele-f16.gguf {sortie} Q4_K_M"),
        code("from google.colab import drive\n"
             "drive.mount('/content/drive')\n"
             "!mkdir -p /content/drive/MyDrive/Atlas\n"
             f"!cp {sortie} /content/drive/MyDrive/Atlas/\n"
             f"print('C\\'est prêt : Mon Drive/Atlas/{sortie}')"),
    ]
    nb = {"nbformat": 4, "nbformat_minor": 5, "cells": cellules,
          "metadata": {"accelerator": "GPU", "colab": {"provenance": []},
                       "kernelspec": {"name": "python3", "display_name": "Python 3"}}}
    return json.dumps(nb, ensure_ascii=False, indent=1).encode("utf-8")
