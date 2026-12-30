# Recette phase 8 — 3.0.0-alpha.8

Tests réalisés le 30 décembre 2026 dans l'environnement Linux/Python 3.12.

| Contrôle | Résultat |
| --- | --- |
| Suite unitaire/API/persistance | 434/434 PASS (396 conservés, 38 nouveaux) |
| Campagne de régression NEXO/ISO 20022 | 27/27 scénarios PASS ; 496/496 contrôles |
| Test JS DOM simulé et vrai serveur HTTP isolé | PASS |
| Base produite avec le code original de phase 7 | PASS : schéma 4, 16 tables identiques à l'ouverture phase 8 et après les échanges logiques RF/APDU du service pur ; rejeu ISO et passerelle d'origine réussi |
| Chaîne intégrée Type A → PPSE → APDU → EMV → ISO 8583 | PASS : aucun effet financier RF/APDU ou préparation ; achat uniquement après envoi, DE39 00, débit virtuel unique ; rejeu persistant |

Nouveaux cas : CRC_A et BCC sur fixtures, ordre filaire des bits,
trame avec octet partiel, deux branches de collision et absence de
réponse, contrôles état/CRC/BCC/NVB, ATS et PPSE, refus de paiement
avant activation, ATC par carte, reset, isolation/concurrence, limites de
sessions, API et DE55. La campagne historique ne couvre pas à elle seule
le nouvel atelier ; les tests tests/test_contactless.py et le test DOM le couvrent.

Rapport machine : [contactless_phase8_regression_campaign.json](contactless_phase8_regression_campaign.json).

Limites : pas de rendu graphique testé dans un navigateur réel, pas d'exécution
sur Windows durant cette recette, aucune validation d'un lecteur NFC,
du protocole physique ou d'un noyau EMV. CI distante et publication GitHub
à effectuer par le propriétaire.
