# Recette locale — 3.0.0-alpha.1

Exécution du 30 décembre 2026, environnement Linux, Python 3.12.

| Contrôle | Résultat |
| --- | --- |
| unittest discover -s tests -q | 219 tests, 0 échec |
| tests.test_iso8583 | 20 nouveaux tests, tous réussis (inclus dans les 219) |
| app.scenarios | 27/27 scénarios métier v2, 496/496 assertions |
| tests.ui_smoke | PASS — interactions JavaScript et véritables appels HTTP, DOM simulé |
| node --check static/iso8583.js | PASS |

Le rapport de campagne est disponible dans `iso8583_phase1_regression_campaign.json`.
Il couvre les scénarios métier existants ; les tests dédiés ISO 8583 sont dans
`tests/test_iso8583.py`. Pas d'exécution de CI distante, de test graphique
dans un navigateur réel, de recette Windows locale ni de certification réseau.
