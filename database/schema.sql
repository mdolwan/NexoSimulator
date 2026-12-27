-- NexoSimulator : stockage local pédagogique. Montants en unités mineures entières.
CREATE TABLE IF NOT EXISTS db_metadata (
  key TEXT PRIMARY KEY, value TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS nexo_requests (
  poi_id TEXT NOT NULL, sale_id TEXT NOT NULL, service_id TEXT NOT NULL,
  category TEXT NOT NULL CHECK(category IN ('Payment','TransactionStatus','Abort','Reversal')),
  scenario TEXT NOT NULL CHECK(scenario IN ('approved','declined','insufficient_funds','pending','timeout_after_approval')),
  fingerprint TEXT NOT NULL CHECK(length(fingerprint)=64),
  request_json TEXT NOT NULL, response_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY(poi_id,sale_id,service_id)
) STRICT;

CREATE TABLE IF NOT EXISTS nexo_payments (
  poi_transaction_id TEXT PRIMARY KEY,
  poi_id TEXT NOT NULL, sale_id TEXT NOT NULL, service_id TEXT NOT NULL,
  transaction_id TEXT NOT NULL,
  currency TEXT NOT NULL CHECK(currency IN ('EUR','USD','GBP','CHF','CAD','JPY')),
  amount_minor INTEGER NOT NULL CHECK(amount_minor>0),
  refunded_minor INTEGER NOT NULL CHECK(refunded_minor>=0 AND refunded_minor<=amount_minor),
  state TEXT NOT NULL CHECK(state IN ('PENDING','APPROVED','DECLINED','ABORTED','REVERSED','PARTIALLY_REFUNDED','REFUNDED')),
  error TEXT, reason TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  UNIQUE(poi_id,sale_id,service_id),
  UNIQUE(poi_id,sale_id,transaction_id),
  FOREIGN KEY(poi_id,sale_id,service_id) REFERENCES nexo_requests(poi_id,sale_id,service_id),
  CHECK((state='REFUNDED' AND refunded_minor=amount_minor) OR
        (state='PARTIALLY_REFUNDED' AND refunded_minor>0 AND refunded_minor<amount_minor) OR
        (state NOT IN ('REFUNDED','PARTIALLY_REFUNDED') AND refunded_minor=0))
) STRICT;

CREATE TABLE IF NOT EXISTS iso_accounts (
  account_id TEXT PRIMARY KEY CHECK(account_id IN ('DEMO-A','DEMO-B')),
  iban TEXT NOT NULL UNIQUE,
  currency TEXT NOT NULL CHECK(currency='EUR'),
  opening_minor INTEGER NOT NULL CHECK(opening_minor>=0),
  balance_minor INTEGER NOT NULL CHECK(balance_minor>=0),
  created_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS iso_flows (
  flow_id TEXT PRIMARY KEY, msgid TEXT NOT NULL UNIQUE,
  fingerprint TEXT NOT NULL CHECK(length(fingerprint)=64),
  stage TEXT NOT NULL CHECK(stage IN ('ACCEPTED','DISPATCHED','SETTLED','REJECTED','PARTIAL')),
  pacs_id TEXT UNIQUE,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS iso_transfers (
  txid TEXT PRIMARY KEY, uetr TEXT NOT NULL UNIQUE,
  flow_id TEXT NOT NULL REFERENCES iso_flows(flow_id),
  ordinal INTEGER NOT NULL CHECK(ordinal>=0),
  block_id TEXT NOT NULL, instr_id TEXT NOT NULL, e2e TEXT NOT NULL UNIQUE,
  debtor TEXT NOT NULL REFERENCES iso_accounts(iban),
  creditor TEXT NOT NULL REFERENCES iso_accounts(iban),
  debtor_name TEXT NOT NULL, creditor_name TEXT NOT NULL,
  amount_minor INTEGER NOT NULL CHECK(amount_minor>0),
  currency TEXT NOT NULL CHECK(currency='EUR'),
  status TEXT NOT NULL CHECK(status IN ('ACCP','PDNG','ACSC','RJCT')),
  reason TEXT,
  UNIQUE(flow_id,ordinal), UNIQUE(flow_id,instr_id),
  CHECK(debtor<>creditor)
) STRICT;

CREATE TABLE IF NOT EXISTS iso_messages (
  flow_id TEXT NOT NULL REFERENCES iso_flows(flow_id),
  ordinal INTEGER NOT NULL CHECK(ordinal>=0),
  message_id TEXT NOT NULL UNIQUE,
  message_type TEXT NOT NULL CHECK(message_type IN ('pain.001','pain.002','pacs.008','pacs.002','camt.054')),
  reference_version TEXT NOT NULL, profile TEXT NOT NULL CHECK(profile='DEMO_PRIVATE'),
  sender TEXT NOT NULL, receiver TEXT NOT NULL,
  document_json TEXT NOT NULL, xml TEXT NOT NULL, created_at TEXT NOT NULL,
  PRIMARY KEY(flow_id,ordinal)
) STRICT;

CREATE TABLE IF NOT EXISTS iso_actions (
  flow_id TEXT NOT NULL REFERENCES iso_flows(flow_id),
  action_id TEXT NOT NULL,
  action TEXT NOT NULL CHECK(action IN ('dispatch','settle','reject','partial')),
  created_at TEXT NOT NULL,
  PRIMARY KEY(flow_id,action_id)
) STRICT;

CREATE TABLE IF NOT EXISTS iso_ledger_entries (
  entry_id TEXT PRIMARY KEY,
  txid TEXT NOT NULL REFERENCES iso_transfers(txid),
  account TEXT NOT NULL REFERENCES iso_accounts(iban),
  amount_minor INTEGER NOT NULL CHECK(amount_minor>0),
  currency TEXT NOT NULL CHECK(currency='EUR'),
  direction TEXT NOT NULL CHECK(direction IN ('DBIT','CRDT')),
  booking_date TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(txid,direction)
) STRICT;

-- Une écriture doit référencer une transaction réglée et le bon compte/montant.
CREATE TRIGGER IF NOT EXISTS ledger_validate_insert
BEFORE INSERT ON iso_ledger_entries
BEGIN
  SELECT CASE WHEN NOT EXISTS (
    SELECT 1 FROM iso_transfers t
    WHERE t.txid=NEW.txid AND t.status='ACSC' AND t.amount_minor=NEW.amount_minor
      AND ((NEW.direction='DBIT' AND NEW.account=t.debtor)
        OR (NEW.direction='CRDT' AND NEW.account=t.creditor))
  ) THEN RAISE(ABORT,'INVALID_LEDGER_ENTRY') END;
END;

-- Le solde est maintenu par SQLite dans la transaction de règlement.
CREATE TRIGGER IF NOT EXISTS ledger_apply_balance
AFTER INSERT ON iso_ledger_entries
BEGIN
  UPDATE iso_accounts SET balance_minor=balance_minor+
    CASE NEW.direction WHEN 'CRDT' THEN NEW.amount_minor ELSE -NEW.amount_minor END
  WHERE iban=NEW.account;
END;

-- Les écritures postées sont append-only ; aucune correction comptable directe.
CREATE TRIGGER IF NOT EXISTS ledger_no_update BEFORE UPDATE ON iso_ledger_entries
BEGIN SELECT RAISE(ABORT,'LEDGER_APPEND_ONLY'); END;
CREATE TRIGGER IF NOT EXISTS ledger_no_delete BEFORE DELETE ON iso_ledger_entries
BEGIN SELECT RAISE(ABORT,'LEDGER_APPEND_ONLY'); END;

CREATE TABLE IF NOT EXISTS iso_statements (
  message_id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL REFERENCES iso_accounts(account_id),
  opening_minor INTEGER NOT NULL CHECK(opening_minor>=0),
  closing_minor INTEGER NOT NULL CHECK(closing_minor>=0),
  debit_minor INTEGER NOT NULL CHECK(debit_minor>=0),
  credit_minor INTEGER NOT NULL CHECK(credit_minor>=0),
  entry_count INTEGER NOT NULL CHECK(entry_count>=0),
  reference_version TEXT NOT NULL,
  document_json TEXT NOT NULL, xml TEXT NOT NULL, created_at TEXT NOT NULL,
  CHECK(closing_minor=opening_minor+credit_minor-debit_minor)
) STRICT;

CREATE TABLE IF NOT EXISTS audit_events (
  request_id TEXT PRIMARY KEY, occurred_at TEXT NOT NULL,
  protocol TEXT NOT NULL, outcome TEXT NOT NULL,
  http_status INTEGER NOT NULL CHECK(http_status BETWEEN 100 AND 599)
) STRICT;

CREATE INDEX IF NOT EXISTS idx_nexo_payment_updated ON nexo_payments(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_iso_flow_updated ON iso_flows(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_iso_ledger_account ON iso_ledger_entries(account,booking_date,created_at);
CREATE INDEX IF NOT EXISTS idx_iso_statements_account ON iso_statements(account_id,created_at);
CREATE INDEX IF NOT EXISTS idx_audit_occurred ON audit_events(occurred_at DESC);
