-- Schema migration 1 -> 2: private ISO 8583 session, independent from previous modules.
-- Executed inside a single BEGIN IMMEDIATE transaction by Database.initialize.

CREATE TABLE iso8583_session (
  singleton INTEGER PRIMARY KEY CHECK(singleton=1),
  session_id TEXT NOT NULL UNIQUE CHECK(length(session_id)=36),
  revision INTEGER NOT NULL CHECK(revision>=0),
  request_counter INTEGER NOT NULL CHECK(request_counter BETWEEN 0 AND 999999),
  authorization_counter INTEGER NOT NULL CHECK(authorization_counter BETWEEN 0 AND 1000),
  network_online INTEGER NOT NULL CHECK(network_online IN (0,1)),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
) STRICT;

CREATE TABLE iso8583_cards (
  card_id TEXT PRIMARY KEY CHECK(card_id IN ('DEMO-ACTIVE','DEMO-LOW','DEMO-EXPIRED','DEMO-BLOCKED','DEMO-UNKNOWN')),
  demo_pan TEXT NOT NULL UNIQUE CHECK(demo_pan IN ('9999990000000001','9999990000000002','9999990000000003','9999990000000004','9999990000000005')),
  label TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('ACTIVE','EXPIRED','BLOCKED','UNKNOWN')),
  opening_minor INTEGER NOT NULL CHECK(opening_minor>=0),
  posted_minor INTEGER NOT NULL CHECK(posted_minor BETWEEN 0 AND opening_minor),
  reserved_minor INTEGER NOT NULL CHECK(reserved_minor BETWEEN 0 AND posted_minor)
) STRICT;

CREATE TABLE iso8583_transactions (
  rrn TEXT PRIMARY KEY CHECK(length(rrn)=12),
  mti TEXT NOT NULL CHECK(mti IN ('0100','0200')),
  original_data TEXT NOT NULL UNIQUE CHECK(length(original_data)=42),
  card_id TEXT NOT NULL REFERENCES iso8583_cards(card_id),
  amount_minor INTEGER NOT NULL CHECK(amount_minor>0 AND amount_minor<=500000),
  authorization_code TEXT NOT NULL CHECK(length(authorization_code)=6),
  state TEXT NOT NULL CHECK(state IN ('AUTHORIZED','CAPTURED','DEBITED','PARTIALLY_REFUNDED','REFUNDED','REVERSED','EXPIRED')),
  parent_rrn TEXT REFERENCES iso8583_transactions(rrn) DEFERRABLE INITIALLY DEFERRED,
  capture_rrn TEXT REFERENCES iso8583_transactions(rrn) DEFERRABLE INITIALLY DEFERRED,
  captured_minor INTEGER NOT NULL CHECK(captured_minor BETWEEN 0 AND amount_minor),
  refunded_minor INTEGER NOT NULL CHECK(refunded_minor BETWEEN 0 AND amount_minor),
  created_revision INTEGER NOT NULL UNIQUE CHECK(created_revision>0),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  CHECK((mti='0100' AND state IN ('AUTHORIZED','CAPTURED','REVERSED','EXPIRED')
         AND parent_rrn IS NULL AND refunded_minor=0
         AND ((state='CAPTURED' AND captured_minor>0 AND capture_rrn IS NOT NULL)
              OR (state<>'CAPTURED' AND captured_minor=0 AND capture_rrn IS NULL)))
        OR
        (mti='0200' AND state IN ('DEBITED','PARTIALLY_REFUNDED','REFUNDED','REVERSED')
         AND captured_minor=0 AND capture_rrn IS NULL
         AND ((state='REFUNDED' AND refunded_minor=amount_minor)
              OR (state='PARTIALLY_REFUNDED' AND refunded_minor>0 AND refunded_minor<amount_minor)
              OR (state IN ('DEBITED','REVERSED') AND refunded_minor=0))))
) STRICT;

CREATE INDEX idx_iso8583_transactions_card ON iso8583_transactions(card_id,created_revision DESC);
