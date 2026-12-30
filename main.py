"""API de démonstration NEXO/ISO 20022 : validation fermée et erreurs sûres."""
import json
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from lxml import etree
from pydantic import ValidationError

from app import __version__
from app.models import NexoRequest, IsoRequest
from app.gateway_models import GatewayRequest
from app.emv_models import EMVDecode, EMVEncode, EMVExample
from app.smartcard_models import CardEmpty, ATRDecode, APDUDecode, CardRevision, CardPrepare, CardExchange
from app.contactless_models import CLCreate, CLPrepare, CLRfExchange, CLApduExchange
from app.journey_models import JourneyPrepare, JourneySend, JourneyReplay
from app.services import journey, contactless, smartcard
from app.services import emv_tlv
from app.services.gateway import Gateway, GatewayError, PROTOCOL as GATEWAY_PROTOCOL
from app.iso8583_models import ISO8583Encode, ISO8583Decode, ISO8583Prepare, ISO8583Send, ISO8583Reset, ISO8583Expire
from app.services.iso8583_simulator import SimulatorError, MESSAGES as ISO8583_SIM_MESSAGES
from app.services.persistent_iso8583 import PersistentISO8583Simulator
from app.services import iso8583_codec
from app.local_http import LocalHttpGuard
from app.iso_flow_models import IsoAdvance
from app.services.iso_flow_engine import IsoFlowEngine, IsoFlowError, ACCOUNTS as ISO_ACCOUNTS, SCENARIOS as ISO_SCENARIOS
from app.services.iso_flow_messages import SCHEMAS as ISO_FLOW_SCHEMAS
from app.retailer_models import RetailerEnvelope
from app.services.retailer_engine import EngineError, RetailerEngine, SCENARIOS
from app.services.retailer_xml import retailer_to_xml
from app.services.audit_logger import audit_event as console_audit
from app.storage import Database, StorageError
from app.dashboard import dashboard as dashboard_snapshot, PERIODS
from app.scenarios import CampaignRequest, ScenarioError, run_campaign
from app.scenario_catalog import catalog as scenario_catalog_data
from app.services.persistent_engines import PersistentRetailerEngine, PersistentIsoFlowEngine
from app.services.business_validator import BusinessError, validate_nexo, validate_iso
from app.services.converter import json_to_xml
from app.services.xsd_validator import XSDValidator

BASE = Path(__file__).resolve().parent
MAX_BODY_BYTES = 256 * 1024
app = FastAPI(title="NexoSimulator — Demo", version=__version__,
              description="Simulateur local NEXO, ISO 20022 et ISO 8583 : profils privés, données fictives uniquement.")
app.add_middleware(LocalHttpGuard)
templates = Jinja2Templates(directory=str(BASE / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

def load_validator(filename):
    try:
        return XSDValidator(filename)
    except (OSError, etree.LxmlError, ValueError):
        return None

nexo_validator = load_validator("nexo_schema.xsd")
iso_validator = load_validator("iso20022_pain001.xsd")
retailer_validator = load_validator("nexo_retailer_demo.xsd")
try:
    database = Database()
except StorageError as exc:
    database = None
    console_audit("STORAGE",str(uuid4()),exc.code,503)
retailer_engine = PersistentRetailerEngine(database)
iso_flow_validators = {kind:load_validator(path) for kind,path in ISO_FLOW_SCHEMAS.items()}
iso_flow_engine = PersistentIsoFlowEngine(database)
iso8583_simulator = PersistentISO8583Simulator(database)

def audit_event(protocol,request_id,outcome,status):
    console_audit(protocol,request_id,outcome,status)
    if database is not None:
        try:
            database.record_audit(protocol,request_id,outcome,status)
        except StorageError:
            console_audit("STORAGE",request_id,"AUDIT_STORE_UNAVAILABLE",503)

def database_ready():
    return database is not None and database.health()


def iso_flow_ready():
    return set(iso_flow_validators)==set(ISO_FLOW_SCHEMAS) and all(v is not None for v in iso_flow_validators.values())

class ApiError(Exception):
    def __init__(self, status, code, details=None):
        self.status, self.code, self.details = status, code, details

MESSAGES = {
    "GATEWAY_EUR_ONLY": "La passerelle démo traite uniquement EUR.",
    "GATEWAY_AMOUNT_LIMIT": "Montant maximal : 5000 EUR par opération.",
    "GATEWAY_CATEGORY_UNSUPPORTED": "Passerelle : Payment et Reversal uniquement.",
    "GATEWAY_CARD_REQUIRED": "Choisir une carte fictive pour le paiement.",
    "GATEWAY_ORIGINAL_CARD_ONLY": "La carte est déterminée par le paiement original.",
    "GATEWAY_PAYMENT_NOT_FOUND": "Paiement de la passerelle introuvable dans ce périmètre.",
    "GATEWAY_ORIGINAL_DECLINED": "Le paiement original a été refusé.",
    "GATEWAY_OPERATION_NOT_FOUND": "Décision de la passerelle introuvable.",
    "INVALID_DASHBOARD_PERIOD": "La période doit être de 7 ou 30 jours.",
    "INVALID_SCENARIO_SELECTION": "Sélection de scénarios invalide.",
    "DUPLICATE_SCENARIO_ID": "Un scénario ne peut être sélectionné deux fois.",
    "UNKNOWN_SCENARIO_ID": "Identifiant de scénario inconnu.",
    "SCENARIO_CAMPAIGN_BUSY": "Une campagne est déjà en cours. Réessayer à la fin.",
    "SCENARIO_CAMPAIGN_TIMEOUT": "La campagne a dépassé le délai maximal.",
    "SCENARIO_WORKER_UNAVAILABLE": "Le processus de campagne est indisponible.",
    "SCENARIO_WORKER_FAILED": "Le processus de campagne n'a pas produit de rapport valide.",
    "DATABASE_UNAVAILABLE": "Stockage SQLite indisponible. Aucune reprise en mémoire.",
    "DATABASE_SCHEMA_UNSUPPORTED": "Schéma de stockage incompatible. Vérifier le fichier.",
    "DATABASE_INVARIANT_FAILED": "Incohérence de stockage. Opération annulée.",
    "STATEMENT_CAPACITY_REACHED": "Capacité des relevés démo atteinte.",
    "ISO_DEMO_IDENTIFIERS_ONLY": "Utiliser les noms et identifiants fictifs DEMO du profil.",
    "ISO_EUR_ONLY": "Le cycle ISO démo est limité à EUR.",
    "ISO_SAME_ACCOUNT": "Les comptes débiteur et créditeur doivent être différents.",
    "ISO_BATCH_LIMIT": "Maximum 50 transferts par lot.",
    "ISO_DUPLICATE_INSTRUCTION": "Identifiant d'instruction dupliqué.",
    "ISO_MESSAGE_ID_CONFLICT": "MsgId déjà utilisé avec un contenu ou scénario différent.",
    "ISO_END_TO_END_CONFLICT": "EndToEndId déjà utilisé dans cette base.",
    "ISO_CAPACITY_REACHED": "Capacité du registre de démonstration atteinte.",
    "ISO_FLOW_NOT_FOUND": "Cycle de paiement introuvable.",
    "ISO_ACCOUNT_NOT_FOUND": "Compte fictif introuvable.",
    "ISO_ACTION_ID_CONFLICT": "ActionID déjà utilisée pour une autre action.",
    "ISO_PARTIAL_REQUIRES_MULTIPLE": "Le scénario partiel nécessite au moins deux transferts.",
    "ISO_INVALID_TRANSITION": "Action non autorisée dans cet état.",
    "ISO_DOCUMENT_VALIDATION_FAILED": "Document généré non conforme au XSD privé. Aucune écriture effectuée.",
    "INVALID_SCENARIO": "Scénario de démonstration invalide pour cette catégorie.",
    "SERVICE_ID_CONFLICT": "ServiceID déjà utilisé avec un contenu différent.",
    "SALE_TRANSACTION_CONFLICT": "Identifiant de vente déjà utilisé. Vérifier son statut.",
    "DEMO_CAPACITY_REACHED": "Capacité de la base démo atteinte. Archiver puis utiliser une nouvelle base.",
    "SIMULATED_TIMEOUT": "Réponse perdue (simulation). Interroger le statut avant toute nouvelle vente.",
    "SCHEMA_UNAVAILABLE": "Service de validation indisponible.",
    "PAYLOAD_TOO_LARGE": "Requête trop volumineuse (maximum 256 Kio).",
    "UNSUPPORTED_MEDIA_TYPE": "Content-Type application/json requis.",
    "INVALID_JSON": "JSON invalide ou ambigu.",
    "INVALID_REQUEST": "Structure ou valeurs de la requête invalides.",
    "INTERNAL_ERROR": "Erreur interne du simulateur.",
    "INVALID_XML": "Syntaxe XML invalide.",
    "DTD_NOT_ALLOWED": "DTD interdite.",
    "XSD_VALIDATION_FAILED": "Le document ne respecte pas le schéma de démonstration.",
    "NON_POSITIVE_AMOUNT": "Le montant de cette opération doit être positif.",
    "UNSUPPORTED_CURRENCY": "Devise hors profil de démonstration.",
    "INVALID_AMOUNT_PRECISION": "Précision incompatible avec la devise.",
    "DEMO_CARD_ONLY": "Seule la carte fictive du simulateur est autorisée.",
    "DEMO_IBAN_ONLY": "Seuls les IBAN fictifs du simulateur sont autorisés.",
    "TRANSACTION_COUNT_MISMATCH": "Nombre de transactions incohérent.",
    "CONTROL_SUM_MISMATCH": "Somme de contrôle incohérente.",
    "MIXED_CURRENCIES_NOT_SUPPORTED": "Le profil démo exige une seule devise par message.",
    "DUPLICATE_PAYMENT_ID": "Identifiant de bloc en double.",
    "DUPLICATE_TRANSFER_ID": "Identifiant de transfert en double.",
}

def field_names(model):
    names = set()
    def visit(value):
        if isinstance(value, dict):
            names.update(value.get("properties", {}).keys())
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(model.model_json_schema())
    return names

MESSAGES.update(journey.MESSAGES)
MESSAGES.update(contactless.MESSAGES)
MESSAGES.update(smartcard.MESSAGES)
MESSAGES.update(emv_tlv.MESSAGES)
MESSAGES.update(iso8583_codec.MESSAGES)
MESSAGES.update(ISO8583_SIM_MESSAGES)

SAFE_FIELDS = field_names(JourneyPrepare) | field_names(JourneySend) | field_names(JourneyReplay) | field_names(CLCreate) | field_names(CLPrepare) | field_names(CLRfExchange) | field_names(CLApduExchange) | field_names(CardEmpty) | field_names(ATRDecode) | field_names(APDUDecode) | field_names(CardRevision) | field_names(CardPrepare) | field_names(CardExchange) | field_names(EMVDecode) | field_names(EMVEncode) | field_names(EMVExample) | field_names(GatewayRequest) | field_names(ISO8583Expire) | field_names(ISO8583Prepare) | field_names(ISO8583Send) | field_names(ISO8583Reset) | field_names(ISO8583Encode) | field_names(ISO8583Decode) | field_names(NexoRequest) | field_names(IsoRequest) | field_names(RetailerEnvelope) | field_names(IsoAdvance) | field_names(CampaignRequest)

def validation_details(exc):
    # Ne jamais renvoyer input, ctx, msg, noms de champs inconnus ou valeurs.
    result = []
    for err in exc.errors(include_url=False, include_context=False, include_input=False)[:20]:
        parts = [str(x) if (isinstance(x, int) or x in SAFE_FIELDS) else "?"
                 for x in err["loc"]]
        result.append({"field": ".".join(parts), "code": err["type"]})
    return result

def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result

def reject_constant(_):
    raise ValueError("Invalid JSON constant")

async def parse_request(request, model):
    media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media != "application/json" and not media.endswith("+json"):
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY_BYTES:
            raise ApiError(413, "PAYLOAD_TOO_LARGE")
        data.extend(chunk)
    try:
        source = json.loads(data.decode("utf-8"), parse_float=Decimal,
                            parse_constant=reject_constant, object_pairs_hook=unique_object)
    except (ValueError, UnicodeError, RecursionError, ArithmeticError):
        raise ApiError(400, "INVALID_JSON") from None
    if not isinstance(source, dict):
        raise ApiError(400, "INVALID_REQUEST")
    try:
        return model.model_validate(source)
    except ValidationError as exc:
        raise ApiError(400, "INVALID_REQUEST", validation_details(exc)) from None

def failure(protocol, request_id, status, code, details=None):
    audit_event(protocol, request_id, code, status)
    content = {"code": code, "detail": MESSAGES.get(code, "Erreur de validation."),
               "requestId": request_id, "simulation": True}
    if details:
        content["errors"] = details
    return JSONResponse(content, status_code=status)

async def process(request, protocol, model, validator, root, business, respond):
    request_id = str(uuid4())
    try:
        if validator is None:
            raise ApiError(503, "SCHEMA_UNAVAILABLE")
        payload = await parse_request(request, model)
        # Les modèles imposent l'ordre des champs et préservent les attributs XML.
        xml = json_to_xml(payload.model_dump(by_alias=True, exclude_none=True), root)
        is_valid, code = validator.validate_xml(xml)
        if not is_valid:
            raise ApiError(400, code or "XSD_VALIDATION_FAILED")
        business(payload)
        result = respond(payload)
        audit_event(protocol, request_id, "VALIDATED_DEMO", 200)
        return JSONResponse(result | {"requestId": request_id, "simulation": True})
    except ApiError as exc:
        return failure(protocol, request_id, exc.status, exc.code, exc.details)
    except BusinessError as exc:
        return failure(protocol, request_id, 400, exc.code)
    except Exception:
        # Pas de trace brute ni de corps de requête dans les logs/HTTP.
        return failure(protocol, request_id, 500, "INTERNAL_ERROR")

@app.get("/health")
async def health():
    ready = all(v is not None for v in (nexo_validator, iso_validator, retailer_validator)) and iso_flow_ready() and database_ready()
    return JSONResponse({"status": "ready" if ready else "degraded", "simulation": True,
                         "nexo": nexo_validator is not None, "iso20022": iso_validator is not None,
                         "retailer": retailer_validator is not None, "isoFlow": iso_flow_ready(), "database": database_ready()},
                        status_code=200 if ready else 503)

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    ready = all(v is not None for v in (nexo_validator, iso_validator, retailer_validator)) and iso_flow_ready() and database_ready()
    return templates.TemplateResponse(request, "index.html", context={
        "status": "Validation et stockage disponibles" if ready else "Service de validation indisponible ou stockage indisponible",
        "ready": ready, "version": __version__})

@app.post("/api/nexo/sale")
async def nexo_sale(request: Request):
    def respond(payload):
        return {"messageHeader": {"messageType": "SaleResponse", "serviceId": "NexoSimulator"},
                "saleResponse": {"saleTransactionID": payload.saleRequest.saleTransactionID,
                                 "response": {"Result": "Success"}}}
    return await process(request, "NEXO", NexoRequest, nexo_validator,
                         "SaleRequest", validate_nexo, respond)

@app.post("/api/iso20022/pain001")
async def iso20022_pain001(request: Request):
    def respond(payload):
        return {"status": "Success", "message": "Message de démonstration valide",
                "mock_response": "Statut simulé (pas de document pain.002 officiel)"}
    return await process(request, "ISO20022", IsoRequest, iso_validator,
                         "Document", validate_iso, respond)


@app.post("/api/nexo/retailer")
async def retailer(request: Request):
    """Profil local inspiré de Retailer 3.1 ; sans réseau bancaire."""
    request_id = str(uuid4())
    protocol = "NEXO_RETAILER_DEMO"
    try:
        if retailer_validator is None:
            raise ApiError(503, "SCHEMA_UNAVAILABLE")
        scenarios = request.query_params.getlist("scenario")
        if len(scenarios) > 1 or any(k != "scenario" for k in request.query_params):
            raise ApiError(400, "INVALID_SCENARIO")
        scenario = scenarios[0] if scenarios else "approved"
        payload = await parse_request(request, RetailerEnvelope)
        ok, code = retailer_validator.validate_xml(retailer_to_xml(payload))
        if not ok:
            raise ApiError(400, code or "XSD_VALIDATION_FAILED")
        outcome = retailer_engine.handle(payload, scenario, request_id=request_id)
        if outcome.timeout:
            return failure(protocol, request_id, 504, "SIMULATED_TIMEOUT")
        category = payload.SaleToPOIRequest.MessageHeader.MessageCategory
        decision = outcome.body["SaleToPOIResponse"][category+"Response"]["Response"]["Result"]
        audit_event(protocol, request_id, "REPLAY" if outcome.replayed else
                    ("DEMO_SUCCESS" if decision == "Success" else "DEMO_FAILURE"), 200)
        return JSONResponse(outcome.body | {"requestId": request_id, "simulation": True,
                                           "replayed": outcome.replayed})
    except (ApiError, EngineError, StorageError) as exc:
        return failure(protocol, request_id, exc.status, exc.code, getattr(exc,"details",None))
    except BusinessError as exc:
        return failure(protocol, request_id, 400, exc.code)
    except Exception:
        return failure(protocol, request_id, 500, "INTERNAL_ERROR")


def validate_flow_document(document):
    validator=iso_flow_validators.get(document["type"])
    if validator is None:
        raise ApiError(503,"SCHEMA_UNAVAILABLE")
    ok,code=validator.validate_xml(document["xml"])
    if not ok:
        if document["type"]=="pain.001":
            raise ApiError(400,code or "XSD_VALIDATION_FAILED")
        raise ApiError(500,"ISO_DOCUMENT_VALIDATION_FAILED")

def iso_flow_response(request_id,data):
    audit_event("ISO20022_FLOW_DEMO",request_id,"REPLAY" if data.get("replayed") else "DEMO_PROCESSED",200)
    return JSONResponse(data | {"requestId":request_id,"simulation":True})

def flow_error(request_id,exc):
    if isinstance(exc,(ApiError,IsoFlowError,StorageError)):
        return failure("ISO20022_FLOW_DEMO",request_id,exc.status,exc.code,getattr(exc,"details",None))
    if isinstance(exc,BusinessError):
        return failure("ISO20022_FLOW_DEMO",request_id,400,exc.code)
    return failure("ISO20022_FLOW_DEMO",request_id,500,"INTERNAL_ERROR")

@app.post("/api/iso20022/flow/pain001")
async def iso_flow_submit(request:Request):
    """Initier un lot fictif ; aucun débit jusqu'à settlement."""
    request_id=str(uuid4())
    try:
        if not iso_flow_ready(): raise ApiError(503,"SCHEMA_UNAVAILABLE")
        scenarios=request.query_params.getlist("scenario")
        if len(scenarios)>1 or any(k!="scenario" for k in request.query_params):
            raise ApiError(400,"INVALID_SCENARIO")
        scenario=scenarios[0] if scenarios else "accept"
        payload=await parse_request(request,IsoRequest)
        return iso_flow_response(request_id,iso_flow_engine.submit(payload,scenario,validate_flow_document,request_id=request_id))
    except Exception as exc:
        return flow_error(request_id,exc)

@app.post("/api/iso20022/flow/{flow_id}/advance")
async def iso_flow_advance(flow_id:str,request:Request):
    """Émettre le pacs.008 ou simuler la décision de règlement."""
    request_id=str(uuid4())
    try:
        if not iso_flow_ready(): raise ApiError(503,"SCHEMA_UNAVAILABLE")
        command=await parse_request(request,IsoAdvance)
        return iso_flow_response(request_id,iso_flow_engine.advance(flow_id,command,validate_flow_document,request_id=request_id))
    except Exception as exc:
        return flow_error(request_id,exc)

@app.get("/api/iso20022/flow/statements/{account_id}")
async def iso_flow_statement(account_id:str):
    """Générer le camt.053 privé des écritures comptabilisées de la base."""
    request_id=str(uuid4())
    try:
        if not iso_flow_ready(): raise ApiError(503,"SCHEMA_UNAVAILABLE")
        return iso_flow_response(request_id,iso_flow_engine.statement(account_id,validate_flow_document,request_id=request_id))
    except Exception as exc:
        return flow_error(request_id,exc)

@app.get("/api/iso20022/flow/{flow_id}")
async def iso_flow_get(flow_id:str):
    """Consulter l'état et les documents validés du cycle fictif."""
    request_id=str(uuid4())
    try:
        return iso_flow_response(request_id,iso_flow_engine.get(flow_id,request_id=request_id))
    except Exception as exc:
        return flow_error(request_id,exc)

@app.get("/api/dashboard")
async def dashboard(request: Request):
    """Indicateurs cohérents en lecture seule. La période filtre la série d'activité."""
    request_id=str(uuid4())
    try:
        values=request.query_params.getlist("days")
        if len(values)>1 or any(k!="days" for k in request.query_params) or (values and values[0] not in {str(x) for x in PERIODS}):
            raise ApiError(400,"INVALID_DASHBOARD_PERIOD")
        if database is None: raise StorageError()
        snapshot=await run_in_threadpool(dashboard_snapshot,database,int(values[0]) if values else 7)
        services={"nexo":nexo_validator is not None, "iso20022":iso_validator is not None,
                  "retailer":retailer_validator is not None, "isoFlow":iso_flow_ready(), "database":True}
        return JSONResponse(snapshot | {"requestId":request_id,"services":services},
                            headers={"Cache-Control":"no-store"})
    except (ApiError,StorageError) as exc:
        status,code=exc.status,exc.code
    except Exception:
        status,code=500,"INTERNAL_ERROR"
    # Même lors d'une erreur, aucune écriture dans la base principale.
    console_audit("DASHBOARD",request_id,code,status)
    return JSONResponse({"code":code,"detail":MESSAGES.get(code,"Erreur de lecture."),"requestId":request_id,"simulation":True},
                        status_code=status,headers={"Cache-Control":"no-store"})

@app.get("/api/storage/overview")
async def storage_overview():
    """Consulter l'historique synthétique local, sans données de carte."""
    request_id=str(uuid4())
    try:
        if database is None: raise StorageError()
        overview=database.overview()
        return JSONResponse(overview | {"simulation":True,"requestId":request_id})
    except StorageError as exc:
        return failure("STORAGE",request_id,exc.status,exc.code)
    except Exception:
        return failure("STORAGE",request_id,500,"INTERNAL_ERROR")

@app.get("/api/scenarios/catalog")
async def scenario_catalog():
    """Catalogue des scénarios prédéfinis du profil privé."""
    return scenario_catalog_data()

@app.post("/api/scenarios/run")
async def scenario_run(request: Request):
    """Campagne HTTP isolée ; la réponse contient les contrôles attendus et constatés."""
    request_id=str(uuid4())
    try:
        payload=await parse_request(request,CampaignRequest)
        # subprocess.run est bloquant ; garder le serveur réactif.
        report=await run_in_threadpool(run_campaign,payload.scenarioIds)
        console_audit("SCENARIO_CAMPAIGN",request_id,report["status"],200)
        return JSONResponse(report | {"requestId":request_id})
    except (ApiError,ScenarioError) as exc:
        status,code=exc.status,exc.code
        details=getattr(exc,"details",None)
    except Exception:
        status,code,details=500,"INTERNAL_ERROR",None
    console_audit("SCENARIO_CAMPAIGN",request_id,code,status)
    body={"code":code,"detail":MESSAGES.get(code,"Erreur de campagne."),
          "requestId":request_id,"simulation":True}
    if details: body["errors"]=details
    return JSONResponse(body,status_code=status)



@app.get("/api/iso8583/profile")
async def iso8583_profile():
    """Profil pédagogique privé, modèles et exemples fictifs."""
    return iso8583_codec.profile()

async def iso8583_process(request, model):
    request_id=str(uuid4())
    protocol="ISO8583_DEMO"
    try:
        payload=await parse_request(request,model)
        if model is ISO8583Encode:
            data=iso8583_codec.encode(payload.mti,payload.fields)
        else:
            data=iso8583_codec.decode(payload.wire)
        audit_event(protocol,request_id,"VALIDATED_DEMO",200)
        return JSONResponse(data | {"requestId":request_id})
    except iso8583_codec.CodecError as exc:
        details={"stage":exc.stage}
        if exc.field is not None: details["field"]=exc.field
        return failure(protocol,request_id,400,exc.code,[details])
    except ApiError as exc:
        return failure(protocol,request_id,exc.status,exc.code,exc.details)
    except Exception:
        return failure(protocol,request_id,500,"INTERNAL_ERROR")

@app.post("/api/iso8583/encode")
async def iso8583_encode(request: Request):
    """Valider le profil démo et construire MTI + bitmap(s) + éléments ASCII."""
    return await iso8583_process(request,ISO8583Encode)

@app.post("/api/iso8583/decode")
async def iso8583_decode(request: Request):
    """Décomposer et valider un message ASCII du profil démo uniquement."""
    return await iso8583_process(request,ISO8583Decode)



@app.get("/api/iso8583/simulator")
async def iso8583_simulator_state():
    """Persistent balances, registry and network status of the synthetic card lab."""
    try:
        return iso8583_simulator.snapshot()
    except StorageError as exc:
        request_id=str(uuid4())
        console_audit("ISO8583_SIMULATOR_DEMO",request_id,exc.code,exc.status)
        return JSONResponse({"code":exc.code,"detail":MESSAGES.get(exc.code,"Erreur de stockage."),
                             "requestId":request_id,"simulation":True},status_code=exc.status)


@app.get("/api/iso8583/simulator/operations/{revision}")
async def iso8583_simulator_operation(revision: str, request: Request):
    """Read an immutable saved decision from the active session, no mutation."""
    request_id=str(uuid4())
    try:
        # Keep malformed values out of the default validation response.
        if not revision.isascii() or not revision.isdigit() or not 1<=len(revision)<=4 or int(revision)<1:
            raise ApiError(400,"INVALID_REQUEST")
        ids=request.query_params.getlist("sessionId")
        if len(ids)!=1 or len(ids[0])!=36:
            raise ApiError(400,"INVALID_REQUEST")
        return iso8583_simulator.operation(ids[0],int(revision))
    except (StorageError,SimulatorError,ApiError) as exc:
        # Read-only failure: no attempt to modify the database to report it.
        console_audit("ISO8583_SIMULATOR_DEMO",request_id,exc.code,exc.status)
        return JSONResponse({"code":exc.code,"detail":MESSAGES.get(exc.code,"Erreur de validation."),
                             "requestId":request_id,"simulation":True},status_code=exc.status)


async def iso8583_simulator_action(request, model):
    request_id=str(uuid4())
    protocol="ISO8583_SIMULATOR_DEMO"
    try:
        payload=await parse_request(request,model)
        if model is ISO8583Prepare:
            data=iso8583_simulator.prepare(payload.sessionId,payload.mti,payload.cardId,
                                           payload.amount,payload.networkCode,payload.originalRrn,payload.linkedAction,
                                           request_id=request_id,emv_data=payload.emvData)
            outcome="REQUEST_PREPARED"
        elif model is ISO8583Send:
            data=iso8583_simulator.send(payload.sessionId,payload.wire,payload.scenario,request_id=request_id)
            outcome=("REPLAY_" if data["replayed"] else "DECISION_")+data["responseCode"]
        elif model is ISO8583Expire:
            if payload.confirm is not True:
                raise ApiError(400,"INVALID_REQUEST")
            data=iso8583_simulator.expire(payload.sessionId,payload.originalRrn,request_id=request_id)
            outcome="EXPIRY_REPLAY" if data["replayed"] else "AUTHORIZATION_EXPIRED"
        else:
            if payload.confirm is not True:
                raise ApiError(400,"INVALID_REQUEST")
            data=iso8583_simulator.reset(payload.sessionId,request_id=request_id)
            outcome="SESSION_RESET"
        # Successful actions already wrote their audit event in the same SQL transaction.
        console_audit(protocol,request_id,outcome,200)
        return JSONResponse(data | {"requestId":request_id})
    except StorageError as exc:
        return failure(protocol,request_id,exc.status,exc.code)
    except SimulatorError as exc:
        return failure(protocol,request_id,exc.status,exc.code)
    except iso8583_codec.CodecError as exc:
        details={"stage":exc.stage}
        if exc.field is not None: details["field"]=exc.field
        return failure(protocol,request_id,400,exc.code,[details])
    except ApiError as exc:
        return failure(protocol,request_id,exc.status,exc.code,exc.details)
    except Exception:
        return failure(protocol,request_id,500,"INTERNAL_ERROR")


@app.post("/api/iso8583/simulator/prepare")
async def iso8583_simulator_prepare(request: Request):
    """Build a canonical request with a fresh demo reference; no balance effect."""
    return await iso8583_simulator_action(request, ISO8583Prepare)


@app.post("/api/iso8583/simulator/send")
async def iso8583_simulator_send(request: Request):
    """Decode a synthetic ASCII message and return a simulated issuer decision."""
    return await iso8583_simulator_action(request, ISO8583Send)


@app.post("/api/iso8583/simulator/reset")
async def iso8583_simulator_reset(request: Request):
    """Explicitly reset only the current persistent ISO 8583 session."""
    return await iso8583_simulator_action(request, ISO8583Reset)



@app.post("/api/iso8583/simulator/expire")
async def iso8583_simulator_expire(request: Request):
    """Simulate expiration of an active authorization; no ISO message or real timer."""
    return await iso8583_simulator_action(request, ISO8583Expire)



@app.get("/api/gateway")
async def gateway_state():
    """Current shared card balances, mapped payment states and recent gateway decisions."""
    try:
        return await run_in_threadpool(Gateway(database).snapshot)
    except StorageError as exc:
        return JSONResponse({"code":exc.code,"detail":MESSAGES.get(exc.code,"Erreur de stockage."),"simulation":True},status_code=exc.status)


@app.get("/api/gateway/operations/{revision}")
async def gateway_operation(revision: str, request: Request):
    """Read an original gateway exchange, without executing it."""
    try:
        ids=request.query_params.getlist("sessionId")
        if not revision.isascii() or not revision.isdigit() or not 1<=len(revision)<=4 or int(revision)<1 or len(ids)!=1 or len(ids[0])!=36 or len(request.query_params)!=1:
            raise ApiError(400,"INVALID_REQUEST")
        return await run_in_threadpool(Gateway(database).operation,ids[0],int(revision))
    except (GatewayError,StorageError,SimulatorError,ApiError) as exc:
        return JSONResponse({"code":exc.code,"detail":MESSAGES.get(exc.code,ISO8583_SIM_MESSAGES.get(exc.code,"Erreur de validation.")),"simulation":True},status_code=exc.status)


@app.post("/api/gateway")
async def gateway_send(request: Request):
    """Translate private NEXO Payment/Reversal to a single simulated ISO decision."""
    request_id=str(uuid4())
    try:
        if retailer_validator is None:raise ApiError(503,"SCHEMA_UNAVAILABLE")
        if request.query_params:raise ApiError(400,"INVALID_REQUEST")
        payload=await parse_request(request,GatewayRequest)
        ok,code=retailer_validator.validate_xml(retailer_to_xml(payload.nexo))
        if not ok:raise ApiError(400,code or "XSD_VALIDATION_FAILED")
        data=await run_in_threadpool(Gateway(database).send,payload,request_id)
        console_audit(GATEWAY_PROTOCOL,request_id,("REPLAY_" if data["replayed"] else "DECISION_")+data["iso8583"]["responseCode"],200)
        return JSONResponse(data|{"requestId":request_id})
    except (ApiError,GatewayError,StorageError,SimulatorError) as exc:
        return failure(GATEWAY_PROTOCOL,request_id,exc.status,exc.code,getattr(exc,"details",None))
    except (BusinessError,iso8583_codec.CodecError) as exc:
        return failure(GATEWAY_PROTOCOL,request_id,400,exc.code)
    except Exception:
        return failure(GATEWAY_PROTOCOL,request_id,500,"INTERNAL_ERROR")



@app.get("/api/emv/profile")
async def emv_profile():
    """Private synthetic tag catalog and deterministic example."""
    return emv_tlv.profile()


async def emv_process(request,model):
    request_id=str(uuid4());protocol="EMV_TLV_DEMO"
    try:
        if request.query_params:raise ApiError(400,"INVALID_REQUEST")
        payload=await parse_request(request,model)
        if model is EMVDecode:data=emv_tlv.decode(payload.hex)
        elif model is EMVEncode:data=emv_tlv.encode([v.model_dump() for v in payload.elements],payload.template)
        else:data=emv_tlv.example(payload.amountMinor,payload.currency,payload.template,payload.tvr)
        audit_event(protocol,request_id,"VALIDATED_DEMO",200)
        return JSONResponse(data|{"requestId":request_id})
    except emv_tlv.EMVError as exc:
        details={}
        if exc.offset is not None:details["offset"]=exc.offset
        if exc.tag is not None:details["tag"]=exc.tag
        return failure(protocol,request_id,400,exc.code,[details] if details else None)
    except ApiError as exc:
        return failure(protocol,request_id,exc.status,exc.code,exc.details)
    except Exception:
        return failure(protocol,request_id,500,"INTERNAL_ERROR")


@app.post("/api/emv/decode")
async def emv_decode(request: Request):
    """Parse allowed synthetic BER-TLV; no credential tags."""
    return await emv_process(request,EMVDecode)


@app.post("/api/emv/encode")
async def emv_encode(request: Request):
    """Encode an ordered list of synthetic tags, optionally wrapped in 70/77."""
    return await emv_process(request,EMVEncode)


@app.post("/api/emv/example")
async def emv_example(request: Request):
    """Build deterministic training data; no real cryptogram generation."""
    return await emv_process(request,EMVExample)



card_lab=smartcard.SmartcardLab()

@app.get("/api/smartcard/profile")
async def smartcard_profile():
    """Private virtual contact card; no physical card or EMV kernel."""
    return smartcard.profile()


@app.get("/api/smartcard/session")
async def smartcard_session(request: Request):
    """Read a virtual card session; no financial operation."""
    request_id=str(uuid4())
    try:
        if set(request.query_params.keys())!={"sessionId"} or len(request.query_params.getlist("sessionId"))!=1:
            raise ApiError(400,"INVALID_REQUEST")
        sid=request.query_params.get("sessionId")
        if len(sid)!=36:raise ApiError(400,"INVALID_REQUEST")
        return JSONResponse(card_lab.snapshot(sid))
    except (smartcard.CardError,ApiError) as exc:
        return failure("SMARTCARD_DEMO",request_id,exc.status,exc.code,getattr(exc,"details",None))
    except Exception:
        return failure("SMARTCARD_DEMO",request_id,500,"INTERNAL_ERROR")


async def smartcard_process(request,model):
    request_id=str(uuid4());protocol="SMARTCARD_DEMO"
    try:
        if request.query_params:raise ApiError(400,"INVALID_REQUEST")
        payload=await parse_request(request,model)
        if model is ATRDecode:
            data=smartcard.decode_atr(payload.hex);outcome="ATR_VALIDATED_DEMO"
        elif model is APDUDecode:
            # Framing-only inspection never echoes untrusted command payload.
            data={"command":smartcard.parse_apdu(payload.hex).summary(False),"simulation":True}
            outcome="APDU_FRAMING_VALIDATED"
        elif model is CardEmpty:
            data=card_lab.create();outcome="VIRTUAL_CARD_CREATED"
        elif model is CardPrepare:
            data=card_lab.prepare(payload.sessionId,payload.revision,payload.action,
                                  payload.amountMinor,payload.currency,payload.tvr)
            outcome="APDU_PREPARED_DEMO"
        elif model is CardExchange:
            data=card_lab.exchange(payload.sessionId,payload.revision,payload.apdu)
            outcome="SW_"+data["exchange"]["sw"]
        else:
            data=card_lab.reset(payload.sessionId,payload.revision);outcome="CARD_RESET_DEMO"
        audit_event(protocol,request_id,outcome,200)
        return JSONResponse(data|{"requestId":request_id})
    except (smartcard.CardError,ApiError) as exc:
        return failure(protocol,request_id,exc.status,exc.code,getattr(exc,"details",None))
    except Exception:
        return failure(protocol,request_id,500,"INTERNAL_ERROR")


@app.post("/api/smartcard/atr/decode")
async def smartcard_atr_decode(request: Request):
    """Decode logical ATR bytes, interfaces, historical bytes and TCK."""
    return await smartcard_process(request,ATRDecode)


@app.post("/api/smartcard/apdu/decode")
async def smartcard_apdu_decode(request: Request):
    """Inspect short APDU framing; untrusted data bytes not echoed."""
    return await smartcard_process(request,APDUDecode)


@app.post("/api/smartcard/session")
async def smartcard_create(request: Request):
    """Power on a new isolated virtual card."""
    return await smartcard_process(request,CardEmpty)


@app.post("/api/smartcard/prepare")
async def smartcard_prepare(request: Request):
    """Prepare a synthetic command for the current card state, no mutation."""
    return await smartcard_process(request,CardPrepare)


@app.post("/api/smartcard/exchange")
async def smartcard_exchange(request: Request):
    """One explicit short APDU exchange, returns R-APDU and status word."""
    return await smartcard_process(request,CardExchange)


@app.post("/api/smartcard/reset")
async def smartcard_reset(request: Request):
    """Reset only the virtual card transaction, preserve its illustrative ATC."""
    return await smartcard_process(request,CardRevision)


contactless_lab=contactless.ContactlessLab()

@app.get("/api/contactless/profile")
async def contactless_profile():
    """Private Type A logical field, no hardware or RF."""
    return contactless.profile()


@app.get("/api/contactless/session")
async def contactless_session(request: Request):
    request_id=str(uuid4())
    try:
        if set(request.query_params.keys())!={"sessionId"} or len(request.query_params.getlist("sessionId"))!=1:
            raise ApiError(400,"INVALID_REQUEST")
        sid=request.query_params.get("sessionId")
        if len(sid)!=36:raise ApiError(400,"INVALID_REQUEST")
        return JSONResponse(contactless_lab.snapshot(sid))
    except (contactless.ContactlessError,ApiError) as exc:
        return failure("CONTACTLESS_DEMO",request_id,exc.status,exc.code,getattr(exc,"details",None))
    except Exception:
        return failure("CONTACTLESS_DEMO",request_id,500,"INTERNAL_ERROR")


async def contactless_process(request,model):
    request_id=str(uuid4());protocol="CONTACTLESS_DEMO"
    try:
        if request.query_params:raise ApiError(400,"INVALID_REQUEST")
        payload=await parse_request(request,model)
        if model is CLCreate:
            data=contactless_lab.create(payload.mode);outcome="FIELD_CREATED"
        elif model is CLPrepare:
            data=contactless_lab.prepare(payload.sessionId,payload.revision,payload.action,payload.target,
                                         payload.amountMinor,payload.currency,payload.tvr)
            outcome="FRAME_PREPARED"
        elif model is CLRfExchange:
            data=contactless_lab.rf_exchange(payload.sessionId,payload.revision,payload.hex,payload.bitLength)
            outcome="RF_"+data["exchange"]["result"]
        elif model is CLApduExchange:
            data=contactless_lab.apdu_exchange(payload.sessionId,payload.revision,payload.apdu)
            e=data["exchange"];outcome="SW_"+e["sw"] if e["sw"] else e["result"]
        else:
            data=contactless_lab.reset(payload.sessionId,payload.revision);outcome="FIELD_RESET"
        audit_event(protocol,request_id,outcome,200)
        return JSONResponse(data|{"requestId":request_id})
    except (contactless.ContactlessError,smartcard.CardError,ApiError) as exc:
        return failure(protocol,request_id,exc.status,exc.code,getattr(exc,"details",None))
    except Exception:
        return failure(protocol,request_id,500,"INTERNAL_ERROR")


@app.post("/api/contactless/session")
async def contactless_create(request: Request):
    return await contactless_process(request,CLCreate)


@app.post("/api/contactless/prepare")
async def contactless_prepare(request: Request):
    return await contactless_process(request,CLPrepare)


@app.post("/api/contactless/rf/exchange")
async def contactless_rf_exchange(request: Request):
    return await contactless_process(request,CLRfExchange)


@app.post("/api/contactless/apdu/exchange")
async def contactless_apdu_exchange(request: Request):
    return await contactless_process(request,CLApduExchange)


@app.post("/api/contactless/reset")
async def contactless_reset(request: Request):
    return await contactless_process(request,CardRevision)


journey_lab=journey.JourneyLab()

def validate_journey_gateway(payload):
    if retailer_validator is None:raise ApiError(503,"SCHEMA_UNAVAILABLE")
    ok,code=retailer_validator.validate_xml(retailer_to_xml(payload.nexo))
    if not ok:raise ApiError(400,code or "XSD_VALIDATION_FAILED")


@app.get("/api/journey")
async def journey_history(request: Request):
    """Read current financial session and recorded journey purchases."""
    request_id=str(uuid4())
    try:
        if request.query_params:raise ApiError(400,"INVALID_REQUEST")
        return await run_in_threadpool(journey.history,database)
    except (ApiError,journey.JourneyError,StorageError,SimulatorError,GatewayError) as exc:
        return failure(journey.PROTOCOL,request_id,exc.status,exc.code,getattr(exc,"details",None))
    except Exception:
        return failure(journey.PROTOCOL,request_id,500,"INTERNAL_ERROR")


@app.get("/api/journey/operations/{revision}")
async def journey_operation(revision: str,request: Request):
    """Original financial exchange plus labelled reconstruction of virtual card steps."""
    request_id=str(uuid4())
    try:
        ids=request.query_params.getlist("sessionId")
        if not revision.isascii() or not revision.isdigit() or not 1<=len(revision)<=4 or int(revision)<1 or len(ids)!=1 or len(ids[0])!=36 or len(request.query_params)!=1:
            raise ApiError(400,"INVALID_REQUEST")
        return await run_in_threadpool(journey_lab.read,database,ids[0],int(revision))
    except (ApiError,journey.JourneyError,GatewayError,StorageError,SimulatorError) as exc:
        return failure(journey.PROTOCOL,request_id,exc.status,exc.code,getattr(exc,"details",None))
    except Exception:
        return failure(journey.PROTOCOL,request_id,500,"INTERNAL_ERROR")


async def journey_process(request,model):
    request_id=str(uuid4());protocol=journey.PROTOCOL
    try:
        if request.query_params:raise ApiError(400,"INVALID_REQUEST")
        payload=await parse_request(request,model)
        if model is JourneyPrepare:
            data=await run_in_threadpool(journey_lab.prepare,database,payload,validate_journey_gateway)
            audit_event(protocol,request_id,"JOURNEY_"+data["status"],200)
        elif model is JourneySend:
            data=await run_in_threadpool(journey_lab.send,database,payload.sessionId,payload.journeyId,
                                        validate_journey_gateway,request_id)
            # Financial audit is committed atomically by Gateway.send.
            console_audit(protocol,request_id,("REPLAY_" if data["replayed"] else "DECISION_")+data["decision"]["responseCode"],200)
        else:
            data=await run_in_threadpool(journey_lab.replay,database,payload.sessionId,payload.revision,
                                        validate_journey_gateway,request_id)
            console_audit(protocol,request_id,"REPLAY_"+data["decision"]["responseCode"],200)
        return JSONResponse(data|{"requestId":request_id})
    except (ApiError,journey.JourneyError,GatewayError,StorageError,SimulatorError,smartcard.CardError,contactless.ContactlessError) as exc:
        return failure(protocol,request_id,exc.status,exc.code,getattr(exc,"details",None))
    except (BusinessError,iso8583_codec.CodecError,emv_tlv.EMVError) as exc:
        return failure(protocol,request_id,400,exc.code)
    except Exception:
        return failure(protocol,request_id,500,"INTERNAL_ERROR")


@app.post("/api/journey/prepare")
async def journey_prepare(request: Request):
    """Execute virtual card steps and prepare immutable NEXO/DE55 draft, no payment."""
    return await journey_process(request,JourneyPrepare)


@app.post("/api/journey/send")
async def journey_send(request: Request):
    """Explicitly send the exact prepared purchase through the existing gateway."""
    return await journey_process(request,JourneySend)


@app.post("/api/journey/replay")
async def journey_replay(request: Request):
    """Replay the original persisted purchase without another financial effect."""
    return await journey_process(request,JourneyReplay)


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    for path, model in [("/api/journey/prepare",JourneyPrepare),("/api/journey/send",JourneySend),("/api/journey/replay",JourneyReplay),("/api/contactless/session",CLCreate),("/api/contactless/prepare",CLPrepare),("/api/contactless/rf/exchange",CLRfExchange),("/api/contactless/apdu/exchange",CLApduExchange),("/api/contactless/reset",CardRevision),("/api/smartcard/atr/decode",ATRDecode),("/api/smartcard/apdu/decode",APDUDecode),("/api/smartcard/session",CardEmpty),("/api/smartcard/prepare",CardPrepare),("/api/smartcard/exchange",CardExchange),("/api/smartcard/reset",CardRevision),("/api/emv/decode",EMVDecode),("/api/emv/encode",EMVEncode),("/api/emv/example",EMVExample),("/api/gateway",GatewayRequest), ("/api/nexo/sale", NexoRequest), ("/api/iso20022/pain001", IsoRequest), ("/api/nexo/retailer", RetailerEnvelope), ("/api/iso20022/flow/pain001",IsoRequest), ("/api/iso20022/flow/{flow_id}/advance",IsoAdvance), ("/api/scenarios/run",CampaignRequest), ("/api/iso8583/encode", ISO8583Encode), ("/api/iso8583/decode", ISO8583Decode), ("/api/iso8583/simulator/prepare", ISO8583Prepare), ("/api/iso8583/simulator/send", ISO8583Send), ("/api/iso8583/simulator/reset", ISO8583Reset), ("/api/iso8583/simulator/expire", ISO8583Expire)]:
        obj = model.model_json_schema(ref_template="#/components/schemas/{model}")
        components.update(obj.pop("$defs", {}))
        components[model.__name__] = obj
        op = schema["paths"][path]["post"]
        op["requestBody"] = {"required": True, "content": {"application/json": {
            "schema": {"$ref": f"#/components/schemas/{model.__name__}"}}}}
        for status in ("400", "413", "415", "500", "503"):
            op["responses"][status] = {"description": MESSAGES.get("INTERNAL_ERROR") if status == "500" else
                                                   {"400":"Requête rejetée","413":"Taille excessive","415":"Type non pris en charge","503":"Validateur indisponible"}[status]}
    for path,body in [("/api/smartcard/atr/decode",{"hex":smartcard.ATR}),
                      ("/api/smartcard/apdu/decode",{"hex":smartcard.command(0,0xA4,4,0,bytes.fromhex(smartcard.AID))}),
                      ("/api/smartcard/session",{})]:
        schema["paths"][path]["post"]["requestBody"]["content"]["application/json"]["example"]=body
    for path in ("/api/smartcard/prepare","/api/smartcard/exchange","/api/smartcard/reset"):
        schema["paths"][path]["post"]["responses"]["409"]={"description":"Révision obsolète, limite ou état incorrect"}
        schema["paths"][path]["post"]["responses"]["404"]={"description":"Session virtuelle introuvable"}
    schema["paths"]["/api/smartcard/exchange"]["post"]["responses"]["200"]={"description":"R-APDU, SW1/SW2 et état virtuel ; un SW différent de 9000 peut être une réponse normale du simulateur."}
    schema["paths"]["/api/smartcard/session"]["get"]["parameters"]=[{"name":"sessionId","in":"query","required":True,"schema":{"type":"string","format":"uuid"}}]
    schema["paths"]["/api/contactless/session"]["post"]["requestBody"]["content"]["application/json"]["example"]={"mode":"single"}
    for path in ("/api/contactless/prepare","/api/contactless/rf/exchange","/api/contactless/apdu/exchange","/api/contactless/reset"):
        schema["paths"][path]["post"]["responses"]["409"]={"description":"Révision obsolète, limite ou état incorrect"}
        schema["paths"][path]["post"]["responses"]["404"]={"description":"Champ virtuel introuvable"}
    schema["paths"]["/api/contactless/rf/exchange"]["post"]["responses"]["200"]={"description":"Résultat RF logique : OK, collision, aucune réponse ou erreur de trame."}
    schema["paths"]["/api/contactless/apdu/exchange"]["post"]["responses"]["200"]={"description":"Résultat APDU logique, sans trame ISO-DEP ; SW ou lien non activé."}
    schema["paths"]["/api/contactless/session"]["get"]["parameters"]=[{"name":"sessionId","in":"query","required":True,"schema":{"type":"string","format":"uuid"}}]
    for status in ("400","404","500"):
        schema["paths"]["/api/contactless/session"]["get"]["responses"][status]={"description":"Champ indisponible"}
    for path in ("/api/journey/prepare","/api/journey/send","/api/journey/replay"):
        schema["paths"][path]["post"]["responses"]["409"]={"description":"Session changée, parcours interrompu ou référence en conflit"}
        schema["paths"][path]["post"]["responses"]["404"]={"description":"Brouillon ou décision introuvable"}
    schema["paths"]["/api/journey/prepare"]["post"]["responses"]["200"]={"description":"Parcours virtuel READY ou BLOCKED, aucun paiement envoyé."}
    schema["paths"]["/api/journey/send"]["post"]["responses"]["200"]={"description":"Décision APPROVED/DECLINED via passerelle, rejeu possible sans nouvel effet."}
    schema["paths"]["/api/journey/replay"]["post"]["responses"]["200"]={"description":"Rejeu exact de la décision conservée."}
    schema["paths"]["/api/journey/operations/{revision}"]["get"]["parameters"].append({"name":"sessionId","in":"query","required":True,"schema":{"type":"string","format":"uuid"}})
    for status in ("400","404","409","500","503"):
        schema["paths"]["/api/journey/operations/{revision}"]["get"]["responses"][status]={"description":"Décision indisponible"}
    sample=emv_tlv.example()
    for path, body in [("/api/emv/decode",{"hex":sample["hex"]}),
                      ("/api/emv/encode",{"elements":[{"tag":t,"value":v} for t,v in sample["tags"].items()]}),
                      ("/api/emv/example",{"amountMinor":"000000010000","currency":"978","tvr":"zero"})]:
        schema["paths"][path]["post"]["requestBody"]["content"]["application/json"]["example"]=body
    gateway_op=schema["paths"]["/api/gateway"]["post"]
    gateway_op["responses"]["200"]={"description":"Décision NEXO et ISO corrélées; approbation ou refus, avec effet unique."}
    gateway_op["responses"]["409"]={"description":"Session, référence ou transition en conflit"}
    gateway_op["responses"]["404"]={"description":"Paiement original introuvable"}
    gateway_read=schema["paths"]["/api/gateway/operations/{revision}"]["get"]
    gateway_read.setdefault("parameters",[]).append({"name":"sessionId","in":"query","required":True,"schema":{"type":"string","format":"uuid"}})
    for status in ("400","404","409","503"):
        gateway_read["responses"][status]={"description":"Décision indisponible"}
    schema["paths"]["/api/iso8583/encode"]["post"]["requestBody"]["content"]["application/json"]["example"]=iso8583_codec.example("0100")
    schema["paths"]["/api/iso8583/decode"]["post"]["requestBody"]["content"]["application/json"]["example"]={"wire":iso8583_codec.encode(**iso8583_codec.example("0800"))["wire"]}
    for action in ("prepare","send","reset","expire"):
        op=schema["paths"]["/api/iso8583/simulator/"+action]["post"]
        op["responses"]["409"]={"description":"Session changée, référence en conflit ou capacité atteinte"}
    schema["paths"]["/api/iso8583/simulator/expire"]["post"]["responses"]["404"]={"description":"Réservation introuvable"}
    schema["paths"]["/api/iso8583/simulator/send"]["post"]["responses"]["200"]={"description":"Décision simulée; DE39=00 ou code de refus. HTTP 200 ne signifie pas une approbation."}
    saved_op=schema["paths"]["/api/iso8583/simulator/operations/{revision}"]["get"]
    saved_op.setdefault("parameters",[]).append({"name":"sessionId","in":"query","required":True,
        "schema":{"type":"string","format":"uuid"},"description":"Identifiant de la session ISO 8583 active"})
    for status in ("400","404","409","503"):
        saved_op["responses"][status]={"description":"Décision indisponible"}
    dashboard_op = schema["paths"]["/api/dashboard"]["get"]
    dashboard_op["parameters"]=[{"name":"days","in":"query","required":False,
        "schema":{"type":"integer","enum":[7,30],"default":7},
        "description":"Période de la série quotidienne (UTC) ; autres indicateurs cumulés."}]
    dashboard_op["responses"]["400"]={"description":"Période invalide"}
    dashboard_op["responses"]["503"]={"description":"Stockage indisponible"}
    campaign_op = schema["paths"]["/api/scenarios/run"]["post"]
    campaign_op["requestBody"]["content"]["application/json"]["examples"]={
        "subset":{"summary":"Campagne ciblée","value":{"scenarioIds":["NEX-06","ISO-01","ISO-07"]}}}
    campaign_op["responses"]["200"]={"description":"Rapport de campagne (PASS/FAIL ; échecs métier attendus possibles)"}
    campaign_op["responses"]["409"]={"description":"Une campagne est déjà en cours"}
    campaign_op["responses"]["503"]={"description":"Processus de campagne indisponible ou délai dépassé"}
    retailer_op = schema["paths"]["/api/nexo/retailer"]["post"]
    retailer_op["parameters"] = [{"name":"scenario","in":"query","required":False,
        "description":"Extension locale : scénario de paiement; approved pour les autres catégories.",
        "schema":{"type":"string","enum":sorted(SCENARIOS),"default":"approved"}}]
    retailer_op["requestBody"]["content"]["application/json"]["examples"] = {
        "payment": {"summary":"Paiement fictif (nouveau ServiceID pour une nouvelle vente)",
          "value":{"SaleToPOIRequest":{"MessageHeader":{"ProtocolVersion":"3.1",
          "MessageClass":"Service","MessageCategory":"Payment","MessageType":"Request",
          "ServiceID":"PAY001","SaleID":"DEMO-SALE","POIID":"DEMO-POI"},
          "PaymentRequest":{"SaleData":{"SaleTransactionID":{"TransactionID":"TX-DEMO001",
          "TimeStamp":"2026-05-06T14:30:00Z"}},
          "PaymentTransaction":{"AmountsReq":{"Currency":"EUR","RequestedAmount":"25.50"}},
          "PaymentData":{"PaymentType":"Normal"}}}}}}
    retailer_op["responses"]["409"] = {"description":"Identifiant déjà utilisé avec conflit"}
    retailer_op["responses"]["504"] = {"description":"Perte simulée de la réponse après approbation"}
    iso_submit=schema["paths"]["/api/iso20022/flow/pain001"]["post"]
    iso_submit["parameters"]=[{"name":"scenario","in":"query","required":False,
        "schema":{"type":"string","enum":sorted(ISO_SCENARIOS),"default":"accept"}}]
    iso_submit["requestBody"]["content"]["application/json"]["examples"]={
        "transfer":{"summary":"Virement fictif de 100 EUR (nouveaux identifiants pour un nouveau lot)",
        "value":{"CstmrCdtTrfInitn":{
            "GrpHdr":{"MsgId":"DEMO-MSG-SWAGGER","CreDtTm":"2026-12-27T15:00:00Z",
                      "NbOfTxs":1,"CtrlSum":"100.00","InitgPty":{"Nm":"DEMO CLIENT A"}},
            "PmtInf":{"PmtInfId":"DEMO-PMT-SWAGGER","PmtMtd":"TRF","NbOfTxs":1,"CtrlSum":"100.00",
                      "Dbtr":{"Nm":"DEMO CLIENT A"},"DbtrAcct":{"Id":{"IBAN":ISO_ACCOUNTS["DEMO-A"]}},
                      "CdtTrfTxInf":{"PmtId":{"InstrId":"DEMO-I-SWAGGER","EndToEndId":"DEMO-E-SWAGGER"},
                      "Amt":{"InstdAmt":{"@Ccy":"EUR","#text":"100.00"}},"Cdtr":{"Nm":"DEMO CLIENT B"},
                      "CdtrAcct":{"Id":{"IBAN":ISO_ACCOUNTS["DEMO-B"]}}}}}}}}
    schema["paths"]["/api/iso20022/flow/{flow_id}/advance"]["post"]["requestBody"]["content"]["application/json"]["examples"]={
        "dispatch":{"value":{"ActionID":"DEMO-ACT-DISPATCH","Action":"dispatch"}},
        "settle":{"value":{"ActionID":"DEMO-ACT-SETTLE","Action":"settle"}}}
    iso_submit["responses"]["409"]={"description":"Identifiant de message ou de transaction en conflit"}
    for path in ("/api/iso20022/flow/{flow_id}/advance","/api/iso20022/flow/{flow_id}","/api/iso20022/flow/statements/{account_id}"):
        operation=schema["paths"][path]["post" if path.endswith("/advance") else "get"]
        operation["responses"]["404"]={"description":"Cycle ou compte démo introuvable"}
        if path.endswith("/advance"): operation["responses"]["409"]={"description":"Action ou transition en conflit"}
    for path, methods in schema["paths"].items():
        if path.startswith("/api/"):
            for operation in methods.values():
                operation.setdefault("responses", {})["403"] = {"description":"Hôte non local ou origine navigateur interdite"}
    app.openapi_schema = schema
    return schema

app.openapi = custom_openapi

if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8001, access_log=False)
