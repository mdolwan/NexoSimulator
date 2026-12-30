# NexoSimulator — 3.0.0

**Simulateur local de flux monétiques et bancaires, laboratoire de tests et de monitoring.**

Projet de portfolio de **Mohammad OLWAN**, Expert en Monétique et Transactions Sécurisées.
Il permet de comprendre, de tester et de démontrer des cycles de paiement sans connexion à
un acquéreur, à une banque ou à un réseau de cartes.

> Version 3.0.0 (livraison de la phase 10, à valider localement avant publication) : parcours de paiement de bout en bout, atelier ISO 14443 / NFC Type A et ISO 7816 / APDU, cartes virtuelles, EMV / BER-TLV, DE55 synthétique, passerelle NEXO / ISO 8583, cycle de vie acquéreur/émetteur et persistance SQLite, basé sur la version 2.0.0. Les profils JSON/XML et ASCII ainsi que les XSD sont privés et simplifiés.
> Ce projet n'est ni une implémentation officielle NEXO/ISO 20022/ISO 8583/ISO 7816/ISO 14443/EMV, ni un produit certifié,
> ni un moyen d'exécuter un paiement réel. Utiliser uniquement des données fictives.

## Fonctionnalités

| Module | Ce que l'on peut démontrer |
| --- | --- |
| Validation | Conversion JSON → XML, validation XSD, contrôles métier et erreurs structurées |
| NEXO Retailer | Paiement, refus, statut, annulation, remboursement partiel/total, rejeu idempotent et perte de réponse |
| ISO 20022 | Cycle simplifié pain.001 → pain.002 → pacs.008/pacs.002 → règlement fictif, camt.054 et camt.053 |
| ISO 8583 | 10 MTI, 16 éléments, encodage et décodage ASCII, bitmap primaire/secondaire, contrôle structure et règles d’usage démo |
| Moteur ISO 8583 (phase 2) | Décisions 0110/0210/0810, cartes fictives, réservation 0100, débit 0200 indépendant, gestion réseau, rejeu sans effet supplémentaire |
| Cycle de vie ISO 8583 (phase 3) | Capture finale totale/partielle, remboursement partiel/total, annulation intégrale 0400/0420, expiration manuelle, références DE90, registre des transactions et historique |
| Passerelle NEXO / ISO 8583 (phase 5) | Achat direct, remboursement, annulation, corrélation ServiceID/POITransactionID ↔ STAN/RRN, réponse NEXO issue de DE39, rejeu persistant |
| Atelier EMV / BER-TLV (phase 6) | 12 tags fictifs, encode/decode, templates 70/77, contrôle DE55 et cohérence DE4/DE49, intégration ISO 8583 et passerelle NEXO |
| Atelier ISO 7816 / APDU (phase 7) | ATR, APDU courtes, SELECT/GPO/READ RECORD/GENERATE AC fictif, SW1/SW2, ATC, export de DE55 vers EMV |
| Atelier ISO 14443 / NFC (phase 8) | Champ virtuel Type A, REQA/ATQA, CL1 avec collision binaire et BCC, SELECT/SAK et CRC_A, RATS/ATS, PPSE puis APDU, export EMV |
| Parcours de paiement (phase 9) | Contact/sans contact → carte virtuelle → DE55 → NEXO → ISO 8583 → décision originale et historique/rejeu ; arrêt local sans carte/collision |
| Persistance (phase 4) | SQLite pour les trois modules, migration v1/v2/v3/v4 → v5, réservations, soldes, messages ISO 8583 et rejeu durables, sauvegarde cohérente |
| Recette | 33 scénarios automatisés exécutés via l'API sur des bases temporaires isolées |
| Console | Interface française, tableau de bord, opérations récentes, éditeurs JSON, exploration et rapports |
| Présentation | Génération d'une base de démo indépendante ; documentation et workflow CI |

## Parcours de paiement de bout en bout

Ouvrir **Parcours de paiement**. Choisir contact ou sans contact, carte
financière fictive, montant EUR et scénario. **Préparer le parcours**
exécute les vrais moteurs virtuels ATR/RF/APDU, assemble DE55 et prépare
la demande NEXO sans effet financier. Puis **Envoyer le paiement** utilise
la passerelle et le registre existants (achat direct 0200/0210).
Consulter chaque étape, DE39, ServiceID/STAN/RRN, réponse NEXO, impact
original et balance actuelle. Les scénarios sans carte/collision arrêtent
le parcours avant envoi. L'historique permet de consulter et rejouer les
décisions durables ; la partie carte est alors reconstruite et signalée.
**Voir** ouvre la fenêtre de détails de chaque étape. **Consulter** ouvre immédiatement la
décision enregistrée en lecture seule : montant, DE39, résultat NEXO, références,
soldes avant/après et les quatre messages financiers originaux. **Afficher le parcours et le rejeu**
charge explicitement la chronologie et place l'écran sur le résultat ; fermer la fenêtre
sans charger conserve le brouillon courant. **Rejouer la décision conservée** reste
une action distincte, sans nouveau débit. **Solde insuffisant simulé (51)** force le refus
d'une carte active lorsque le réseau est connecté, sans débit ni réservation. Le schéma SQLite 5
reste inchangé depuis le correctif 9.1. Voir
[le guide de phase 9](docs/PAYMENT_JOURNEY_PHASE9.md).

## Atelier ISO 14443 / NFC (phase 8 conservée)

Ouvrir **Atelier ISO 14443 / NFC**. Créer un champ virtuel d'une carte,
de deux cartes (collision), ou vide. Préparer puis envoyer REQA,
ANTICOLLISION CL1, résoudre la collision le cas échéant, SELECT CL1,
RATS. Observer ATQA, UID, BCC, CRC_A, SAK et ATS. Après activation,
SELECT PPSE puis SELECT AID, GPO, READ RECORD et GENERATE AC fictif.
Importer les 12 tags dans l'atelier EMV : aucun paiement n'est envoyé
automatiquement. Il s'agit de trames logiques Type A à UID de quatre
octets (CL1) et d'APDU au niveau applicatif, ni RF physique, ni transport
ISO-DEP complet, ni noyau EMV. Le registre financier SQLite reste au
schéma 5 depuis le correctif 9.1, champs virtuels en mémoire. Voir [le guide de phase 8](docs/CONTACTLESS_PHASE8.md).

## Atelier ISO 7816 / APDU (phase 7 conservée)

Ouvrir **Atelier ISO 7816 / APDU**. Une carte à contact virtuelle est créée
avec un AID privé et un ATR fictif. Décoder l'ATR (TS/T0/interfaces/TCK),
puis cliquer **Préparer APDU** et **Envoyer APDU** quatre fois, de SELECT
à GPO, READ RECORD et GENERATE AC. Observer les SW1/SW2 et l'ATC.
Le cryptogramme est fixe et fictif, pas une authentification EMV.
Après succès, transférer les 12 tags vers l'atelier EMV, puis préparer
et envoyer une demande ISO 8583 distincte si souhaité. Aucune opération
financière n'est créée par les APDU. La carte est volatile ; le registre
financier reste persistant, au schéma SQLite 5 depuis le correctif 9.1. Voir
[le guide de phase 7](docs/SMARTCARD_PHASE7.md).

## Atelier EMV / BER-TLV (phase 6 conservée)

Ouvrir **Atelier EMV / BER-TLV** : générer un exemple de 100 EUR en
liste plate (12 tags, 74 octets), observer les octets Tag, Length et Value,
ou explorer les templates 70/77. Le module refuse les tags inconnus ou
sensibles, les valeurs non autorisées, les longueurs erronées et les
doublons. Il est limité à un profil fictif ; 9F26 et 9F37 sont fixes,
aucun calcul de cryptogramme, aucune carte réelle ni noyau EMV.

Préparer un 0100 avec DE55 puis envoyer. Le champ 55 est optionnel pour
0100/0200 directs et le codec contrôle 9F02=DE4 et 5F2A=DE49. Le
moteur financier ne change pas ses décisions : montant, solde, carte,
scénario et réseau. Un bouton transfère le TLV à la passerelle NEXO pour
un achat direct. Le schéma de compatibilité SQLite était passé à 4 sans nouvelle
table, afin d'éviter l'ouverture des nouveaux messages DE55 par une version
antérieure. Voir [le guide de phase 6](docs/EMV_PHASE6.md).

## Passerelle NEXO / ISO 8583 (phase 5 conservée)

Ouvrir **Passerelle NEXO / ISO 8583**. Sélectionner Payment — Achat direct,
Carte active, 100 EUR ; **Nouvelle demande NEXO**, puis **Envoyer via la
passerelle**. Observer le 0200, le 0210, DE39 et PaymentResponse, avec
corrélation ServiceID/POITransactionID ↔ STAN/RRN. Le solde fictif de la
carte passe de 500 à 400 EUR (sur une base neuve).

Le même JSON rejoue la décision sans nouvel effet, même après redémarrage.
Un remboursement ou une annulation retrouve l'achat via POITransactionID
et le DE90. Le registre de l'atelier ISO 8583 est l'unique source financière ;
la passerelle ne crée pas de deuxième débit ni de ligne dans le Retailer
autonome. Les décisions refusées sont également conservées. Le schéma SQLite 3 de la phase 5
avait ajouté une table de correspondance ; la réinitialisation de la session carte
supprime aussi ces correspondances. La vue de l'état est locale ; les
catégories NEXO TransactionStatus et Abort ne sont pas traduites. Voir
[le guide de passerelle (phase 5)](docs/NEXO_ISO8583_PHASE5.md).

## Persistance ISO 8583 (phase 4 conservée)

L'état des cartes fictives, les réservations, les décisions (y compris les refus),
les références, l'état réseau et l'historique sont conservés dans SQLite.
Après un arrêt/redémarrage avec la même base, la session et ses soldes restent
identiques. Dans l'historique, **Charger pour rejeu** recharge la demande et la
réponse originales sans effet métier ; **Envoyer au simulateur** vérifie ensuite
le rejeu exact (aucun nouveau débit, crédit ou hold). L'onglet Stockage affiche
les compteurs, les cartes et les 20 dernières transactions ISO 8583.

Une base de schéma 1, 2, 3 ou 4 est migrée automatiquement vers le schéma 5 dans une seule
transaction, sans modifier les lignes métier historiques. Sauvegarder la base
avec l'ancienne version avant la migration. Les opérations ISO 8583 des phases
2 et 3 étaient volatiles et ne peuvent pas être récupérées après leur arrêt.
**Réinitialiser la session ISO 8583** efface définitivement ses décisions et
transactions dans la base active, restaure ses soldes initiaux et change son
identifiant ; les corrélations de la passerelle sont aussi supprimées. Les données Retailer autonome, ISO 20022 et l'audit technique sont conservées.
Voir [le guide phase 4](docs/ISO8583_PHASE4.md).

## Cycle de vie ISO 8583 (phase 3 conservée)

Dans **Atelier ISO 8583**, le panneau **Simulateur acquéreur / émetteur — cycle
de vie** conserve les opérations de phase 2 et ajoute les opérations liées.

1. Carte active, 0100 de 100 EUR. Préparer puis envoyer : solde comptable
   500 EUR, réservé 100 EUR, disponible 400 EUR.
2. Choisir **0200 — Capture d’une autorisation**, l’origine RRN du 0100,
   montant 80 EUR. Préparer puis envoyer : solde comptable 420 EUR,
   réservé 0 EUR, disponible 420 EUR. La capture est finale : le reste de
   la réservation est libéré, sans seconde capture possible.
3. Choisir **0200 — Remboursement**, le RRN du débit 0200, montant 25 EUR :
   solde 445 EUR, reste remboursable 55 EUR.
4. Essayer de rembourser 100 EUR : refus DE39=13, aucun crédit. Rembourser
   ensuite exactement 55 EUR : solde 500 EUR.
5. Pour une nouvelle réservation : 0400 ou 0420 annule intégralement
   l’origine ; l’option d'expiration la libère par événement local explicite.

Le DE90 lie l’origine à une nouvelle opération du profil privé. Les 0200
sans DE90 restent des achats directs. Un HTTP 200 peut contenir un refus :
lire DE39. Le rejeu exact ne réapplique pas l’effet. Le registre et
l’historique affichent les RRN, états, soldes réservés/remboursables, codes
et événements. Depuis la phase 4, ils sont persistants. Voir [le guide historique du cycle de vie](docs/ISO8583_PHASE3.md).

## Atelier de validation ISO 8583 (phase 1 conservée)

Ouvrir **Atelier ISO 8583** dans le menu. Choisir un MTI, charger un exemple,
cliquer sur **Valider et encoder** puis **Décoder et valider**. Observer
les champs, les bits actifs et les erreurs. Exemples : 0100 (autorisation),
0200 (demande financière), 0400/0420 (annulation), 0800 (gestion réseau,
bitmap secondaire).

API : `GET /api/iso8583/profile`, `POST /api/iso8583/encode`,
`POST /api/iso8583/decode`. Exemples dans Swagger et
[le guide de l'atelier](docs/ISO8583_PHASE1.md).

Le profil pédagogique `DEMO_ASCII_1987_LIKE_V1` est une convention privée :
pas de packager réseau officiel, de BCD, de données carte réelles ni de mouvements
financiers réels. Le profil conserve cinq PAN volontairement non valides au contrôle
Luhn et permet DE90 dans 0200/0210 (révision 3) et DE55 fictif dans 0100/0200 directs (révision 4 du profil). Les messages synthétiques, soldes et décisions ISO 8583 sont conservés dans les
tables dédiées ; l'audit technique ne contient pas les corps des messages.
Les documents historiques 2.0.0 et alpha.1 à alpha.5 restent applicables à leurs versions.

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

Ouvrir la console : 6 paiements Retailer autonomes, 4 lots ISO 20022 (5 virements), 2 relevés CAMT, 4 décisions ISO 8583 dont 2 parcours (00/51), un remboursement passerelle et une réservation.
Les soldes fictifs initiaux 1 000 EUR et 500 EUR deviennent **800 EUR et 700 EUR**.
Un achat Retailer de 100 EUR partiellement remboursé de 25 EUR conserve 75 EUR remboursables. Côté carte, DEMO-ACTIVE possède 425 EUR comptables, 50 EUR réservés et 375 EUR disponibles. Cette base de présentation distincte permet d’utiliser directement Consulter sur les décisions 00 et 51.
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
| GET | /api/iso8583/profile | Contrat du codec privé |
| POST | /api/iso8583/encode | Valider et encoder les champs |
| POST | /api/iso8583/decode | Décoder et valider ASCII |
| GET | /api/iso8583/simulator | Session et soldes fictifs |
| POST | /api/iso8583/simulator/prepare | Générer une nouvelle référence et demande |
| POST | /api/iso8583/simulator/send | Décision simulée à partir du message ASCII |
| POST | /api/iso8583/simulator/reset | Réinitialiser la session persistante avec confirmation |
| POST | /api/iso8583/simulator/expire | Expirer une réservation active (événement local) |
| GET | /api/iso8583/simulator/operations/{revision}?sessionId=... | Consulter la demande et la décision enregistrées sans les exécuter |
| GET | /api/journey | Session financière et historique des achats du parcours |
| POST | /api/journey/prepare | Exécuter les étapes carte virtuelles, aucun envoi financier |
| POST | /api/journey/send | Envoyer le brouillon immutable (gateway existant) |
| GET | /api/journey/operations/{revision} | Lire une décision, partie carte reconstruite |
| POST | /api/journey/replay | Rejeu exact de la décision enregistrée |
| GET | /api/contactless/profile | Profil logique Type A et modes |
| GET/POST | /api/contactless/session | Lire / créer un champ virtuel |
| POST | /api/contactless/prepare | Préparer RF logique ou APDU |
| POST | /api/contactless/rf/exchange | Détection / activation Type A |
| POST | /api/contactless/apdu/exchange | APDU après activation |
| POST | /api/contactless/reset | Réinitialiser la liaison virtuelle |
| GET | /api/smartcard/profile | Profil privé et mots d’état |
| GET/POST | /api/smartcard/session | Lire / créer une carte virtuelle |
| POST | /api/smartcard/atr/decode | Structure ATR et TCK |
| POST | /api/smartcard/apdu/decode | Structure APDU courte |
| POST | /api/smartcard/prepare | Préparer une commande fictive |
| POST | /api/smartcard/exchange | Échange APDU explicite et SW |
| POST | /api/smartcard/reset | Réinitialiser le contexte carte sans toucher aux soldes |
| GET | /api/emv/profile | Catalogue des tags fictifs |
| POST | /api/emv/example | Exemple BER-TLV déterministe |
| POST | /api/emv/encode | Encoder la liste de tags |
| POST | /api/emv/decode | Lire et valider les TLV autorisés |
| GET | /api/gateway | État, cartes et paiements corrélés |
| POST | /api/gateway | Traduire Payment ou Reversal, décision NEXO/ISO atomique |
| GET | /api/gateway/operations/{revision}?sessionId=... | Consulter une décision enregistrée |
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
.\.venv\Scripts\python.exe -m app.db_backup --output data\backup_v3.db
```

Les deux commandes d'export refusent d'écraser un fichier existant.
La base par défaut est `data/nexosimulator.db`. Le test JS nécessite Node.js et simule le DOM
avec un vrai serveur HTTP de test ; il ne valide pas le rendu dans un navigateur.
Les tests et campagnes travaillent sur des bases temporaires distinctes. La campagne
comporte 33 scénarios (751 contrôles lors de la recette locale). Le test graphique
supplémentaire est facultatif en local ; la CI comprend un job Chromium séparé :

```bat
.\.venv\Scripts\python.exe -m pip install -r requirements-browser.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m tests.journey_browser_smoke
```

Sous Linux, les dépendances système Chromium peuvent nécessiter
`python -m playwright install --with-deps chromium`.

## Documentation

**Guides complets V3.0.0** : [Français](docs/USER_GUIDE_FR.md) · [English](docs/USER_GUIDE_EN.md) · [العربية](docs/USER_GUIDE_AR.md).

- [Notes de version 3.0.0](docs/RELEASE_NOTES_V3.md)
- [Recette finale V3.0.0](docs/RELEASE_TEST_RESULTS_V3.md)

- [Guide du parcours de paiement, phase 9](docs/PAYMENT_JOURNEY_PHASE9.md)
- [Recette du parcours de paiement, phase 9](docs/PAYMENT_JOURNEY_PHASE9_TEST_RESULTS.md)
- [Correctif 9.1 : fenêtre Voir et DE39 51](docs/PAYMENT_JOURNEY_PHASE9_FIX.md)

- [Guide ISO 14443 / NFC, phase 8](docs/CONTACTLESS_PHASE8.md)
- [Recette ISO 14443 / NFC, phase 8](docs/CONTACTLESS_PHASE8_TEST_RESULTS.md)

- [Guide ISO 7816 / APDU, phase 7](docs/SMARTCARD_PHASE7.md)
- [Recette ISO 7816 / APDU, phase 7](docs/SMARTCARD_PHASE7_TEST_RESULTS.md)

- [Guide de l'atelier EMV / BER-TLV, phase 6](docs/EMV_PHASE6.md)
- [Recette EMV, phase 6](docs/EMV_PHASE6_TEST_RESULTS.md)
- [Guide historique de la passerelle NEXO / ISO 8583, phase 5](docs/NEXO_ISO8583_PHASE5.md)
- [Recette de la passerelle, phase 5](docs/NEXO_ISO8583_PHASE5_TEST_RESULTS.md)
- [Guide historique de persistance ISO 8583, phase 4](docs/ISO8583_PHASE4.md)
- [Recette ISO 8583, phase 4](docs/ISO8583_PHASE4_TEST_RESULTS.md)
- [Guide historique du cycle de vie ISO 8583, phase 3](docs/ISO8583_PHASE3.md)
- [Recette ISO 8583, phase 3](docs/ISO8583_PHASE3_TEST_RESULTS.md)
- [Guide historique du moteur ISO 8583, phase 2](docs/ISO8583_PHASE2.md)
- [Recette ISO 8583, phase 2](docs/ISO8583_PHASE2_TEST_RESULTS.md)
- [Guide historique du codec ISO 8583, phase 1](docs/ISO8583_PHASE1.md)
- [Architecture et modèle de données](docs/ARCHITECTURE.md)
- [Plan de recette historique V2](docs/RECETTE.md)
- [Présentation professionnelle / portfolio](docs/PORTFOLIO.md)
- [Pitch et démonstration pour un entretien](docs/PRESENTATION_ENTRETIEN.md)
- [Notes de version 2.0.0](docs/RELEASE_NOTES.md)
- [Guide de publication GitHub](docs/GITHUB_PUBLICATION.md)
- [Historique détaillé des phases 2–7 (conservé)](docs/HISTORIQUE_DEVELOPPEMENT.md)
- [Changelog](CHANGELOG.md)
- [Périmètre de sécurité](SECURITY.md)

Le correctif Windows de fermeture explicite des connexions SQLite dans les tests est
intégré. Le schéma SQLite 5 succède aux schémas 1, 2, 3 et 4 par migration automatique.
Sauvegarder la base précédente avec l'ancienne version avant tout changement.
La publication GitHub et la validation de la CI distante restent à effectuer par le propriétaire.

La console et l'API sont conçues pour le bouclage local (localhost, 127.0.0.1, [::1]).
Ne jamais exposer ce serveur sur Internet ni l'utiliser comme passerelle bancaire.
Aucune licence tierce n'est attribuée au code du projet ici : le propriétaire doit choisir
et ajouter sa licence de publication si souhaité. Les dépendances gardent leurs propres licences.
