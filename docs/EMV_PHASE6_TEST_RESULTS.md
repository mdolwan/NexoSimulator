# Recette locale — EMV / BER-TLV (3.0.0-alpha.6)

30 décembre 2026 — Linux, Python 3.12.

| Contrôle | Résultat |
| --- | --- |
| tests.test_emv | 35/35 nouveaux tests réussis |
| unittest discover -s tests -q | 362/362 tests réussis (327 historiques + 35 nouveaux) |
| app.scenarios | 27/27 scénarios métier historiques, 496/496 assertions |
| tests.ui_smoke | PASS : modules historiques, EMV encode/decode, template, contrôle du montant, envoi DE55, rejeu, transfert passerelle |
| Migration d'une base créée par le véritable code alpha.5 | PASS : lignes des 16 anciennes tables identiques, NEXO/ISO 20022, réservation ISO 8583 et achat/remboursement passerelle conservés ; nouvelle opération DE55 et rejeu réussis |
| Redémarrage HTTP réel avec deux processus Uvicorn | PASS : message DE55 conservé et rejoué dans les deux API ; solde 400 EUR et réservé 100 EUR, aucun nouvel effet |
| node --check / compileall | PASS |

Cas testés : fixture indépendante de 74 octets et offsets, hex et round-trip,
templates 70/77, tags incomplets, tags sensibles inconnus, longueur tronquée,
forme indéfinie/non canonique, taille et doublons, BCD et date invalide,
valeurs cryptographiques fixes, montant/devise incohérents, bit 55 et LLL
ASCII, refus de DE55 sur catégories non autorisées, absence d'écho dans la
réponse, pas d'effet sur erreur de préparation/envoi, décision de refus,
persistance et rejeu après réouverture, capture classique après autorisation
avec DE55, concurrence, passerelle avec DE55, conflit de référence, migration
atomique, contrôle HTTP/OpenAPI et absence de données rejetées dans l'erreur.

Les scénarios historiques sont dans emv_phase6_regression_campaign.json.
Le DOM simulé déclenche des interactions JS et des appels HTTP réels, mais
ne vérifie pas le rendu graphique. La CI distante, Windows, les lecteurs
et cartes physiques, ainsi que tout contrôle cryptographique réel ne font
pas partie de cette recette. Aucun noyau ni certification EMV.
