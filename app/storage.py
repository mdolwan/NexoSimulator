"""SQLite : identité du fichier, version de schéma, transactions et lecture sûre."""
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import json
import os
import sqlite3

BASE=Path(__file__).resolve().parents[1]
SCHEMA_PATH=BASE/"database"/"schema.sql"
ISO8583_SCHEMA_PATH=BASE/"database"/"iso8583_schema.sql"
ISO8583_OPERATIONS_PATH=BASE/"database"/"iso8583_operations.sql"
GATEWAY_SCHEMA_PATH=BASE/"database"/"gateway_schema.sql"
DATABASE_PATH_ENV="NEXOSIM_DB_PATH"
APPLICATION_ID=0x4E584F53
SCHEMA_VERSION=5
LEGACY_TABLES=frozenset({"db_metadata","nexo_requests","nexo_payments","iso_accounts","iso_flows",
                  "iso_transfers","iso_messages","iso_actions","iso_ledger_entries","iso_statements","audit_events"})
ISO8583_TABLES=frozenset({"iso8583_session","iso8583_cards","iso8583_transactions","iso8583_operations"})
V2_TABLES=LEGACY_TABLES|ISO8583_TABLES
GATEWAY_TABLES=frozenset({'gateway_operations'})
TABLES=V2_TABLES|GATEWAY_TABLES
TRIGGERS=frozenset({"ledger_validate_insert","ledger_apply_balance","ledger_no_update","ledger_no_delete"})

class StorageError(Exception):
    """Erreur technique sans chemin, SQL ou données brutes dans la réponse."""
    def __init__(self,status=503,code="DATABASE_UNAVAILABLE"):
        self.status,self.code=status,code
        super().__init__(code)

def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")

def minor(value,scale=2):
    d=Decimal(value)
    n=d.scaleb(scale)
    if not n.is_finite() or n!=n.to_integral_value() or not -(2**63)<=n<(2**63):
        raise StorageError(500,"DATABASE_INVARIANT_FAILED")
    return int(n)

def decimal_minor(value,scale=2):
    return Decimal(value).scaleb(-scale)

def money_text(value,scale=2):
    return f"{decimal_minor(value,scale):.{scale}f}"

def dumps(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"),allow_nan=False)

class Database:
    def __init__(self,path=None):
        value=path if path is not None else os.environ.get(DATABASE_PATH_ENV)
        if value is not None and (not str(value).strip() or str(value)==":memory:"):
            raise StorageError()
        self.path=Path(value if value is not None else BASE/"data"/"nexosimulator.db").expanduser().resolve()
        self.ready=False
        self.initialize()

    def connect(self,create=False):
        conn=None
        try:
            if create:
                conn=sqlite3.connect(str(self.path),timeout=10,isolation_level=None)
            else:
                # Ne jamais créer silencieusement une base après sa disparition.
                conn=sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,timeout=10,isolation_level=None)
            conn.row_factory=sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=10000")
            conn.execute("PRAGMA synchronous=FULL")
            return conn
        except sqlite3.Error:
            if conn is not None: conn.close()
            raise StorageError() from None

    @staticmethod
    def _identity(conn):
        return (conn.execute("PRAGMA application_id").fetchone()[0],
                conn.execute("PRAGMA user_version").fetchone()[0])

    @staticmethod
    def _execute_script(conn,script):
        # sqlite3.executescript() can implicitly commit. Execute each complete
        # SQL statement individually, including trigger bodies, under the lock.
        pending=""
        for line in script.splitlines(keepends=True):
            pending+=line
            if sqlite3.complete_statement(pending):
                conn.execute(pending)
                pending=""
        if pending.strip() and not all(not ln.strip() or ln.lstrip().startswith("--") for ln in pending.splitlines()):
            raise StorageError(503,"DATABASE_SCHEMA_UNSUPPORTED")

    def initialize(self):
        from app.services.iso_flow_engine import ACCOUNTS, OPENING
        from app.services.persistent_iso8583 import seed_session, load_engine
        from app.services.gateway import verify_gateway
        conn=None
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            conn=self.connect(create=True)
            # WAL is chosen for genuinely new databases only. Recheck identity
            # after acquiring the write lock; never mutate a foreign database.
            ident,version=self._identity(conn)
            names={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if (ident,version)==(0,0) and not names:
                conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("BEGIN IMMEDIATE")
            ident,version=self._identity(conn)
            names={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            fresh=(ident,version)==(0,0) and not names
            migrating=(ident,version)==(APPLICATION_ID,1)
            migrating_v2=(ident,version)==(APPLICATION_ID,2)
            if fresh:
                self._execute_script(conn,SCHEMA_PATH.read_text(encoding="utf-8"))
                self._execute_script(conn,ISO8583_SCHEMA_PATH.read_text(encoding="utf-8"))
                self._execute_script(conn,ISO8583_OPERATIONS_PATH.read_text(encoding="utf-8"))
                self._execute_script(conn,GATEWAY_SCHEMA_PATH.read_text(encoding="utf-8"))
                conn.execute(f"PRAGMA application_id={APPLICATION_ID}")
                conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            elif migrating:
                self._verify(conn,version=1,tables=LEGACY_TABLES)
                if (ISO8583_TABLES|GATEWAY_TABLES) & names:
                    raise StorageError(503,"DATABASE_SCHEMA_UNSUPPORTED")
                self._execute_script(conn,ISO8583_SCHEMA_PATH.read_text(encoding="utf-8"))
                self._execute_script(conn,ISO8583_OPERATIONS_PATH.read_text(encoding="utf-8"))
                self._execute_script(conn,GATEWAY_SCHEMA_PATH.read_text(encoding="utf-8"))
                conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            elif migrating_v2:
                self._verify(conn,version=2,tables=V2_TABLES)
                if GATEWAY_TABLES & names:
                    raise StorageError(503,"DATABASE_SCHEMA_UNSUPPORTED")
                self._execute_script(conn,GATEWAY_SCHEMA_PATH.read_text(encoding="utf-8"))
                self._upgrade_scenario(conn)
                conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            elif ident==APPLICATION_ID and version in (3,4):
                self._verify(conn,version=version,tables=TABLES)
                self._upgrade_scenario(conn)
                conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            elif (ident,version)!=(APPLICATION_ID,SCHEMA_VERSION):
                raise StorageError(503,"DATABASE_SCHEMA_UNSUPPORTED")
            self._verify(conn)
            stamp=utc_now()
            opening=conn.execute("SELECT value FROM db_metadata WHERE key='opening_date'").fetchone()
            # Seed uniquement à la création ; le solde d'un compte existant n'est jamais réinitialisé.
            count=conn.execute("SELECT count(*) FROM iso_accounts").fetchone()[0]
            if count==0:
                if not fresh or opening is not None or conn.execute("SELECT count(*) FROM iso_flows").fetchone()[0] or conn.execute("SELECT count(*) FROM iso_ledger_entries").fetchone()[0]:
                    raise StorageError(503,"DATABASE_INVARIANT_FAILED")
                conn.execute("INSERT INTO db_metadata(key,value) VALUES('opening_date',?)",(stamp[:10],))
                for aid,iban in ACCOUNTS.items():
                    amount=minor(OPENING[iban])
                    conn.execute("INSERT INTO iso_accounts VALUES(?,?,?,?,?,?)",(aid,iban,"EUR",amount,amount,stamp))
            actual={r["account_id"]:(r["iban"],r["opening_minor"]) for r in conn.execute("SELECT * FROM iso_accounts")}
            expected={aid:(iban,minor(OPENING[iban])) for aid,iban in ACCOUNTS.items()}
            if actual!=expected or (count and opening is None):
                raise StorageError(503,"DATABASE_INVARIANT_FAILED")
            # Vérification des relations et de l'équilibre du journal au démarrage.
            if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise StorageError(503,"DATABASE_INVARIANT_FAILED")
            mismatch=conn.execute("""SELECT t.txid FROM iso_transfers t
                LEFT JOIN iso_ledger_entries e ON e.txid=t.txid GROUP BY t.txid
                HAVING count(e.entry_id) <> CASE t.status WHEN 'ACSC' THEN 2 ELSE 0 END LIMIT 1""").fetchone()
            calculated={iban:amount for iban,amount in expected.values()}
            for e in conn.execute("SELECT * FROM iso_ledger_entries ORDER BY rowid"):
                calculated[e["account"]]+=(e["amount_minor"] if e["direction"]=="CRDT" else -e["amount_minor"])
            balances={r["iban"]:r["balance_minor"] for r in conn.execute("SELECT * FROM iso_accounts")}
            if mismatch is not None or calculated!=balances:
                raise StorageError(503,"DATABASE_INVARIANT_FAILED")
            if fresh or migrating:
                seed_session(conn)
            # Validate the persistent card lab and reconstruct the decisions
            # from the saved journal once on open/migration.
            engine=load_engine(conn,verify_journal=True)
            verify_gateway(conn,engine)
            conn.commit()
            if os.name!="nt":
                try: self.path.chmod(0o600)
                except OSError: pass
            self.ready=True
        except StorageError:
            if conn is not None and conn.in_transaction: conn.rollback()
            raise
        except (OSError,sqlite3.Error):
            if conn is not None and conn.in_transaction: conn.rollback()
            raise StorageError() from None
        finally:
            if conn is not None: conn.close()

    def _upgrade_scenario(self,conn):
        """Expand scenario CHECK; preserve both linked journals under the same lock.
        Foreign keys remain enabled; copy the dependent gateway before dropping it.
        All statements, copies and subsequent journal verification commit together.
        """
        conn.execute("CREATE TEMP TABLE saved_iso AS SELECT * FROM iso8583_operations")
        conn.execute("CREATE TEMP TABLE saved_gateway AS SELECT * FROM gateway_operations")
        conn.execute("DROP TABLE gateway_operations")
        conn.execute("DROP TABLE iso8583_operations")
        self._execute_script(conn,ISO8583_OPERATIONS_PATH.read_text(encoding="utf-8"))
        self._execute_script(conn,GATEWAY_SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO iso8583_operations SELECT * FROM saved_iso ORDER BY revision")
        conn.execute("INSERT INTO gateway_operations SELECT * FROM saved_gateway ORDER BY revision")
        conn.execute("DROP TABLE saved_iso")
        conn.execute("DROP TABLE saved_gateway")

    def _verify(self,conn,version=SCHEMA_VERSION,tables=TABLES):
        if self._identity(conn)!=(APPLICATION_ID,version):
            raise StorageError(503,"DATABASE_SCHEMA_UNSUPPORTED")
        names={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        triggers={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        if not tables<=names or not TRIGGERS<=triggers:
            raise StorageError(503,"DATABASE_SCHEMA_UNSUPPORTED")
        if conn.execute("PRAGMA quick_check").fetchone()[0]!="ok":
            raise StorageError(503,"DATABASE_INVARIANT_FAILED")

    @contextmanager
    def transaction(self,write=False):
        if not self.ready: raise StorageError()
        conn=self.connect()
        try:
            if self._identity(conn)!=(APPLICATION_ID,SCHEMA_VERSION):
                raise StorageError(503,"DATABASE_SCHEMA_UNSUPPORTED")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except sqlite3.IntegrityError:
            if conn.in_transaction: conn.rollback()
            raise StorageError(500,"DATABASE_INVARIANT_FAILED") from None
        except sqlite3.Error:
            if conn.in_transaction: conn.rollback()
            raise StorageError() from None
        except BaseException:
            if conn.in_transaction: conn.rollback()
            raise
        finally:
            conn.close()

    def health(self):
        try:
            with self.transaction() as conn:
                from app.services.persistent_iso8583 import load_engine
                from app.services.gateway import verify_gateway
                verify_gateway(conn,load_engine(conn))
                return conn.execute("SELECT count(*) FROM iso_accounts").fetchone()[0]==2
        except StorageError:
            return False

    @staticmethod
    def add_audit(conn,protocol,request_id,outcome,status):
        if request_id is None: return
        conn.execute("""INSERT INTO audit_events(request_id,occurred_at,protocol,outcome,http_status)
                     VALUES(?,?,?,?,?) ON CONFLICT(request_id) DO NOTHING""",
                     (request_id,utc_now(),protocol,outcome,status))

    def record_audit(self,protocol,request_id,outcome,status):
        with self.transaction(write=True) as conn:
            self.add_audit(conn,protocol,request_id,outcome,status)

    def overview(self):
        from app.services.business_validator import CURRENCY_SCALE
        from app.services.persistent_iso8583 import load_engine
        from app.services.gateway import verify_gateway
        with self.transaction() as conn:
            verify_gateway(conn,load_engine(conn))
            counts={table:conn.execute("SELECT count(*) FROM "+table).fetchone()[0]
                    for table in sorted(TABLES-{"db_metadata"})}
            accounts=[{"accountId":r["account_id"],"currency":r["currency"],
                       "openingBalance":money_text(r["opening_minor"]),"balance":money_text(r["balance_minor"])}
                      for r in conn.execute("SELECT * FROM iso_accounts ORDER BY account_id")]
            nexo=[]
            for r in conn.execute("SELECT * FROM nexo_payments ORDER BY updated_at DESC LIMIT 20"):
                scale=CURRENCY_SCALE[r["currency"]]
                nexo.append({"poiTransactionId":r["poi_transaction_id"],"POIID":r["poi_id"],
                    "SaleID":r["sale_id"],"ServiceID":r["service_id"],"saleTransactionId":r["transaction_id"],
                    "state":r["state"],"currency":r["currency"],"amount":money_text(r["amount_minor"],scale),
                    "refunded":money_text(r["refunded_minor"],scale),"updatedAt":r["updated_at"]})
            flows=[]
            for r in conn.execute("SELECT * FROM iso_flows ORDER BY updated_at DESC LIMIT 20"):
                amounts=[t[0] for t in conn.execute("SELECT amount_minor FROM iso_transfers WHERE flow_id=?",(r["flow_id"],))]
                flows.append({"flowId":r["flow_id"],"originalMessageId":r["msgid"],"stage":r["stage"],
                              "transactionCount":len(amounts),"requestedAmount":money_text(sum(amounts)),"updatedAt":r["updated_at"]})
            card_balances=[{"cardId":r["card_id"],"label":r["label"],"state":r["state"],
                "posted":money_text(r["posted_minor"]) if r["state"]!="UNKNOWN" else None,
                "reserved":money_text(r["reserved_minor"]) if r["state"]!="UNKNOWN" else None,
                "available":money_text(r["posted_minor"]-r["reserved_minor"]) if r["state"]!="UNKNOWN" else None,
                "currency":"EUR"} for r in conn.execute("SELECT * FROM iso8583_cards ORDER BY card_id")]
            card_transactions=[{"rrn":r["rrn"],"mti":r["mti"],"cardId":r["card_id"],"state":r["state"],
                "amount":money_text(r["amount_minor"]),"refunded":money_text(r["refunded_minor"]),
                "parentRrn":r["parent_rrn"],"updatedAt":r["updated_at"]}
                for r in conn.execute("SELECT * FROM iso8583_transactions ORDER BY created_revision DESC LIMIT 20")]
            return {"schemaVersion":SCHEMA_VERSION,"counts":counts,"accounts":accounts,
                    "recentNexoPayments":nexo,"recentIsoFlows":flows,
                    "iso8583Cards":card_balances,"recentIso8583Transactions":card_transactions,
                    "recentAuditEvents":[dict(r) for r in conn.execute(
                        "SELECT occurred_at,protocol,outcome,http_status,request_id FROM audit_events ORDER BY occurred_at DESC LIMIT 20")]}
