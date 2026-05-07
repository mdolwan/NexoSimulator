# main.py
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
import uvicorn
import datetime
import json

# Importation des services
from app.services.xsd_validator import XSDValidator
from app.services.converter import json_to_xml
from app.services.audit_logger import log_nexo_transaction

# Initialisation de l'application FastAPI
app = FastAPI(title="Simulateur Nexo & ISO20022", version="1.0.0")

# Configuration des templates et fichiers statiques
templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

# Initialisation des validateurs XSD
try:
    nexo_validator = XSDValidator("nexo_schema.xsd")
except FileNotFoundError as e:
    print(f"⚠️ Avertissement Nexo: {e}")
    nexo_validator = None

try:
    iso_validator = XSDValidator("iso20022_pain001.xsd")
except FileNotFoundError as e:
    print(f"⚠️ Avertissement ISO 20022: {e}")
    iso_validator = None

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    """Page d'accueil du simulateur"""
    context = {
        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "✅ Le système est prêt pour la simulation"
    }
    return templates.TemplateResponse(request, "index.html", context=context)

@app.post("/api/nexo/sale")
async def nexo_sale(request: Request):
    """
    Reçoit une requête Nexo, la convertit en XML, la valide via XSD,
    et retourne une réponse simulée si conforme.
    """
    try:
        # Lecture du corps JSON
        body = await request.json()
        
        # Conversion JSON vers XML (Racine par défaut : SaleRequest)
        xml_payload = json_to_xml(body, root_tag="SaleRequest")
        
        # Validation stricte contre le schéma XSD Nexo
        if nexo_validator:
            is_valid, error_msg = nexo_validator.validate_xml(xml_payload)
            if not is_valid:
                raise HTTPException(status_code=400, detail=f"Validation XSD échouée : {error_msg}")
        
        # Journalisation sécurisée (Masquage du PAN)
        log_nexo_transaction(body)
        
        # Extraction de l'ID
        txn_id = body.get("saleRequest", {}).get("saleTransactionID", "UNKNOWN")
        
        # Génération de la réponse simulée
        return {
            "messageHeader": {
                "messageType": "SaleResponse",
                "serviceId": "NexoSimulator"
            },
            "saleResponse": {
                "saleTransactionID": txn_id,
                "response": { "Result": "Success" }
            }
        }
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Format JSON invalide")
    except Exception as e:
        print(f"🔴 ERREUR NEXO: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Erreur interne: {str(e)}")

@app.post("/api/iso20022/pain001")
async def iso20022_pain001(request: Request):
    """
    Reçoit une demande de virement ISO 20022 (pain.001), valide le schéma et répond.
    """
    try:
        body = await request.json()
        
        # Conversion JSON vers XML avec l'élément racine 'Document' pour ISO 20022
        xml_payload = json_to_xml(body, root_tag="Document")
        
        # Validation stricte contre le schéma XSD ISO 20022
        if iso_validator:
            is_valid, error_msg = iso_validator.validate_xml(xml_payload)
            if not is_valid:
                raise HTTPException(status_code=400, detail=f"Validation XSD ISO échouée : {error_msg}")
        
        # Journalisation simple
        msg_id = body.get("CstmrCdtTrfInitn", {}).get("GrpHdr", {}).get("MsgId", "UNKNOWN")
        print(f"[AUDIT ISO] Requête reçue | MsgId: {msg_id} | Status: Validé")
        
        # Réponse simulée (Mock pain.002)
        return {
            "status": "Success",
            "message": "Message ISO 20022 valide reçu",
            "mock_response": "pain.002 (Status Report) généré"
        }
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Format JSON invalide")
    except Exception as e:
        print(f" ERREUR ISO: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Erreur interne: {str(e)}")

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8001, reload=True)
    # cd c:\Users\Olwan\NexoSimulator
    # .venv\Scripts\activate
    # python -m uvicorn main:app --reload --port 8001
    """ 
   
{
  "messageHeader": {
    "protocolVersion": "1.0",
    "messageClass": "Service",
    "messageCategory": "Payment",
    "messageType": "SaleRequest",
    "serviceId": "NexoSimulator",
    "timestamp": "2026-05-06T14:30:00Z"
  },
  "saleRequest": {
    "saleTransactionID": "TXN-20260506-001",
    "saleToAcquirerData": {
      "merchantID": "MERCH-TEST-001",
      "terminalID": "TERM-POS-01",
      "acquirerID": "ACQ-BANK-FR"
    },
    "paymentTransaction": {
      "amountsReq": {
        "currency": "EUR",
        "requestedAmount": 25.50
      },
      "paymentData": {
        "cardNumber": "4111111111111111",
        "expiryDate": "12/28",
        "cardholderName": "TEST CARD"
      }
    }
  }
}
     ///  ISO 20022 pain.001 exemple de payload JSON pour test de validation XSD et conversion XML
     {
  "CstmrCdtTrfInitn": {
    "GrpHdr": {
      "MsgId": "MSG-ISO-20260506-001",
      "CreDtTm": "2026-05-06T10:00:00",
      "NbOfTxs": "1",
      "CtrlSum": "150.00",
      "InitgPty": { "Nm": "Mohammad OLWAN" }
    },
    "PmtInf": {
      "PmtInfId": "PMT-001",
      "PmtMtd": "TRF",
      "NbOfTxs": "1",
      "CtrlSum": "150.00",
      "Dbtr": { "Nm": "Mohammad OLWAN" },
      "DbtrAcct": { "Id": { "IBAN": "FR7630006000011234567890189" } },
      "CdtTrfTxInf": {
        "PmtId": {
          "InstrId": "INST-001",
          "EndToEndId": "E2E-001"
        },
        "Amt": {
          "InstdAmt": {
            "@Ccy": "EUR",
            "#text": "150.00"
          }
        },
        "Cdtr": { "Nm": "Supplier SARL" },
        "CdtrAcct": { "Id": { "IBAN": "FR7630006000011234567890188" } }
      }
    }
  }
}
     """