# Phase 8 — Atelier ISO 14443 / NFC (Type A)

Version 3.0.0-alpha.8. Profil privé DEMO_14443A_CL1_V1, carte à proximité
**virtuelle**. L'utilisateur apprend la séparation entre détection de la carte
(ISO 14443-3), activation des paramètres (RATS/ATS) et dialogue applicatif APDU
inspiré d'ISO 7816 et EMV. La note publique
[NXP AN10834 — PICC selection](https://www.nxp.com/docs/en/application-note/AN10834.pdf)
constitue une référence pédagogique pour les étapes de sélection et d'activation.

## Périmètre et limites

Simulation de données logiques seulement. Pas de lecteur NFC/PCSC, émission à
13,56 MHz, modulation, encodage physique, parité, temporisations RF, ISO-DEP
I/R/S-blocks, chaînage, WTX, PPS, HLTA/WUPA, Type B, cascade CL2/CL3, UID réels,
noyau EMV contactless ou certification. Le profil se limite à deux UID fictifs
de quatre octets, un seul niveau CL1 et RATS FSDI 5/CID 0.
Les UID sont des identifiants de simulation, non des identités bancaires.
L'APDU est échangée au niveau applicatif après RATS, et non dans une trame RF
complète. Le moteur EMV de la phase 7 est réutilisé avec une application privée.
PPSE est imposé dans notre parcours pédagogique, pas comme règle universelle.
Les politiques terminal de détection de plusieurs cartes et de refus de paiement
ne sont pas reproduites : résoudre une collision dans ce laboratoire ne signifie
pas qu'un terminal de paiement réel doit accepter une transaction multicartes.

## 1. Créer le champ virtuel

Dans la console, ouvrir **Atelier ISO 14443 / NFC**. Le premier accès crée
un champ avec une carte. Changer **Scénario du nouveau champ**, puis cliquer
**Nouveau champ virtuel** pour les autres cas.

| Scénario | UID disponibles | Résultat REQA |
| --- | --- | --- |
| Une carte | 08A1B2C3 | ATQA 0400 |
| Deux cartes — collision | 08A1B2C3, 08A1B2C7 | ATQA 0400, collision au CL1 |
| Aucune carte | aucun | NO_CARD, aucune réponse |

Un champ commence en FIELD_READY. La liste montre les cartes et leurs
compteurs ATC. Le champ est indépendant de l'atelier ISO 7816 et du
registre financier. La réinitialisation du champ efface liaison,
sélection et contexte applicatif tout en gardant les ATC de la session.
Un nouveau champ repart avec ATC 0. Les sessions sont volatiles en mémoire ;
une actualisation complète de la page crée une nouvelle session. Limites :
64 champs (éviction du plus anciennement utilisé), 1 h sans activité,
500 échanges/réinitialisations, 50 entrées d'historique.

## 2. Détection Type A : une carte

Pour chaque étape cliquer **Préparer commande** puis **Envoyer commande**.
La prochaine action est proposée automatiquement. Les trames logiques
incluent les octets et le nombre exact de bits. Les octets de CRC_A sont
présentés dans l'ordre de transmission (poids faible d'abord).

| Commande | Trame émise | Bits | Réponse | État |
| --- | --- | --- | --- | --- |
| REQA | 26 | 7 | 0400 (ATQA) | READY |
| ANTICOLLISION CL1 | 9320 | 16 | 08A1B2C3D8 | UID_RESOLVED |
| SELECT CL1 | 937008A1B2C3D8C7B8 | 72 | 20FC70 (SAK + CRC_A) | SELECTED |
| RATS | E050BCA5 | 32 | 067500400080909E (ATS + CRC_A) | ACTIVATED |

ATQA (Answer To Request A) représente les caractéristiques du profil.
Le BCC est le XOR des quatre octets d'UID, D8 pour la carte A, DC pour la
carte B. SELECT transmet SEL 93, NVB 70, UID+BCC et CRC_A. CRC_A est calculé
avec une initialisation 6363 et le polynôme réfléchi 8408. Une modification
invalide est rejetée. SAK 20 indique ici la sélection finale avec capacité
ISO-DEP. RATS demande les paramètres de liaison ; notre unique exemple
utilise FSDI 5/CID 0. ATS expose TL=6, T0=75 (TA/TB/TC présents, FSCI=5,
FSC=64 octets), TA=00, TB=40 (FWI 4/SFGI 0), TC=00 (CID/NAD non pris en
charge) et historique 80. Les deux derniers octets 909E sont CRC_A et ne
font pas partie de la valeur TL. Ces paramètres sont illustratifs ;
aucun transport ISO-DEP de blocs n'est exécuté.

## 3. Résoudre une collision

Choisir **Deux cartes — collision**, puis **Nouveau champ virtuel**.
Exécuter REQA et ANTICOLLISION CL1. Le résultat COLLISION donne
le premier bit de divergence (27, compté à partir de 1 en ordre filaire
LSB d'abord) et les 26 bits communs (08A1B203 ; dernier octet partiel).

| Branche | Trame de résolution | Bits | UID résolu |
| --- | --- | --- | --- |
| A | 935308A1B203 | 43 | 08A1B2C3 |
| B | 935308A1B207 | 43 | 08A1B2C7 |

Choisir **Branche UID**. NVB 53 signifie cinq octets complets
(SEL,NVB et trois octets d'UID), suivis de trois bits de préfixe. Le
simulateur filtre les deux UID selon ces bits, retourne les 13 bits
restants du bloc UID+BCC, et affiche l'UID reconstruit. La résolution
continue par SELECT CL1 et RATS. Le choix de branche est une interaction
pédagogique ; il n'est pas une politique de sélection automatique de
cartes bancaires. Le simulateur n'émet aucune trame vers un dispositif réel.

## 4. APDU applicatives après activation

Après ACTIVATED, cliquer Préparer/Envoyer pour chaque étape.
Une APDU avant RATS renvoie NOT_ACTIVATED (pas de SW1/SW2 de carte).
Le profil exige l'étape PPSE avant SELECT AID.

| Action | Commande (exemple) | État après SW 9000 |
| --- | --- | --- |
| SELECT PPSE | 00A404000E325041592E5359532E444446303100 | PPSE_SELECTED |
| SELECT AID privé | 00A4040006F04E45584F0100 | AID_SELECTED |
| GPO (100 EUR) | 80A800000A8308000000010000097800 | GPO_DONE |
| READ RECORD | 00B2010C00 | RECORD_READ |
| GENERATE AC fictif | 80AE80001500000001000009782612300000000000000102030400 | AC_GENERATED |

SELECT PPSE (2PAY.SYS.DDF01) renvoie un FCI fictif avec un seul
AID de démonstration, F04E45584F01, et une priorité.
Le CDOL1/GPO et le traitement APDU sont ceux de la phase 7.
Le compteur ATC augmente une fois après un GENERATE AC réussi.
9F26 vaut DEADBEEFCAFEBABE, 9F37 vaut 01020304. Ils ne sont pas
générés par un algorithme cryptographique. Il ne s'agit pas d'une
authentification carte ni d'un noyau de paiement contactless.

## 5. Recette des refus

| Expérience | Résultat attendu |
| --- | --- |
| REQA en scénario sans carte | NO_CARD, aucun octet reçu |
| ANTICOLLISION avec deux UID | COLLISION, bit 27 |
| SELECT avant UID résolu | STATE_ERROR |
| Modifier le dernier octet CRC du SELECT | CRC_ERROR |
| BCC incorrect avec CRC correct | BCC_ERROR |
| RATS avant sélection | STATE_ERROR |
| APDU avant RATS | NOT_ACTIVATED, aucun SW |
| SELECT AID avant PPSE | SW 6985 |
| Renvoyer le même GENERATE AC | SW 6985, ATC inchangé |
| Réinitialiser le champ | FIELD_READY, ATC conservés, export effacé |

Les refus RF ne sont pas des réponses APDU. Une erreur de trame logique
ou collision est généralement un résultat HTTP 200 du laboratoire, sans
effet sur l'état métier ou l'ATC (la collision elle-même fait progresser
l'état). Les erreurs d'hexadécimal, de longueur, de contrat et de session
sont des erreurs HTTP. Le numéro de révision protège des commandes
concurrentes. Aucun rejeu automatique. Les corps refusés ne sont pas
conservés en clair ; les métadonnées et les réponses synthétiques sûres
figurent dans l'historique.

## 6. Relier la carte au paiement

Après AC_GENERATED cliquer **Utiliser dans Atelier EMV / BER-TLV**.
La liste DE55 contient 12 tags primitifs synthétiques, dont 9F02, 5F2A,
9F36 et 9F26. Aucune opération financière n'est automatiquement envoyée.
Sur une base neuve choisir une carte financière active, montant 100 EUR,
0100. La préparation n'a aucun effet ; l'envoi explicite doit donner
DE39 00, comptable 500 EUR, réservé 100 EUR, disponible 400 EUR.
À la place de l'autorisation, un 0200 direct débite 100 EUR.
La passerelle NEXO reste disponible via l'atelier EMV. Ce lien n'est pas
une preuve que la carte est authentique ; le profil financier continue à
utiliser EUR uniquement. Un reset RF ne retire pas les TLV déjà importés
dans un autre onglet et n'annule pas les transactions financières envoyées.

## 7. API

| Méthode | Route | Corps / fonction |
| --- | --- | --- |
| GET | /api/contactless/profile | Profil, modes, limites |
| POST | /api/contactless/session | mode single/collision/empty |
| GET | /api/contactless/session?sessionId=... | État |
| POST | /api/contactless/prepare | sessionId, revision, action ; target pour resolve, amountMinor/currency pour GPO, tvr pour AC |
| POST | /api/contactless/rf/exchange | sessionId, revision, hex, bitLength |
| POST | /api/contactless/apdu/exchange | sessionId, revision, apdu |
| POST | /api/contactless/reset | sessionId, revision |

SQLite conserve le schéma 4. Les échanges ne sont pas enregistrés dans
le registre financier ; seuls leurs codes techniques/audit de l'API
sont persistés. Sauvegarder la base précédente avant mise à jour.

## Quick guide (English)

Open the ISO 14443 / NFC lab. Create a one-card field, prepare/send REQA,
ANTICOLLISION, SELECT CL1 and RATS. Check ATQA, UID, SAK and ATS. Continue
with SELECT PPSE, SELECT AID, GPO, READ RECORD and GENERATE AC. In the
two-card scenario resolve collision bit 27 by choosing a UID branch.
No-card scenario produces no response. Transfer the synthetic TLV to EMV
and explicitly send an ISO 8583 payment only if desired. All radio frames
are logical, not physical RF or ISO-DEP blocks. No real card, keys, or
certification. Virtual field sessions are in memory.

## دليل سريع بالعربية

افتح تبويب Atelier ISO 14443 / NFC. اختر بطاقة واحدة، ثم حضّر وأرسل
REQA، ANTICOLLISION، SELECT CL1، RATS. راقب ATQA وUID وSAK وATS.
بعد التفعيل نفّذ SELECT PPSE، SELECT AID، GPO، READ RECORD، GENERATE AC.
عند وجود بطاقتين يظهر التصادم في البت 27، اختر فرع UID لحله.
عند غياب البطاقة تظهر NO_CARD. انقل البيانات التجريبية إلى EMV قبل
إرسال طلب مالي منفصل إذا رغبت. لا يوجد اتصال NFC حقيقي أو تشفير حقيقي؛
المحاكاة منطقية ومؤقتة، والمعاملات المالية التجريبية تظل محفوظة في SQLite.
