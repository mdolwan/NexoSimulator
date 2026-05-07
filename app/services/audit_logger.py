# app/services/audit_logger.py
import logging
from datetime import datetime

# Configuration du journaliseur (Logger) de base
logger = logging.getLogger("NexoSecureLog")
if not logger.handlers:
    # Format du journal : Date - Niveau - Message
    handler = logging.StreamHandler()
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

def mask_pan(card_number: str) -> str:
    """
    Fonction pour masquer le PAN (Primary Account Number) conformément au PCI-DSS.
    Conserve les 6 premiers et 4 derniers chiffres, remplace le reste par des étoiles.
    """
    if not card_number or len(card_number) < 10:
        return "INVALID_PAN"
    # Exemple: 4111111111111111 -> 411111******1111
    return f"{card_number[:6]}{'*' * (len(card_number) - 10)}{card_number[-4:]}"

def log_nexo_transaction(request_body: dict):
    """
    Enregistre les détails de la transaction de manière sécurisée.
    """
    try:
        # Extraction des données de manière sécurisée (evite les erreurs si clé manquante)
        sale_req = request_body.get("saleRequest", {})
        txn_id = sale_req.get("saleTransactionID", "UNKNOWN")
        
        # Récupération et masquage du PAN
        raw_pan = sale_req.get("paymentTransaction", {}).get("paymentData", {}).get("cardNumber")
        safe_pan = mask_pan(raw_pan) if raw_pan else "N/A"
        
        # Récupération du montant
        amount = sale_req.get("paymentTransaction", {}).get("amountsReq", {}).get("requestedAmount", "0.00")
        currency = sale_req.get("paymentTransaction", {}).get("amountsReq", {}).get("currency", "EUR")
        
        # Écriture dans le journal (Console/Terminal)
        logger.info(f"✅ Transaction Reçue | ID: {txn_id} | PAN: {safe_pan} | Montant: {amount} {currency}")
        
    except Exception as e:
        logger.error(f"Erreur lors du logging sécurisé: {str(e)}")