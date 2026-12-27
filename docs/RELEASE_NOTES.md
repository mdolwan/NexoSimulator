# NexoSimulator v2.0.0

Simulateur local de flux monétiques et bancaires, conçu comme projet de portfolio
par Mohammad OLWAN, Expert en Monétique et Transactions Sécurisées.

## Fonctionnalités
- Validation structurée JSON/XML et XSD privés de démonstration.
- NEXO Retailer : cycle de paiement, refus, statut, annulation et remboursement ;
  idempotence et simulation de perte de réponse.
- Cycle de virements ISO 20022 simplifié : statuts, règlement fictif et relevés.
- Stockage SQLite transactionnel, journal technique et sauvegarde.
- Console française : tableau de bord, exploration des opérations, 27 scénarios et rapports.
- Générateur de données de présentation, isolé de la base active.
- Workflow de vérification Linux/Windows et documentation technique.

## Compatibilité et recette
- Python 3.12 recommandé ; dépendances directes dans requirements.txt.
- Schéma SQLite v1 inchangé par rapport à la phase 8 ; conserver une sauvegarde.
- Correction de deux tests pour libérer explicitement les fichiers SQLite sous Windows.
- 199 tests Python, 27 scénarios et 496 contrôles attendus/obtenus vérifiés localement.
- Le contrôle JavaScript utilise un serveur HTTP de test et un DOM simulé.
- Vérifier la CI distante et le rendu dans un navigateur avant diffusion.

## Périmètre
Profils privés, données fictives, aucune connexion à un réseau bancaire ou de cartes.
Aucun paiement réel ni certification officielle NEXO, ISO 20022 ou PCI DSS.
Le serveur est destiné au bouclage local uniquement.
