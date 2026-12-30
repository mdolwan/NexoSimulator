# Phase 9 — Parcours de paiement de bout en bout

Version 3.0.0-alpha.9. Profil privé DEMO_JOURNEY_V1. Ce module rassemble les
ateliers que l'on a construits dans les phases précédentes. Il exécute
leurs moteurs réels de simulation, sans inventer des réponses d'émetteur
dans l'interface.

## 1. Objectif et périmètre

Dans une même vue, suivre un achat fictif depuis la présentation de la carte
jusqu'au registre financier :

- Carte virtuelle à contact : ATR, SELECT, GPO, READ RECORD, GENERATE AC.
- Carte virtuelle sans contact Type A : REQA/ATQA, ANTICOLLISION CL1,
  SELECT/SAK, RATS/ATS, SELECT PPSE, SELECT AID, GPO, READ RECORD, GENERATE AC.
- BER-TLV : assemblage de 12 tags synthétiques en DE55.
- NEXO Retailer : demande PaymentRequest privée et validée via le XSD.
- Passerelle : conversion en 0200 avec DE55, STAN et RRN, décision simulée,
  0210 et DE39, PaymentResponse NEXO.
- SQLite : un seul registre financier et une seule décision durable.

Ce parcours couvre **l'achat direct 0200/0210 en EUR** et pas toutes les
variantes possibles d'un paiement réel. Les autorisations distinctes 0100,
captures, annulations, remboursements et expiration restent accessibles
dans les ateliers ISO 8583 et passerelle précédents. ISO 20022 reste un
laboratoire bancaire séparé ; il n'est pas présenté comme une conséquence
automatique d'un achat par carte. Les profils sont privés et simplifiés.

Aucun paiement réel, carte réelle, signal NFC, noyau EMV, cryptogramme
calculé, vérification cryptographique, clearing de réseau ou règlement
interbancaire réel. Les APDU du parcours utilisent une nouvelle carte
virtuelle isolée ; elles ne modifient pas les sessions ouvertes dans les
ateliers ISO 7816 et ISO 14443. Un profil de carte financière fictif
(choisi dans la liste) est associé au parcours uniquement à des fins
pédagogiques ; ce n'est pas une preuve d'identité carte.

## 2. Vue principale

Ouvrir **Parcours de paiement** dans la barre latérale.

### Configurer l'achat

- Présentation de la carte : contact, sans contact, sans carte, collision.
- Profil financier : carte active, petit solde (30 EUR sur base neuve),
  expirée, bloquée, inconnue.
- Montant : EUR, positif, au plus deux décimales, maximum 5000 EUR.
- Scénario : normal, refus général (05), émetteur indisponible (91),
  erreur système (96).

Les compteurs sur cette zone indiquent les soldes **actuels** du registre
partagé. Le registre peut avoir été modifié dans un autre atelier :
Actualiser pour lire l'état courant. Le compteur « Décisions du parcours »
compte seulement les achats de ce module, y compris les refus.

### Préparer le parcours

Cliquez **Préparer le parcours**. Le serveur exécute automatiquement les
échanges virtuels de la carte, assemble DE55 et génère un PaymentRequest
avec identifiants uniques. Aucun STAN/RRN n'est attribué et aucun paiement
n'est envoyé à cette étape. L'état READY signifie uniquement que les données
de la demande sont prêtes ; ce n'est pas une approbation financière.
Le bouton Envoyer le paiement est désactivé si l'état est BLOCKED.
La préparation ne réserve ni ne débite de fonds.

### Résultat financier

Cliquez **Envoyer le paiement**. C'est l'unique étape qui peut produire
un effet financier. La passerelle existante traduit et valide la demande
sous une transaction SQLite atomique. Le moteur produit le DE39, réponse
0210, et la réponse PaymentResponse NEXO. En cas d'approbation, une seule
transaction d'achat est créée et un débit fictif est enregistré.
Les refus produisent une décision enregistrée mais sans débit.

DE39, résultat NEXO, MTI, effet, ServiceID, STAN, RRN et POITransactionID
sont affichés. L'impact avant/après provient de la décision originale,
et non d'une comparaison des soldes actuels après d'autres opérations.

### Chronologie

Chaque ligne est une étape logique : acteurs, protocole, nom du message,
résultat ou statut et bouton **Voir**. Ce bouton affiche les données
et le contexte détaillé, notamment ATR, trames RF, C-APDU/R-APDU,
SW1/SW2, TLV, PaymentRequest, 0200 avec DE55, décision, 0210,
PaymentResponse et impact SQLite. La chronologie du moteur est agencée
pour la lecture pédagogique ; ce ne sont pas des mesures temporelles
de paquets réseau réels.

### Historique et rejeu

Les trente derniers achats transmis par le parcours (approuvés/refusés)
sont filtrés dans les décisions existantes de la passerelle. Les
identifiants privés SaleID DEMO-JOURNEY-V1, POIID DEMO-JOURNEY-CONTACT ou
DEMO-JOURNEY-NFC et TX-JNY-<identifiant> distinguent ce profil. Les brouillons
interrompus ne créent pas de ligne financière. Les autres opérations
restent accessibles via Passerelle / ISO 8583 / Historique & audit.

Cliquez **Consulter** pour lire seul l'échange NEXO/ISO original et ses
soldes avant/après. La partie ATR/RF/APDU est reconstruite par le même
profil déterministe à partir de la requête enregistrée et de DE55, et
signalée **Carte reconstruite · finance enregistrée**. Elle n'est ni
un enregistrement de l'ancien dialogue physique ni un audit RF.

**Rejouer la décision conservée** envoie exactement la même requête
canonique aux contrôles de rejeu de la passerelle. L'ancien DE39 est
restitué et aucune seconde écriture de débit/crédit/réservation n'est créée.
L'historique original demeure disponible après arrêt/redémarrage avec la
même base. Un refus rejoué reste un refus, même si les conditions ont changé.

## 3. Exercices pratiques

### A. Contact, achat 100 EUR

Sur une base neuve, choisir Contact, Carte active, 100 EUR, normal.
Préparer : ATR, quatre APDU réussies, 12 tags. Solde comptable 500 EUR.
Envoyer : DE39 00, NEXO Success, 0200 → 0210, comptable 400 EUR,
réservé 0 EUR, disponible 400 EUR. Cliquer Rejouer : toujours 400 EUR.
Dans la chronologie, Voir sur 0200 permet d'inspecter DE4 (000000010000),
DE11, DE37 et DE55. La réponse 0210 ne recopie pas DE55 comme cryptogramme
émetteur.

### B. Sans contact, achat 50 EUR

Choisir Carte sans contact, montant 50 EUR, Carte active, normal. Préparer :
REQA, ANTICOLLISION, SELECT CL1, RATS, PPSE puis APDU jusqu'au cryptogramme
fictif. Après le premier achat A (sans autres opérations), l'envoi donne
DE39 00 et solde comptable 350 EUR.

### C. Solde insuffisant

Choisir Carte active — petit solde, 100 EUR, normal. Après préparation,
les APDU peuvent être réussies, mais l'envoi donne DE39 51, NEXO Failure.
Le solde de 30 EUR reste inchangé sur base neuve. Cette différence est
essentielle : succès du protocole carte n'est pas approbation financière.

### D. Réseau et émetteur

Choisir l'émetteur indisponible : la décision 91 (Unavailable) est enregistrée,
aucun débit. Si l'atelier ISO 8583 a déconnecté le réseau, le scénario normal
produit également 91 (NETWORK_OFFLINE). Le scénario erreur système produit
96 ; refus général produit 05. Les traces expliquent le motif réel simulé.
Aucun ARPC ni authentification de la carte réelle.

### E. Arrêt avant lien bancaire

Choisir Sans contact — aucune carte : NO_CARD, état BLOCKED. Choisir ensuite
Sans contact — collision (arrêt) : COLLISION, bit 27 dans le détail, état
BLOCKED. Aucun message financier et aucun débit ; le bouton Envoyer reste
désactivé. La collision est volontairement traitée comme un arrêt dans ce
parcours pédagogique ; l'atelier ISO 14443 permet toujours d'étudier les
branches d'anticollision séparément.

### F. Lecture et rejeu après redémarrage

Après un achat, arrêter le serveur, relancer avec la même base. Ouvrir le
parcours et Consulter dans l'historique. Observer les références d'origine,
le code décision et la source reconstruite pour les échanges carte.
Rejouer la décision conservée : même montant, RRN et DE39, aucun nouvel effet.
Consulter le registre et les soldes actuels dans les ateliers existants.

## 4. Architecture et sécurité

Le service de parcours appelle les classes VirtualCard ou VirtualField
de l'application, puis leur encodeur EMV. Il ne maintient aucun compte
ni moteur de décision distinct. Le brouillon contient le PaymentRequest
canonique (montant, carte, scénario, DE55) et une référence aléatoire.
POST send accepte uniquement sessionId et journeyId, pas un montant ou
un scénario de remplacement. Le XSD privé est contrôlé à la préparation
et à l'envoi/rejeu. L'idempotence durable et la protection concurrente
sont celles de Gateway.send et du registre existant.

Les brouillons sont **volatils**, 64 au plus, expiration après une heure
d'inactivité. Un redémarrage ou une éviction peut faire perdre un brouillon.
En cas de réponse d'envoi incertaine, ne pas créer un nouvel achat : répéter
le même envoi ou vérifier l'historique et utiliser le rejeu de la décision
conservée. La réinitialisation de la session financière dans ISO 8583
invalide les anciens identifiants et supprime ses décisions liées, y compris
les achats de parcours. Sauvegarder la base précédente avant mise à jour.

SQLite reste au schéma 4, aucun nouveau fichier SQL ni table financière.
Les messages NEXO et ISO 8583 sont conservés sans changement dans les
tables existantes. L'audit technique des préparations/arrêts peut être
persisté, mais les détails RF/APDU ne sont pas ajoutés aux tables.
La lecture d'un historique réussie n'écrit pas de nouvel audit financier.
Les soldes du NEXO Retailer autonome et les flux ISO 20022 restent distincts.

## 5. API

| Méthode | Route | Fonction |
| --- | --- | --- |
| GET | /api/journey | Session, cartes, réseau, historique de parcours |
| POST | /api/journey/prepare | sessionId, mode, cardId, amount, scenario |
| POST | /api/journey/send | sessionId, journeyId |
| GET | /api/journey/operations/{revision}?sessionId=... | Consulter la décision originale ; partie carte reconstruite |
| POST | /api/journey/replay | sessionId, revision ; rejeu exact |

Modes : contact, contactless, no_card, collision.
Scénarios : normal, general_decline, issuer_unavailable, system_error.
La réponse HTTP 200 peut contenir un parcours BLOCKED ou un paiement
DECLINED ; lire le statut et DE39. Le contrat local et les contrôles de
session restent stricts ; une session changée renvoie une erreur 409.

## English quick guide

Open Payment Journey (Parcours de paiement). Choose contact/contactless,
a demo financial card and EUR purchase amount. Prepare: the actual virtual
card services execute RF/APDU steps and assemble synthetic DE55, without
financial mutation. Send explicitly to obtain the real result from the
existing simulated NEXO/ISO 8583 gateway (0200/0210). Inspect individual
steps; a no-card or collision scenario stops locally. A completed purchase
or decline is stored once. Read and replay it from history, even after a
restart with the same database. The card portion is explicitly reconstructed
from the deterministic private profile on saved reads, not recorded RF.
No production payment, card reader, cryptography, network clearing/settlement.

## دليل سريع بالعربية

افتح تبويب Parcours de paiement. اختر التلامس أو اللاتلامس، بطاقة مالية
افتراضية ومبلغاً باليورو. اضغط Préparer le parcours لتنفيذ خطوات البطاقة
وبناء DE55 دون التأثير المالي. اضغط Envoyer le paiement لإرسال طلب
شراء مباشر تجريبي 0200 إلى البوابة الموجودة والحصول على 0210 وDE39.
زر Voir يسمح بفحص تفاصيل كل خطوة. غياب البطاقة أو التصادم يوقف الرحلة
قبل الإرسال. راجع التاريخ واضغط Consulter، ثم Rejouer la décision conservée
لإعادة القرار من دون خصم إضافي. بعد إعادة تشغيل التطبيق تبقى الرسائل
المالية الأصلية محفوظة؛ أما خطوات البطاقة فيعاد بناؤها بوضوح من النموذج
التجريبي نفسه. لا توجد بطاقة حقيقية أو تشفير حقيقي أو تسوية مصرفية فعلية.
