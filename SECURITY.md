# Sécurité — périmètre et limites

NexoSimulator est un outil de démonstration **local et hors production**.

## Mesures présentes
- Profils fermés et XSD privés ; validation JSON, détection des clés dupliquées et
  limite de corps de 256 Kio ; traitement XML sans DTD ni résolution externe.
- Identifiants de démonstration, calculs des montants en unités mineures,
  contraintes de stockage, atomicité des opérations métier.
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
NEXO ou ISO 20022. Ne pas considérer les tests comme un audit de sécurité complet.
Les en-têtes HTTP n'empêchent pas tout accès depuis des programmes locaux.

## Signalement
Signaler les problèmes au propriétaire du dépôt en privé, en décrivant la version,
le cas reproductible exclusivement fictif et les conséquences, sans information bancaire réelle.
