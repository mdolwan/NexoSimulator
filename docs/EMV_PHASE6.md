# Phase 6 — Atelier EMV / BER-TLV et DE55 (3.0.0-alpha.6)

## Périmètre du laboratoire

Comprendre visuellement la structure Tag-Length-Value, la signification des
données de transaction EMV et leur passage dans un message ISO 8583. Ce module
n'est ni un noyau EMV, ni un lecteur de carte, ni un validateur EMVCo. Les
valeurs de test sont fabriquées ; le simulateur ne lit aucune carte physique
et ne calcule aucun cryptogramme valide. Les décisions financières continuent
à dépendre de l'ancien moteur ISO 8583 (état, montant, solde, scénario, réseau),
pas d'une analyse EMV ou du TVR. Aucune certification ni connexion bancaire.

## Structure BER-TLV

Un TLV contient un tag, sa longueur en **octets**, puis sa valeur.
Par exemple, pour 100 EUR :

```text
9F02 06 000000010000
```

| Partie | Signification |
| --- | --- |
| 9F02 | Amount, Authorised : identifiant du montant |
| 06 | Six octets de données |
| 000000010000 | Douze chiffres BCD, 10000 centimes = 100 EUR |

Le texte hexadécimal représente des octets : chaque paire de caractères
représente un octet. Ce n'est pas du chiffrement. Des octets de longueur
BER canoniques sont analysés, mais la liste fermée de tags de ce laboratoire
limite les longueurs effectivement acceptées. Un template construit (70 ou 77)
contient les TLV enfants. Ces templates sont des exercices de structure,
pas des réponses réelles READ RECORD ou GPO. Le profil impose un seul
template externe, sans template imbriqué, et interdit les doublons.

## Douze tags du profil pédagogique

| Tag | Nom | Longueur | Exemple |
| --- | --- | --- | --- |
| 82 | Application Interchange Profile | 2 | 1800 (fixe) |
| 95 | Terminal Verification Results | 5 | 0000000000 |
| 9A | Transaction Date | 3 | 261230 (fixture 30/12/2026) |
| 9C | Transaction Type | 1 | 00 (achat) |
| 5F2A | Transaction Currency Code | 2 | 0978 |
| 9F02 | Amount, Authorised | 6 | 000000010000 |
| 9F03 | Amount, Other | 6 | 000000000000 |
| 9F1A | Terminal Country Code | 2 | 0250 |
| 9F26 | Application Cryptogram | 8 | DEADBEEFCAFEBABE, factice |
| 9F27 | Cryptogram Information Data | 1 | 80, type ARQC fictif |
| 9F36 | Application Transaction Counter | 2 | 0001, illustratif |
| 9F37 | Unpredictable Number | 4 | 01020304, fixe et non aléatoire |

Seule cette liste est acceptée. La date de l'exemple, le compteur et
le nombre prétendument imprévisible sont des valeurs de test reproductibles,
**pas** un ATC persistant ni la sécurité d'une vraie carte. Le TVR peut
être nul ou non nul pour l'exercice ; ce choix ne déclenche pas une
décision de risque. Le faux cryptogramme 9F26 n'est pas calculé, ni validé,
ni utilisé comme preuve d'authenticité. Les tags PAN, piste, données
personnelles, PIN, IAD et scripts émetteur ne sont pas acceptés.

## Exercice A — BER-TLV

1. Ouvrir **Atelier EMV / BER-TLV**. Choisir EUR, 100.00 et Liste plate.
2. Cliquer sur **Générer le TLV** : 12 tags, 74 octets, DE55 complet.
3. Dans le tableau, observer les offsets (indices d'octets depuis zéro),
   le tag 9F02 de longueur 6 et la devise 5F2A=0978. Le JSON et le
   texte hex peuvent être édités ; Encoder BER-TLV ou Décoder et valider
   vérifie la syntaxe, les longueurs et les valeurs fictives.
4. Choisir Template 77 puis générer : 76 octets, noeud externe et 12
   tags enfants. Le template est valide comme exercice, mais ne peut pas
   être directement transmis en DE55 dans le profil.
5. Pour une erreur structurelle, remplacer le texte par
   9F02060000 (longueur six octets annoncée, valeur tronquée), puis
   Décoder et valider. Résultat EMV_TRUNCATED, aucun effet financier.
6. Regénérer la liste plate pour la suite.

## Exercice B — DE55 dans ISO 8583

1. Avec la liste plate EUR de 100 EUR, sélectionner 0100 — Autorisation,
   Carte active et montant ISO 8583 100 EUR.
2. Cliquer sur **Préparer ISO 8583 avec DE55** ; la demande contient
   DE4=000000010000, DE49=978, DE55 (TLV). Aucun effet financier pendant
   la préparation. Le bit 55 du bitmap est présent. La longueur LLLVAR
   utilisée dans ce profil ASCII est 148 caractères pour 74 octets TLV ;
   ce n'est pas le packager binaire d'un réseau bancaire.
3. **Envoyer au simulateur** : sur une base neuve, DE39=00, solde
   comptable 500 EUR, réservé 100 EUR, disponible 400 EUR. Aucun ARPC
   n'est calculé et DE55 du terminal n'est pas renvoyé dans 0110.
4. Renvoyer la même demande : rejeu, même réservation, aucun nouvel effet.
5. Modifier seulement le montant ISO à 120 EUR, sans changer les tags,
   puis préparer. La requête est rejetée avec EMV_DE55_AMOUNT_MISMATCH
   avant l'envoi et sans changement d'état financier. Avec une devise
   différente entre 5F2A et DE49, le codec rejette EMV_DE55_CURRENCY_MISMATCH.
6. Ouvrir Atelier ISO 8583 : la demande et son DE55 sont enregistrés
   dans le même journal. Charger pour rejeu restaure le message original,
   même après redémarrage. La capture classique 0200 liée par DE90
   reste possible et n'utilise pas DE55 dans ce profil.

## Exercice C — NEXO → ISO 8583 avec EMV

Dans l'atelier EMV, créer une liste plate complète EUR et cliquer
**Utiliser dans la passerelle NEXO**. La passerelle reçoit le champ
de transport local emvData et le montant ; aucune transaction n'a lieu.
Choisir la carte, Nouvelle demande NEXO, puis Envoyer via la passerelle.
La demande 0200 contient DE55, la réponse 0210 contient DE39 et la
réponse NEXO reflète cette décision. Un achat direct de 100 EUR sur le
solde initial 500 EUR donne 400 EUR comptables ; si l'exercice B a
précédemment réservé 100 EUR, le disponible devient 300 EUR.
Utiliser une nouvelle demande uniquement pour une nouvelle opération.
La passerelle refuse DE55 sur un remboursement ou une annulation.
La carte de démonstration et la session sont partagées.

## Contrats API

| Méthode | Route | Fonction |
| --- | --- | --- |
| GET | /api/emv/profile | Catalogue et exemple |
| POST | /api/emv/example | Exemple reproductible : amountMinor, currency, template, tvr |
| POST | /api/emv/encode | Liste ordonnée elements (tag/value), template optionnel |
| POST | /api/emv/decode | Hexadécimal, arbre des TLV et indication de complétude |
| POST | /api/iso8583/simulator/prepare | Champ optionnel emvData, 0100 ou 0200 direct |
| POST | /api/gateway | Champ optionnel emvData uniquement pour Payment |

La validation TLS/EMV cryptographique n'est pas effectuée ; le résultat
de l'atelier porte cryptographicValidation=NOT_PERFORMED.
ISO 8583 autorise 55 uniquement dans les demandes 0100/0200 directes,
avec une liste plate complète et cohérente en montant et devise.
DE55 est optionnel : les demandes historiques restent identiques.
Le transport 0100/0200 existant reste limité à EUR pour une décision
financière positive ; les autres devises peuvent être explorées hors
transaction dans le codec pédagogique.

## Persistance
Aucune nouvelle table : les messages ISO 8583 et décisions existants
stockent les TLV autorisés, et la corrélation de la passerelle conserve
le contexte synthétique. Le schéma de compatibilité devient 4 : les
versions antérieures au support de DE55 ne doivent pas ouvrir cette base.
Le schéma 1, 2 ou 3 est migré dans une transaction et les lignes historiques
sont préservées. Sauvegarder au préalable avec l'ancienne version, dans
son dossier (serveur arrêté) :

```bat
.\.venv\Scripts\python.exe -m app.db_backup --output data\backup_before_v3_phase6.db
```

Copier la sauvegarde dans le nouveau dossier comme data/nexosimulator.db
si la destination n'existe pas. Si NEXOSIM_DB_PATH est défini, vérifier sa
valeur et travailler sur une copie. Pour revenir à l'ancienne version,
utiliser une copie de la sauvegarde antérieure, pas la base de schéma 4.
Les actions de l'atelier, la passerelle et le registre carte restent locaux.

## EN — Quick start
Open EMV / BER-TLV, generate the flat EUR 100 example, inspect the twelve
tags, prepare a 0100 request with DE55, then send explicitly. Verify that
the reserved balance is EUR 100 and exact replay creates no second hold.
Change only the ISO amount to EUR 120: the amount mismatch must block
preparation. Import the flat EUR TLV into the NEXO gateway to see it pass
through 0200. Cryptogram and counter values are simulated, not security
credentials. No EMV kernel, physical card, or cryptographic verification.

## العربية — تجربة سريعة
افتح تبويبة Atelier EMV / BER-TLV واختر المثال المسطح بمبلغ 100 يورو.
اضغط Générer le TLV. ستجد 12 وسمًا وطول البيانات 74 بايت.
اختر 0100 — Autorisation واضغط Préparer ISO 8583 avec DE55 ثم
Envoyer au simulateur. على قاعدة جديدة سيبقى الرصيد المحاسبي 500 يورو،
ويصبح المحجوز 100 يورو والمتاح 400 يورو. أعد الإرسال للتحقق من عدم
تكرار الحجز. غيّر مبلغ ISO فقط إلى 120 يورو وستُرفض محاولة التحضير
بسبب عدم تطابق قيمة 9F02 مع DE4. ويمكن نقل TLV إلى بوابة NEXO بواسطة
Utiliser dans la passerelle NEXO. جميع القيم افتراضية، ولا يوجد تحقق
تشفيري فعلي أو اتصال ببطاقة حقيقية.
