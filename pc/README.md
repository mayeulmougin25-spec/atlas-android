# ATLAS — ton assistant personnel

Atlas est un assistant IA qui tourne sur ton PC Windows. Tu lui parles (ou tu lui écris) depuis ton ordinateur ou ton téléphone Android, et il agit sur ton PC.

## Ce qu'Atlas sait faire

| Tu dis… | Atlas… |
|---|---|
| « Ouvre Deezer », « Lance Chrome » | ouvre l'application |
| « Mets Get Lucky de Daft Punk », « Joue l'album Discovery » | lance la musique sur Deezer |
| « Mets ma playlist Sport », « Lance mes coups de cœur » | lance tes playlists Deezer (profil public, à enregistrer dans le menu de ton compte > « Mon profil Deezer ») |
| « Mets YouTube », « Cherche des recettes de crêpes » | ouvre le site ou la recherche |
| « Monte le son », « Chanson suivante », « Pause » | contrôle la musique et le volume |
| « Rappelle-moi de sortir le linge dans 20 minutes » | te prévient sur le PC **et** le téléphone |
| « Comment va mon PC ? » | donne processeur, mémoire, disque, batterie |
| « Qu'est-ce qu'il y a dans mes téléchargements ? » | liste et lit tes fichiers |
| « Quel temps fait-il à Lyon ? », « Qui a gagné le match ? » | cherche sur internet (avec Claude) |
| « Retiens que je préfère le café » | s'en souvient pour toujours |
| « Verrouille le PC », « Éteins l'ordi dans 10 minutes » | le fait (**en te demandant confirmation** pour éteindre) |
| « Dessine un astronaute à cheval dans le style manga » | crée l'image avec Stable Diffusion, **gratuitement sur ton PC** |
| 📎 une photo ou une capture + « Qu'est-ce que c'est ? » | analyse l'image |
| « Regarde mon écran, pourquoi j'ai cette erreur ? » | fait une capture de ton écran et l'analyse |
| 📎 un PDF, Word ou Excel + « Résume-moi ça » | lit le fichier et te répond |
| « Fais-moi un CV en Word », « Écris un exposé en PDF » | crée le document dans `Documents\Atlas` |
| « Fais un tableau Excel de mon budget » | crée le tableau (avec formules) |
| « Fais un graphique de mes dépenses par mois » | dessine le graphique |
| « Résume mes e-mails non lus », « Réponds à Paul que c'est OK » | lit et envoie tes e-mails Gmail (**confirmation avant chaque envoi**) |
| « Qu'est-ce que j'ai demain ? », « Ajoute dentiste jeudi 14 h » | gère ton Google Agenda |
| « Trouve mon exposé sur les volcans dans le Drive » | cherche, lit et enregistre des fichiers dans Google Drive |

**Commande vocale, même fenêtre fermée :** appuie sur **Ctrl + Espace** n'importe où (jeu, navigateur…) et parle, ou active « Atlas » mains libres avec le bouton 〰 en haut à droite : dis « **Atlas** », attends le bip, puis ta demande. Une petite bulle en bas de l'écran affiche la réponse, qu'Atlas lit à voix haute (clic gauche : ouvrir Atlas, clic droit : la cacher). Le raccourci se coupe dans le menu de ton compte.

**Écrit ou oral ?** Quand tu **écris**, Atlas répond en détail (titres, listes, tableaux, code), comme un chatbot classique. Quand tu **parles**, il répond court pour que ce soit agréable à écouter.

**Réponses rapides :** la réponse s'écrit en direct pendant qu'Atlas la trouve, et à l'oral il commence à parler dès la première phrase. Les demandes simples passent par **Claude Haiku** (rapide et peu cher), le grand modèle reste pour le code, les documents et les fichiers. Choisis « **Atlas · Rapide** » dans le menu du haut pour que Haiku réponde en premier ; sous une réponse de Haiku, « Réponse plus poussée » la refait avec le grand modèle.

**Dark Atlas (navigation privée, créateur seulement) :** menu de ton compte > « Dark Atlas ». Tu discutes avec des modèles locaux sans filtre qui tournent sur ton PC avec [Ollama](https://ollama.com) : **Dolphin 3** (réentraîné sans les refus) ou **Qwen 2.5 abliterated** (mécanisme de refus retiré). Un bouton les télécharge (~5 Go chacun). Rien n'est enregistré : pas d'historique, pas de synchronisation avec le téléphone, et la conversation (avec les fichiers envoyés) est oubliée quand tu quittes. Claude n'intervient jamais. Tous les outils d'Atlas restent disponibles (PC, musique, Gmail, Agenda, Drive, images, documents…), avec la même demande de confirmation pour les actions sensibles, sauf la mémoire : Dark Atlas ne retient rien sur toi. Ce que les outils font reste fait (un e-mail envoyé est envoyé, un fichier créé reste dans tes créations). Si le modèle choisi ne gère pas les outils (c'est peut-être le cas de Dolphin 3), Dark Atlas discute seulement ; Qwen 2.5 abliterated les gère. Ce sont de petits modèles : moins malins, plus lents sur un PC sans carte graphique, et ils inventent plus souvent : vérifie ce qu'ils disent.

**Entraîner Dark Atlas :** sous une réponse de Dark Atlas, « 👍 Garder » enregistre l'échange (tu peux corriger la réponse) : c'est la seule chose que Dark Atlas enregistre, et seulement quand tu cliques. Avec au moins 20 exemples, le bouton « Entraîner » :
- sur un PC avec une **carte NVIDIA (8 Go ou plus)** : entraîne directement sur le PC pendant la durée choisie (15 min à 4 h), puis ajoute « … · perso » dans la liste des modèles. La première fois, Atlas télécharge les outils (~5 Go) et le modèle complet (~16 Go) : prévois ~40 Go libres. Dark Atlas est en pause pendant l'entraînement ; « Arrêter » garde ce qui est déjà appris ;
- **sans carte NVIDIA** : télécharge un notebook pour **Google Colab** (gratuit) qui contient tes exemples ; tu ramènes le fichier `.gguf` obtenu dans le dossier d'import puis tu cliques sur « Importer ».

Le modèle apprend à répondre comme dans tes exemples (style, français, ce qu'il sait de toi) ; il ne devient pas plus intelligent.

**Historique :** toutes tes conversations sont enregistrées (bouton ☰ à gauche). Tu peux en rouvrir une pour continuer, ou la supprimer.

**Joindre des fichiers :** bouton 📎, ou glisse-dépose un fichier dans la fenêtre, ou colle une capture d'écran avec Ctrl+V.

---

## Installation (à faire une seule fois)

### 1. Installer Python
1. Va sur https://www.python.org/downloads/ et télécharge Python (3.11 ou plus récent).
2. Lance l'installeur et **coche bien la case « Add python.exe to PATH »** en bas de la première fenêtre.
3. Clique sur « Install Now ».

### 2. Choisir le cerveau d'Atlas
Tu peux configurer les deux : Atlas utilise Claude par défaut et bascule tout seul sur le modèle local s'il n'y a plus internet.

**Claude (recommandé, le plus intelligent)**
- Crée un compte sur https://platform.claude.com et ajoute quelques euros de crédit. Une conversation coûte en général moins d'un centime avec le réglage par défaut.
- Connecte Atlas à ton compte, au choix :
  - **Option A :** installe l'outil `ant` (CLI Anthropic) et tape `ant auth login` dans un terminal. Une page s'ouvre pour te connecter, il n'y a pas de clé à copier.
  - **Option B :** dans la console, va dans **API Keys**, crée une clé, et colle-la dans le fichier `.env` d'Atlas (étape 3), sur la ligne `ANTHROPIC_API_KEY=`.

**Modèle local (gratuit, fonctionne sans internet)**
1. Installe Ollama : https://ollama.com/download
2. Ouvre un terminal (touche Windows, tape `cmd`, Entrée) et tape :
   ```
   ollama pull qwen2.5:7b
   ```
   Ça télécharge environ 5 Go. Il faut un PC correct : 16 Go de RAM, idéalement une carte graphique NVIDIA.

### 3. (Optionnel) Installer le créateur d'images

Atlas crée les images avec **Stable Diffusion Forge**, un logiciel gratuit qui tourne sur ta carte graphique **NVIDIA** (une RTX 2050 avec 4 Go suffit). **Atlas lance Forge tout seul** quand tu lui demandes une image : tu n'as rien à ouvrir.

1. Sur la page GitHub **lllyasviel/stable-diffusion-webui-forge**, clique sur **« Click Here to Download One-Click Package (CUDA 12.1 + Pytorch 2.3.1) »** (fichier `webui_forge_cu121_torch231.7z`).
2. Clic droit sur le fichier > **Extraire tout** > choisis `C:\Forge`. (Si Windows ne sait pas ouvrir les `.7z`, installe 7-Zip.)
3. Dans le dossier extrait, double-clique sur **`update.bat`** et attends qu'il ait fini.
4. Télécharge un **modèle d'image** et mets le fichier `.safetensors` dans `webui\models\Stable-diffusion` :
   - **Recommandé : DreamShaper XL Lightning** (sur civitai.com, cherche « DreamShaper XL », version *Lightning*). Belles images, rapide.
   - Plus léger si ton PC rame : **DreamShaper 8** (2 Go, images plus petites).
5. Double-clique une fois sur **`run.bat`** pour vérifier : une page `http://127.0.0.1:7860` s'ouvre, essaie d'y créer une image, puis ferme la fenêtre noire.

C'est tout : demande ensuite « Dessine-moi… » à Atlas. **La 1ʳᵉ image prend 1 à 3 minutes** (le temps de démarrer Forge), les suivantes sont bien plus rapides. Atlas règle tout seul le nombre d'étapes et la taille selon le modèle, et éteint Forge quand tu éteins Atlas. Si Forge est ailleurs que dans `C:\Forge`, `Téléchargements` ou le Bureau, indique son dossier dans `ATLAS_SD_FORGE_DIR=` du fichier `.env`.

> Avec le cerveau local (Ollama), choisis un modèle qui voit les images pour l'analyse de photos, par exemple `ollama pull qwen2.5vl:7b` puis `ATLAS_OLLAMA_MODEL=qwen2.5vl:7b`. Claude, lui, voit les images et lit les PDF directement.

### 4. Lancer Atlas
1. Double-clique sur **`lancer_atlas.bat`**.
   - La 1ʳᵉ fois, il installe tout ce qu'il faut (une à deux minutes).
   - Il crée aussi le fichier **`.env`** : ouvre-le avec le Bloc-notes pour mettre ta clé Claude et ton prénom (`ATLAS_USER_NAME=`), puis relance Atlas.
2. Ton navigateur s'ouvre sur l'interface d'Atlas. C'est prêt !

> Si Windows affiche une alerte du **pare-feu**, clique sur **Autoriser** (réseaux privés). C'est ce qui permet à ton téléphone de se connecter.

### 5. Connecter ton compte Google (pour qu'Atlas te reconnaisse comme son créateur)

Une fois ton compte Google connecté, Atlas sait que **tu es son créateur et administrateur** : il t'appelle par ton prénom, affiche ta photo, et a accès à **Gmail, Google Agenda et Google Drive**. Les autres personnes deviennent des **invités** (voir plus bas).

Google demande que chaque logiciel ait sa propre « clé ». Tu la crées une fois, gratuitement (environ 10 minutes) :

1. Va sur **console.cloud.google.com** avec ton compte Google, et crée un projet nommé `Atlas` (menu en haut à gauche, à côté du logo Google Cloud, puis **Nouveau projet**).
2. Menu ☰ > **API et services** > **Bibliothèque**. Cherche et **active** ces trois API, une par une : **Gmail API**, **Google Calendar API**, **Google Drive API**.
3. Menu ☰ > **Google Auth Platform** (ou « Écran de consentement OAuth ») > **Commencer** :
   - Nom de l'application : `Atlas`, adresse e-mail d'assistance : la tienne ;
   - Audience : **Externe** ;
   - Coordonnées : ton adresse e-mail. Accepte le règlement, puis **Créer**.
4. Toujours dans Google Auth Platform > **Audience** : clique sur **Publier l'application** puis confirme. (Sans ça, Google te déconnecte d'Atlas tous les 7 jours.)
5. **Clients** > **Créer un client** > Type d'application : **Application de bureau** > nom `Atlas` > **Créer**, puis **Télécharger le JSON**.
6. Renomme le fichier téléchargé en **`google_client.json`** et mets-le dans le dossier **`data`** d'Atlas (à côté de `code_acces.txt`).
7. Relance Atlas. **Sur le PC**, clique sur **Se connecter avec Google** (ou ta pastille en haut à droite > Connecter mon compte Google).
8. Google affiche « **Google n'a pas validé cette application** » : c'est normal, c'est TON application. Clique sur **Paramètres avancés** > **Accéder à Atlas**, puis **coche toutes les cases** et **Continuer**.

C'est fait : Atlas t'accueille comme son créateur. Le premier compte Google connecté devient le propriétaire. Après ça, Atlas refuse tout autre compte Google.

> Pour changer de propriétaire, supprime le fichier `data/proprietaire.json` et relance Atlas.
> Tes identifiants Google restent sur ton PC, dans `data/google_token.json` (ne partage pas ce dossier).

---

## Atlas comme une vraie application Windows

Après le premier lancement de `lancer_atlas.bat`, une icône **« Atlas AI »** apparaît sur le bureau et dans le menu Démarrer
(tu peux aussi la recréer avec `creer_raccourcis.bat`).

- Double-clic sur l'icône → Atlas s'ouvre dans **sa propre fenêtre** (Edge en mode application), sans fenêtre noire.
- Clic droit sur l'icône dans la barre des tâches → **Épingler à la barre des tâches**.
- Pour éteindre : menu de ton profil (en haut à droite) → **⏻ Éteindre Atlas**.
- Si Atlas tourne déjà, l'icône rouvre seulement la fenêtre.
- En cas de souci, le journal est dans `data/atlas.log`, ou lance `lancer_atlas.bat` pour voir les messages.

## Allumer et éteindre Atlas depuis le téléphone

Quand Atlas se lance sur le PC, il installe aussi un tout petit programme, le **veilleur**, qui démarre avec Windows (raccourci « Atlas veilleur » dans le dossier Démarrage). Il ne consomme presque rien et attend seulement que ton téléphone lui demande d'allumer Atlas.

- Dans l'appli du téléphone, bouton **💻** : il montre si Atlas est allumé sur le PC, et propose **Allumer Atlas** ou **Éteindre Atlas**.
- À la voix : « Atlas, allume Atlas sur le PC » ou « éteins Atlas sur le PC ».
- Si tu demandes quelque chose au PC alors qu'Atlas y est éteint, le téléphone l'allume tout seul avant.

Le **PC lui-même doit être allumé** (écran verrouillé, ça marche ; en veille ou éteint, non) et sur le même Wi-Fi. Seul un téléphone lié (administrateur) peut allumer ou éteindre Atlas. Pour ne pas avoir de veilleur : `ATLAS_VEILLEUR=0` dans `.env`, et supprime le raccourci « Atlas veilleur » du dossier Démarrage (touches Windows + R, tape `shell:startup`).

## Administrateur et invités

| | Toi (créateur, administrateur 👑) | Un invité (famille, amis) |
|---|---|---|
| Comment se connecter | Google sur le PC, ou **code de liaison** sur le téléphone | le **code d'accès** |
| Discuter, images, documents, tableaux | ✅ | ✅ |
| Actions sur le PC, rappels, mémoire | ✅ | ❌ |
| Gmail, Agenda, Drive | ✅ | ❌ |
| Historique | le tien | le sien, séparé du tien |

- Les créations des invités vont dans `Documents\Atlas\Invites`.
- Menu de ta photo > **Déconnecter mes autres appareils** : tout le monde, sauf toi sur cet appareil, doit se reconnecter.
- Tant qu'aucun compte Google n'est connecté, le code d'accès donne les droits d'administrateur, pour que tu puisses installer Atlas.

---

## Utiliser Atlas depuis ton téléphone Android

1. Ton téléphone doit être sur le **même Wi-Fi** que ton PC.
2. Dans la fenêtre noire d'Atlas sur le PC, repère la ligne **Téléphone : http://192.168.x.x:8765/** et tape cette adresse dans Chrome sur ton téléphone.
3. **Pour être reconnu comme le créateur :** sur le PC, clique sur ta photo en haut à droite > **Lier un appareil**. Un code à 6 chiffres s'affiche, valable 5 minutes. Tape-le sur le téléphone dans **Code de liaison**. (La connexion Google ne marche que sur le PC : Google ne l'autorise pas sur une adresse Wi-Fi locale.)
4. Menu ⋮ de Chrome → **Ajouter à l'écran d'accueil** : Atlas devient une appli sur ton téléphone.

Pour l'**appli Android Atlas**, c'est pareil : dans ses réglages, section « Relier ton PC », mets l'adresse du PC et le code de liaison à 6 chiffres.

**Pour parler à Atlas depuis le téléphone :** Chrome bloque le micro des pages web en connexion locale. Le plus simple, c'est d'utiliser **le micro de ton clavier** (l'icône 🎤 de Gboard) pour dicter. Atlas te répond quand même à voix haute.

> **Le code d'accès** (dans `data/code_acces.txt`) donne seulement l'accès **invité**. Donne-le aux personnes à qui tu veux prêter Atlas.

---

## Les réglages (fichier `.env`)

| Réglage | Rôle |
|---|---|
| `ANTHROPIC_API_KEY` | ta clé Claude (laisse vide si tu utilises `ant auth login`) |
| `ATLAS_MODE` | `auto`, `claude` ou `local` |
| `ATLAS_CLAUDE_EFFORT` | réflexion à l'oral : `low` (rapide, idéal pour la voix), `medium` ou `high` |
| `ATLAS_CLAUDE_EFFORT_TEXT` | réflexion à l'écrit : `medium` par défaut, `high` pour des réponses très poussées (plus lent et plus cher) |
| `ATLAS_CLAUDE_FAST_MODEL` | Claude rapide pour les demandes simples (`claude-haiku-5-5` par défaut ; vide = toujours le grand modèle) |
| `ATLAS_CLAUDE_FAST_EFFORT` | réflexion de Claude rapide : `low` par défaut |
| `ATLAS_OLLAMA_KEEP_ALIVE` | combien de temps le modèle du PC reste chargé : `-1` = toujours (par défaut), `30m` = 30 minutes |
| `ATLAS_WHISPER_BEAM` | transcription de la voix : `1` = rapide (par défaut), `5` = un peu plus précise mais plus lente |
| `ATLAS_SD_URL` | adresse de Stable Diffusion Forge (par défaut `http://127.0.0.1:7860`) |
| `ATLAS_SD_STEPS` | qualité des images : 20 = rapide, 30 = plus fin |
| `ATLAS_OUTPUT_DIR` | où ranger les créations (par défaut `Documents\Atlas`) |
| `ATLAS_OLLAMA_MODEL` | le modèle local (ex : `qwen2.5:14b` si ton PC est puissant) |
| `ATLAS_USER_NAME` | ton prénom |

Tu peux aussi changer de cerveau à tout moment avec le menu **Auto / Claude / Local** en haut de l'interface.

---

## Comment c'est construit (pour apprendre)

```
atlas/
├── lancer_atlas.bat      ← double-clic pour démarrer
├── main.py               ← point de départ : affiche les adresses et lance le serveur
├── .env                  ← tes réglages et ta clé (secret !)
├── data/                 ← mémoire, conversations, fichiers envoyés, code d'accès
└── atlas/
    ├── config.py         ← lit les réglages
    ├── tools.py          ← LES CAPACITÉS d'Atlas (c'est ici que tu en ajoutes)
    ├── creations.py      ← images, documents, tableaux, graphiques, capture d'écran
    ├── attachments.py    ← lit les fichiers que tu envoies (images, PDF, Word, Excel)
    ├── history.py        ← enregistre les conversations
    ├── accounts.py       ← connexion Google, administrateur et invités
    ├── google_tools.py   ← Gmail, Google Agenda, Google Drive
    ├── brain.py          ← le cerveau : discute avec Claude ou Ollama
    ├── server.py         ← le serveur web qui relie l'interface au cerveau
    └── web/index.html    ← l'interface (PC et téléphone)
```

**Le principe :** quand tu parles à Atlas, `brain.py` envoie ta phrase à l'IA avec la liste des outils de `tools.py`. L'IA répond par exemple « utilise l'outil `open_application` avec `chrome` ». Atlas exécute l'outil, renvoie le résultat à l'IA, et l'IA te formule la réponse.

### Ajouter ta propre capacité
Ouvre `atlas/tools.py` et ajoute à la fin, par exemple :

```python
@tool("open_my_project", "Ouvre le dossier de mon projet perso.")
def open_my_project():
    _start(r"C:\Users\TonNom\Documents\MonProjet")
    return "Dossier du projet ouvert."
```

Relance Atlas, et dis « ouvre mon projet ». C'est tout : l'IA découvre le nouvel outil toute seule. Ajoute `sensitive=True` dans `@tool(...)` pour qu'Atlas demande ta permission avant de l'utiliser.

---

## Sécurité
- Atlas **demande toujours confirmation** avant d'éteindre ou redémarrer le PC, ou de lancer une commande système.
- Atlas **demande aussi confirmation** avant d'envoyer un e-mail ou de supprimer un rendez-vous.
- Seul ton compte Google (ou un appareil que tu as lié) a les droits d'administrateur.
- Ne partage jamais ton fichier `.env` (ta clé Claude) ni le dossier `data` (tes connexions Google).
- Atlas n'est accessible que sur ton Wi-Fi, pas depuis internet.

## Prochaines étapes possibles
- Accéder à Atlas hors de chez toi, de façon sécurisée, avec Tailscale. Ça débloque aussi le micro directement dans le navigateur du téléphone.
- Une voix plus naturelle (synthèse vocale de meilleure qualité).
- Domotique : lumières et prises connectées.
