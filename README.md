# Atlas pour Android

L'appli Atlas pour ton téléphone : un assistant qui remplace Google Assistant, que tu réveilles en disant « **Atlas** » et qui fonctionne même PC éteint.

## Ce qu'il sait faire

| Tu dis… | Atlas… |
|---|---|
| « Réveille-moi à 7h », « Minuteur 10 minutes » | règle l'alarme ou le minuteur |
| « Appelle Maman », « Envoie un SMS à Léo : j'arrive » | appelle ou envoie, **après ta confirmation** (« oui » / « non ») |
| « Ouvre WhatsApp », « Allume la lampe », « Baisse le son » | contrôle le téléphone |
| « Emmène-moi à la gare », « Mets du Daft Punk », « Lance mon Flow » | lance le GPS ou la musique |
| « Mets ma playlist Sport », « Quelles sont mes playlists ? » | lance tes playlists Deezer (colle le lien de ton profil Deezer public dans ⚙ Réglages > Musique) |
| « Quel temps fait-il demain ? », « Qui a gagné le match ? » | cherche sur internet |
| « Retiens que mon frère s'appelle Hugo » | s'en souvient pour toujours |
| « Mets Get Lucky sur le PC », « Éteins le PC » | transmet à Atlas sur ton PC (si relié) |

## Installer l'appli

1. Sur ton téléphone, ouvre la page **Releases** de ce dépôt GitHub (dans la colonne de droite) et télécharge **Atlas.apk**.
2. Ouvre le fichier. Android demande d'autoriser l'installation depuis ton navigateur : accepte. C'est normal pour une appli qui ne vient pas du Play Store.
3. Pour une mise à jour, refais la même chose : la nouvelle version s'installe par-dessus l'ancienne.

## La configurer (5 minutes)

Ouvre Atlas, puis ⚙ **Réglages**, et suis les étapes dans l'ordre :

1. **Clé API Claude :** colle ta clé (créée sur platform.claude.com, rubrique API Keys) et ton prénom.
2. **Autorisations :** accepte le micro, les contacts, les appels, les SMS et les notifications. Autorise aussi Atlas à **s'afficher par-dessus les autres applis**.
3. **Remplacer Google Assistant :** choisis Atlas comme « Assistant numérique ».
   - Sur Samsung : *Paramètres > Fonctions avancées > Touche latérale > Appui prolongé* : **Réveiller l'assistant numérique**.
   - Désactive « Hey Google » : appli Google > ta photo > *Paramètres > Google Assistant > Hey Google et Voice Match*.
4. **« Atlas » mains libres :** active l'écoute permanente, puis touche « Empêcher le téléphone d'endormir Atlas ».
   - Sur Samsung, ajoute aussi Atlas dans *Paramètres > Batterie > Limites d'utilisation en arrière-plan > Applis jamais en veille*.
5. **PC (facultatif) :** colle l'adresse « Téléphone : http://… » affichée par Atlas sur ton PC. Le code d'accès est récupéré automatiquement.

## Bon à savoir

- **Batterie :** l'écoute permanente consomme un peu. Une notification « Atlas » reste affichée, Android l'impose pour toute appli qui écoute le micro. Tu peux couper l'écoute dans les réglages et garder l'appui long sur la touche latérale.
- **Après un redémarrage du téléphone :** ouvre Atlas une fois pour relancer l'écoute. Android interdit aux applis de rallumer le micro toutes seules au démarrage.
- **Le mot d'activation** est reconnu sur le téléphone, sans internet : rien n'est envoyé tant que tu n'as pas dit « Atlas ». Ensuite, ta phrase est transcrite par le service vocal de Google, puis envoyée à Claude.
- **Ta clé API** reste enregistrée uniquement sur ton téléphone.

## Pour les curieux : comment c'est construit

```
core/   le cerveau (Kotlin pur) : discute avec Claude et utilise les outils
app/    l'appli Android
  ├─ PhoneTools.kt      les actions sur le téléphone (ajoute les tiennes ici !)
  ├─ AtlasSession.kt    voix : écoute, réponse parlée, confirmations
  ├─ WakeWordService.kt écoute du mot « Atlas » (Vosk, hors ligne)
  ├─ assist/            ce qui permet de remplacer Google Assistant
  ├─ MainActivity.kt    l'écran de conversation
  └─ SettingsActivity.kt les réglages
```

À chaque modification envoyée sur GitHub, l'APK est recompilé automatiquement (onglet **Actions**), et une nouvelle version apparaît dans **Releases**.
