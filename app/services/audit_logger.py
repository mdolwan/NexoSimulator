"""Journal de démonstration : uniquement métadonnées générées par le serveur."""
import logging
import re

logger = logging.getLogger("NexoSimulator.audit")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)
logger.propagate = False

def mask_pan(card_number: str) -> str:
    # Fonction utilitaire, non utilisée dans les journaux.
    if not isinstance(card_number, str) or not re.fullmatch(r"[0-9]{12,19}", card_number):
        return "INVALID_PAN"
    return "*" * (len(card_number) - 4) + card_number[-4:]

def audit_event(protocol: str, request_id: str, outcome: str, status: int):
    logger.info("protocol=%s request_id=%s outcome=%s http_status=%d",
                protocol, request_id, outcome, status)
