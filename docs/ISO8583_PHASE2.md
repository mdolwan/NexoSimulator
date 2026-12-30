# ISO 8583 — Simulateur acquéreur / émetteur, 3.0.0-alpha.2

> Document historique. Voir [ISO8583_PHASE3.md](ISO8583_PHASE3.md) pour le cycle de vie lié de la version alpha.3.

## Objectif

La phase 1 construit et lit des messages d'un profil ASCII privé.
La phase 2 ajoute une décision synthétique à partir du message réellement
encodé/décodé, puis une réponse ISO 8583 générée et validée. Aucun réseau
bancaire, cryptogramme EMV, PIN réel ni transfert financier réel. Le parcours
Terminal → Acquéreur → Émetteur → Acquéreur → Terminal est simulé dans un
seul processus ; ce ne sont pas deux serveurs bancaires distincts.

## Exercice dans la console (français)

1. Ouvrir **Atelier ISO 8583**, panneau **Simulateur acquéreur / émetteur**.
2. Choisir 0100, la carte active, 100 EUR et le scénario normal.
3. Cliquer **Préparer une nouvelle demande** : aucune variation des soldes.
4. Cliquer **Envoyer au simulateur** : lire la demande et réponse ASCII,
   DE39=00, les soldes et les étapes du parcours.
5. Renvoyer la même demande : le résultat porte « rejeu », sans nouveau débit
   ou réservation. Préparer une nouvelle demande pour une opération distincte.
6. Choisir 0200, montant 25,50 EUR. Préparer et envoyer : débit indépendant.
7. Choisir la carte au petit solde et montant 100 EUR : DE39=51.
8. Pour le réseau, choisir 0800 et 002. Un achat normal ultérieur donne 91.
   Choisir 0800 et 001 pour reconnecter, ou 301 pour l'écho.
9. **Actualiser les soldes** relit la session. **Réinitialiser la session ISO
   8583** demande confirmation et efface seulement les données en mémoire
   du moteur ISO 8583.

## Comptes fictifs et montants

| Carte | Solde initial | État | PAN de démonstration |
| --- | --- | --- | --- |
| DEMO-ACTIVE | 500,00 EUR | ACTIVE | 9999990000000001 |
| DEMO-LOW | 30,00 EUR | ACTIVE | 9999990000000002 |
| DEMO-EXPIRED | 500,00 EUR | EXPIRED | 9999990000000003 |
| DEMO-BLOCKED | 500,00 EUR | BLOCKED | 9999990000000004 |
| DEMO-UNKNOWN | Aucun compte | UNKNOWN | 9999990000000005 |

Tous les PAN ci-dessus sont fixes, synthétiques et échouent volontairement
au contrôle Luhn. Le codec conserve le format et les 15 DE de la phase 1 ;
la liste de PAN autorisés est étendue en révision 2.

Solde disponible = solde comptable − total réservé.
Les calculs sont des entiers en centimes EUR, sans float. Le moteur
n'autorise que le code traitement 000000 et la devise 978 ; le codec
peut valider un message de son profil plus large sans l'approuver.

| Opération | Comptable | Réservé | Disponible |
| --- | --- | --- | --- |
| Initial | 500,00 | 0,00 | 500,00 |
| 0100 de 100 EUR | 500,00 | 100,00 | 400,00 |
| Rejeu exact du 0100 | 500,00 | 100,00 | 400,00 |
| 0200 indépendant de 25,50 EUR | 474,50 | 100,00 | 374,50 |

**Attention : le 0200 ne capture pas le 0100.** Préparer une 0200 après
une 0100 est une nouvelle transaction ; pour cette phase, la réservation
initiale reste active. Elle ne s'expire pas et ne se libère pas automatiquement.
La phase 3 définira le cycle de vie et le rapprochement des références.
Les messages 0400/0410/0420/0430 restent disponibles dans le codec, mais
sont rejetés par le moteur à cette étape.

## Décisions du profil pédagogique

| DE39 | Motif |
| --- | --- |
| 00 | Achat/demande réseau accepté |
| 05 | Carte bloquée ou scénario refus général |
| 12 | Code traitement ou devise non pris en charge par le moteur |
| 13 | Montant valide au codec, supérieur au plafond pédagogique de 5 000 EUR |
| 14 | PAN fictif autorisé au codec mais inconnu du registre |
| 51 | Montant supérieur au solde disponible |
| 54 | Carte expirée (état fixe démo) |
| 91 | Scénario émetteur indisponible ou liaison fictive déconnectée |
| 96 | Scénario erreur système |

HTTP 200 = le moteur a traité la demande, pas nécessairement une acceptation.
HTTP 400 = enveloppe, syntaxe ou règles du profil rejetées. Exemple : montant
zéro, PAN hors liste, champ manquant. Ces erreurs ne constituent pas une
décision émetteur DE39. HTTP 409 = session périmée, conflit ou capacité.
Les scénarios forcés concernent des décisions synthétiques, pas de réelles
pannes réseau. La réponse reprend les champs de la demande et ajoute le
DE39, plus le DE38 pour une approbation 0110/0210.

## API et session

1. **GET /api/iso8583/simulator** → sessionId, cartes, réseau, compteurs,
   scénarios. Utiliser le sessionId effectivement renvoyé.
2. **POST /api/iso8583/simulator/prepare** :

   ```json
   {"sessionId":"<sessionId réel>","mti":"0100","cardId":"DEMO-ACTIVE","amount":"100.00"}
   ```

   Pour le réseau, omettre cardId/amount et envoyer mti 0800, networkCode 001,
   002 ou 301. Le service réserve une référence (STAN/RRN), encode le
   message, mais n'agit sur aucun solde.
3. **POST /api/iso8583/simulator/send** :

   ```json
   {"sessionId":"<sessionId réel>","wire":"<request.wire de prepare>","scenario":"normal"}
   ```

   Le moteur décode la demande avec le codec ; renvoie request, response,
   responseCode, decision, reason, effect, before, after, trace, replayed et le
   snapshot de session courant.
4. **POST /api/iso8583/simulator/reset** : sessionId actuel et confirm true.
   Le nouveau sessionId invalide les anciennes enveloppes.

Le RRN (DE37) identifie les opérations carte dans cette session ; le couple
DE7/DE11 identifie les opérations réseau. Une demande ASCII et un scénario
identiques rejouent la décision originale. Modifier les données, le MTI ou
le scénario avec une référence carte utilisée est un conflit. Les snapshots
before/after d'un rejeu décrivent la décision originale ; le champ session
donne l'état courant. Un verrou protège la décision, les mutations, le cache
et le snapshot. Après 1000 décisions inédites, le moteur refuse les nouvelles
demandes ; les rejeux restent possibles jusqu'à la réinitialisation.

## Limites et séparation des modules

- Session **volatile**, globale par processus (un seul worker Uvicorn).
  Redémarrage ou réinitialisation : perte des décisions et des réservations.
  Un onglet navigateur n'est pas une session indépendante. Pas d'authentification.
- Aucun changement des tables, des soldes NEXO, des comptes ISO 20022 ou de
  la logique de rapprochement. SQLite reçoit uniquement les événements d'audit
  synthétiques (code, UUID, statut HTTP et date). Le tableau de bord v2 peut
  compter ces événements d'audit, pas les transactions ISO 8583.
- Pas de vrai routage réseau, HSM, EMV, clearing/settlement, chargeback, capture,
  cycle de vie complet ou homologation ISO 8583.
- Les exemples statiques, l'encodage et le décodage de l'atelier existant
  restent sans effet sur la session bancaire.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest tests.test_iso8583_simulator -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.ui_smoke
```

Le test UI utilise Node.js et un DOM simulé ; il ne valide pas le rendu
graphique du navigateur. Les tests ne sont pas nécessaires au démarrage
normal du serveur.
