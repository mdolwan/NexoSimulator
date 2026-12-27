"""Les tests n'ouvrent jamais la base du développeur."""
import os
from tempfile import TemporaryDirectory
from pathlib import Path
_tmp=TemporaryDirectory(prefix="nexosim-tests-")
os.environ["NEXOSIM_DB_PATH"]=str(Path(_tmp.name)/"test.sqlite3")
