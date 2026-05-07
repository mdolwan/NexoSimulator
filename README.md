# 🏦 Validateur & Simulateur de Paiement (Nexo & ISO 20022)

Outil de validation structurelle et de simulation de flux de paiement conforme aux standards industriels **Nexo** (Point of Sale) et **ISO 20022** (Virements interbancaires).  
Conçu pour tester l'intégrité des messages, valider les schémas XSD en temps réel et garantir la conformité PCI-DSS.

> **Développé par Mohammad OLWAN** – Expert en Monétique et Transactions Sécurisées

## 🚀 Fonctionnalités Clés

- ✅ **Validation XSD Stricte** : Contrôle rigoureux de la structure via `lxml`. Rejet immédiat (`400`) de tout message non conforme.
- 📝 **Éditeur JSON Interactif** : Interface web permettant de modifier, tester et valider les messages bruts sans outils externes.
- 🔒 **Sécurité PCI-DSS (Scope Reduction)** : Masquage automatique du `PAN` et du `CVV` dans les journaux systèmes. Aucune donnée sensible n'est stockée.
- 🔄 **Conversion JSON ↔ XML** : Adaptation transparente entre les formats API modernes et les standards bancaires historiques.
- 🧩 **Architecture Modulaire** : Séparation claire des responsabilités (Validation, Logging, Routing, Schemas).

## 🛠️ Technologies & Dépendances

| Bibliothèque | Rôle Technique | Contexte dans NexoSimulator |
|--------------|----------------|-----------------------------|
| **`fastapi`** | Framework web asynchrone pour la création d'API REST performantes et documentées automatiquement (OpenAPI/Swagger). | Gère le routage des endpoints, le parsing des payloads JSON et la sérialisation des réponses. Fournit l'interface de documentation technique pour les tests d'intégration. |
| **`uvicorn[standard]`** | Serveur ASGI haute performance basé sur `uvloop` et `httptools`. Le profil `[standard]` inclut le support du rechargement à chaud et des protocoles étendus. | Moteur d'exécution de l'application. Gère les connexions concurrentes, le cycle de vie des requêtes et le mode développement (`--reload`). |
| **`jinja2`** | Moteur de templating Python permettant de générer du HTML dynamique par injection de variables et contrôles logiques. | Rendu de l'interface web (`templates/index.html`). Injecte les métadonnées d'état et structure l'éditeur JSON interactif. |
| **`lxml`** | Bibliothèque de traitement XML/HTML ultra-rapide, wrapper des moteurs C `libxml2` et `libxslt`. Support natif de la validation XSD. | Cœur du module `xsd_validator.py`. Parse les messages convertis en XML et les valide strictement contre les schémas officiels Nexo et ISO 20022. |
| **`pydantic`** | Bibliothèque de validation de données et de gestion des types via des modèles Python (`BaseModel`). | Utilisé en interne par FastAPI pour la vérification structurelle des objets JSON entrants, la conversion de types et la génération automatique des schémas de réponse. |

💡 **Note d'Architecture & Conformité :**  
Ces dépendances ont été sélectionnées pour leur maturité industrielle, leur faible empreinte mémoire et leur compatibilité avec les exigences des systèmes de paiement. Elles fonctionnent entièrement en mode **éphémère (in-memory)** : aucune donnée sensible (`PAN`, `CVV`, `IBAN`) n'est persistée sur disque, ce qui aligne le projet avec les principes de **Scope Reduction PCI-DSS**.

## 📂 Structure du Projet

```text
NexoSimulator/
├── main.py # Point d'entrée et routes API FastAPI
├── app/
│ ├── init.py
│ └── services/
│ ├── init.py
│ ├── audit_logger.py # Journalisation sécurisée (Masquage PAN/CVV)
│ ├── converter.py # Conversion JSON vers XML pour validation
│ └── xsd_validator.py # Moteur de validation XSD (lxml)
├── schemas/
│ ├── nexo_schema.xsd # Schéma de validation Nexo
│ ├── nexo_sale_request.xsd # Schéma alternatif Nexo
│ └── iso20022_pain001.xsd # Schéma de validation ISO 20022
├── templates/
│ ├── index.html # Interface Web principale (Éditeur JSON)
│ └── index01.html # Version alternative de l'interface
├── static/
│ └── style.css # Feuilles de style CSS
├── .gitignore # Fichiers exclus du versionning Git
├── requirements.txt # Dépendances Python
└── README.md # Documentation du projet