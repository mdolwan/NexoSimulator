# Recette locale — passerelle NEXO / ISO 8583 (3.0.0-alpha.5)

30 décembre 2026 — Linux, Python 3.12.

| Contrôle | Résultat |
| --- | --- |
| tests.test_gateway | 26/26 nouveaux tests réussis |
| unittest discover -s tests -q | 327/327 tests réussis (301 historiques + 26 nouveaux) |
| app.scenarios | 27/27 scénarios métier historiques, 496/496 assertions |
| tests.ui_smoke | PASS : navigation, modules historiques, achat via passerelle, remboursement, refus excédentaire, annulation, chargement/rejeu, stockage |
| Migration d'une base créée par le véritable code alpha.4 | PASS : lignes des 15 tables précédentes identiques, 6 paiements NEXO, 4 lots ISO, soldes 800/700 EUR, réservation ISO 8583 de 100 EUR et son rejeu conservés ; nouvelle passerelle fonctionnelle |
| Redémarrage HTTP réel avec deux processus Uvicorn | PASS : achat puis remboursement, rejeu original après redémarrage, solde actuel 425 EUR, deux décisions |
| node --check / compileall | PASS |

Nouveaux cas : mapping DE4/DE49/MTI/DE11/DE37/DE90, refus et indisponibilité
réseau, contrôle EUR/carte/catégorie/plafond, annulation après remboursement,
scope marchand/POI, rejeu exact après réouverture, conflits ServiceID/vente,
lecture sans effet, concurrence sur paiement ou remboursement, partage du
registre avec l'atelier, isolation du Retailer autonome, rollback de l'effet
carte sur échec de corrélation ou d'audit, migration atomique, reset en
cascade, corruption de réponse détectée, contrôles HTTP/OpenAPI.

Rapport des scénarios historiques : nexo_iso8583_phase5_regression_campaign.json.
Le DOM simulé déclenche les contrôleurs JS et les requêtes HTTP d'un serveur
isolé. Il ne valide pas le rendu graphique. Windows, navigateur graphique et
CI distante n'ont pas été testés lors de cette recette. Le profil de
correspondance est privé et pédagogique, non certifié.
