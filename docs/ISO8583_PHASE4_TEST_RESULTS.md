# Recette locale — ISO 8583 phase 4 (3.0.0-alpha.4)

30 décembre 2026 — Linux, Python 3.12.

| Contrôle | Résultat |
| --- | --- |
| tests.test_iso8583_persistence | 26/26 nouveaux tests réussis |
| unittest discover -s tests -q | 301/301 tests réussis (275 historiques + 26 nouveaux) |
| app.scenarios | 27/27 scénarios métier historiques, 496/496 assertions |
| tests.ui_smoke | PASS : navigation, NEXO, ISO 20022, codec et cycle carte, chargement de la demande conservée, rejeu explicite, vue Stockage schéma 2 |
| Migration d'une base créée par le véritable code alpha.3 | PASS : les lignes des 11 tables historiques sont identiques, 6 paiements NEXO, 4 lots ISO, soldes 800/700 EUR, cinq cartes nouvelles, seconde ouverture identique |
| Redémarrage HTTP réel avec deux processus Uvicorn successifs | PASS : session identique, message et réponse conservés, rejeu exact, toujours une seule décision et 100 EUR réservés |
| node --check / compileall | PASS |

Cas supplémentaires : conservation des références préparées, décisions acceptées et
refusées, captures, remboursements, annulation et expiration, état du réseau,
concurrence par connexions indépendantes, rejeu et conflit, rollback injecté
dans le journal et l'audit, sauvegarde cohérente, réinitialisation isolée,
identifiants obsolètes, base manquante/corrompue, migration atomique, refus de bases
étrangères et schémas incomplets, lecture API d'une décision conservée.

Rapport des scénarios historiques : iso8583_phase4_regression_campaign.json.
Le test DOM simulé déclenche des interactions JS et des appels au vrai serveur HTTP,
mais il ne vérifie pas le rendu graphique. La recette Windows, le rendu visuel
dans un navigateur et la CI GitHub distante n'ont pas été exécutés dans cette session.
Aucune certification ni validation de production n'est revendiquée.
