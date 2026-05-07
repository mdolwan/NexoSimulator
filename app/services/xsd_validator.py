# app/services/xsd_validator.py
from lxml import etree
from pathlib import Path
from typing import Tuple, Optional

# Correction du chemin : remonte de 3 niveaux pour atteindre la racine du projet (NexoSimulator)
# Structure : NexoSimulator -> app -> services -> xsd_validator.py
XSD_BASE_PATH = Path(__file__).parent.parent.parent / "schemas"


class XSDValidator:
    """
    Classe de validation des messages XML contre les schémas XSD.
    Utilisée pour assurer la conformité des messages Nexo/ISO20022.
    """
    
    def __init__(self, schema_filename: str):
        """
        Initialise le validateur avec un fichier XSD spécifique.
        """
        self.schema_path = XSD_BASE_PATH / schema_filename
        self.schema: Optional[etree.XMLSchema] = None
        self._load_schema()
    
    def _load_schema(self) -> None:
        """
        Charge et compile le schéma XSD depuis le système de fichiers.
        """
        # Vérification de l'existence du fichier XSD
        if not self.schema_path.exists():
            raise FileNotFoundError(
                f"Schéma XSD introuvable : {self.schema_path}"
            )
        
        # Parsing et compilation du schéma pour validation
        schema_doc = etree.parse(str(self.schema_path))
        self.schema = etree.XMLSchema(schema_doc)
    
    def validate_xml(self, xml_content: str) -> Tuple[bool, Optional[str]]:
        """
        Valide un contenu XML contre le schéma chargé.
        """
        try:
            # Parsing du contenu XML fourni
            xml_doc = etree.fromstring(xml_content.encode('utf-8'))
            
            # Vérification de conformité contre le schéma XSD
            if self.schema is not None and self.schema.validate(xml_doc):
                return True, None
            else:
                # Extraction sécurisée du premier erreur de validation
                error_msg = self.schema.error_log.filter_from_errors()[0].message
                return False, f"Erreur de structure XSD : {error_msg}"
                
        except etree.XMLSyntaxError as e:
            return False, f"Syntaxe XML invalide : {str(e)}"
        except Exception as e:
            return False, "Erreur interne de validation (détails masqués)"