# Atlas sur la montre Garmin (Forerunner 165)

L'appli de la montre envoie la question à l'appli Atlas du téléphone (via Garmin Connect, en
Bluetooth). Le téléphone répond comme d'habitude : modèles gratuits du PC d'abord, sinon Claude Haiku.

## Compiler (sur le PC, avec les outils officiels de Garmin)
1. Installer Visual Studio Code, puis l'extension **Monkey C** (Garmin).
2. Installer le **SDK Manager** de Garmin (developer.garmin.com/connect-iq/sdk/), se connecter
   avec un compte Garmin, télécharger le dernier SDK et l'appareil **Forerunner 165**.
3. Dans VS Code : `Ctrl+Shift+P` → « Monkey C: Generate a Developer Key » (une seule fois).
4. Ouvrir le dossier `garmin/`, puis `Ctrl+Shift+P` → « Monkey C: Build for Device » → fr165.
   On obtient un fichier `.prg`.

## Installer sur la montre
Brancher la montre au PC (câble USB) et copier le `.prg` dans le dossier `GARMIN/APPS` de la
montre, puis la débrancher. « Atlas » apparaît dans la liste des applis de la montre.

L'appli Atlas du téléphone doit être ouverte (ou tourner en arrière-plan) pour répondre.
