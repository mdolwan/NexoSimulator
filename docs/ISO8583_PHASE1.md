# Atelier ISO 8583 — 3.0.0-alpha.1

> Document historique de la phase 1. Pour les ajouts de la phase 2 et les cinq PAN autorisés, voir [ISO8583_PHASE2.md](ISO8583_PHASE2.md).

## Objectif et périmètre

Un laboratoire local pour apprendre la structure des messages carte. Le profil
**DEMO_ASCII_1987_LIKE_V1** est un contrat privé inspiré de la convention de MTI
à quatre chiffres et des éléments de données couramment rencontrés. Il ne
représente pas une édition normative complète d'ISO 8583 ni le format d'un
réseau réel. Les profils de réseau peuvent différer par la présence des champs,
leur encodage et leur usage, y compris les codes de réponse. Ne pas utiliser pour
la production, une homologation ou des données bancaires réelles.

## Démarrer

Voir le README pour l'installation. Dans le menu, ouvrir **Atelier ISO 8583**.
Le choix du MTI permet de consulter les règles ; le bouton **Charger l’exemple**
remplace les deux éditeurs. Encoder transforme le JSON en message ASCII.
Décoder transforme un message ASCII en champs JSON. Chaque action valide la
structure puis les règles d'usage du profil. Les bits actifs sont surlignés ;
le bit 1 annonce la présence d'un bitmap secondaire et n'est pas un DE.

L'exemple 0100 comporte un montant de 100 EUR (10 000 centimes, DE4
`000000010000`). Essayer de le remplacer par `000000000000` : erreur
`ISO8583_INVALID_AMOUNT`, stade usage. Avec 0800, observer le DE70 et le
bitmap secondaire. Pour tester un refus 0110, choisir le code 51 dans le DE39
et supprimer le DE38 ; ce sont encore des messages statiques, et non une
décision d'un émetteur.

## Types de message (MTI)

| Demande / avis | Réponse | Usage pédagogique |
| --- | --- | --- |
| 0100 | 0110 | Autorisation |
| 0200 | 0210 | Transaction financière |
| 0400 | 0410 | Annulation technique |
| 0420 | 0430 | Avis d'annulation |
| 0800 | 0810 | Gestion réseau |

## Contrat de données privé

Format de transport : MTI (4 caractères), bitmap primaire (16 caractères
hexadécimaux majuscules), bitmap secondaire (16 caractères s'il est annoncé),
puis champs triés par numéro croissant. Les longueurs LLVAR et LLLVAR sont
préfixées respectivement de 2 et 3 chiffres ASCII. Tous les caractères sont ASCII ;
un caractère représente un octet. Pas d'en-tête réseau ou de préfixe de trame,
pas de bitmap binaire ou de troisième bitmap, pas de BCD.

| DE | Format / longueur maximale | Signification |
| --- | --- | --- |
| 2 | LLVAR 19, numérique | PAN fictif unique 9999990000000001 |
| 3 | fixe 6, numérique | Code traitement (000000 ou 200000) |
| 4 | fixe 12, numérique | Montant strictement positif en unités mineures |
| 7 | fixe 10, numérique | MMDDhhmmss, contrôle calendrier de démonstration sur année 2000 |
| 11 | fixe 6, numérique | STAN |
| 32 | LLVAR 11, numérique | Identifiant acquéreur fictif (1 ou 00000000001) |
| 37 | fixe 12, alphanumérique | RRN fictif DEMO + huit chiffres |
| 38 | fixe 6, alphanumérique | Autorisation fictive D + cinq chiffres |
| 39 | fixe 2, alphanumérique | Réponse parmi les neuf codes du profil |
| 41 | fixe 8, alphanumérique | DEMO0001 |
| 42 | fixe 15, alphanumérique | DEMO00000000001 |
| 48 | LLLVAR 40, alphanumérique/tiret | Marqueur DEMO-PURCHASE, DEMO-REFUND, DEMO-TRAINING ou DEMO-REVERSAL |
| 49 | fixe 3, numérique | Devise 978, 840, 826, 756, 124 ou 392 |
| 70 | fixe 3, numérique | 001, 002 ou 301 |
| 90 | fixe 42, numérique | MTI d’origine 0100/0200 + STAN + DE7 + IDs de démo fixes |

Champs obligatoires communs (B) : 3, 4, 7, 11, 37, 41, 49.
Champs optionnels communs (O) : 32, 42, 48.

| MTI | Obligatoires | Optionnels / conditionnels |
| --- | --- | --- |
| 0100, 0200 | B + 2 | O |
| 0110, 0210 | B + 39 | O + 2 ; 38 requis si réponse 00, interdit sinon |
| 0400, 0420 | B + 90 | O + 2 |
| 0410, 0430 | B + 90 + 39 | O + 2 |
| 0800 | 7, 11, 70 | Aucun |
| 0810 | 7, 11, 39, 70 | Aucun |

Les valeurs de DE90 ne sont pas encore reliées à une transaction enregistrée.
Le STAN, le RRN et les identifiants n'offrent aucune garantie d'unicité sur
plusieurs messages. Les différences réseau et règles métier complètes devront
faire l'objet de profils versionnés lors des phases suivantes.

## API

- GET /api/iso8583/profile : formats, types, règles, modèles, codes réponse.
- POST /api/iso8583/encode : objet JSON `{"mti":"0800","fields":{"7":"1230143000","11":"000001","70":"301"}}`.
- POST /api/iso8583/decode : objet JSON `{"wire":"0800822000000000000004000000000000001230143000000001301"}`.

Les deux POST acceptent uniquement JSON. HTTP 200 indique une validation réussie
dans le profil, pas une acceptation bancaire ; la réponse contient le MTI,
les bitmaps, les champs, le message ASCII et les statuts de validation.
HTTP 400 indique une enveloppe, structure ou règle rejetée (code et, lorsque
disponible, stade et champ). HTTP 413 et 415 : limites du transport.
Le contrôle d'accès local et l'audit synthétique héritent du serveur v2.
Seul l'événement d'audit est enregistré ; aucun mouvement financier,
message ISO 8583 ou changement des soldes en base.

## Tests

```bat
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest tests.test_iso8583 -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.ui_smoke
```

Le dernier contrôle nécessite Node.js 18+ et utilise un DOM simulé, pas un
navigateur graphique. Les 27 scénarios métier v2 demeurent inchangés.
Les tests ne sont pas obligatoires pour démarrer le serveur.

## Phases suivantes (proposées)

1. Moteur émetteur et acquéreur simulés : autorisation/transaction financière,
   décisions simulées et gestion réseau.
2. Corrélation des références, idempotence, annulation et stockage cohérent.
3. Pont NEXO ↔ ISO 8583, scénarios de recette, indicateurs, documentation finale.
