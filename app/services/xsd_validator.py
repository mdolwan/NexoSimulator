"""Validation XSD locale, sans DTD ni accès réseau, erreurs sans données brutes."""
from pathlib import Path
from lxml import etree

XSD_BASE_PATH = Path(__file__).resolve().parents[2] / "schemas"

class XSDValidator:
    def __init__(self, schema_filename: str):
        self.schema_path = XSD_BASE_PATH / schema_filename
        parser = self._parser()
        doc = etree.parse(str(self.schema_path), parser)
        if doc.docinfo.doctype:
            raise ValueError("DTD interdite")
        self.schema = etree.XMLSchema(doc)

    @staticmethod
    def _parser():
        return etree.XMLParser(resolve_entities=False, load_dtd=False,
                               no_network=True, huge_tree=False, recover=False)

    def validate_xml(self, xml_content: str) -> tuple[bool, str | None]:
        try:
            root = etree.fromstring(xml_content.encode("utf-8"), self._parser())
            if root.getroottree().docinfo.doctype:
                return False, "DTD_NOT_ALLOWED"
            self.schema.assertValid(root)
            return True, None
        except (etree.XMLSyntaxError, UnicodeError):
            return False, "INVALID_XML"
        except etree.DocumentInvalid:
            return False, "XSD_VALIDATION_FAILED"
