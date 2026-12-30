# ISO 8583 — Persistance SQLite (3.0.0-alpha.4)

> Document historique de la phase 4. La phase 5 utilise le schéma 3 et ajoute une passerelle ; le reset carte efface également ses correspondances. Voir [phase 5](NEXO_ISO8583_PHASE5.md).

## Objectif
Continuer un cycle d'autorisation, capture, remboursement ou annulation même après
l'arrêt de l'application. Les décisions déjà enregistrées sont rejouables sans
réappliquer leurs effets. Le profil de phase 3 reste inchangé : uniquement des
cartes, messages, montants et relations synthétiques.

## Exercice 1 — Vérifier le redémarrage
1. Ouvrir Atelier ISO 8583. Sur une session neuve, la carte DEMO-ACTIVE possède
   500 EUR comptables, 0 réservés, 500 disponibles.
2. Préparer puis envoyer une autorisation 0100 de 100 EUR. DE39=00 ; solde
   comptable 500 EUR, réservation 100 EUR, disponible 400 EUR. Noter le RRN.
3. Arrêter le serveur (Ctrl+C), le relancer depuis le même dossier avec le
   même fichier de base (y compris la variable NEXOSIM_DB_PATH, si définie).
4. Actualiser Atelier ISO 8583. La session, le RRN, les trois soldes, le réseau
   et l'historique doivent être identiques.
5. Cliquer sur **Charger pour rejeu** dans la ligne de l'autorisation :
   on retrouve la demande ASCII et la réponse originale, en lecture seule.
   Cliquer sur **Envoyer au simulateur**. Le résultat porte l'indication de
   rejeu : DE39=00, sans nouveau hold, sans nouvelle ligne de décision.
6. Sélectionner la capture 0200 de l'autorisation, montant 80 EUR. Solde
   comptable 420, réservé 0, disponible 420. Un remboursement de 25 EUR donne
   ensuite 445 EUR comptables et 55 EUR encore remboursables.
7. Ouvrir Stockage et historique : schéma 2, compteurs, cartes fictives et
   transactions récentes. Le tableau de bord historique reste consacré
   aux indicateurs NEXO/ISO 20022.

## Exercice 2 — Sauvegarde et migration
- Pour une installation neuve : décompresser dans un nouveau dossier et
  suivre le README. La base par défaut est data/nexosimulator.db.
- Pour conserver une base v1 (version 2 ou alpha.1–3), fermer le serveur
  précédent. Depuis **son ancien dossier**, créer une sauvegarde cohérente
  avec un nom disponible :

  ```bat
  .\.venv\Scripts\python.exe -m app.db_backup --output data\backup_before_v3_phase4.db
  ```

  Créer le dossier data dans le nouveau projet si nécessaire et copier cette
  sauvegarde sous le nom data/nexosimulator.db avant la première exécution de
  la nouvelle version. Ne jamais écraser une base existante. Si l'ancienne
  base utilisait NEXOSIM_DB_PATH, vérifier cette variable avant la sauvegarde et
  configurer la nouvelle version sur la copie souhaitée. Ne pas copier un fichier
  SQLite actif seul : des écritures peuvent encore se trouver dans son WAL.
- Au premier démarrage, le schéma 1 est reconnu par son identité et ses tables.
  Les quatre nouvelles tables sont créées, les cinq cartes initialisées, les
  données historiques vérifiées, puis la transaction est validée. En cas
  d'erreur, la migration est annulée. Les lignes NEXO/ISO 20022 et l'audit
  antérieur ne sont pas réécrits. Une base étrangère, incomplète ou de version
  inconnue est refusée.
- Les phases 2 et 3 stockaient les opérations ISO 8583 uniquement en mémoire ;
  leurs transactions ne sont pas présentes dans la base à migrer.
- Une fois migrée, utiliser la version alpha.4 avec le schéma 2. Pour revenir
  à une ancienne version, utiliser une **copie de la sauvegarde v1**, jamais
  la base v2 déjà modifiée.
- La commande app.db_backup dans alpha.4 sauvegarde aussi le laboratoire carte,
  avec ses résultats de rejeu. Ne pas ouvrir un fichier de sauvegarde
  sur lequel on souhaite conserver un instantané immuable : en faire une copie.

## Modèle de données
| Table | Rôle |
| --- | --- |
| iso8583_session | Identifiant stable de session, révision, compteurs, état du réseau |
| iso8583_cards | Cinq cartes fictives et soldes comptables/réservés en centimes |
| iso8583_transactions | RRN, état, montant, DE90, relation autorisation/capture, remboursement |
| iso8583_operations | Journal ordonné, demande/réponse ASCII, décision JSON, clé unique de rejeu et empreinte d'intégrité |

Les anciennes tables ne changent pas. L'écriture du registre, des soldes,
des décisions et de l'audit est atomique. Le moteur vérifie les montants et
références, reconstitue les soldes ; à l'ouverture, le journal est également
rejoué en mémoire pour contrôler sa cohérence avec le registre. Il n'existe
aucun repli vers une session volatile si la base est indisponible.

## API et consultation
- GET /api/iso8583/simulator : session, persistence=SQLITE, cartes et historique récent.
- POST /api/iso8583/simulator/prepare : demande et identifiant de session.
- POST /api/iso8583/simulator/send : même session, wire et scénario pour le rejeu.
- GET /api/iso8583/simulator/operations/{revision}?sessionId=... :
  décision originale, horodatage et demande/réponse ; lecture seule.
  Une expiration locale n'a pas de demande/réponse ISO à rejouer.
- POST /api/iso8583/simulator/expire : événement manuel de libération.
- POST /api/iso8583/simulator/reset : confirmation explicite ; nouveaux
  identifiant et soldes initiaux, suppression du journal et du registre carte.
  Les autres modules et l'audit technique sont conservés.

Le résultat d'un rejeu est le résultat initial (même en cas de refus), tandis
que la session jointe reflète l'état actuel. Un identifiant de session précédent
est rejeté après reset. Une même référence et un contenu différent sont
refusés. Le compteur de préparations évite le recyclage de références à chaque
redémarrage.

## Limites
Une session partagée par base, 1000 décisions ISO distinctes (avec événements
d'expiration supplémentaires). La vue de l'historique est récente, non une
interface exhaustive de recherche/export. Le reset est destructif pour le
laboratoire ISO 8583 de la base courante. L'expiration reste manuelle ; pas de
planification automatique, d'intégration avec un réseau réel ni de certification.
Le fichier SQLite n'est pas chiffré, l'empreinte du résultat n'est pas une signature.
Ne jamais utiliser de données bancaires réelles ni exposer le service sur Internet.
