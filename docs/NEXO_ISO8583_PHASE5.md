# Phase 5 — Passerelle NEXO / ISO 8583 (3.0.0-alpha.5)

> Document historique de la phase 5. La phase 6 conserve cette passerelle et ajoute DE55 fictif aux achats, avec schéma de compatibilité 4. Voir [phase 6](EMV_PHASE6.md).

## But pédagogique

Le module représente la traduction d'un message d'une caisse (profil privé
inspiré de NEXO Retailer 3.1) en message financier du laboratoire ISO 8583.
Le laboratoire joue les rôles acquéreur/émetteur sans aucun réseau externe.
Il ne s'agit pas d'une spécification officielle de correspondance NEXO/ISO,
ni d'une intégration certifiée à un acquéreur. Les messages ASCII sont encodés,
pas chiffrés. L'onglet Retailer autonome reste indépendant.

```mermaid
sequenceDiagram
    participant POS as Caisse NEXO
    participant G as Passerelle
    participant A as Acquéreur simulé
    participant I as Émetteur / registre carte
    POS->>G: PaymentRequest (EUR)
    G->>A: 0200 / DE4 / DE11 / DE37
    A->>I: Routage simulé
    I-->>A: 0210 / DE39
    A-->>G: Décision
    G-->>POS: PaymentResponse
    Note over G,I: Une seule transaction SQLite pour corrélation, effet et audit
```

## Opérations prises en charge

| Entrée NEXO privée | ISO 8583 privé | Effet si DE39=00 |
| --- | --- | --- |
| PaymentRequest (Normal) | 0200 → 0210, DE3=000000 | Débit financier direct |
| ReversalRequest, Refund | 0200 → 0210, DE3=200000, DE90 origine | Crédit partiel/total lié |
| ReversalRequest, MerchantCancel | 0400 → 0410, DE90 origine | Annulation intégrale d'un débit non remboursé |

Le paiement est un achat direct (pas une préautorisation 0100 suivie d'une
capture). Les préautorisations et captures restent disponibles dans l'atelier
ISO 8583. TransactionStatus et Abort ne sont pas traduits par la passerelle ;
la vue des paiements corrélés affiche leur état actuel. L'atelier Retailer
autonome conserve ses catégories et scénarios. La passerelle est limitée à
EUR, aux cinq cartes fictives et au plafond pédagogique de 5 000 EUR.

### Correspondances

| NEXO / contexte simulé | ISO 8583 |
| --- | --- |
| RequestedAmount ou ReversedAmount | DE4, centimes sur 12 chiffres |
| Currency=EUR | DE49=978 |
| Carte fictive sélectionnée (contexte externe au message NEXO) | DE2 du profil privé |
| ServiceID / SaleID / POIID / SaleTransactionID | Corrélation SQLite avec DE11 (STAN), DE37 (RRN), pas de copie littérale dans un champ ISO |
| OriginalPOITransaction | Référence vers le paiement corrélé, puis DE90 de l'origine |
| DE39=00 | Response.Result=Success |
| DE39=05,14,51,54 | Failure / Refusal |
| DE39=12,13 | Failure / NotAllowed |
| DE39=91,96 | Failure / Unavailable |

Les valeurs d'ErrorCondition et d'AdditionalResponse sont les conventions du
profil de démonstration. HTTP 200 signifie que la décision métier a été
traitée, pas nécessairement approuvée. Les erreurs de requête (devise,
identifiant incohérent, paiement original absent, catégorie non prise en
charge) sont distinctes et ne génèrent pas de débit.

## Recette dans l'interface

1. Sur une base neuve, ouvrir **Passerelle NEXO / ISO 8583**. Vérifier la carte
   active : comptable 500 EUR, réservé 0, disponible 500.
2. Choisir Payment — Achat direct, Carte active, 100 EUR, scénario normal.
   Cliquer sur **Nouvelle demande NEXO**, puis **Envoyer via la passerelle**.
   Observer PaymentRequest, 0200 (DE4=000000010000), 0210 (DE39=00),
   PaymentResponse Success, ServiceID/POITransactionID/STAN/RRN.
   Le solde comptable et disponible est 400 EUR, sans hold.
3. Cliquer à nouveau sur **Envoyer via la passerelle** sans changer le JSON :
   le résultat original est rejoué, le solde reste 400 EUR et le nombre de
   décisions n'augmente pas. Modifier des paramètres en gardant le même
   ServiceID provoque un conflit. Pour une nouvelle vente, préparer une
   nouvelle demande (nouveau ServiceID et SaleTransactionID).
4. Choisir Reversal — Remboursement, sélectionner le paiement original,
   montant 25 EUR, préparer et envoyer. DE90 référence l'achat, DE3=200000 ;
   solde 425 EUR, remboursable 75 EUR.
5. Essayer de rembourser 100 EUR : DE39=13, NEXO Failure, aucun crédit.
   Préparer ensuite un remboursement de 75 EUR : solde 500 EUR.
6. Créer un achat distinct de 50 EUR puis Reversal — Annulation totale sur
   ce nouvel achat. Voir 0400/0410, état REVERSED, solde 500 EUR.
7. Choisir Carte active — petit solde pour un achat de 100 EUR : DE39=51,
   NEXO Failure, aucun débit. Le scénario de refus et l'état réseau sont
   également partagés avec l'atelier ISO 8583.
8. Ouvrir Atelier ISO 8583 : les achats, remboursements et annulations sont
   visibles dans le même registre. Ouvrir Historique & audit : compteur des
   décisions de passerelle. Revenir à la passerelle et, dans Dernières
   décisions, utiliser Charger pour rejeu : lecture seule ; Envoyer ensuite
   explicitement pour constater le rejeu sans effet supplémentaire.
9. Arrêter et relancer l'application sur le même fichier SQLite. L'état
   actuel, les corrélations et les décisions d'origine restent disponibles.
   Sur un rejeu, la réponse d'origine et son impact historique ne doivent pas
   être confondus avec les soldes actuels affichés en haut de page.

## Persistance et sécurité
Schéma SQLite 3 : table gateway_operations, clé primaire liée à une révision
d'iso8583_operations, identifiants NEXO uniques dans leur périmètre, POITransactionID
pour l'original, requête NEXO canonique, réponse NEXO originale et empreintes
SHA-256 de cohérence. Les messages ISO ne sont pas dupliqués ; la table les
référence. L'adaptateur prépare et traite le message dans la même transaction
BEGIN IMMEDIATE que l'écriture de la corrélation et de l'audit. Un échec
d'écriture annule tout, soldes compris. Le rejeu exact (y compris les refus)
conserve la décision. Les montants ne sont pas enregistrés une deuxième fois
dans nexo_payments : le registre carte reste la seule source financière.
Les identifiants de vente du module autonome et de la passerelle sont deux
espaces distincts. Aucune déduplication globale entre ces modules indépendants.

Le schéma 2 de la phase 4 ou le schéma historique 1 est migré automatiquement
vers le schéma 3, sans réécriture des anciennes lignes ; sauvegarder auparavant
avec l'ancienne version. Réinitialiser la session ISO 8583 supprime aussi les
corrélations (cascade) et invalide l'identifiant précédent ; les données
Retailer autonome, ISO 20022 et l'audit technique sont conservés.
Cette réinitialisation est destructive ; conserver une sauvegarde indépendante.
Pas de données réelles ni de service public. Empreintes non signées, base non
chiffrée, une session partagée, au plus 1000 décisions ISO distinctes pour le
laboratoire entier. Historique récent de 30 décisions dans l'interface.
Les opérations directes dans l'atelier peuvent modifier le même paiement ;
l'état actuel de la passerelle reflète ce registre, pas l'ancien résultat.

## API

- GET /api/gateway : identifiant session, cartes, réseau, paiements et historique.
- POST /api/gateway : objet JSON contenant sessionId, scénario (normal par
  défaut), cardId (paiement seulement) et nexo (RetailerEnvelope de
  démonstration). Reçoit request, nexoResponse, iso8583, correlation, state et
  replayed. L'identifiant de session actif est obligatoire.
- GET /api/gateway/operations/{revision}?sessionId=... : lecture de la
  demande/réponse conservée et de la décision ISO associée, sans mutation.

Exemple : obtenir sessionId avec GET et utiliser la console pour construire
un message complet. L'API est documentée dans Swagger (/docs). Les composants
de formulaire ne font jamais d'opération financière à eux seuls.

## Retour à l'ancienne version

Arrêter le serveur avant changement de version. Depuis l'ancien dossier,
exécuter la sauvegarde avec l'ancien exécutable :

```bat
.\.venv\Scripts\python.exe -m app.db_backup --output data\backup_before_v3_phase5.db
```

Copier la sauvegarde dans le nouveau dossier sous data/nexosimulator.db
(uniquement si la destination n'existe pas). Respecter NEXOSIM_DB_PATH si
utilisé. Ne pas copier un fichier actif seul. Les anciennes versions
n'acceptent pas le schéma 3 : revenir à une **copie** de la sauvegarde v2
si nécessaire.
