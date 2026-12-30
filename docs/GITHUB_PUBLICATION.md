# Publication sur GitHub — mdolwan/NexoSimulator

Version préparée : **3.0.0**. Cette livraison n'effectue aucune modification du dépôt
distant. Le propriétaire décide de la publication après vérification.

## 1. Préparer
- Sauvegarder le code actuellement publié et les bases locales hors Git.
- Vérifier cette version dans un dossier séparé (README, recette, démo).
- Utiliser une copie Git propre du dépôt original, sur sa branche principale actuelle et à jour.
- Vérifier les droits sur les contributions et les fichiers, la licence choisie et l'absence de données réelles.

Depuis la copie Git locale, vérifier :

```bat
git status
git remote -v
git branch --show-current
```

Si la copie n'est pas propre ou ne pointe pas vers le dépôt prévu, s'arrêter.
Après avoir confirmé la branche de départ et sa mise à jour, créer une branche :

```bat
git switch -c release/v3.0.0
```

Copier **le contenu** de l'archive V3.0.0 à la racine de la copie Git (y compris
`.github/`, `.gitignore` et les sources). Ne pas écraser le dossier caché `.git`.
Ne pas copier `.venv/`, `data/`, secrets, logs ni rapports locaux.
Comparer les fichiers obsolètes et supprimer seulement ceux confirmés inutiles.
Conserver une éventuelle licence existante ; aucune licence nouvelle n'a été choisie automatiquement.

## 2. Recetter
Depuis le dossier contenant main.py et requirements-dev.txt :

```bat
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m app.scenarios --output campaign-report.json
```

Le rapport est un fichier neuf ; s'il existe, utiliser un nouveau nom.
Contrôler la console sur le navigateur, les soldes et les cas de remboursement.
Voir [la recette V3](RELEASE_TEST_RESULTS_V3.md). Node.js permet également de lancer `python -m tests.ui_smoke`.

## 3. Proposer le changement
```bat
git status --short
git add -A
git diff --cached --stat
git diff --cached
git commit -m "Release v3.0.0: payment simulator and portfolio documentation"
git push -u origin release/v3.0.0
```

Avant le commit, examiner les fichiers préparés : aucune base, donnée sensible,
clé ni environnement virtuel. Pour désindexer un fichier inattendu sans l'effacer
du disque : `git restore --staged chemin/du/fichier`.

Sur GitHub, ouvrir une pull request vers la branche principale réellement utilisée.
Attendre les vérifications Actions Linux et Windows ainsi que le job Chromium ; examiner les rapports.
Ne fusionner qu'après revue et résultats satisfaisants.

## 4. Publier la release
Après fusion, depuis la page Releases, créer une release nommée **NexoSimulator v3.0.0**
avec le tag `v3.0.0` sur le commit fusionné vérifié. Avant création, s'assurer
que ce tag n'existe pas déjà. Utiliser [les notes de version](RELEASE_NOTES_V3.md)
comme description. Si les vérifications distantes restent incomplètes, différer
la publication ou désigner explicitement la release comme pré-release.

Après publication : vérifier le tag, le contenu de l'archive source GitHub
et le résultat final du workflow. Ne pas publier les bases de démonstration générées. Ne pas utiliser git push --force. La branche de release n’est pas à elle seule une release GitHub : le tag et la publication doivent être créés séparément après fusion.
