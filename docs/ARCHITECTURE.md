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
  API --> READ[Vue dashboard et historique]
  READ --> DB
  API --> CAMPAIGN[Worker de recette isolé]
  CAMPAIGN --> TEMP[(Bases temporaires)]
```

## Modules
| Fichier/répertoire | Responsabilité |
| --- | --- |
| main.py | Routes, parsing, santé, contrat OpenAPI |
| app/local_http.py | Contrôles d'hôte et d'origine, en-têtes |
| app/models.py, retailer_models.py, iso_flow_models.py | Contrats des messages |
| app/services/ | Validation métier, conversion, moteurs, persistance transactionnelle |
| app/storage.py, database/schema.sql | Initialisation, transactions, identité/version du schéma |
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
