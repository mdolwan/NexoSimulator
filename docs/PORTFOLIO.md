# Présentation professionnelle

## Présentation courte (FR)
NexoSimulator est un simulateur local de processus monétiques et bancaires conçu pour
démontrer la validation de messages, la résilience transactionnelle et la recette
fonctionnelle. Il combine un moteur Retailer, un cycle simplifié ISO 20022, un laboratoire ISO 8583, une passerelle NEXO / ISO 8583, des ateliers EMV, ISO 7816 et NFC Type A virtuels, un parcours de paiement complet, une
persistance SQLite et une console de monitoring. Le laboratoire de scénarios permet
de vérifier des cas de succès, de refus, de remboursement, d'idempotence, de règlement
et de reprise. Tous les échanges utilisent des données fictives et des profils privés.

## Compétences illustrées
- Monétique : paiement, refus, statuts, remboursement, prévention des doublons.
- Flux bancaires : initiation, statut, décision de règlement, écritures et relevés.
- Ingénierie : API REST, JSON/XML, XSD, Python, FastAPI, SQLite, JavaScript.
- Qualité : tests de régression, scénarios métier, tests d'intégration, rapport de recette.
- Exploitation : audit technique, indicateurs, sauvegardes, gestion des erreurs.

## Démonstration en cinq minutes
1. Ouvrir la base de présentation V3 : tableau de bord et historique du parcours. Consulter les décisions 00 et 51 (sans nouvel effet).
2. Présenter un paiement de 100 EUR et son remboursement partiel de 25 EUR.
3. Demander un remboursement supérieur au reste : refus, solde remboursable inchangé.
4. Présenter le lot ISO partiellement réglé et les soldes fictifs.
5. Ouvrir les campagnes de tests et lancer une recette isolée (33 scénarios, catalogue 2.0).

## Évolutions possibles
Profils de messages plus riches à partir des spécifications autorisées ; séparation
des environnements, meilleur contrôle d'accès, observabilité, export de rapports,
tests E2E dans un vrai navigateur, vérification des dépendances et automatisation
de livraison. Une connexion réelle nécessiterait un tout autre périmètre de sécurité,
d'intégration et de validation réglementaire.
