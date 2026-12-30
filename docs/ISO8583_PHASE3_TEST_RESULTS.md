# Recette locale — ISO 8583 phase 3 (3.0.0-alpha.3)

30 décembre 2026 — Linux, Python 3.12.

| Contrôle | Résultat |
| --- | --- |
| tests.test_iso8583_lifecycle | 29/29 nouveaux tests réussis |
| unittest discover -s tests -q | 275/275 tests réussis (246 historiques + 29 nouveaux) |
| app.scenarios | 27/27 scénarios métier historiques, 496/496 assertions |
| tests.ui_smoke | PASS : navigation, paiements et remboursement NEXO, flux ISO 20022, stockage, validation, codec ISO 8583, simulateur bancaire et cycle de vie |
| node --check / compileall | PASS : scripts modifiés |

Nouveaux cas : capture totale/partielle et release du reste, référence
originelle DE90, remboursement partiel/total et rejet du montant excédentaire
(100 EUR sur 25,50 EUR), annulation active et financière, expiration locale,
état invalide, mauvaise carte, identité ambiguë, rejeu, concurrence (double
capture, remboursements), erreur d'encodage atomique, isolation des cartes,
reset et isolation SQLite, API/OpenAPI. Le DOM simulé teste les boutons et
appels HTTP réels, mais aucun rendu visuel dans un navigateur ni recette
Windows/CI distante n'a été exécuté dans cette session.

Rapport des scénarios historiques : `iso8583_phase3_regression_campaign.json`.
Le moteur demeure un profil privé à usage pédagogique, sans persistance du
registre ISO 8583 ni autorisation de production.
