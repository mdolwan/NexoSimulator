# app/services/converter.py
import xml.etree.ElementTree as ET
from typing import Dict, Any

def json_to_xml(data: Dict[str, Any], root_tag: str = "Request") -> str:
    """
    Convertit un dictionnaire JSON en chaîne XML valide.
    Gère les attributs (@), le contenu texte (#text/#value) et les éléments enfants.
    """
    def _build(parent: ET.Element, content: Any, tag: str):
        if isinstance(content, dict):
            elem = ET.SubElement(parent, tag)
            
            # Extraction du contenu texte principal
            text_val = content.get('#text') or content.get('#value')
            if text_val is not None:
                elem.text = str(text_val)
            
            # Parcours des autres clés pour attributs ou enfants
            for k, v in content.items():
                if k.startswith('@'):
                    # Transformation en attribut XML (ex: @Ccy -> Ccy="EUR")
                    elem.set(k[1:], str(v))
                elif k not in ['#text', '#value']:
                    _build(elem, v, k)
        elif isinstance(content, list):
            for item in content:
                _build(parent, item, tag)
        else:
            ET.SubElement(parent, tag).text = str(content)

    root = ET.Element(root_tag)
    for key, value in data.items():
        _build(root, value, key)
        
    return ET.tostring(root, encoding="unicode")