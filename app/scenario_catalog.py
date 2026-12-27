"""Catalogue des scénarios prédéfinis du profil privé de démonstration."""
from dataclasses import dataclass

CATALOG_VERSION = "1.0"

@dataclass(frozen=True)
class Scenario:
    id: str
    protocol: str
    category: str
    title: str
    objective: str

    def public(self):
        return {"id": self.id, "protocol": self.protocol, "category": self.category,
                "title": self.title, "objective": self.objective}

CATALOG = (
    Scenario("NEX-01", "NEXO", "NORMAL", "Paiement approuvé", "Autoriser un achat fictif de 100 EUR et contrôler le statut."),
    Scenario("NEX-02", "NEXO", "EXCEPTION", "Paiement refusé", "Un refus métier peut être transporté par HTTP 200."),
    Scenario("NEX-03", "NEXO", "EXCEPTION", "Fonds insuffisants", "Contrôler le motif de refus et l'absence de montant remboursable."),
    Scenario("NEX-04", "NEXO", "NORMAL", "Annulation d'une opération en cours", "Passer de PENDING à ABORTED via Abort."),
    Scenario("NEX-05", "NEXO", "NORMAL", "Remboursement partiel puis total", "Rembourser 25 EUR puis 75 EUR sur un achat de 100 EUR."),
    Scenario("NEX-06", "NEXO", "EXCEPTION", "Remboursement supérieur au solde", "Refuser 100 EUR si seuls 75 EUR restent remboursables."),
    Scenario("NEX-07", "NEXO", "NORMAL", "Annulation MerchantCancel", "Annuler un achat approuvé et vérifier qu'il n'est plus remboursable."),
    Scenario("NEX-08", "NEXO", "EXCEPTION", "Timeout après approbation", "HTTP 504, interrogation de statut et rejeu sans créer un second achat."),
    Scenario("NEX-09", "NEXO", "EXCEPTION", "Rejeu d'un remboursement", "Le même ServiceID ne rembourse qu'une seule fois."),
    Scenario("NEX-10", "NEXO", "EXCEPTION", "Conflit de ServiceID", "Refuser un montant différent avec le même ServiceID (HTTP 409)."),
    Scenario("NEX-11", "NEXO", "EXCEPTION", "Double identifiant de vente", "Une nouvelle requête ne doit pas créer une seconde vente avec le même TransactionID."),
    Scenario("NEX-12", "NEXO", "EXCEPTION", "Montant invalide", "Refuser un montant négatif ou une précision incompatible avec EUR."),
    Scenario("NEX-13", "NEXO", "EXCEPTION", "Référence hors périmètre", "Un autre POI ne peut pas rembourser la transaction."),
    Scenario("ISO-01", "ISO 20022", "NORMAL", "Virement réglé de bout en bout", "pain.001 → pacs.008 → règlement → camt.054 / camt.053 ; vérifier les soldes."),
    Scenario("ISO-02", "ISO 20022", "EXCEPTION", "Rejet au niveau de la banque", "Rejet initial sans écriture comptable."),
    Scenario("ISO-03", "ISO 20022", "EXCEPTION", "Rejet interbancaire", "Rejet après dispatch sans mouvement de fonds."),
    Scenario("ISO-04", "ISO 20022", "NORMAL", "Règlement partiel d'un lot", "Régler 100 EUR et rejeter 50 EUR dans un lot de deux virements."),
    Scenario("ISO-05", "ISO 20022", "EXCEPTION", "Solde débiteur insuffisant", "Rejeter un transfert de 1 200 EUR sur un compte de 1 000 EUR."),
    Scenario("ISO-06", "ISO 20022", "EXCEPTION", "Transition interdite", "Refuser un règlement avant dispatch ; ne rien comptabiliser."),
    Scenario("ISO-07", "ISO 20022", "EXCEPTION", "Rejeu de l'instruction et du règlement", "Vérifier MsgId, ActionID et absence de double écriture."),
    Scenario("ISO-08", "ISO 20022", "EXCEPTION", "Conflit de MsgId", "Refuser la modification d'un lot portant un MsgId déjà utilisé."),
    Scenario("ISO-09", "ISO 20022", "EXCEPTION", "Doublon EndToEndId", "Détecter une transaction déjà référencée dans un autre lot."),
    Scenario("ISO-10", "ISO 20022", "EXCEPTION", "Somme de contrôle incohérente", "Refuser une CtrlSum différente de la somme des transferts."),
    Scenario("ISO-11", "ISO 20022", "EXCEPTION", "Échec de validation XML et rollback", "Injecter un rejet XSD de camt.054, vérifier le rollback puis reprendre."),
    Scenario("DB-01", "SQLite", "NORMAL", "Reprise des données persistantes", "Rouvrir la base et retrouver l'achat remboursé, le cycle et les écritures."),
    Scenario("API-01", "API", "EXCEPTION", "JSON invalide et champ interdit", "Refuser le JSON ambigu et vérifier l'absence de données métier enregistrées."),
    Scenario("API-02", "API", "EXCEPTION", "XSD indisponible", "Injecter un validateur absent ; vérifier HTTP 503 et zéro paiement."),
)
BY_ID = {s.id: s for s in CATALOG}

def catalog():
    return {"catalogVersion": CATALOG_VERSION, "simulation": True,
            "officialCertification": False, "scenarios": [s.public() for s in CATALOG]}
