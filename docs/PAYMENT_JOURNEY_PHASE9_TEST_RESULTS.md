# Recette phase 9 — 3.0.0-alpha.9

Tests réalisés le 30 décembre 2026 dans l'environnement Linux/Python 3.12.

| Contrôle | Résultat |
| --- | --- |
| Suite unitaire/API/persistance | 468/468 PASS (434 conservés, 34 nouveaux) |
| Campagne de régression NEXO/ISO 20022 | 27/27 scénarios PASS ; 496/496 contrôles |
| Test JS DOM simulé et vrai serveur HTTP isolé | PASS |
| Base produite avec code original phase 8 | PASS : schéma 4, 16 tables identiques à l'ouverture phase 9 et après préparation (service pur) ; rejeu ISO et passerelle d'origine réussi, nouvel achat envoyé une seule fois puis rejoué après réouverture |
| Chaînes intégrées contact et sans contact | PASS : appels effectifs aux services virtuels, DE55, XSD et demande NEXO, 0200/0210, résultat, impact original et historique |
| Concurrence et rejeu durable | PASS : quatre envois concurrents d'un même brouillon, un seul débit ; rejeu après redémarrage du service sans nouveau débit |
| Refus / arrêt | PASS : absence carte, collision sans décision financière ; carte faible/expirée/bloquée/inconnue, réseau coupé, 05/91/96 conservés sans débit |

Les tests tests/test_journey.py couvrent les nouvelles fonctionnalités ; la
campagne historique couvre les anciens modules et ne valide pas à elle seule
le parcours. Le test UI utilise un vrai serveur HTTP et un DOM simulé.
Aucune validation graphique sur navigateur réel ou exécution sur Windows
n'a été effectuée dans cette recette. Aucun test de conformité EMV/ISO.
La CI distante et la publication GitHub restent à effectuer.

Rapport machine : [journey_phase9_regression_campaign.json](journey_phase9_regression_campaign.json).
