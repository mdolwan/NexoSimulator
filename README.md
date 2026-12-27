# NexoSimulator — 2.0.0

**Simulateur local de flux monétiques et bancaires, laboratoire de tests et de monitoring.**

Projet de portfolio de **Mohammad OLWAN**, Expert en Monétique et Transactions Sécurisées.
Il permet de comprendre, de tester et de démontrer des cycles de paiement sans connexion à
un acquéreur, à une banque ou à un réseau de cartes.

> Version de démonstration 2.0.0, préparée pour publication. Les profils JSON/XML et les XSD sont privés et simplifiés.
> Ce projet n'est ni une implémentation officielle NEXO/ISO 20022, ni un produit certifié,
> ni un moyen d'exécuter un paiement réel. Utiliser uniquement des données fictives.

## Fonctionnalités

| Module | Ce que l'on peut démontrer |
| --- | --- |
| Validation | Conversion JSON → XML, validation XSD, contrôles métier et erreurs structurées |
| NEXO Retailer | Paiement, refus, statut, annulation, remboursement partiel/total, rejeu idempotent et perte de réponse |
| ISO 20022 | Cycle simplifié pain.001 → pain.002 → pacs.008/pacs.002 → règlement fictif, camt.054 et camt.053 |
| Persistance | SQLite, montants en unités mineures, historique, audit technique, sauvegarde cohérente |
| Recette | 27 scénarios automatisés exécutés via l'API sur des bases temporaires isolées |
| Console | Interface française, tableau de bord, opérations récentes, éditeurs JSON, exploration et rapports |
| Présentation | Génération d'une base de démo indépendante ; documentation et workflow CI |

## Installation et démarrage (Windows)

Prérequis : Python 3.12 (SQLite 3.37+), terminal Windows ; Node.js 18+ uniquement pour le contrôle JS facultatif.
Décompresser l'archive dans un dossier **neuf**. Dans ce dossier, vérifier la présence
de `main.py`, `requirements.txt` et `requirements-dev.txt`. Ne pas recopier une ancienne `.venv`.

Les commandes suivantes fonctionnent dans CMD et PowerShell :

```bat
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001 --no-access-log
```

Sous Linux/macOS, utiliser `python3.12 -m venv .venv` et `.venv/bin/python`.
Si l'installation échoue, vérifier la version Python et l'accès au registre de paquets ; les
dépendances directes sont épinglées, mais pas les dépendances transitives.

- Console : <http://127.0.0.1:8001/>
- Santé : <http://127.0.0.1:8001/health>
- Contrat JSON OpenAPI : <http://127.0.0.1:8001/openapi.json>
- Swagger UI : <http://127.0.0.1:8001/docs> (peut charger des ressources CDN ; la console principale est autonome).

## Démo pour un entretien

Créer un fichier dédié, sans écraser sa base habituelle. Depuis CMD, serveur arrêté :

```bat
.\.venv\Scripts\python.exe -m app.demo_seed --output data\portfolio_demo.db
set "NEXOSIM_DB_PATH=data\portfolio_demo.db"
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001 --no-access-log
```

Sous PowerShell, remplacer uniquement la commande `set` par :

```powershell
$env:NEXOSIM_DB_PATH = "data\portfolio_demo.db"
```

Ouvrir la console : 6 paiements, 4 lots ISO (5 virements), 2 relevés CAMT.
Les soldes fictifs initiaux 1 000 EUR et 500 EUR deviennent **800 EUR et 700 EUR**.
Un achat 100 EUR partiellement remboursé de 25 EUR conserve 75 EUR remboursables.
La démo est générée en passant par les API et leurs contrôles, non par injection de lignes SQL.
Le générateur refuse un fichier existant et la destination de la base active, même si celle-ci n'existe pas.
Les identifiants de réponse et les horodatages techniques varient à chaque création.

Pour revenir à la base habituelle, arrêter le serveur (Ctrl+C), réinitialiser la variable puis le relancer :
CMD : `set NEXOSIM_DB_PATH=` ; PowerShell : `Remove-Item Env:NEXOSIM_DB_PATH`.
Conserver ou sauvegarder les bases séparément.

## Contrat API

| Méthode | Route | Rôle |
| --- | --- | --- |
| GET | /health | Disponibilité |
| POST | /api/nexo/sale | Validation NEXO historique |
| POST | /api/nexo/retailer | Cycle Retailer, paramètre scenario |
| POST | /api/iso20022/pain001 | Validation ISO historique |
| POST | /api/iso20022/flow/pain001 | Initier un lot ISO |
| POST | /api/iso20022/flow/{flow_id}/advance | Faire évoluer un lot |
| GET | /api/iso20022/flow/{flow_id} | État, documents et transactions |
| GET | /api/iso20022/flow/statements/{account_id} | Générer/archiver un relevé fictif |
| GET | /api/storage/overview | Historique, compteurs, comptes et audit |
| GET | /api/dashboard?days=7 | Indicateurs et activité UTC (7 ou 30 jours) |
| GET | /api/scenarios/catalog | Catalogue de recette |
| POST | /api/scenarios/run | Lancer une campagne isolée |

Un statut HTTP 200 ne garantit pas une opération acceptée : lire aussi `Response.Result` et
l'état métier. Une perte de réponse HTTP 504 simulée peut masquer un paiement approuvé :
interroger le statut avant de relancer. Une tentative de remboursement supérieure au solde
remboursable est refusée dans son intégralité.

## Tests et sauvegarde

```bat
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m app.scenarios --list
.\.venv\Scripts\python.exe -m app.scenarios --output campaign-report.json
.\.venv\Scripts\python.exe -m tests.ui_smoke
.\.venv\Scripts\python.exe -m app.db_backup --output data\backup_v2.db
```

Les deux commandes d'export refusent d'écraser un fichier existant.
La base par défaut est `data/nexosimulator.db`. Le test JS nécessite Node.js et simule le DOM
avec un vrai serveur HTTP de test ; il ne valide pas le rendu dans un navigateur.
Les tests et campagnes travaillent sur des bases temporaires distinctes.

## Documentation

- [Architecture et modèle de données](docs/ARCHITECTURE.md)
- [Plan de recette et résultats](docs/RECETTE.md)
- [Présentation professionnelle / portfolio](docs/PORTFOLIO.md)
- [Pitch et démonstration pour un entretien](docs/PRESENTATION_ENTRETIEN.md)
- [Notes de version 2.0.0](docs/RELEASE_NOTES.md)
- [Guide de publication GitHub](docs/GITHUB_PUBLICATION.md)
- [Historique détaillé des phases 2–7 (conservé)](docs/HISTORIQUE_DEVELOPPEMENT.md)
- [Changelog](CHANGELOG.md)
- [Périmètre de sécurité](SECURITY.md)

Le correctif Windows de fermeture explicite des connexions SQLite dans les tests est
intégré. Le schéma SQLite demeure en version 1 : aucune migration ni réinitialisation
n'est prévue. Sauvegarder la base précédente avant tout changement de version.
La publication GitHub et la validation de la CI distante restent à effectuer par le propriétaire.

La console et l'API sont conçues pour le bouclage local (localhost, 127.0.0.1, [::1]).
Ne jamais exposer ce serveur sur Internet ni l'utiliser comme passerelle bancaire.
Aucune licence tierce n'est attribuée au code du projet ici : le propriétaire doit choisir
et ajouter sa licence de publication si souhaité. Les dépendances gardent leurs propres licences.
