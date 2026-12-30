# ISO 8583 — Cycle de vie, 3.0.0-alpha.3

> Document historique de la phase 3. À partir de la phase 4, les soldes et décisions sont persistants. Voir [phase 4](ISO8583_PHASE4.md).

## Périmètre

La phase 3 ajoute la corrélation des opérations carte, le cycle de vie
des autorisations et des débits, les remboursements, annulations et
expirations simulées. Les décisions restent pédagogiques : les règles
ci-dessous définissent un profil privé, pas le protocole d'un réseau de
cartes ni une qualification EMV ou ISO. Aucun flux réel.

## Exercice dans l'interface

Lancer l'application comme indiqué dans le README. Ouvrir **Atelier ISO
8583**. Si nécessaire, **Réinitialiser la session ISO 8583** (confirmation ;
uniquement cette session volatile). Le panneau **Cycle de vie des transactions
ISO 8583** montre les origines, captures, remboursements et états. Les
opérations se préparent et s'envoient avec deux boutons comme en phase 2.

| Étape | Sélection et montant | Comptable | Réservé | Disponible |
| --- | --- | ---: | ---: | ---: |
| Initial | Carte active | 500,00 | 0,00 | 500,00 |
| Autorisation | 0100 de 100 EUR | 500,00 | 100,00 | 400,00 |
| Capture finale | Capture 0200, RRN du 0100, 80 EUR | 420,00 | 0,00 | 420,00 |
| Remboursement partiel | Remboursement 0200, RRN de la capture, 25 EUR | 445,00 | 0,00 | 445,00 |
| Tentative excédentaire | Remboursement de 100 EUR (reste 55) | 445,00 | 0,00 | 445,00 |
| Remboursement du reste | Remboursement de 55 EUR | 500,00 | 0,00 | 500,00 |

Chaque ligne correspond à une nouvelle demande préparée ; rejouer la même
demande ne produit aucun effet supplémentaire. Le refus excédentaire est
intégral, DE39=13, sans crédit partiel automatique. Le RRN à sélectionner
pour rembourser est celui du **débit 0200**, non celui du 0100.

Pour l'annulation, créer une nouvelle réservation de 50 EUR, sélectionner
0400 ou 0420 et le RRN de cette réservation, puis préparer et envoyer.
Le montant est repris intégralement de l'origine. Vérifier la libération
de 50 EUR et l'état Annulée. Un débit non remboursé peut aussi être annulé
intégralement ; après un remboursement partiel, utiliser le remboursement
du reste, pas une annulation.

Pour l'expiration, créer une réservation, sélectionner **Expiration
simulée (sans message ISO)**, son RRN, puis confirmer **Expirer la
réservation (démo)**. La réservation est libérée et l'état devient Expirée.
Il n'y a pas de minuterie ni d'expiration réelle automatique.

## Contrat métier privé

| Opération | MTI requête/réponse | Lien | Effet |
| --- | --- | --- | --- |
| Autorisation | 0100/0110 | Aucun | Réserve, sans débit |
| Achat direct | 0200/0210, DE3=000000 | Sans DE90 | Débit |
| Capture | 0200/0210, DE3=000000 | DE90 de l'autorisation | Débit du montant capturé ; libération intégrale du hold original |
| Remboursement | 0200/0210, DE3=200000 | DE90 du débit | Crédit, plafonné au reste remboursable |
| Annulation/reversal | 0400/0410 ou 0420/0430 | DE90, montant intégral | Libération du hold ou crédit intégral du débit non remboursé |
| Expiration simulée | Aucun | RRN de l'autorisation | Libération du hold actif |
| Réseau | 0800/0810 | Aucun | Gestion de liaison fictive |

Le profil de la phase 3 autorise DE90 dans 0200 et 0210. Ce choix pédagogique
n'est pas une affirmation de compatibilité avec tous les profils 8583.
Le DE90 sur 42 caractères contient le MTI d'origine (4), le STAN original (6),
DE7 original (10), l'ID acquéreur fictif (11), l'ID forwarder fictif (11).
Le moteur recalcule et indexe cet identifiant pour chaque origine approuvée,
refuse les identités ambiguës et vérifie que le PAN correspond à l'origine.
Les deux identifiants institutionnels sont fixes et fictifs.

- Capture : une seule capture finale, égale ou inférieure au montant
  autorisé. Une capture partielle libère le reste et interdit une seconde
  capture. Le nouveau débit possède son propre RRN, lié au RRN parent.
  Le code d'autorisation fictif est repris de l'autorisation d'origine.
- Remboursement : plusieurs crédits partiels possibles, jusqu'au total
  débité. Le code réponse indique le rejet intégral au-delà du reste.
- Annulation : uniquement réservation active ou débit non remboursé ;
  les deux MTI ont le même effet dans ce profil privé. Pas d'annulation
  partielle. Pour un débit issu d'une capture, annuler le débit, non le
  0100 déjà capturé.
- Expiration : action pédagogique explicite idempotente ; interdite sur
  une origine déjà capturée, annulée ou un débit. N'est pas un MTI.
- Scénarios de refus ou d'indisponibilité réseau : aucune mutation des
  soldes ni des états d'origine.
- DE39=12 : origine inconnue, carte différente, transition interdite ou
  autre opération non prise en charge ; DE39=13 : montant au-delà de la
  réservation/du reste remboursable, ou annulation non intégrale.
- HTTP 200 signifie une décision traitée ; lire DE39 pour approbation
  (00). HTTP 400 rejette le format/enveloppe ; HTTP 409 pour conflit,
  capacité, session surannée ou transition d'expiration interdite.

## États et invariant

```text
0100 AUTHORIZED
   ├─ 0200 capture finale → CAPTURED + nouveau débit DEBITED
   ├─ 0400/0420 → REVERSED
   └─ expiration manuelle → EXPIRED

0200 DEBITED
   ├─ remboursement partiel → PARTIALLY_REFUNDED → REFUNDED
   ├─ remboursement intégral → REFUNDED
   └─ 0400/0420 (sans remboursement précédent) → REVERSED
```

Calculs en centimes entiers. Disponible = comptable − réservé.
Le montant encore remboursable est le débit moins les remboursements
approuvés, et zéro pour un débit annulé ou totalement remboursé. Avant
validation de chaque effet, le moteur recompose les soldes attendus à
partir du registre candidat et compare aux balances. La réponse est encodée
avant mutation. Le verrou de session empêche une double capture concurrente
ou le dépassement concurrent des remboursements.

## API

Routes conservées : GET /api/iso8583/simulator, POST /prepare, /send, /reset
sous /api/iso8583/simulator. Nouvelle route POST /expire sous le même préfixe.

Récupérer le sessionId via GET. Après une 0100 approuvée, son RRN est dans
transaction.rrn. Pour une capture :

```json
{"sessionId":"<sessionId réel>","mti":"0200","originalRrn":"<RRN du 0100>","linkedAction":"capture","amount":"80.00"}
```

Envoyer à /prepare, puis transmettre request.wire à /send avec le même
sessionId et scenario normal. Pour un remboursement, linkedAction refund,
RRN du débit, montant désiré. Pour annuler, mti 0400 ou 0420 et originalRrn ;
omettre cardId, amount et linkedAction (issus de l'origine). Pour expirer,
POST /expire avec sessionId, originalRrn et confirm true. Aucun message
ISO n'est généré pour /expire. Le résultat inclut le nouvel état.

Le snapshot comporte transactions (registre des 0100 et débits approuvés),
recentOperations (30 dernières décisions ou expirations), cartes,
compteurs et sessionId. /send renvoie aussi transaction (nouvelle origine
si créée), originalTransaction (origine après décision si trouvée), action,
reason et effect. Un rejeu renvoie la réponse et les états de la décision
originale ainsi que le snapshot courant ; il n'ajoute pas d'événement au
registre/historique. Une référence identique mais un wire ou scénario
différent est un conflit. Les décisions échouées n'ajoutent pas de
transaction approuvée mais sont visibles dans l'historique.

## Limites

- Données volatiles, une session globale par processus, un seul worker :
  aucun registre transactionnel ISO 8583 en SQLite jusqu'à la phase 4.
  Le redémarrage détruit toutes les réservations, opérations et références.
- Les modules NEXO et ISO 20022, leur schéma SQLite et leurs soldes sont
  inchangés. Seuls des événements techniques synthétiques sont audités en DB.
- Pas de compensation/règlement, carte réelle, EMV, cryptographie de
  production, multi-capture ou timer automatique.
- Les anciennes documentations restent historiques (alpha.1/alpha.2).
- L'atelier codec reste stateless : encoder/décoder ne réserve pas de fonds.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest tests.test_iso8583_lifecycle -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.ui_smoke
```

Le test UI nécessite Node.js et utilise un DOM simulé avec requêtes HTTP
réelles. Les tests ne sont pas nécessaires pour démarrer le serveur.
