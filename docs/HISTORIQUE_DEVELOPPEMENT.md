# NexoSimulator — 2.0.0-beta.6

Validateur et simulateur **local** de messages de paiement, projet de portfolio
initialement développé par Mohammad OLWAN — Expert en Monétique et Transactions Sécurisées.

Cette phase 7 conserve la validation, le moteur Retailer, le cycle ISO 20022, SQLite et les campagnes isolées (phases 2 à 6). Elle ajoute une console professionnelle en français et un tableau de bord opérationnel alimenté par les données persistées.
Les profils JSON/XML et XSD sont **privés, simplifiés et pédagogiques** : ils ne constituent
pas les schémas officiels NEXO ou ISO 20022. Le produit n'est ni certifié PCI DSS ni
connecté à un acquéreur, à une banque ou à un réseau de cartes. Aucun paiement n'est exécuté.

## Démarrage (Windows PowerShell)

Python 3.12 recommandé (tests réalisés avec Python 3.12). SQLite 3.37 ou supérieur est nécessaire pour les tables STRICT ; SQLite est inclus dans la distribution standard de Python, aucun serveur SQL à installer.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001 --no-access-log
```

Sous Linux/macOS, créer l'environnement avec `python3 -m venv .venv`,
puis utiliser `.venv/bin/python` à la place de `.\.venv\Scripts\python.exe`.
Les commandes d'installation utilisent le registre de paquets Python configuré sur la machine.
Les dépendances directes sont épinglées aux versions de l'environnement testé
(les dépendances transitives ne sont pas verrouillées).

- Application : http://127.0.0.1:8001/
- Swagger : http://127.0.0.1:8001/docs
- État des validateurs : http://127.0.0.1:8001/health

## Fonctionnement

1. Vérification du type de contenu et de la taille du corps (256 Kio).
2. Lecture du JSON sans clés dupliquées et avec montants décimaux.
3. Validation de structure/types par des modèles Pydantic.
4. Conversion JSON → XML dans l'ordre des champs du modèle.
5. Validation contre le XSD local.
6. Contrôles métier.
7. Réponse de simulation et journal technique (métadonnées serveur uniquement).

### API

| Méthode | Route | Fonction |
| --- | --- | --- |
| GET | / | Éditeur JSON et exemples |
| GET | /health | Vérification de disponibilité des XSD et de SQLite |
| GET | /docs | Swagger / contrat JSON |
| POST | /api/nexo/sale | Validation et réponse de vente fictive (phase 2, inchangée) |
| POST | /api/nexo/retailer?scenario=approved | Moteur de cycle de vie Retailer (phase 3) |
| POST | /api/iso20022/pain001 | Validation de demande de virement fictive (phase 2) |
| POST | /api/iso20022/flow/pain001 | Initier un lot du cycle bancaire démo |
| POST | /api/iso20022/flow/{flow_id}/advance | Déclencher émission interbancaire ou décision de règlement |
| GET | /api/iso20022/flow/{flow_id} | État, transactions et documents générés |
| GET | /api/iso20022/flow/statements/{account_id} | Relevé fictif CAMT, instantané archivé |
| GET | /api/storage/overview | Historique récent, soldes, compteurs et audit SQLite |
| GET | /api/dashboard?days=7 | Indicateurs, activité quotidienne (7/30 jours UTC), comptes et opérations récentes |
| GET | /api/scenarios/catalog | Catalogue des scénarios prédéfinis |
| POST | /api/scenarios/run | Exécuter une campagne isolée et obtenir le rapport |

Statuts : 200 (validation acceptée, simulation), 400 (requête rejetée),
413 (trop volumineuse), 415 (type de contenu non pris en charge),
503 (XSD indisponible ou capacité Retailer atteinte), 500 (erreur interne non détaillée),
409 (conflit d'idempotence Retailer), 504 (perte de réponse simulée).

## Données de démonstration uniquement

Les deux exemples de la page / sont préremplis. Ne jamais utiliser un PAN,
un CVV, un nom de porteur ou un IBAN réels. Le profil n'accepte que le PAN
fictif de test présent dans l'exemple et deux IBAN de démonstration calculés
avec une banque/agence 00000. La vérification de format ne remplace ni
une vérification bancaire ni une autorisation réelle.

Devises supportées par ce profil : EUR, USD, GBP, CHF, CAD et JPY.
Les achats et virements doivent être positifs ; la précision est contrôlée
(2 décimales pour les cinq premières devises, 0 pour JPY).
Le profil ISO démo accepte un ou plusieurs blocs PmtInf et une ou plusieurs
transactions CdtTrfTxInf (objet unique ou liste). Les compteurs et sommes
de contrôle du groupe et de chaque bloc doivent correspondre aux transactions.
Une seule devise par message et des identifiants distincts sont exigés par
ce profil d'exemple. Limites : 20 blocs, 100 transactions par bloc, taille
totale du JSON plafonnée à 256 Kio.

La date de carte est vérifiée syntaxiquement (MM/AA), pas par rapport à
l'horloge actuelle ; le CVV est vérifié syntaxiquement, jamais authentifié.
La réponse ISO reste un statut fictif, **pas** un document pain.002 officiel.
Les journaux applicatifs contiennent seulement protocole, UUID serveur, résultat/code
et statut HTTP ; ils ne contiennent pas le corps du message. La commande de démarrage
désactive les logs d'accès HTTP qui pourraient autrement enregistrer des paramètres d'URL.

## Structure

```text
main.py
app/
  models.py
  retailer_models.py
  iso_flow_models.py
  storage.py
  db_backup.py
  dashboard.py
  scenario_catalog.py
  scenario_cases.py
  scenario_worker.py
  scenarios.py
  services/
    audit_logger.py
    business_validator.py
    converter.py
    xsd_validator.py
    retailer_xml.py
    persistent_engines.py
    retailer_engine.py
    iso_flow_messages.py
    iso_flow_engine.py
schemas/
  nexo_schema.xsd
  nexo_retailer_demo.xsd
  iso_flow/  # Six XSD privés avec namespaces dédiés
  iso20022_pain001.xsd
templates/
  index.html
static/
  style.css
  app.js
  dashboard.js
  retailer.js
  iso_flow.js
  storage.js
  scenarios.js
database/
  schema.sql
tests/
  test_regression.py
  test_retailer.py
  test_iso_flow.py
  test_storage.py
  test_scenarios.py
  test_dashboard.py
  ui_smoke.py
  ui_smoke.cjs
requirements.txt
requirements-dev.txt
```

## Corrections de la phase 2

- Validation fermée (HTTP 503 si XSD absent ou invalide), sans approbation par défaut.
- Erreurs HTTP déterministes, pas de détails bruts ou de valeurs sensibles dans les erreurs.
- Modèles explicites, ordre XML canonique pour les profils et attributs préservés.
- Décimaux exacts, prise en charge du zéro et des booléens par le convertisseur.
- Analyse XML sans DTD ni accès réseau, taille maximale du JSON.
- Règles métier, sommes et compteurs, plusieurs transferts et blocs.
- Interface conservée, exemples fictifs, état de disponibilité et CSS externe.
- Suppression du fichier XSD vide et du template alternatif inutilisé.
- Tests de régression et documentation OpenAPI des corps de requête.

## Limites / suite

La conversion est JSON → XML uniquement. Pas d'authentification,
de TLS, de gestion de sessions, de paiements réels, de rapprochement ou de moteur
officiel NEXO/ISO 20022. Le serveur doit rester sur localhost. Le profil de
démonstration est volontairement restrictif, notamment pour les données de test.
Les versions officielles des protocoles, des réponses normalisées et des tests d'intégration industriels restent à traiter. Les scénarios Retailer sont des simulations déterministes, pas des autorisations bancaires. Pas de validation PCI DSS, de test d'intrusion complet
ou d'audit des dépendances transitives.

## Phase 3 — moteur Retailer (2.0.0-beta.2)

Le nouvel endpoint `POST /api/nexo/retailer` est indépendant des deux API de
phase 2. Il illustre les notions Sale/POI et le cycle de vie d'un paiement
avec un profil **inspiré de NEXO Retailer 3.1, non officiel**. Les données
d'entrée passent par les modèles Pydantic et le fichier XSD local
`nexo_retailer_demo.xsd`, puis par le moteur métier. Le convertisseur dédié
produit notamment des attributs XML dans l'en-tête et les montants.

### Essai depuis l'interface

1. Ouvrir http://127.0.0.1:8001/ puis choisir **Nexo Retailer 3.1 (démo)**.
2. Choisir Paiement, scénario Accepté et envoyer l'exemple (25,50 EUR).
3. Choisir Remboursement référencé : l'interface conserve la référence POI
   retournée et produit une requête de 10,00 EUR. Envoyer.
4. Renvoyer exactement la même requête : `replayed: true`, remboursement
   toujours de 10,00 EUR, solde remboursable 15,50 EUR.
5. Pour vérifier le refus de dépassement, générer un nouvel exemple de
   remboursement (nouveau ServiceID) et saisir 16,00 EUR : Failure,
   REFUND_EXCEEDS_BALANCE. Le solde reste 15,50 EUR.
6. Choisir Statut : un nouveau ServiceID interroge le paiement initial.
7. Pour tester une autre vente, choisir Paiement et Nouvel exemple.
   Choisir En cours (Busy), envoyer, puis Abandon : état ABORTED.
8. Pour tester une réponse perdue, choisir Paiement et le scénario Réponse
   perdue après accord. Envoyer (HTTP 504), puis choisir Statut et envoyer.
   Le paiement initial est APPROVED, sans effectuer un second débit.

### Contrat de démonstration

Requête de paiement (scénario via paramètre d'URL, et non dans le protocole) :

```json
{
  "SaleToPOIRequest": {
    "MessageHeader": {
      "ProtocolVersion": "3.1",
      "MessageClass": "Service",
      "MessageCategory": "Payment",
      "MessageType": "Request",
      "ServiceID": "PAY001",
      "SaleID": "DEMO-SALE",
      "POIID": "DEMO-POI"
    },
    "PaymentRequest": {
      "SaleData": {
        "SaleTransactionID": {
          "TransactionID": "TX-DEMO001",
          "TimeStamp": "2026-05-06T14:30:00Z"
        }
      },
      "PaymentTransaction": {
        "AmountsReq": { "Currency": "EUR", "RequestedAmount": "25.50" }
      },
      "PaymentData": { "PaymentType": "Normal" }
    }
  }
}
```

Le moteur impose des identifiants fictifs SaleID/POIID commençant par
DEMO-, un ServiceID de 1 à 10 caractères, un identifiant de vente TX-,
un horodatage avec fuseau et un montant positif exact. Aucune donnée
de carte n'est demandée ou acceptée par cet endpoint.

| Catégorie | Corps | Sémantique du profil démo |
| --- | --- | --- |
| Payment | PaymentRequest | Achat fictif, montant positif |
| TransactionStatus | TransactionStatusRequest | MessageReference obligatoire vers le ServiceID du paiement |
| Abort | AbortRequest | Arrêter seulement un paiement PENDING |
| Reversal | ReversalRequest | OriginalPOITransaction.POITransactionID.TransactionID obligatoire |
| Reversal avec MerchantCancel | ReversalRequest | Annulation totale avant remboursement |
| Reversal avec Refund | ReversalRequest | ReversedAmount positif dans la devise du paiement original |

Les extensions locales `PaymentStatus`, `State`, `DecisionCode`,
`RemainingRefundableAmount`, `replayed`, le scénario par URL,
`CashierCancel`, les valeurs de ReversalReason et la réponse JSON
`AbortResponse` servent à l'apprentissage ; elles ne sont pas déclarées
officielles. En particulier, le profil n'implémente pas une session Login/Logout,
la réponse de statut ne contient pas la réponse NEXO officielle répétée et
le retour JSON de l'abandon diffère des intégrations qui utilisent HTTP 204.

### Scénarios

| Paramètre scenario | Résultat |
| --- | --- |
| approved | HTTP 200 / Success / APPROVED |
| declined | HTTP 200 / Failure / DECLINED |
| insufficient_funds | HTTP 200 / Failure / DECLINED (motif distinct) |
| pending | HTTP 200 / Failure / Busy / PENDING (reste en cours jusqu'à Abort) |
| timeout_after_approval | HTTP 504 simulé après enregistrement de l'accord |

HTTP 200 signifie que le message a été traité ; il faut lire
`Response.Result` et l'état métier. Une interrogation de statut sur un
paiement terminé retourne Success même si ce paiement était refusé.

### Règles d'idempotence et de remboursement

- Clé de requête : (POIID, SaleID, ServiceID). Même corps normalisé et même
  scénario → même réponse mémorisée, `replayed=true`. Le premier timeout
  injecté est remplacé par la réponse enregistrée lors du rejeu.
- Même clé avec contenu ou scénario différent → HTTP 409.
- Un TransactionID de vente est unique par paire (POIID, SaleID). Une autre
  requête Payment avec cet identifiant → HTTP 409, même après refus.
- Une interrogation nouvelle doit avoir un nouveau ServiceID : un rejeu
  retourne l'ancien instantané (pas forcément l'état actuel).
- Le montant cumulé des remboursements ne dépasse jamais le montant initial.
  Les transactions SQLite BEGIN IMMEDIATE sérialisent les mutations, y compris entre connexions indépendantes.
- MerchantCancel est une annulation totale démo possible uniquement pour
  APPROVED sans remboursement. Le remboursement total passe à REFUNDED,
  le remboursement partiel à PARTIALLY_REFUNDED.
- États : PENDING, APPROVED, DECLINED, ABORTED, REVERSED,
  PARTIALLY_REFUNDED, REFUNDED.
- Registre borné à 2 000 requêtes uniques ; pas d'éviction qui permettrait
  de rejouer une vente. À saturation, nouvelles requêtes refusées avec
  HTTP 503 ; les rejeux identiques restent possibles.
- **Persistance (phase 5)** : l'historique et les protections de déduplication
  restent disponibles après redémarrage. Exécution locale avec un worker recommandée.

### Références techniques (lecture, pas de certification)

- [Swedbank Pay — format des messages Retailer 3.1](https://developer-pos.stage.swedbankpay.com/pax-terminal/Nexo-Retailer/Quick-guide/messageformat)
- [Swedbank Pay — interrogation du statut](https://developer-pos.stage.swedbankpay.com/pax-terminal/Nexo-Retailer/Quick-guide/transactionstatus)
- [Swedbank Pay — abandon et transport](https://developer-ecom.stage.swedbankpay.com/pax-terminal/Nexo-Retailer/Quick-guide/abortpayment)
- [Adyen — remboursement référencé et non référencé](https://docs.adyen.com/point-of-sale/basic-tapi-integration/refund-payment)

Ces documents décrivent des implémentations de fournisseurs. Ils servent de
références conceptuelles ; le profil privé de ce projet n'est pas leur API
et ne doit pas être utilisé pour une intégration réelle.

## Phase 4 — cycle ISO 20022 (2.0.0-beta.3)

Le moteur Retailer et les API de validation des phases précédentes sont
conservés. Le nouvel onglet **ISO 20022 — Cycle bancaire** permet d'expérimenter
le cycle d'un virement par lot ; il ne s'agit pas d'une connexion SEPA, SWIFT,
T2, TIPS, STEP2 ou d'une chambre de compensation réelle.

Les six familles/version de référence (issues des archives ISO 20022 de 2019)
sont représentées par des **profils XSD privés**. Les documents XML générés ne
sont pas conformes aux XSD officiels : le namespace commence volontairement
par `urn:nexosimulator:demo:iso20022:`, suivi de l'identifiant de version.
Les structures sont partielles ; les notions de BAH, agents, routage, frais,
calendriers bancaires, cut-off, règles de clearing, retours/reversals et
reporting réglementaire ne sont pas implémentées.

| Famille | Version de référence | Rôle dans le scénario pédagogique |
| --- | --- | --- |
| pain.001 | pain.001.001.09 | Client → banque : initiation du lot |
| pain.002 | pain.002.001.10 | Banque → client : état initial puis actualisations |
| pacs.008 | pacs.008.001.08 | Banque émettrice → circuit interbancaire fictif : instruction |
| pacs.002 | pacs.002.001.10 | Circuit interbancaire fictif → banque : statut de traitement |
| camt.054 | camt.054.001.08 | Notification fictive des écritures de débit et crédit |
| camt.053 | camt.053.001.08 | Relevé fictif d'un compte à la demande |

Les références officielles de nomenclature sont :
- [Payments Initiation V10](https://www.iso20022.org/catalogue-messages/iso-20022-messages-archive?search=pain.002.001.10)
- [Payments Clearing and Settlement V09](https://www.iso20022.org/catalogue-messages/iso-20022-messages-archive?search=pacs.008)
- [Bank-to-Customer Cash Management V08](https://www.iso20022.org/catalogue-messages/iso-20022-messages-archive?search=camt.053.001.08)

### Scénarios depuis l'interface

1. Choisir le nouvel onglet ISO 20022 — Cycle bancaire.
2. Choisir l'exemple d'un virement de 100 EUR. Les noms et les identifiants
   fictifs sont préremplis. Cliquer sur Soumettre pain.001.
   Le lot est ACCEPTED (ACCP) ; aucun débit n'est enregistré.
3. Cliquer sur Émettre pacs.008. Le lot est DISPATCHED (PDNG). Les
   rapports pacs.002 et pain.002 actualisés sont générés.
   Aucun fonds n'est réservé ni débité à cette étape.
4. Cliquer sur Simuler règlement. Si les fonds sont suffisants, le lot est
   SETTLED (ACSC dans ce profil), les rapports finaux et camt.054 sont
   générés. Les écritures fictives concordantes sont enregistrées.
5. Ouvrir Compte A · relevé et Compte B · relevé.
   Au tout premier virement de 100 EUR de A vers B, les soldes passent
   de 1 000,00 à 900,00 EUR pour A, et de 500,00 à 600,00 EUR pour B.
   Les résultats suivants dépendent des opérations précédentes conservées en base.
6. Sélectionner un document dans la liste pour consulter JSON/XML,
   puis Télécharger le document XML si souhaité.
7. Tester Rejet du lot à l'initiation, le rejet interbancaire après émission,
   le règlement partiel d'un lot de 100+50 EUR (première transaction
   traitée, deuxième rejetée), puis l'exemple à 1 200 EUR pour vérifier
   les fonds insuffisants sur A dans une base neuve.

### Contrat API

Soumettre `POST /api/iso20022/flow/pain001?scenario=accept` avec le même
format JSON que l'éditeur précédent, mais des identifiants préfixés DEMO-,
des noms préfixés DEMO et les deux IBAN fictifs. L'autre scénario d'entrée
est `reject_at_bank`. La réponse contient `flowId`, `stage`,
`summary`, `transfers`, `messages` et les documents XML validés.

Pour avancer :

```json
{"ActionID":"DEMO-ACT-001","Action":"dispatch"}
```

Envoyer à `POST /api/iso20022/flow/{flow_id}/advance`. Après dispatch,
utiliser un nouvel ActionID pour `settle`, `reject` ou `partial`
(au moins deux transactions). Un nouveau lot exige des MsgId et EndToEndId
différents ; la réutilisation d'un MsgId avec contenu identique renvoie le
cycle existant. Une action identique renvoie l'état courant sans double
écriture. La réutilisation du même identifiant avec un contenu modifié,
une transition impossible ou un doublon EndToEndId renvoie HTTP 409.

Pour consulter le statut, GET `/api/iso20022/flow/{flow_id}`.
Pour un relevé cumulé, GET `/api/iso20022/flow/statements/DEMO-A`
ou `/api/iso20022/flow/statements/DEMO-B`. Le relevé est archivé et couvre les écritures depuis la création de la base (pas un relevé bancaire officiel).

### Règles et décisions de conception

- Le nouveau cycle est limité à EUR, à deux comptes fictifs (A/B),
  et à des montants représentés avec Decimal. Les deux comptes doivent
  être différents ; aucun découvert n'est permis.
- Jusqu'à 50 transactions par lot, 100 lots et 1 000 transactions par
  base ; les anciennes données ne sont pas évincées. À saturation,
  les créations sont refusées (503), les consultations restent possibles.
- Les statuts de simulation sont ACCP (accepté à l'initiation),
  PDNG (en attente), ACSC (règlement simulé terminé), RJCT (rejeté),
  PART (lot aux résultats mixtes). Les codes et transitions ont une
  portée **pédagogique** et n'interprètent pas toutes les règles d'un scheme.
- Le contrôle des fonds intervient lors du règlement ; l'acceptation
  initiale et le statut PDNG ne signifient pas que les fonds sont réservés.
  Si l'argent manque, la transaction est rejetée avec AM04 dans ce profil.
  La simulation de rejet générique utilise MS03.
- Dans un lot, les transferts sont traités dans l'ordre des instructions
  avec contrôle de solde après chaque écriture. Les transferts réussis
  ont une paire débit/crédit pour des montants égaux. Le scénario
  `partial` tente le premier transfert et rejette les autres.
- Le solde au relevé = solde d'ouverture + crédits - débits.
  Le moteur produit camt.054 uniquement pour les écritures effectivement
  comptabilisées. Un rejet ne crée aucune écriture.
- Les documents générés sont validés contre leur XSD privé **avant**
  que la nouvelle étape ou les écritures soient enregistrées. Si un
  XSD manque ou si une génération est invalide, aucune mutation de
  l'opération en cause n'est enregistrée.
- Les états, identifiants de déduplication, documents et écritures sont persistés depuis la phase 5. Un redémarrage ne modifie pas les soldes ni l'historique.
- L'interface Retailer affiche également un résumé des montants demandé,
  remboursé et encore remboursable, sans changer son contrat API.

### Vérification

Exécuter les tests avec `python -m unittest discover -s tests -v`.
Ils couvrent la régression des phases précédentes, les six XSD du profil,
les soldes, l'idempotence, les refus, les lots partiels et la concurrence.

## Phase 5 — stockage SQLite durable (2.0.0-beta.4)

### Fonctionnement

La base est créée automatiquement dans `data/nexosimulator.db` au premier démarrage.
Le schéma SQL versionné est version 1 (`database/schema.sql`). Les comptes
fictifs A (1 000 EUR) et B (500 EUR) sont initialisés une seule fois.
Les tables utilisent des types STRICT, clés primaires et étrangères, contraintes
d'unicité et montants entiers en unités mineures (100,00 EUR = 10 000 centimes,
100 JPY = 100 unités). Aucun montant monétaire n'est stocké en REAL.

| Table | Fonction |
| --- | --- |
| db_metadata | Date d'ouverture de la base |
| nexo_requests | Requêtes Retailer, empreintes et réponses de rejeu |
| nexo_payments | Achat, état et total remboursé |
| iso_accounts | Comptes fictifs, soldes d'ouverture et courants |
| iso_flows | Identité et état des cycles |
| iso_transfers | Virements, références, montants, décisions |
| iso_messages | Messages ISO privés validés, JSON et XML |
| iso_actions | Identifiants d'actions pour l'idempotence |
| iso_ledger_entries | Journal débit/crédit non modifiable par l'application |
| iso_statements | Instantanés camt.053 générés |
| audit_events | Métadonnées techniques (UUID serveur, résultat, protocole, HTTP, UTC) |

Les adaptateurs persistants chargent l'état borné depuis SQLite, exécutent le
moteur métier existant et enregistrent les changements dans la même transaction.
L'idempotence repose sur les identifiants et les empreintes des requêtes.
SQLite utilise WAL, synchronous=FULL et les clés étrangères. Chaque mutation
utilise BEGIN IMMEDIATE ; une erreur annule la transaction (rollback).
Le règlement ne produit que deux écritures concordantes par transfert réglé.
Les triggers vérifient le montant, le sens et le compte, mettent à jour le
solde et interdisent la modification/suppression des écritures. La paire
complète et les soldes sont également vérifiés avant commit. Le contrôle
au démarrage vérifie le schéma, les relations et le journal.

Un timeout Retailer simulé après approbation enregistre la transaction et
l'événement avant de répondre HTTP 504. Une nouvelle interrogation du statut
utilise un nouveau ServiceID ; le même ServiceID et le même contenu rejouent
la réponse antérieure. Le montant remboursé reste cumulatif après redémarrage.

### Reprise après redémarrage

1. Créer un achat Retailer de 100 EUR. Rembourser 25 EUR.
2. Initier un virement ISO de 100 EUR, effectuer dispatch mais ne pas régler.
3. Arrêter Uvicorn (Ctrl+C), puis relancer avec la même commande depuis le
   même projet. Dans **Historique SQLite**, cliquer sur Actualiser l'historique.
4. Ouvrir le paiement Retailer, envoyer la nouvelle requête de statut :
   PARTIALLY_REFUNDED, 25 EUR remboursés, 75 EUR encore remboursables.
   Un nouveau remboursement de 100 EUR est refusé (REFUND_EXCEEDS_BALANCE).
5. Ouvrir le cycle ISO : DISPATCHED ; simuler le règlement. Sur une base neuve,
   A = 900 EUR et B = 600 EUR ; deux écritures concordantes.
6. Redémarrer une nouvelle fois. Le cycle reste SETTLED ; les soldes ne changent
   pas. Les messages JSON/XML et les écritures sont toujours disponibles.

Les dernières opérations et les compteurs sont exposés par
`GET /api/storage/overview`. L'historique UI affiche les 20 plus récemment
actualisées de chaque moteur, et les 20 derniers événements techniques.
L'API de consultation d'un cycle accepte toujours son flowId ; le statut
Retailer accepte toujours les références d'origine.

### Sauvegarde (PowerShell)

Créer une sauvegarde cohérente en utilisant l'API SQLite (même avec Uvicorn actif).
Le fichier cible ne doit pas déjà exister. Depuis la racine du projet :

```powershell
.\.venv\Scripts\python.exe -m app.db_backup --output nexosimulator_backup.db
```

Pour tester une nouvelle base sans supprimer l'ancienne, arrêter le serveur
et choisir un autre fichier avec la variable d'environnement :

```powershell
$env:NEXOSIM_DB_PATH = "$PWD\data\nouvelle_demo.db"
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001 --no-access-log
```

Pour rouvrir la base par défaut, arrêter le serveur, puis :

```powershell
Remove-Item Env:NEXOSIM_DB_PATH
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001 --no-access-log
```

Pour restaurer une sauvegarde, arrêter le serveur et utiliser une **copie**
de la sauvegarde comme nouveau chemin NEXOSIM_DB_PATH. Ne pas remplacer un
fichier SQLite ouvert ni copier seulement le fichier principal pendant qu'il
est utilisé en mode WAL. Les fichiers de données sont exclus de Git.

### Limites assumées

- Les moteurs SQLite ne se substituent pas aux anciens historiques en mémoire
  (les opérations de phase 4 déjà arrêtées ne peuvent pas être récupérées).
- SQLite est local, non chiffré, sans authentification ni contrôle d'accès
  par rôle. Ne pas exposer le port publiquement ni utiliser des données
  bancaires réelles. Il n'y a pas de certification de conformité.
- Seuls les profils métier fictifs Retailer et ISO flow enregistrent leurs
  demandes/documents. Les deux endpoints de validation simple restent sans
  stockage du corps de requête ; un audit technique seul est enregistré
  quand SQLite est disponible. Ne jamais saisir de PAN/CVV réels.
- En cas d'indisponibilité de SQLite, les opérations persistantes sont refusées,
  sans repli en mémoire. L'audit technique d'un échec de stockage peut uniquement
  être disponible dans la console si la base est inaccessible.
- Limites conservées : 2 000 requêtes Retailer, 100 cycles ISO, 1 000 transferts,
  50 transferts par lot ; 2 000 instantanés camt.053. Pas de purge automatique :
  archiver et utiliser une nouvelle base si nécessaire. Les événements d'audit
  augmentent avec l'utilisation. La stratégie de chargement des états convient
  uniquement à un registre de démonstration borné, pas à une production bancaire.
- Le stockage SQL ne réalise aucune compensation ou règlement réel. Le journal
  démo n'est pas un grand livre bancaire certifié ni une preuve infalsifiable.

### Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Les 140 tests précédents sont conservés (les tests API métier utilisent
désormais les adaptateurs sur des bases temporaires isolées). Des tests de
phase 5 couvrent la durabilité, la reprise dans un autre processus Python,
la concurrence entre connexions, les contraintes SQL, le rollback, les
montants en centimes et en JPY, l'audit sûr, les relevés et la sauvegarde.

## Phase 6 — laboratoire de scénarios de test (2.0.0-beta.5)

Le laboratoire transforme les parcours manuels des phases précédentes en
campagnes reproductibles. Il vérifie **le contrat du simulateur**, et non
la conformité aux véritables normes NEXO/ISO ou la certification d'un terminal,
d'un acquéreur ou d'un réseau de paiement. Les scénarios sont prédéfinis et
entièrement fictifs : aucun accès à un système bancaire n'est effectué.

### Lancer une campagne dans l'interface

1. Installer les dépendances actualisées (httpx est désormais une dépendance
   d'exécution, car utilisé pour le transport ASGI local).
2. Démarrer le simulateur et ouvrir l'onglet **Scénarios de test**.
3. Filtrer par protocole NEXO, ISO 20022, SQLite ou API et par type de test
   (normal ou exceptionnel).
4. Sélectionner un ou plusieurs cas, puis cliquer sur **Exécuter la sélection**.
   Le bouton **Exécuter tout le catalogue** lance les 27 cas.
5. Le rapport affiche le verdict de chaque scénario et de chaque contrôle :
   valeur attendue, valeur constatée, temps d'exécution et éventuelle erreur.
   Développer une ligne pour lire les contrôles détaillés.
6. Télécharger le rapport JSON ou CSV (UTF-8 BOM, séparateur point-virgule,
   une ligne par contrôle). Le rapport reste affiché dans le navigateur
   jusqu'à nouvelle campagne ou rechargement ; il n'est pas archivé dans la
   base principale afin que les campagnes ne la modifient pas.

**PASS** signifie que les contrôles ont obtenu les valeurs attendues.
Un refus de paiement, une erreur HTTP 409 ou 504, ou un rejet XSD peut
être un PASS s'il était prévu par le scénario. **FAIL** signifie qu'au
moins un contrôle a observé un résultat inattendu. **ERROR** indique
une exception d'exécution du cas. Les contrôles dépendants ne sont pas
exécutés si un prérequis a échoué. Ces verdicts ne représentent pas les
états d'une transaction bancaire.

### Catalogue (v1.0)

| ID | Parcours | Résultat central attendu |
| --- | --- | --- |
| NEX-01 | Paiement approuvé | APPROVED, statut et montant |
| NEX-02 | Refus | HTTP 200 / Failure / DECLINED |
| NEX-03 | Fonds insuffisants | INSUFFICIENT_FUNDS_DEMO |
| NEX-04 | Abort | PENDING → ABORTED |
| NEX-05 | Remboursement partiel puis total | 25 + 75 = 100 EUR |
| NEX-06 | Remboursement excessif | REFUND_EXCEEDS_BALANCE, solde inchangé |
| NEX-07 | MerchantCancel | REVERSED, remboursement ultérieur refusé |
| NEX-08 | Timeout après approbation | HTTP 504, statut APPROVED, rejeu |
| NEX-09 | Rejeu d'un remboursement | un seul remboursement |
| NEX-10 | Conflit de ServiceID | HTTP 409, montant initial conservé |
| NEX-11 | Conflit de TransactionID | HTTP 409, un achat |
| NEX-12 | Montants invalides | HTTP 400, aucune opération |
| NEX-13 | Référence hors périmètre | NotFound, aucun remboursement |
| ISO-01 | Règlement complet | 900 / 600 EUR, deux écritures, camt |
| ISO-02 | Rejet banque | REJECTED, zéro écriture |
| ISO-03 | Rejet interbancaire | REJECTED, zéro écriture |
| ISO-04 | Règlement partiel | 100 EUR réglés, 50 EUR rejetés |
| ISO-05 | Solde insuffisant | AM04, zéro écriture |
| ISO-06 | Transition interdite | HTTP 409, état conservé |
| ISO-07 | Rejeu | pas de double règlement |
| ISO-08 | Conflit MsgId | HTTP 409 |
| ISO-09 | Doublon EndToEndId | HTTP 409 |
| ISO-10 | Contrôle CtrlSum | HTTP 400 |
| ISO-11 | Rejet XSD de notification | HTTP 500, rollback, reprise |
| DB-01 | Réouverture SQLite | mêmes opérations, soldes et écritures |
| API-01 | JSON invalide / champ interdit | HTTP 400, pas de données métier |
| API-02 | Validateur indisponible | HTTP 503, pas de paiement |

Les cas couvrent des parcours normaux et exceptionnels, notamment la perte de
réponse et la prévention des doublons. Les scénarios de type DB-01 vérifient
la réouverture de la base avec de nouveaux adaptateurs ; les tests automatisés
de la phase 5 vérifient séparément une reprise dans un autre processus Python.

### Isolation et architecture

- Le serveur principal crée un dossier temporaire et lance un processus Python
  de campagne avec un délai maximal de 60 secondes. Une seule campagne
  simultanée par processus serveur est autorisée (HTTP 409 si occupé).
- Le processus de campagne définit un chemin SQLite temporaire avant
  d'importer l'application. Chaque scénario reçoit une base neuve et
  autonome (1 000 EUR sur DEMO-A, 500 EUR sur DEMO-B). Les cas n'ont aucun
  effet les uns sur les autres, même si les mêmes identifiants sont réutilisés.
- Les tests invoquent les **véritables routes FastAPI** via
  `httpx.ASGITransport`. Ils traversent les modèles, XSD, règles métier,
  transactions et lectures SQLite, sans réseau ni serveur bancaire.
- Les injections de fautes XSD sont strictement limitées au processus
  de campagne. Aucune modification du validateur du serveur principal,
  de ses données métier ou son audit SQLite.
- Une fois la campagne terminée, les fichiers temporaires sont supprimés.
  Le rapport contient uniquement les métadonnées et les valeurs comparées ;
  aucun corps brut de carte ou de requête n'est exporté.
- Le serveur principal conserve son déploiement local à un seul worker.
  Ce laboratoire n'est pas un générateur de charge ni un test d'intrusion.

### API de campagne

`GET /api/scenarios/catalog` : métadonnées et identifiants des scénarios.

`POST /api/scenarios/run` avec `Content-Type: application/json` :

```json
{"scenarioIds":["NEX-06","NEX-08","ISO-01","ISO-07"]}
```

La sélection est obligatoire, limitée aux 27 cas prédéfinis, sans doublons.
Aucun texte de script, URL, fichier, ou charge utile arbitraire ne peut être
fourni à ce point d'entrée.

La réponse JSON contient runId, versions, date UTC, durée des cas,
simulation=true, officialCertification=false, isolation, verdict de campagne,
compteurs et détail des contrôles. HTTP 200 indique une campagne terminée,
y compris lorsque le verdict est FAIL. Les erreurs de sélection (400),
campagne occupée (409) ou processus indisponible/délai dépassé (503)
sont distinctes des verdicts des cas.

### Ligne de commande (PowerShell)

Depuis la racine du projet, après installation des requirements :

```powershell
.\.venv\Scripts\python.exe -m app.scenarios --list
.\.venv\Scripts\python.exe -m app.scenarios --case NEX-06 --case ISO-01
.\.venv\Scripts\python.exe -m app.scenarios --output rapport_campagne.json
```

Sans option --case, tous les scénarios sont exécutés. --output crée un
nouveau fichier sans écraser un fichier existant. Codes de sortie :
0 (tous PASS), 1 (campagne terminée avec FAIL/ERROR), 2 (campagne non terminée
ou rapport non enregistrable). Le rapport JSON peut être utilisé dans une CI
locale ou comme preuve pédagogique de recette, pas comme certificat officiel.

### Compatibilité avec la phase 5

Le schéma SQLite demeure **version 1** ; aucune migration ou suppression des
données existantes n'est nécessaire. Une nouvelle installation utilise par
défaut sa propre base dans `data/nexosimulator.db`. Pour retrouver un historique
de phase 5, arrêter l'ancien serveur, créer une sauvegarde cohérente à l'aide
de `app.db_backup` (voir phase 5), puis démarrer la phase 6 avec une copie de
cette sauvegarde en définissant `NEXOSIM_DB_PATH`. Ne pas remplacer une base
ouverte ; aucune donnée de phase 5 n'est distribuée dans l'archive.

### Résultats de validation

La campagne complète contient 27 scénarios et, sur une exécution sans erreur,
496 contrôles (HTTP, structure de réponse, états et montants métier).
La suite de régression comprend les 159 tests des phases précédentes
plus 16 nouveaux tests de campagne, soit 175 tests. Les tests de campagne
emploient des bases temporaires et vérifient notamment que la base principale
reste identique, la classification FAIL/ERROR, les sélections invalides,
les délais, les erreurs techniques et le contrat API.

Le fichier `docs/phase6_campaign_report.json` est un exemple de rapport réellement
généré lors de la validation de cette version, sans données réelles.

## Phase 7 — console monétique et tableau de bord (2.0.0-beta.6)

### Navigation et expérience utilisateur

La nouvelle console est en français, responsive et fonctionne avec le JavaScript
natif du navigateur. Elle ne dépend ni d'un CDN, ni d'une bibliothèque graphique
distante, ni d'un service bancaire. Le tableau de bord est la page d'accueil.
Le menu regroupe les fonctionnalités existantes :

- Supervision : **Tableau de bord**, **Historique & audit**.
- Simulateurs : **NEXO Retailer**, **Cycle ISO 20022**.
- Validation & qualité : **Validation NEXO**, **Validation ISO** et **Campagnes de test**.
- L'accès API/Swagger reste disponible depuis le bandeau supérieur, ainsi que
  l'état de disponibilité du service. Le menu est repliable sur petit écran.

Les éditeurs JSON et les consoles de résultats sont séparés par protocole
pour éviter de confondre les réponses. Les statuts métier restent explicites
et les contrôles d'étape ISO, les documents XML, les exports de campagne
et les fonctions de reprise sont conservés.

Le simulateur Retailer dispose de champs **Montant** et **Devise** pour
générer le JSON d'un achat ou d'un remboursement. Après une modification de
ces champs, le bouton d'envoi est bloqué jusqu'à génération du nouveau JSON
et d'un nouveau ServiceID. Le JSON reste éditable directement et constitue
la requête envoyée ; ces champs sont des aides de génération, pas une
validation financière supplémentaire. Pour vérifier l'idempotence, renvoyer
le même JSON et le même scénario sans le régénérer. Les montants demandé,
remboursé et encore remboursable sont indiqués après une réponse de statut.

### Indicateurs rendus par la base

| Indicateur | Définition |
| --- | --- |
| Paiements Retailer | Nombre d'achats enregistrés, tous états confondus ; ni requêtes de statut ni rejeux comptabilisés comme nouveaux achats |
| Virements ISO 20022 | Nombre de transactions individuelles, distinct du nombre de lots |
| Montant ISO réglé | Somme en EUR des transferts au statut ACSC |
| Écritures comptables | Nombre de lignes débit et crédit du journal ISO |
| Activité quotidienne | Nombre de nouveaux achats et transferts par date de création UTC, sur 7 ou 30 jours |
| Comptes de règlement | Solde d'ouverture, solde actuel, débits et crédits des comptes fictifs |
| États des opérations | Répartition des états courants de tous les paiements et transferts |
| Montants Retailer par devise | Achats approuvés hors MerchantCancel, remboursements cumulés, net simulé |
| Opérations récentes | 12 achats ou cycles bancaires les plus récemment mis à jour ; bouton de reprise |

Les compteurs et montants sont cumulatifs sur la base ; le sélecteur de période
ne change que la série quotidienne. Les achats NEXO ne sont jamais additionnés
aux transferts ISO. La ventilation Retailer conserve chaque devise indépendamment
(EUR, USD, GBP, CHF, CAD, JPY) : aucune conversion ni taux de change implicite.
Les achats refusés, en attente, abandonnés et annulés sont exclus du montant
approuvé ; les remboursements partiels ou complets sont déduits. Les montants
restent exacts : unités mineures entières dans SQLite, sommes entières en Python
et chaînes décimales en JSON. Le graphique compare des nombres d'opérations,
et non des volumes monétaires de devises différentes.

L'API `GET /api/dashboard?days=7` (ou `days=30`) lit une seule transaction
SQLite cohérente, retourne les données, puis ferme la connexion. Les lectures
n'ajoutent pas d'événements dans l'audit SQLite, même en cas de requête invalide.
L'API renvoie HTTP 400 si la période n'est pas autorisée, HTTP 503 si la base
est indisponible. Tous les résultats sont obtenus depuis les opérations
persistantes ; les campagnes de test de phase 6 sont exécutées dans des bases
temporaires et ne figurent **jamais** parmi les indicateurs du tableau de bord.
Aucun chiffre démonstratif de paiement n'est inventé dans une base neuve.

### Vérification manuelle (base nouvelle)

1. Ouvrir la page d'accueil ; les compteurs d'opérations sont à zéro et les
   soldes fictifs sont 1 000 EUR pour DEMO-A et 500 EUR pour DEMO-B.
2. Ouvrir NEXO Retailer. Choisir Paiement, saisir 100,00 EUR, cliquer
   Générer le JSON, puis Envoyer la requête.
3. Choisir Remboursement référencé, saisir 25,00, générer le JSON et envoyer.
   Le paiement devient PARTIALLY_REFUNDED, avec 75,00 EUR encore remboursables.
4. Retourner au tableau de bord : 1 achat, 100,00 EUR d'achats approuvés,
   25,00 EUR remboursés, 75,00 EUR net. Cliquer sur Ouvrir pour retrouver
   une nouvelle interrogation de statut de cette opération.
5. Ouvrir Cycle ISO 20022. Soumettre l'exemple de 100 EUR, émettre pacs.008
   et simuler le règlement. Retourner au tableau de bord : 1 virement,
   100,00 EUR réglés, deux écritures, soldes 900 et 600 EUR.
6. Sélectionner la période 30 jours ; la série historique change de période,
   mais les totaux restent identiques. Ouvrir Campagnes de test et exécuter
   une campagne ; les indicateurs ne doivent pas changer.
7. Arrêter puis relancer le serveur : les mêmes opérations et soldes
   réapparaissent dans le tableau de bord. Aucun effacement de la base.

Si vous retrouvez une base de phase 5 ou 6, les chiffres initiaux peuvent être
différents : ils reflètent les opérations réellement effectuées dans cette base.
Le schéma SQLite demeure **version 1** ; aucune migration n'est nécessaire.
Voir les instructions de sauvegarde et `NEXOSIM_DB_PATH` en phase 5/6.
Après extraction de l'archive de phase 7 dans un dossier vide, `main.py` et
`requirements-dev.txt` sont directement à la racine (pas de sous-dossier
supplémentaire).

### Tests et limites

L'ensemble des 175 tests précédents est conservé. Les 13 nouveaux tests portent
sur les agrégats, la séparation des devises, les grands montants exacts, la
période, les références de reprise, le contrat API/UI, l'indisponibilité et
l'isolation des campagnes, soit 188 tests Python.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Un contrôle facultatif de la logique JavaScript peut être exécuté avec
Node.js 18 ou supérieur. Il utilise un DOM minimal simulé et lance un serveur
isolé sur une base SQLite temporaire, jamais votre base habituelle :

```powershell
.\.venv\Scripts\python.exe -m tests.ui_smoke
```

Ce contrôle exerce les navigations, les montants Retailer, le remboursement,
la reprise, le règlement ISO, les graphiques, une campagne, l'historique et
les validations classiques. Il ne valide pas le rendu pixel par pixel dans
un véritable navigateur ; la vérification visuelle sur Windows reste à faire.
L'application demeure pédagogique, non certifiée et limitée à des données
fictives. Elle ne doit pas être publiée comme plateforme de paiement réelle.

Le rapport `docs/phase7_campaign_report.json` a été obtenu en exécutant les
27 scénarios sur la version 2.0.0-beta.6.
