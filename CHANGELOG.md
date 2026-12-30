# Historique des versions

## 3.0.0 — Livraison finale phase 10
- Consulter ouvre une fenêtre de lecture seule contenant décision et messages ISO/NEXO originaux ; sélection/chargement explicites sans effet financier. Navigation visible vers le résultat et retour des erreurs de consultation.
- Retour visible des actions Charger pour rejeu des ateliers ISO 8583 et passerelle ; assets versionnés.
- Catalogue 2.0 : 6 nouveaux scénarios API isolés (33 au total), couvrant cycle ISO 8583, passerelle, DE55, parcours contact/sans contact, refus et collision. Réinitialisation des adaptateurs dans chaque cas de campagne.
- Démo V3 enrichie avec décisions 00/51 consultables, remboursement et hold ; compatible SQLite 5, aucun nouveau schéma.
- Guides FR/EN/AR, notes de release, recette, publication GitHub et job navigateur CI. Publication effective par le propriétaire après validation.

## 3.0.0-alpha.9.1 — Correctif phase 9
- Inspection immédiate des étapes du parcours dans une fenêtre modale (Fermer ou Échap).
- Scénario explicite de solde insuffisant simulé (DE39 51), refus sans débit/réservation, soumis aux contrôles carte/réseau ; distinction du refus réel lié au disponible fictif.
- Disponible dans Parcours, Passerelle, EMV et ISO 8583 pour achats directs et autorisations.
- Schéma SQLite 5 : migration atomique des journaux ISO et passerelle, sans effacer les décisions ni les corrélations.

## 3.0.0-alpha.9 — Parcours de paiement de bout en bout, phase 9
- Orchestration des services carte contact/Type A virtuels, DE55 et demande NEXO ; chronologie avec inspection des vrais échanges simulés.
- Préparation sans effet financier, arrêt local sans carte/collision, envoi explicite vers la passerelle pour achat direct 0200/0210.
- Brouillons bornés et immuables, décision unique, historique et rejeu durable via les tables existantes ; reconstruction carte signalée à la lecture.
- Schéma SQLite 4 inchangé ; 34 nouveaux tests, interface et documentation. Aucun clearing/règlement réel ni nouveau moteur financier.

## 3.0.0-alpha.8 — ISO 14443 / NFC, phase 8
- Champ virtuel Type A (une carte, collision de deux cartes, aucun UID), anticollision CL1 à préfixe binaire, BCC et CRC_A, sélection UID et activation RATS/ATS.
- SELECT PPSE fictif et réutilisation des APDU, compteur ATC indépendant par carte, sessions bornées, historique RF/APDU et refus distincts.
- Export de 12 tags vers EMV sans opération financière automatique. Schéma SQLite 4 inchangé.
- 38 nouveaux tests, interface et documentation. Aucun lecteur NFC, signal RF, transport ISO-DEP de blocs, noyau contactless ni certification.

## 3.0.0-alpha.7 — Carte virtuelle ISO 7816 / APDU, phase 7
- Décodeur ATR logique (interfaces, historique et TCK) et APDU courtes ; profil privé SELECT → GPO → READ RECORD → GENERATE AC.
- SW1/SW2, historique volatile borné, ATC illustratif, sessions isolées et révision concurrente.
- Export de 12 tags fictifs vers EMV / BER-TLV et DE55, sans transaction financière automatique.
- Schéma SQLite 4 inchangé ; 34 nouveaux tests, interface et documentation. Aucun lecteur physique, cryptogramme réel, certification ou ISO 14443.

## 3.0.0-alpha.6 — Atelier EMV / BER-TLV, phase 6
- Encodeur/décodeur BER-TLV fermé (12 tags fictifs, templates 70/77), tableau des offsets, longueurs en octets et valeurs ; détection des longueurs non canoniques, erreurs et doublons.
- Profil ISO 8583 révision 4 : DE55 optionnel pour 0100/0200 directs, hex ASCII LLLVAR, vérification 9F02/DE4 et 5F2A/DE49, aucun écho de cryptogramme dans la réponse.
- Génération et transfert du contexte synthétique DE55 dans la passerelle NEXO Payment, intégration au même registre carte et rejeu.
- Schéma de compatibilité SQLite 4 sans table supplémentaire ; migration des bases précédentes et conservation des résultats.
- Aucun noyau EMV, lecteur réel ni validation cryptographique ; valeurs 9F26 et 9F37 factices fixes.
- 35 nouveaux tests, documentation et recette d'intégration.

## 3.0.0-alpha.5 — Passerelle NEXO / ISO 8583, phase 5
- Nouveau module indépendant du Retailer autonome : Payment → 0200/0210, Refund → 0200/0210 avec DE90, MerchantCancel → 0400/0410.
- Corrélation ServiceID/POITransactionID ↔ STAN/RRN, réponse NEXO fondée sur DE39 et refus métier.
- Un seul registre financier ISO 8583 ; conversion, décision, corrélation et audit sous la même transaction SQLite. Rejeu persistant et conflits de références contrôlés.
- Schéma 3, migration atomique des schémas 1 et 2, reset carte incluant la passerelle sans altérer Retailer autonome et ISO 20022.
- Console avec quatre messages, parcours simulé, état actuel, historique/rejeu ; API et documentation.
- 26 nouveaux tests et recette d'intégration.

## 3.0.0-alpha.4 — ISO 8583, phase 4
- Persistance SQLite des cartes fictives, réservations, transactions, décisions, réseau et références ; rejeu exact après arrêt/redémarrage.
- Migration atomique du schéma 1 vers le schéma 2, préservation des données et contrôles au démarrage ; aucune réinitialisation automatique.
- Transaction unique pour les soldes, le registre, le résultat de rejeu et l'audit ; annulation complète en cas d'échec.
- Historique : chargement de la demande/réponse conservée et rejeu explicite ; lecture de stockage enrichie.
- Réinitialisation ISO 8583 explicite et destructive, limitée au laboratoire carte ; ancien identifiant de session invalidé.
- Nouveau guide, 26 tests dédiés, test DOM du rejeu et régression NEXO/ISO 20022.

## 3.0.0-alpha.3 — ISO 8583, phase 3
- Cycle de vie lié par DE90 : 0100 puis capture 0200 finale totale ou partielle (libère le reste du hold), achat direct 0200 conservé.
- Remboursements 0200/code traitement 200000, partiels et totaux, sans dépasser le montant encore remboursable.
- Annulation intégrale 0400/0410 ou 0420/0430 d'une réservation active ou d'un débit non remboursé.
- Expiration manuelle de la réservation, hors message ISO, idempotente.
- Registre des transactions, RRN parent/capture, états, historique récent, vérification des soldes recomposés.
- Revision 3 du profil : DE90 optionnel pour 0200/0210 ; règles d'usage et concurrence protégées sous verrou.
- La persistance transactionnelle n'est pas encore implémentée ; SQLite, NEXO et ISO 20022 inchangés.

## 3.0.0-alpha.2 — ISO 8583, phase 2
- Simulateur acquéreur/émetteur : 0100/0110, 0200/0210 et 0800/0810, décision DE39 et traçage.
- Cinq cartes fictives (dont une inconnue), compteurs entiers de centimes, réservation et débit indépendant.
- Réseau fictif connecté/déconnecté ; scénarios de refus et indisponibilité.
- Rejeu identique sans effet supplémentaire, conflit sur référence modifiée et limite de session ; verrou atomique en mémoire.
- Préparation de messages ASCII, UI interactive, quatre routes API, guide et tests.
- Réinitialisation explicite de la session ISO 8583 uniquement ; aucune persistance transactionnelle ni modification du schéma v2.
- Le cycle de vie complet (capture, annulation, remboursement, expiration) et la persistance durable ne sont pas encore implémentés.

## 3.0.0-alpha.1 — ISO 8583, phase 1
- Atelier interactif (8e onglet) : exemples de 10 MTI, 15 DE, encodage/décodage ASCII.
- Bitmaps primaire et secondaire, longueurs fixes/LLVAR/LLLVAR, lecture de chaque bit.
- Contrôles de structure et d’usage d’un profil pédagogique privé ; erreurs structurées.
- Trois routes API, exemples OpenAPI, audit sans corps de message, tests et guide.
- Aucun changement de schéma SQLite ; pas encore de moteur d’autorisation ou de cycle financier ISO 8583.

## 2.0.0 — Phase 9 (version préparée pour publication)
- Intégration du correctif Windows (fermeture explicite de SQLite dans les tests).
- Version applicative centralisée et vérifiée dans la console, OpenAPI et les campagnes.
- Bilan de recette de la version 2.0.0 ; documentation de livraison et d'entretien.
- Aucun changement des opérations métier ni de la version du schéma SQLite.
- Publication à valider par le propriétaire après recette locale et CI distante.

## 2.0.0-rc.1 — Phase 8
- Garde HTTP locale, refus de requêtes navigateur d'origine différente, en-têtes de sécurité.
- Gestionnaires JS externes à la place des deux gestionnaires inline.
- Générateur de démo par appels ASGI et sauvegarde SQLite dans un fichier neuf.
- README remanié, dossier d'architecture, recette, portfolio, guide de publication,
  périmètre de sécurité ; documentation antérieure conservée.
- Workflow de vérification proposé pour Linux et Windows, tests de régression supplémentaires.
- Schéma SQLite inchangé ; les bases de phase 7 restent compatibles.
- Pas de changement volontaire des règles métier ni de connexion à des réseaux réels.

## 2.0.0-beta.6 — Phase 7
Console française et tableau de bord en lecture cohérente ; navigation et contrôles JS.

## 2.0.0-beta.5 — Phase 6
Catalogue de scénarios, campagnes isolées et rapport JSON.

## 2.0.0-beta.4 — Phase 5
Persistance SQLite, reprise, contraintes, sauvegarde et audit.

## 2.0.0-beta.3 — Phase 4
Cycle de virements ISO 20022 simplifié, règlement fictif, relevés et notifications.

## 2.0.0-beta.2 — Phase 3
Moteur Retailer : paiement, statut, annulation, remboursement et idempotence.

## Phase 2
Correction du validateur historique et des contrôles de montants, JSON, XML et XSD.
