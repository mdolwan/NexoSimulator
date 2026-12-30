# Recette locale — ISO 8583 phase 2 (3.0.0-alpha.2)

30 décembre 2026 — Linux, Python 3.12.

| Contrôle | Résultat |
| --- | --- |
| tests.test_iso8583_simulator | 27/27 nouveaux tests réussis |
| unittest discover -s tests -q | 246/246 tests réussis (219 historiques + 27 nouveaux) |
| app.scenarios | 27/27 scénarios métier historiques, 496/496 assertions |
| tests.ui_smoke | PASS : navigation, paiements et remboursement NEXO, flux ISO 20022, stockage, validation, codec ISO 8583 et moteur bancaire (acceptation, refus, rejeu, réseau, reset) |
| node --check | PASS : scripts modifiés |

Nouveaux cas : réservation et débit indépendant, précision centimes, plafond,
codes DE39, état carte et réseau, conflit/répétition, concurrence distincte et
identique, capacité, reset/stale session, atomicité face à une erreur
d'encodage, liste fermée de PAN, refus de corps incorrects et d'origine
interdite, isolation du stockage et audit sans message.

Le rapport de la campagne historique exécutée sur cette version est
`iso8583_phase2_regression_campaign.json`. La recette dédiée ISO 8583
est constituée de tests unitaires/API et d'un DOM simulé avec de vrais appels
HTTP. Aucun contrôle graphique réel ni exécution Windows/CI distante dans
cette session. Le moteur est strictement pédagogique, hors production.
