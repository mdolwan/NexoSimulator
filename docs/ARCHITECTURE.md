# Architecture technique

L'application FastAPI est un monolithe local avec modules séparés. Les couches sont
volontairement simples pour la pédagogie ; le tableau de bord ne crée aucune opération.

```mermaid
flowchart TD
  UI[Console locale HTML / JS] --> HTTP[Garde HTTP locale]
  CLI[CLI de tests et démonstration] --> HTTP
  HTTP --> API[Routes FastAPI]
  API --> VALID[Modèles Pydantic / contrôles métier / XSD]
  VALID --> RET[Moteur Retailer]
  VALID --> ISO[Moteur de cycle ISO 20022]
  RET --> DB[(SQLite)]
  ISO --> DB
  API --> JOURNEY[Parcours de paiement]
  JOURNEY --> CL[Champ Type A virtuel / RF logique]
  JOURNEY --> VC[Carte virtuelle / APDU]
  JOURNEY --> MEM[Sessions en mémoire]
  JOURNEY -->|envoi explicite| GW[Passerelle NEXO / ISO 8583]
  API --> CL
  CL --> VC
  CL --> MEM
  API --> VC
  VC --> MEM
  VC -. export TLV explicite .-> UI
  API --> CARD[Moteur ISO 8583 + adaptateur transactionnel]
  CARD --> DB
  API --> GW
  GW --> CARD
  GW --> DB
  API --> READ[Vue dashboard et historique]
  READ --> DB
  API --> CAMPAIGN[Worker de recette isolé]
  CAMPAIGN --> TEMP[(Bases temporaires)]
```

## Modules
| Fichier/répertoire | Responsabilité |
| --- | --- |
| main.py | Routes, parsing, santé, contrat OpenAPI |
| app/services/journey.py, app/journey_models.py | Orchestration carte/DE55, brouillon immutable, envoi explicite par passerelle et lecture/rejeu de l’historique existant |
| app/services/contactless.py, app/contactless_models.py | Détection et activation Type A logique, sélection UID, PPSE, APDU et export TLV sans effet financier |
| app/services/smartcard.py, app/smartcard_models.py | Carte virtuelle, ATR, APDU courtes, état et export TLV indépendant du registre financier |
| app/local_http.py | Contrôles d'hôte et d'origine, en-têtes |
| app/models.py, retailer_models.py, iso_flow_models.py | Contrats des messages |
| app/services/ | Validation métier, conversion, moteurs, persistance transactionnelle |
| app/storage.py, database/schema.sql, database/iso8583_schema.sql, database/iso8583_operations.sql, database/gateway_schema.sql | Initialisation, migration v1/v2/v3/v4 vers v5, transactions, identité/version du schéma |
| app/dashboard.py | Agrégats via une transaction de lecture |
| app/scenarios.py, scenario_worker.py, scenario_cases.py | Catalogue et exécution découplée |
| app/demo_seed.py, app/db_backup.py | Démo via API ; sauvegarde cohérente |
| schemas/ | XSD privés de démonstration |
| templates/, static/ | Interface et contrôleurs JavaScript |
| tests/ | Tests métier, API, persistance, simulation et release |

## Persistance
```mermaid
erDiagram
  nexo_requests ||--o| nexo_payments : "requête de paiement initiale"
  iso_flows ||--|{ iso_transfers : contient
  iso_flows ||--o{ iso_actions : historise
  iso_flows ||--o{ iso_messages : genere
  iso_transfers ||--o{ iso_ledger_entries : reglement
  iso_accounts ||--o{ iso_ledger_entries : mouvement
  iso_accounts ||--o{ iso_statements : releve
```

Ce diagramme est simplifié : la clé étrangère NEXO relie le paiement à sa requête
initiale par (poi_id, sale_id, service_id). Les références de remboursement et de statut
restent dans les messages métier. Les contraintes effectives sont dans `database/schema.sql`.
En complément : `db_metadata` identifie le schéma et `audit_events` historise les décisions.
Les montants entiers sont exprimés en unités mineures, avec échelle selon devise ; aucune
conversion de change. Les écritures fictives ISO sont équilibrées (débit/crédit).

## Flux fonctionnels
NEXO : requête de vente → validation → résultat métier → statut consultable → éventuel
remboursement (limité au solde remboursable). ServiceID et transaction sont contrôlés :
un rejeu identique restitue la réponse existante, un conflit est rejeté.

ISO : pain.001 → pain.002 (acceptation/refus bancaire fictif) → dispatch avec pacs.008
→ décision pacs.002 → écritures de règlement fictif/camt.054 si applicable
→ camt.053 sur demande. Le lot peut être accepté, dispatché, réglé, partiellement
réglé ou rejeté. Ce n'est pas un système de compensation interbancaire réel.

## Conception
Les profils, statuts et codes sont limités à l'exercice. Les opérations du moteur et
leurs clés d'idempotence sont transactionnelles. L'audit technique est séparé du
traitement métier ; son échec ne signifie pas que le paiement fictif n'a pas été enregistré.
Le dashboard ne mélange pas achats carte et virements ni des devises différentes.
Le filtre 7/30 jours porte sur la série d'activité ; les totaux sont historiques.

## Extension ISO 8583 (phase 4)

Les tables `iso8583_session`, `iso8583_cards`, `iso8583_transactions` et
`iso8583_operations` sont indépendantes des tables NEXO et ISO 20022.
Les FK lient le registre carte et le journal ; les montants restent des entiers.
Pour chaque mutation, l'adaptateur reconstruit le moteur de phase 3 à partir de
SQLite sous une transaction d'écriture, vérifie les invariants et enregistre le
résultat avec les effets et l'audit. Voir [phase 4](ISO8583_PHASE4.md).

## Passerelle (phase 5)

La table gateway_operations corrèle une révision d'iso8583_operations à la
requête/réponse NEXO, ses identifiants et la référence d'achat. Le service
app/services/gateway.py utilise le moteur carte et son adaptateur de persistance
dans la même transaction SQLite. Aucun effet ne passe par le registre Retailer
autonome. Voir [phase 5](NEXO_ISO8583_PHASE5.md).

## Atelier EMV / BER-TLV (phase 6)

app/services/emv_tlv.py réalise l'encodage/décodage et la validation du profil
fermé. Le codec ISO 8583 appelle la validation DE55 avant tout effet financier.
Le champ facultatif emvData de la préparation carte ou de la passerelle est
transporté dans le journal existant ; pas de nouvelle table, de second registre
ni d'authentification cryptographique. Le schéma 4 signale ce changement
de compatibilité. Voir [phase 6](EMV_PHASE6.md).


## Correctif du parcours 9.1

Le scénario `insufficient_funds` est enregistré par le moteur partagé,
uniquement pour autorisation et achat direct. Il renvoie DE39 51 avec
`SIMULATED_INSUFFICIENT_FUNDS`, sans mouvement de fonds, après les contrôles
de réseau, statut carte, devise et plafond. Le scénario normal conserve
`INSUFFICIENT_FUNDS` lorsque le montant excède réellement le disponible.
Le schéma 5 étend la contrainte CHECK du journal ISO : migration transactionnelle
des deux journaux liés, avec vérification des données et des clés étrangères.
La fenêtre native HTML dialog affiche les messages à l'endroit du clic.

## Livraison 3.0.0 (phase 10)

`static/journey.js` sépare l’inspection de l’historique (GET, modal en lecture seule)
du chargement du résultat dans le formulaire et du rejeu (POST explicite).
Fermer la fenêtre ne remplace pas un brouillon ; une erreur de lecture est affichée
au même endroit. Les messages NEXO et ISO 8583 proviennent du journal ; la trace carte
est reconstruite et signalée. Aucune nouvelle table ni modification de moteur financier.

Le catalogue de campagne 2.0 ajoute six cas dans `app/scenario_card_cases.py`.
Chaque cas possède sa propre base SQLite temporaire ; le worker réinstancie
les adaptateurs persistants ainsi que les laboratoires volatils. Le scénario de
réouverture reproduit cette réinstanciation avant lecture/rejeu. La démo générée
séparément contient les nouvelles décisions et les anciens flux.
