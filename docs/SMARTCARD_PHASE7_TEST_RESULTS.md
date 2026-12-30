# Recette phase 7 — 3.0.0-alpha.7

Tests réalisés le 30 décembre 2026 dans l'environnement Linux/Python 3.12.

| Contrôle | Résultat |
| --- | --- |
| Suite unitaire/API/persistance | 396/396 PASS (362 conservés, 34 nouveaux) |
| Campagne de régression NEXO/ISO 20022 | 27/27 scénarios PASS, 496/496 contrôles |
| Test JS DOM simulé + vrai serveur HTTP isolé | PASS |
| Base produite par le code original de phase 6 | PASS : schéma 4, les 16 tables identiques à l'ouverture phase 7 et après APDU (service pur) ; rejeu ISO et passerelle originaux réussi |
| Chaîne intégrée carte → EMV → ISO 8583 | PASS : aucun effet financier APDU et préparation ; achat uniquement après envoi, DE39 00 et débit virtuel unique ; rejeu persistant |

Nouveaux cas : structure ATR et TCK, APDU courtes, fixtures indépendantes,
états et statut SW, erreur de montant/devise, Le, ATC, double GENERATE AC,
reset, isolation, concurrence, éviction et expiration, HTTP et absence de
retour des données de commande rejetées, transfert DE55 et achat explicite.
La campagne historique ne couvre pas à elle seule le nouvel atelier ; les tests
tests/test_smartcard.py et le test DOM le couvrent.

Rapport machine : [smartcard_phase7_regression_campaign.json](smartcard_phase7_regression_campaign.json).

Limites : pas de rendu graphique testé dans un navigateur réel, pas d'exécution
sur Windows durant cette recette, aucun lecteur physique ni certification.
La CI distante et la publication GitHub restent à effectuer.
