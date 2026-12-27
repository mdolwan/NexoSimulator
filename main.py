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
              description="Simulateur local : profils XSD simplifiés, données fictives uniquement.")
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

SAFE_FIELDS = field_names(NexoRequest) | field_names(IsoRequest) | field_names(RetailerEnvelope) | field_names(IsoAdvance) | field_names(CampaignRequest)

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


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    for path, model in [("/api/nexo/sale", NexoRequest), ("/api/iso20022/pain001", IsoRequest), ("/api/nexo/retailer", RetailerEnvelope), ("/api/iso20022/flow/pain001",IsoRequest), ("/api/iso20022/flow/{flow_id}/advance",IsoAdvance), ("/api/scenarios/run",CampaignRequest)]:
        obj = model.model_json_schema(ref_template="#/components/schemas/{model}")
        components.update(obj.pop("$defs", {}))
        components[model.__name__] = obj
        op = schema["paths"][path]["post"]
        op["requestBody"] = {"required": True, "content": {"application/json": {
            "schema": {"$ref": f"#/components/schemas/{model.__name__}"}}}}
        for status in ("400", "413", "415", "500", "503"):
            op["responses"][status] = {"description": MESSAGES.get("INTERNAL_ERROR") if status == "500" else
                                                   {"400":"Requête rejetée","413":"Taille excessive","415":"Type non pris en charge","503":"Validateur indisponible"}[status]}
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
