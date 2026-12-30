# Guide utilisateur — NexoSimulator 3.0.0 (français)

## 1. Comprendre la monétique

La monétique désigne notamment le traitement des paiements par carte. Chez un commerçant, le POS (caisse) saisit le prix, le terminal échange avec la carte, l'acquéreur traite la demande du commerçant et l'émetteur décide pour la carte du client. Une autorisation peut réserver le montant sans débiter ; un achat direct peut débiter immédiatement dans notre modèle. Un remboursement crédite une vente existante, une annulation inverse une opération admissible. Le règlement interbancaire est une autre étape : ne pas confondre une réponse d'autorisation avec le transfert définitif entre banques.

NexoSimulator reproduit ces rôles **sur votre ordinateur** avec des profils de démonstration privés. Les cartes, les soldes et les messages sont fictifs. L'autonome Retailer, le registre carte partagé ISO 8583/passerelle/parcours, et les comptes de virement ISO 20022 sont trois univers distincts. Aucune connexion bancaire, carte physique, cryptographie EMV réelle, conformité ou certification n'est fournie. Ne saisissez jamais une donnée réelle de carte ou de compte.

## 2. Démarrage (Windows)

Extraire dans un nouveau dossier, ouvrir PowerShell/CMD dans le dossier contenant main.py. Python 3.12 est requis.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001 --no-access-log
```

Ouvrir http://127.0.0.1:8001/. La console est en français. Ctrl+C dans le terminal arrête le serveur. Les tests ne sont pas requis à chaque démarrage, mais sont recommandés avant une livraison. HTTP 200 désigne le traitement technique réussi, pas forcément l'approbation du paiement.

## 3. Les treize onglets

### Tableau de bord
Vue de supervision : activité quotidienne, états des paiements et des virements, montants Retailer par devise, comptes de règlement fictifs, opérations récentes. **Actualiser** recharge les indicateurs ; les raccourcis ouvrent les ateliers ou relevés. Les montants des différentes devises ne doivent pas être additionnés comme s'ils étaient tous en EUR.

### Historique & audit
Soldes de comptes ISO 20022 et cartes ISO 8583, 20 dernières opérations des registres, 20 événements d'audit techniques. L'audit indique notamment le protocole, l'identifiant de requête, le résultat et l'état HTTP ; ce n'est pas le message bancaire complet. Actualiser pour récupérer l'état courant. La chronologie du parcours se trouve dans son onglet dédié.

### Parcours de paiement
Atelier le plus complet, le meilleur point de départ.
1. **Configurer l'achat** : contact (ISO 7816), sans contact (ISO 14443 Type A), absence de carte ou collision ; carte financière fictive, montant EUR et scénario. Observer comptable, réservé, disponible et nombre de décisions.
2. **Préparer le parcours** exécute la séquence carte virtuelle, construit les tags EMV et la demande NEXO. Aucun débit avant **Envoyer le paiement**.
3. **Résultat financier** : DE39, résultat NEXO, MTI 0200/0210, effet original ; ServiceID, STAN, RRN et POITransactionID corrèlent les messages. Les soldes avant/après sont ceux de la décision, distincts des soldes actuels.
4. **Chronologie des échanges** : un clic sur **Voir** ouvre étape, acteur, résultat et détail ; demande/réponse HEX, ASCII ou JSON selon le cas. Fermer ou Échap.
5. **Historique des achats** : **Consulter** ouvre immédiatement la décision originale (acceptée/refusée), montant, motif, soldes, identifiants, et panneaux dépliants ISO/NEXO. Aucun achat nouveau ; les échanges carte sont reconstruits et signalés. Fermer préserve le brouillon. **Afficher le parcours et le rejeu** charge explicitement la chronologie. Cliquer **Rejouer la décision conservée** pour vérifier l'idempotence.
6. Sans carte ou collision, arrêt local : pas de demande financière, pas de décision dans l'historique.

### NEXO Retailer
Cycle caisse/terminal autonome : paiement, interrogation de statut, annulation d'une opération en attente (Abort), remboursement ou MerchantCancel. Choisir l'opération, le scénario, le montant et la référence originale si nécessaire. **Générer le JSON (nouveau ServiceID)** puis **Envoyer la requête**. Lire Result, ErrorCondition, PaymentStatus et RemainingRefundableAmount. Réenvoyer le même JSON/scénario pour vérifier le rejeu ; ne pas régénérer le ServiceID pour un rejeu. Le registre est différent de l'atelier ISO 8583.

### Atelier ISO 8583
Deux parties :
- **Simulateur acquéreur/émetteur** : cartes et soldes, MTI/opération, montant et scénario ou origine. Préparer une demande puis envoyer. 0100/0110 réserve ; 0200/0210 direct débite ; 0200 lié capture ou rembourse via DE90 ; 0400/0410 ou 0420/0430 annule ; 0800/0810 illustre la gestion réseau. Expiration locale confirmée d'une réservation. Lire réponse, trace et impact.
- **Codec** : choisir MTI, charger exemple, modifier champs, encoder et décoder ASCII ; observer bitmap primaire/secondaire, champs présents, DE39. Le codec seul ne débite rien. Le profil n'est pas un format réseau officiel.
- **Dernières décisions** : Charger pour rejeu affiche la demande/réponse conservée et remonte au statut. Envoyer au simulateur déclenche seulement le rejeu exact si la demande n'est pas modifiée.
- *Réinitialiser la session ISO 8583* efface transactions, décisions, correspondances passerelle et parcours de cette session ; ne l'utiliser que si ces données peuvent être perdues. Retailer autonome et ISO 20022 restent.

### Passerelle NEXO / ISO 8583
Choisir achat, remboursement ou annulation. **Nouvelle demande NEXO**, puis **Envoyer via la passerelle**. La conversion crée la demande ISO et revient au résultat NEXO. Voir trois messages et les corrélations, paiements et reste remboursable. Code 51, 05, 91 ou 96 donne un refus NEXO. Un achat de 100 puis remboursement de 25 laisse 75 remboursables ; une demande de 100 ensuite est refusée dans son intégralité. Le moteur carte est partagé, il n'y a pas de deuxième débit. Charger pour rejeu puis envoyer la même demande pour vérifier le résultat durable.

### Atelier EMV / BER-TLV
TLV = Tag (identifiant), Length (taille), Value (valeur). Construire 12 tags fictifs, générer/encoder, décoder et vérifier le tableau (offset, longueur, valeur). 9F02 = montant mineur, 5F2A = devise (978 EUR), 9F26 = cryptogramme synthétique fixe, 9F37 = nombre synthétique. Le champ DE55 contient le TLV hexadécimal. Préparer ISO 8583 avec DE55 puis envoyer explicitement, ou importer dans la passerelle. Si le montant/devises sont incohérents, rejet avant décision. Pas de calcul cryptographique ou de noyau EMV réel.

### Atelier ISO 7816 / APDU
Créer une nouvelle carte virtuelle. Décoder l'ATR (réponse au reset : TS, T0, interfaces, historique, TCK si présent). Préparer puis envoyer une APDU par étape : SELECT Application → GET PROCESSING OPTIONS → READ RECORD → GENERATE AC. Observer commande, réponse, SW1/SW2 (9000 = succès de commande, pas approbation financière), historique et ATC. Exporter ensuite les données vers l'atelier EMV. La carte et l'historique APDU sont volatils ; aucun paiement automatique.

### Atelier ISO 14443 / NFC
Créer un champ virtuel vide, à une carte ou à collision de deux cartes. REQA/ATQA détecte ; ANTICOLLISION CL1 et SELECT identifient un UID ; RATS/ATS active le dialogue logique. Résoudre la collision dans cet atelier avec les commandes de préfixe, puis sélectionner. SELECT PPSE, SELECT AID, GPO, READ RECORD, GENERATE AC ; préparer et envoyer chaque commande. Observer historique RF/APDU, BCC et CRC_A (intégrité, pas authentification). Export EMV sans effet financier. Pas de radio ni lecteur physique ; la liaison et la carte sont simulées, non un noyau sans-contact certifié.

### Cycle ISO 20022
Virements bancaires fictifs, séparés des cartes. Configurer une instruction ou lot : **1 · Soumettre pain.001**, statut pain.002 ; **2 · Émettre pacs.008**, puis **3 · Simuler règlement**, rejet ou règlement partiel et pacs.002. Lire suivi, montants réglés/rejetés, messages XML, notifications camt.054 et relevés camt.053 par compte. Solde neuf A=1 000 EUR, B=500 EUR ; un transfert réglé de 100 donne A=900 et B=600. Seul le règlement fictif génère les écritures. Profil privé, pas le réseau SWIFT ni validation CBPR+ complète.

### Validation NEXO
Modifier la requête JSON SaleRequest de démonstration, **Envoyer et valider**. La réponse indique XML, résultat XSD et contrôles métier. Un XML structurellement valide peut être rejeté par une règle métier. Cet onglet ne lance aucun paiement.

### Validation ISO
Similaire pour pain.001 : JSON → XML, validation XSD privée et contrôles de cohérence, par exemple nombre de virements et CtrlSum. Aucun virement exécuté ; utiliser Cycle ISO 20022 pour un cycle simulé.

### Campagnes de test
Catalogue 2.0 : 33 scénarios (normaux et exceptions). Filtrer par protocole/catégorie, sélectionner, **Exécuter la sélection** ou **Exécuter tout le catalogue**. Lire PASS/FAIL/ERROR, attendu/obtenu, code et durée ; exporter JSON/CSV. Chaque cas est exécuté par API sur une SQLite temporaire séparée. Un refus métier attendu peut être PASS. Aucune certification officielle.

## 4. Exercices reproductibles

Base neuve, réseau connecté et carte DEMO-ACTIVE à 500 EUR.
- Achat contact 100 EUR normal : 00, Success, DEBIT, comptable 400. Consulter et rejouer : toujours 400, une décision.
- Sans contact, scénario **Solde insuffisant simulé (51)**, 100 EUR : 51, Failure, NONE, comptable toujours 400. La décision est visible même si le solde suffirait (refus forcé).
- Refaire en normal avec DEMO-LOW (30 EUR initiaux) et 100 EUR : 51 par insuffisance du disponible. Le réseau hors ligne, l'état carte et autres contrôles peuvent prévaloir.
- Sans carte/collision : BLOCKED, aucun ajout financier.
- ISO 8583 : 0100 de 60 réserve 60 sans débit ; capture partielle 40 débite 40 et libère la totalité du hold ; remboursement lié jusqu'au montant effectivement débité. Ne pas traiter 0200 direct comme une capture.
- ISO 20022 : régler 100 EUR ; vérifier les deux comptes et le relevé.

En cas de réponse incertaine, consulter les décisions et les références avant tout nouvel achat. Rejeu ≠ nouvel achat.

## 5. Données, tests et dépannage

Utiliser la base neuve par défaut (data/nexosimulator.db), ou une copie de sauvegarde de la base précédente. Schéma 5 depuis le correctif 9.1 ; migration des bases 1–4 au démarrage. Copier seulement une sauvegarde cohérente, serveur arrêté. Ne jamais ouvrir une base migrée avec une version antérieure ni publier data/ ou .venv/.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m app.scenarios --output campaign-report.json
.\.venv\Scripts\python.exe -m app.demo_seed --output data\portfolio_demo.db
```

Les exports et la démo refusent d'écraser les fichiers existants. Pour ouvrir la démo dédiée : arrêter le serveur, définir `$env:NEXOSIM_DB_PATH = "data\portfolio_demo.db"`, relancer. Elle contient les décisions 00 et 51, remboursement et hold ; DEMO-ACTIVE 425/50/375 EUR (comptable/réservé/disponible). Pour revenir à la base habituelle : arrêter, `Remove-Item Env:NEXOSIM_DB_PATH`, relancer.

Si ancienne interface visible : vérifier version 3.0.0 dans la console, arrêter l'ancien serveur, puis Ctrl+F5. Si le port est occupé, arrêter le processus de démonstration précédent. Les tests de navigateur sont optionnels (requirements-browser.txt et Chromium) ; voir README. Publier sur GitHub seulement après recette et CI, voir GITHUB_PUBLICATION.md.
