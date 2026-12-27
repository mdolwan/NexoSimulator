"""Sauvegarde cohérente SQLite, même lorsque le simulateur est ouvert."""
import argparse
from pathlib import Path
import sqlite3

from app.storage import Database, StorageError, APPLICATION_ID, SCHEMA_VERSION


def backup(database, output):
    output=Path(output).expanduser().resolve()
    # Réservation exclusive : aucune sauvegarde préexistante ne peut être écrasée.
    try:
        with output.open("xb"):
            pass
    except OSError:
        raise StorageError(503,"BACKUP_DESTINATION_UNAVAILABLE") from None
    source=destination=None
    ok=False
    try:
        source=database.connect()
        if database._identity(source)!=(APPLICATION_ID,SCHEMA_VERSION):
            raise StorageError(503,"DATABASE_SCHEMA_UNSUPPORTED")
        destination=sqlite3.connect(str(output))
        source.backup(destination)
        if destination.execute("PRAGMA quick_check").fetchone()[0]!="ok":
            raise StorageError(503,"DATABASE_INVARIANT_FAILED")
        ok=True
    except (OSError,sqlite3.Error):
        raise StorageError(503,"BACKUP_FAILED") from None
    finally:
        if destination is not None: destination.close()
        if source is not None: source.close()
        if not ok:
            try: output.unlink()
            except OSError: pass
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,help="Nouveau fichier de sauvegarde (ne doit pas exister)")
    args=parser.parse_args()
    try:
        # Ne pas créer de base vide si le fichier source a disparu.
        import os
        from app.storage import BASE,DATABASE_PATH_ENV
        source=Path(os.environ.get(DATABASE_PATH_ENV,BASE/"data"/"nexosimulator.db")).expanduser().resolve()
        if not source.is_file(): raise StorageError()
        backup(Database(source),args.output)
        print("Sauvegarde SQLite terminée.")
    except StorageError as exc:
        parser.exit(1,f"Échec : {exc.code}\n")


if __name__=="__main__":
    main()
