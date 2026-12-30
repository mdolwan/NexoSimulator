# Phase 7 — Atelier ISO 7816 / APDU

Version 3.0.0-alpha.7. Laboratoire pédagogique de carte à contact **virtuelle**.
Profil privé DEMO_7816_CONTACT_V1. Utiliser uniquement des exemples fictifs.

## Objectif

Comprendre ce qui précède un paiement EMV : le terminal dialogue avec la carte
par APDU, sélectionne une application, fournit montant/devise, lit un
enregistrement puis demande un résultat de transaction. Le terminal peut ensuite
assembler les données pour le champ DE55 d'une demande ISO 8583.

Ce prototype n'est ni un lecteur PC/SC, ni une implémentation complète d'ISO/IEC
7816 ou d'EMV, ni un noyau certifié. Aucun échange électrique T=0/T=1, PPS,
authentification carte, SDA/DDA/CDA, PIN, calcul de cryptogramme, clé ou donnée
de carte réelle. Le choix du profil privé et des valeurs fixes est volontaire.
Le second GENERATE AC, PPSE, la messagerie sécurisée et les
commandes APDU étendues ne sont pas implémentés. ISO 14443/NFC est hors périmètre.

## 1. Carte et état

Ouvrir **Atelier ISO 7816 / APDU**. La première ouverture crée une carte
virtuelle (AID privé F04E45584F01) et un ATR de démonstration. La carte ne
correspond à aucune identité bancaire ni PAN. État POWERED, ATC 0.
Nouvelle carte virtuelle crée une autre session ; Réinitialiser la carte
efface le contexte de la transaction et revient à POWERED, sans remettre
l'ATC à zéro. L'historique de la session est conservé dans ce dernier cas.
Aucun solde ou réservation ISO 8583 n'est modifié.

Chaque carte est isolée en mémoire du serveur. L'identifiant de session est
conservé en mémoire dans la page : actualiser le navigateur ou redémarrer
le serveur ne restaure pas cette carte. Le registre financier SQLite,
lui, demeure persistant. Limites : 64 cartes (éviction de la moins récemment
utilisée), inactivité d'une heure, 500 commandes/réinitialisations,
50 entrées d'historique. Une révision détecte les appels
concurrents : HTTP 409 impose une actualisation ; aucun rejeu automatique.

## 2. ATR

ATR (Answer To Reset) : résultat logique après démarrage de la carte. Le
décodeur lit les octets hexadécimaux, contrôle TS, T0, chaînes des interfaces,
taille des octets historiques et XOR TCK si requis. Il ne valide pas
toutes les règles physiques ou de négociation d'ISO 7816.

Exemple : 3B840144454D4F86.

| Octets | Interprétation |
| --- | --- |
| 3B | TS : convention directe |
| 84 | T0 : TD1 présent, 4 octets historiques |
| 01 | TD1 : indicateur de protocole T=1, aucune interface suivante |
| 44 45 4D 4F | Historique ASCII « DEMO » |
| 86 | TCK : XOR de T0 jusqu'au TCK vaut zéro |

Cliquer **Décoder ATR**. Attendu : TCK PASS. Remplacer le dernier octet par
85 : CARD_ATR_CHECKSUM. Exemple sans TCK, T=0 : 3B00. TS 3F est accepté en
représentation logique (pas de conversion d'une forme d'onde).
Le champ ATR est un éditeur d'exemples, pas un moyen de changer la carte.

## 3. APDU

C-APDU : CLA (classe), INS (instruction), P1/P2 (paramètres), Lc (longueur de
données), Data (données), Le (longueur attendue). Les cas courts 1, 2S, 3S
et 4S sont reconnus ; Le 00 signifie jusqu'à 256 octets. L'inspecteur
**Décoder APDU** valide uniquement le framing et masque les données
arbitraires. R-APDU : données facultatives puis SW1/SW2.

Avec la carte nouvellement créée, cliquer **Préparer APDU** puis **Envoyer
APDU** pour chaque ligne. L'interface propose l'étape suivante après succès.
Le montant et la devise sont lus au GPO (100.00 EUR dans ce parcours).
Le TVR fictif est choisi au GENERATE AC. Les APDU restent modifiables.

| Action | Commande (exemple) | Effet sur la carte | État après SW 9000 |
| --- | --- | --- | --- |
| SELECT | 00A4040006F04E45584F0100 | Sélection AID, FCI 6F avec label et PDOL 9F38 | SELECTED |
| GPO | 80A800000A8308000000010000097800 | Montant 100 EUR ; réponse 80, AIP 1800, AFL 08010100 (SFI 1, record 1) | GPO_DONE |
| READ RECORD | 00B2010C00 | Template 70, CDOL1 et dates fictives | RECORD_READ |
| GENERATE AC | 80AE80001500000001000009782612300000000000000102030400 | Template 77, CID 80, ATC 0001 et cryptogramme fixe | AC_GENERATED |

Le PDOL 9F02065F2A02 demande montant sur 6 octets BCD et devise sur 2.
Le CDOL1 9F02065F2A029A039C0195059F3704 demande 21 octets :
montant, devise, date, type de transaction, TVR et nombre imprévisible
(fixe dans ce profil). GENERATE AC accepte une demande ARQC fictive,
vérifie montant et devise issus du GPO et les valeurs fermées du laboratoire
EMV. Il augmente l'ATC une seule fois après succès. La réponse ne contient
pas tous les tags DE55 ; le laboratoire assemble séparément la liste complète
de 12 tags à partir du contexte et des constantes de test.

Exemple de réponse AC : 77149F2701809F360200019F2608DEADBEEFCAFEBABE9000.
9F26 = DEADBEEFCAFEBABE, 9F37 = 01020304. Ce ne sont pas des valeurs calculées.

## 4. Tester les refus

| Expérience | Attendu |
| --- | --- |
| READ RECORD sur POWERED | 6985 |
| SELECT avec AID différent | 6A82 |
| Le = 01 pour SELECT correct | 6C20 |
| APDU courte avec Lc incohérent | 6700 |
| READ RECORD mauvais numéro après GPO | 6A83 |
| GENERATE AC montant différent de GPO | 6A80 |
| Renvoyer le même GENERATE AC après succès | 6985, ATC inchangé |
| Réinitialiser après succès | POWERED, ATC conservé, export supprimé |

Les SW sont des réponses normales de la carte virtuelle (HTTP 200). Les erreurs
de transport, de contrat et de session ont des codes HTTP distincts. Un SW
autre que 9000 n'altère ni l'état métier de la carte ni l'ATC. Il enregistre
seulement une entrée technique et une nouvelle révision. Un hexadécimal
mal formé est refusé avant échange. Aucun corps de commande refusée n'est
enregistré ni renvoyé ; les données fictives autorisées des succès peuvent
apparaître dans l'historique volatile.

## 5. Relier la carte au paiement

Après AC_GENERATED, cliquer **Utiliser dans Atelier EMV / BER-TLV**.
Vérifier 12 tags, montant 9F02, devise 5F2A, ATC 9F36 et 9F26 fixe.
Le bouton importe le TLV sans envoyer une opération financière.

Sur un registre financier neuf, carte active fictive : solde 500 EUR.
Choisir 0100 (autorisation), montant 100 EUR, et préparer. Toujours 500 EUR
disponibles. **Envoyer au simulateur** : DE39 00, comptable 500 EUR,
réservé 100 EUR, disponible 400 EUR. Un 0200 direct à la place du 0100
aurait débité 100 EUR immédiatement. Le moteur travaille en EUR uniquement,
même si la carte virtuelle accepte d'autres devises du profil. Le module
ne vérifie pas le cryptogramme ni le lien réel entre carte virtuelle et
carte financière de démonstration. Le transfert vers la passerelle NEXO
reste possible, avec choix et envoi explicites distincts.
Le reset de carte ne retire pas les TLV déjà importés dans les autres onglets,
ni ne supprime les décisions financières déjà envoyées.

## 6. API et stockage

- GET /api/smartcard/profile : profil/limites.
- POST /api/smartcard/atr/decode : {"hex":"3B840144454D4F86"}.
- POST /api/smartcard/apdu/decode : {"hex":"00B2010C00"}.
- POST /api/smartcard/session : {} ; crée la session.
- GET /api/smartcard/session?sessionId=... : lecture de l'état.
- POST /api/smartcard/prepare : sessionId, revision, action et, selon action,
  amountMinor/currency (GPO), tvr (AC).
- POST /api/smartcard/exchange : sessionId, revision, apdu.
- POST /api/smartcard/reset : sessionId, revision.

SQLite reste au schéma 4. Aucune nouvelle table : les journaux SQLite
contiennent uniquement des métadonnées techniques de l'API carte ; les APDU
du laboratoire restent en mémoire. Conserver une sauvegarde de la base
de la phase précédente avant une mise à jour.

## Quick guide (English)

Open the ISO 7816 / APDU lab. Start with a synthetic virtual card, decode
its ATR and prepare/send SELECT → GPO → READ RECORD → GENERATE AC. Expect
9000 after each exchange, ATC 1 after the first successful AC. Repeat the
last command: 6985, no second ATC increment. Export the complete synthetic
TLV to the EMV lab; only explicitly preparing and sending ISO 8583 or a
gateway payment can change the fictional balance. Session state is volatile.
No physical reader, real credentials, real cryptography or certification.

## دليل سريع بالعربية

افتح تبويب Atelier ISO 7816 / APDU. تظهر بطاقة افتراضية جديدة.
فك ترميز ATR، ثم حضّر وأرسل الأوامر الأربعة بالترتيب. بعد كل أمر ناجح
تظهر 9000، وبعد الأمر الأخير يصبح عداد ATC مساوياً للواحد. إعادة
إرسال الأمر الأخير تعطي 6985 من دون زيادة العداد. انقل البيانات إلى
مختبر EMV، ثم أرسل عملية مالية تجريبية صراحةً إذا رغبت. لا تتغير
الأرصدة بمجرد تبادل APDU. البطاقة افتراضية مؤقتة؛ البيانات المالية
التجريبية دائمة في SQLite. لا يوجد قارئ حقيقي أو تشفير حقيقي أو
اعتماد رسمي.
