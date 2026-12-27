"""Convertisseur JSON -> XML. L'ordre est fourni par les modèles de contrat."""
import re
from decimal import Decimal
from typing import Any
from xml.etree import ElementTree as ET

XML_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")

def _name(value: str) -> str:
    if not isinstance(value, str) or not XML_NAME.fullmatch(value):
        raise ValueError("Nom XML invalide")
    return value

def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        if not value.is_finite() or abs(value.adjusted()) > 100:
            raise ValueError("Nombre XML invalide")
        return format(value, "f")
    if isinstance(value, (str, int, float)):
        return str(value)
    raise ValueError("Valeur XML invalide")

def json_to_xml(data: dict[str, Any], root_tag: str = "Request") -> str:
    if not isinstance(data, dict):
        raise ValueError("Objet JSON attendu")
    def build(parent, tag, content):
        tag = _name(tag)
        if isinstance(content, list):
            for item in content:
                if isinstance(item, list):
                    raise ValueError("Liste imbriquée invalide")
                build(parent, tag, item)
            return
        elem = ET.SubElement(parent, tag)
        if isinstance(content, dict):
            if "#text" in content and "#value" in content:
                raise ValueError("Deux valeurs texte concurrentes")
            for key, value in content.items():
                if key in {"#text", "#value"}:
                    elem.text = _scalar(value)
                elif key.startswith("@"):
                    elem.set(_name(key[1:]), _scalar(value))
                else:
                    build(elem, key, value)
        else:
            elem.text = _scalar(content)
    root = ET.Element(_name(root_tag))
    for key, value in data.items():
        build(root, key, value)
    return ET.tostring(root, encoding="unicode")
