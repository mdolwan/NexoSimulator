# NexoSimulator — présentation en entretien (FR)

**Mohammad OLWAN | Ingénieur en informatique, Expert en Monétique et Transactions Sécurisées**

## Pitch oral (45–60 secondes)
J'ai développé NexoSimulator, un simulateur local de flux monétiques et bancaires.
L'objectif est de reproduire, avec des données exclusivement fictives, des situations
qu'une équipe paiement doit savoir analyser : acceptation et refus, remboursement,
doublon, perte de réponse et écart de statut. Le projet associe un moteur de paiement
inspiré de NEXO Retailer, un cycle simplifié de virement ISO 20022, un moteur ISO 8583 et une passerelle, des ateliers EMV/ISO 7816/NFC et un parcours virtuel de bout en bout, une persistance SQLite
et un tableau de bord. J'ai également construit une recette automatisée comportant
33 scénarios métier et 751 points de contrôle. Ce projet illustre ma capacité à relier
les messages, les règles fonctionnelles, les états enregistrés et les tests.
Il s'agit d'une démonstration pédagogique, et non d'une solution de paiement certifiée.

## Démonstration en cinq minutes
Préparer une base de démonstration neuve avec la commande du README.

| Durée | Action | Message à transmettre |
| --- | --- | --- |
| 0:00–0:45 | Historique du parcours : Consulter 00 puis 51 | Voir la décision originale, les messages et soldes avant/après sans paiement. |
| 0:45–2:00 | Paiement de 100 €, déjà remboursé de 25 € ; demander 100 € | Refus métier : le solde de 75 € est préservé. HTTP 200 ne vaut pas succès métier. |
| 2:00–3:00 | Demander 75 € avec un ServiceID neuf, puis rejouer la même requête | Remboursement total, rejeu idempotent : pas de deuxième remboursement. |
| 3:00–4:00 | Consulter lot ISO partiel et journal | Le règlement fictif de 200 € au total produit 4 écritures équilibrées. |
| 4:00–5:00 | Lancer une campagne isolée, examiner son rapport | Cas nominaux et négatifs, contrôle reproductible sans mutation de la base de présentation. |

## Questions techniques et réponses courtes
**Pourquoi séparer HTTP et résultat métier ?**
Une requête techniquement traitée peut recevoir un refus métier. Après un timeout simulé,
une transaction peut avoir été approuvée ; interroger le statut avant toute relance.

**Comment empêcher un remboursement excessif ?**
Le moteur contrôle le solde remboursable à partir du montant initial et des remboursements
précédents, dans une transaction. Il refuse un montant supérieur au solde.

**Comment limiter les doublons ?**
Le profil enregistre un identifiant de service, un contexte et une empreinte de la demande.
Un rejeu identique restitue l'issue enregistrée ; une réutilisation conflictuelle est refusée.

**Comment relier simulation, qualité et opérations ?**
Les règles sont testées par API et en persistance ; le dashboard exploite des états et
des montants cohérents, l'audit technique aide à comprendre les décisions.

**Que manque-t-il pour une connexion réelle ?**
Des spécifications officielles autorisées, une intégration acquéreur/banque, une sécurité
et une gestion des accès adaptées, des validations réglementaires et des essais indépendants.
Le projet ne traite aucune donnée bancaire réelle.

## Ligne CV proposée
Développement d'un simulateur local NEXO Retailer / ISO 20022 / ISO 8583 / EMV / cartes virtuelles ISO 7816 et NFC (Python, FastAPI,
SQLite) : validation JSON/XML/XSD, idempotence, gestion du cycle de vie des paiements,
tableau de bord, 33 scénarios automatisés et rapports de recette.
