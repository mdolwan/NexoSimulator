# Recette — version 2.0.0

## Contrôle automatisé (27 décembre 2026)
Environnement d'exécution de la release : Linux, Python 3.12.16, SQLite 3.55.0,
Node.js v24.24.0, dépendances directes de requirements.txt.
Les tests utilisent une base temporaire, indépendamment de la base du développeur.

| Contrôle | Résultat |
| --- | --- |
| Suite Python (métier, API, persistance, dashboard, release) | 199/199 PASS |
| Campagne de scénarios HTTP | 27/27 PASS |
| Contrôles attendus/obtenus de la campagne | 496/496 PASS |
| Test JS avec serveur HTTP réel et DOM simulé | PASS |
| Générateur de démo : destination neuve, base active intacte, refus d'écrasement | PASS |
| Garde HTTP : hôtes, origines, GET inter-origine, headers et OpenAPI | PASS |
| Compatibilité phase 8 → 2.0.0 (base fictive) | PASS : schéma et lignes inchangés à l'ouverture + lecture dashboard |
| Démo manuelle via API sur cette base | PASS : refus de 100 €, remboursement de 75 € puis rejeu sans doublon |
| Correctif des connexions SQLite dans les tests Windows | Intégré ; suite Linux entièrement rejouée |
| GitHub Actions / Windows | CI distante à exécuter ; pas d'exécution Windows dans cet environnement |
| Rendu dans un navigateur graphique | À vérifier manuellement |

Rapport brut : [phase9_campaign_report.json](phase9_campaign_report.json).
Les résultats représentent les scénarios définis, pas une certification ni une
mesure de conformité exhaustive. Les identifiants et durées changent à chaque campagne.

## Recette fonctionnelle (base de démonstration)
| Étape | Critère d'acceptation |
| --- | --- |
| Générer la base et lancer le serveur sur cette base | Console affiche 6 paiements, 4 lots, 5 virements |
| Consulter /health | HTTP 200, status ready, validateurs et database true |
| Tableau de bord : achats EUR | Brut 165 EUR, remboursé 25 EUR, net 140 EUR |
| Tableau de bord : achats JPY | Brut et net 2 500 JPY ; aucune somme EUR + JPY |
| Tableau de bord : ISO | 200 EUR réglés ; 1 250 EUR rejetés ; 50 EUR ouverts |
| Comptes | A = 800 EUR, B = 700 EUR, 4 écritures |
| Remboursement du paiement de 100 EUR restant à 75 EUR, demander 100 EUR | Result Failure, REFUND_EXCEEDS_BALANCE ; total remboursé reste 25 EUR |
| Demander 75 EUR avec un nouveau ServiceID pour ce paiement | REFUNDED, reste 0 EUR |
| Rejouer un paiement identique | Même réponse métier, replayed=true, pas de nouveau paiement |
| Lancer les campagnes | 27 PASS, base principale inchangée |
| Arrêter et relancer même base | Historique, soldes et décisions conservés |
| Relancer le générateur vers le fichier existant | Retour non nul et fichier intact |

Le rejet d'un remboursement est une décision métier : HTTP 200 et Result Failure
signifient **aucun remboursement supplémentaire**, pas un remboursement du montant
affiché dans RequestedAmount. Pour tester une nouvelle opération de remboursement,
utiliser un nouveau ServiceID et une référence POI valide.
Attention : le paiement pending de la démo occupe son POIID dans le profil Retailer ;
pour de nouvelles ventes, choisir un POIID fictif distinct ou annuler cette demande.

## Maintenance
Le workflow GitHub proposé exécute la suite Python, la campagne et le contrôle JS sur
Linux et Windows. Le rapport est archivé par plateforme lorsque la campagne a produit
son fichier. Inspecter le résultat réel avant publication et corriger toute régression.
