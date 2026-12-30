# Sécurité — périmètre et limites

NexoSimulator est un outil de démonstration **local et hors production**.

## Mesures présentes
- Profils fermés et XSD privés ; validation JSON, détection des clés dupliquées et
  limite de corps de 256 Kio ; traitement XML sans DTD ni résolution externe.
- Identifiants de démonstration, calculs des montants en unités mineures,
  contraintes de stockage, atomicité des opérations métier.
- ISO 8583 : profil ASCII fermé, liste fermée de cinq PAN fictifs non valides au contrôle Luhn, identifiants de démonstration, aucun PIN, piste, MAC ni donnée EMV réelle ; stockage local des seuls messages synthétiques ISO 8583 dans les tables dédiées. Ne jamais coller de données bancaires réelles.
- Depuis la phase 4, le simulateur ISO 8583 conserve la session, les soldes, les réservations,
  les transactions, les décisions et les messages synthétiques dans SQLite. Une seule session
  globale par base, bornée à 1000 décisions distinctes ; `BEGIN IMMEDIATE` protège les écritures.
  Le rejeu exact conserve l'effet initial, y compris après redémarrage. La réinitialisation explicite
  efface les données métier de cette session et invalide son identifiant ; les correspondances de la passerelle sont supprimées par cascade ; l'audit technique reste.
- Contrôles de cohérence et reconstruction du journal à l'ouverture, SHA-256 des résultats pour
  détecter une altération accidentelle (ni signature, ni protection contre une modification malveillante
  de la base). Sauvegarder l'ancienne base avant la migration. Aucune récupération des données volatiles
  des versions alpha.2 et alpha.3.
- Parcours de paiement : préparation carte synthétique isolée, demande NEXO privée validée et brouillon immutable borné ; envoi explicite par identifiant de brouillon, aucun nouvel effet avant envoi. Un seul registre et une seule transaction atomique via la passerelle existante ; rejeu exact de la décision d'origine, historique filtré, reconstruction carte explicitement signalée. Ne pas préparer un deuxième achat en cas de réponse incertaine : vérifier les décisions conservées.
- ISO 14443 / NFC : champ logique synthétique Type A sans NFC physique, UID fictifs CL1, vérification BCC/CRC_A (intégrité de trame seulement, pas d’authentification), sessions bornées et état de liaison avant APDU ; aucune clé, donnée bancaire réelle ou opération financière automatique. Historique RF/APDU volatile, métadonnées techniques dans l’audit.
- ISO 7816 / APDU : profil fermé de carte virtuelle, ATR logique et APDU courtes, aucune commande PIN, lecteur physique ou clé ; sessions volatiles bornées, révisions et historique limité ; les commandes refusées ne sont pas conservées en clair. Aucun effet sur le registre financier ; seulement audit technique.
- EMV / BER-TLV : liste fermée de 12 tags fictifs et valeurs contrôlées, maximum 256 octets, pas de PAN/piste/PIN/IAD ni cryptogramme réel ; les constantes 9F26/9F37 ne constituent pas de sécurité. DE55 optionnel en hex ASCII, contrôlé avec montant et devise. Journaux techniques sans corps de message ; les données fictives acceptées sont conservées dans le journal ISO et le contexte passerelle. Aucun cryptogramme émetteur calculé, aucun lecteur de cartes ni noyau EMV.
- Les opérations liées contrôlent leur référence d’origine DE90, leur état et leur montant ; les balances candidates sont recomposées à partir du registre dans la transaction avant validation. L’expiration est un événement local confirmé, non une horloge ou un message réseau.
- Passerelle NEXO / ISO 8583 : requête NEXO privée, carte choisie dans une liste fictive, EUR seulement ; identifiants corrélés à une seule décision ISO. Pas de second registre financier, aucune connexion bancaire. Le Retailer autonome est distinct. Résultats de rejeu et correspondances synthétiques conservés localement, empreintes non signées.
- Journaux synthétiques : protocole, UUID serveur, décision/code et statut HTTP.
- Garde HTTP : hôtes de bouclage uniquement ; pour les routes API et méthodes
  non sûres, refus des origines navigateur différentes et des métadonnées
  Sec-Fetch-Site inter-origines lorsqu'elles sont présentes. Refus avant traitement métier.
- En-têtes nosniff, DENY, no-referrer, non-cache API ; politique CSP sur la
  console (scripts locaux, styles inline tolérés). Swagger a son propre périmètre.
- Génération de bases fictives et campagnes isolées ; pas d'écrasement de sauvegarde
  existante ; fichiers locaux ignorés par Git.

## Limites importantes
Ces mesures ne constituent ni une authentification, ni une autorisation, ni un
pare-feu. Un client local qui sait appeler l'API peut générer des opérations.
Le filtre d'hôte ne vérifie pas l'identité ni la provenance réseau du client.
Le serveur doit être lancé avec `--host 127.0.0.1`, jamais avec 0.0.0.0 ou derrière
un proxy public. Pas de secrets, données bancaires réelles, PAN/CVV réels ni IBAN
réels. Pas de chiffrement applicatif des bases locales, de HSM, de gestion de clés,
d'authentification multi-utilisateur, de TLS intégré, de certification PCI DSS,
NEXO, ISO 20022 ou ISO 8583. Ne pas considérer les tests comme un audit de sécurité complet.
Les en-têtes HTTP n'empêchent pas tout accès depuis des programmes locaux.

## Signalement
Signaler les problèmes au propriétaire du dépôt en privé, en décrivant la version,
le cas reproductible exclusivement fictif et les conséquences, sans information bancaire réelle.
