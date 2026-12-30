# Correctif phase 9 — 3.0.0-alpha.9.1

## Inspection des étapes

Dans **Parcours de paiement**, préparez puis envoyez un achat. Dans la
chronologie, cliquez sur **Voir** : la fenêtre affiche le numéro, l'acteur,
le protocole, le résultat, le commentaire, la demande et la réponse de
l'étape. Une étape de traitement peut avoir seulement un commentaire.
Fermez avec **Fermer** ou **Échap**. Cet affichage ne réalise aucune transaction.

## Deux façons de démontrer DE39 51

1. **Solde insuffisant simulé (51)** : carte active, réseau connecté,
   montant 1 EUR. Après préparation et envoi : réponse 0210 avec DE39 51,
   NEXO Failure, motif SIMULATED_INSUFFICIENT_FUNDS,
   effet NONE. Le solde comptable, réservé et disponible restent identiques.
   Même si le disponible est suffisant, le scénario simule un refus de
   l'émetteur. Une carte expirée, bloquée, inconnue ou un réseau déconnecté
   peut produire son propre motif, prioritaire.
2. **Selon carte, solde et réseau** : DEMO-LOW (30 EUR sur base neuve),
   achat 100 EUR. Le moteur vérifie réellement le disponible fictif :
   DE39 51, motif INSUFFICIENT_FUNDS. Aucun débit.

Rejouer la décision conservée : même référence et même réponse, aucune
nouvelle décision financière. L'option simulée ne concerne pas une capture,
un remboursement, une annulation ou un message réseau.

## Mise à jour / Update / التحديث

Conserver le dossier de la phase 9 précédente. Extraire cette archive dans
un autre dossier. Pour reprendre l'historique, arrêter l'ancienne application,
copier la base sauvegardée dans le nouveau dossier `data` sous le nom
`nexosimulator.db` ou définir NEXOSIM_DB_PATH sur une **copie** de la base.
Le schéma 5 est migré au démarrage ; ne pas ouvrir la base migrée avec
l'ancienne application. Pour revenir en arrière, utiliser la sauvegarde v4.

The new modal displays real simulated step data immediately. Select
**Solde insuffisant simulé (51)** on an active virtual card with the
simulated network online. Sending a direct purchase generates code 51,
NEXO Failure, and no debit or hold. Normal mode retains actual fictional
balance checking. Preserve the original v4 database before migration.

زرّ Voir يفتح نافذة فورية تعرض تفاصيل الرسالة دون تنفيذ أي عملية مالية.
اختر Solde insuffisant simulé (51) مع بطاقة افتراضية نشطة وشبكة متصلة؛
النتيجة 51 ورفض NEXO دون خصم أو حجز. الوضع العادي يبقى مرتبطاً بالرصيد
الافتراضي المتاح. احتفظ بنسخة من قاعدة البيانات القديمة قبل الترقية.

## Vérification

- Tests unitaires et API, y compris migration v4, rollback, refus 51, rejeu.
- Campagne existante NEXO / ISO 20022 et test DOM du parcours.
- Test de rendu Chromium optionnel : `python -m tests.journey_browser_smoke`,
  avec Playwright et Chromium installés séparément. Non exécuté jusqu'à la
  validation graphique dans cet environnement (binaire Chromium absent).
- Aucun test matériel NFC ou cryptographie réelle ; environnement pédagogique.
