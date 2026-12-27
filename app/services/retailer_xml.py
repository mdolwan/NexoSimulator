"""Projection JSON -> XML à attributs pour le XSD privé du profil Retailer."""
from app.retailer_models import RetailerEnvelope
from app.services.converter import json_to_xml

ATTRIBUTE_ELEMENTS = frozenset({
    "MessageHeader", "SaleTransactionID", "AmountsReq", "PaymentData",
    "MessageReference", "POITransactionID",
})

def retailer_to_xml(payload: RetailerEnvelope) -> str:
    def project(value):
        if isinstance(value, dict):
            return {k: ({"@" + field: val for field, val in v.items()}
                        if k in ATTRIBUTE_ELEMENTS else project(v))
                    for k, v in value.items()}
        return value
    source = payload.model_dump(exclude_none=True)["SaleToPOIRequest"]
    return json_to_xml(project(source), "SaleToPOIRequest")
