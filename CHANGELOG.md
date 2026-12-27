# Historique des versions

## 2.0.0 — Phase 9 (version préparée pour publication)
- Intégration du correctif Windows (fermeture explicite de SQLite dans les tests).
- Version applicative centralisée et vérifiée dans la console, OpenAPI et les campagnes.
- Bilan de recette de la version 2.0.0 ; documentation de livraison et d'entretien.
- Aucun changement des opérations métier ni de la version du schéma SQLite.
- Publication à valider par le propriétaire après recette locale et CI distante.

## 2.0.0-rc.1 — Phase 8
- Garde HTTP locale, refus de requêtes navigateur d'origine différente, en-têtes de sécurité.
- Gestionnaires JS externes à la place des deux gestionnaires inline.
- Générateur de démo par appels ASGI et sauvegarde SQLite dans un fichier neuf.
- README remanié, dossier d'architecture, recette, portfolio, guide de publication,
  périmètre de sécurité ; documentation antérieure conservée.
- Workflow de vérification proposé pour Linux et Windows, tests de régression supplémentaires.
- Schéma SQLite inchangé ; les bases de phase 7 restent compatibles.
- Pas de changement volontaire des règles métier ni de connexion à des réseaux réels.

## 2.0.0-beta.6 — Phase 7
Console française et tableau de bord en lecture cohérente ; navigation et contrôles JS.

## 2.0.0-beta.5 — Phase 6
Catalogue de scénarios, campagnes isolées et rapport JSON.

## 2.0.0-beta.4 — Phase 5
Persistance SQLite, reprise, contraintes, sauvegarde et audit.

## 2.0.0-beta.3 — Phase 4
Cycle de virements ISO 20022 simplifié, règlement fictif, relevés et notifications.

## 2.0.0-beta.2 — Phase 3
Moteur Retailer : paiement, statut, annulation, remboursement et idempotence.

## Phase 2
Correction du validateur historique et des contrôles de montants, JSON, XML et XSD.
