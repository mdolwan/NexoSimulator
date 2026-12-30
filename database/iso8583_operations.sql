-- Each accepted OR declined decision is durable. A local expiry is also an event,
-- but has no ISO wire, result JSON or replay key. Exact ISO replays insert no new event.
CREATE TABLE iso8583_operations (
  revision INTEGER PRIMARY KEY CHECK(revision>0),
  replay_key TEXT UNIQUE,
  action TEXT NOT NULL CHECK(action IN ('AUTHORIZE','PURCHASE','CAPTURE','REFUND','REVERSAL','NETWORK','EXPIRY')),
  rrn TEXT,
  original_rrn TEXT REFERENCES iso8583_transactions(rrn) DEFERRABLE INITIALLY DEFERRED,
  mti TEXT CHECK(mti IN ('0100','0200','0400','0420','0800')),
  amount_minor INTEGER CHECK(amount_minor>0 AND amount_minor<=999999999999),
  response_code TEXT CHECK(response_code IN ('00','05','12','13','14','51','54','91','96')),
  effect TEXT NOT NULL CHECK(effect IN ('NONE','HOLD','DEBIT','CAPTURE','CREDIT','RELEASE','REVERSAL_CREDIT','NETWORK_ON','NETWORK_OFF')),
  reason TEXT NOT NULL,
  scenario TEXT CHECK(scenario IN ('normal','general_decline','issuer_unavailable','system_error','insufficient_funds')),
  request_wire TEXT,
  response_wire TEXT,
  result_json TEXT,
  result_digest TEXT CHECK(length(result_digest)=64),
  created_at TEXT NOT NULL,
  CHECK((action='EXPIRY' AND replay_key IS NULL AND mti IS NULL AND response_code IS NULL
         AND scenario IS NULL AND request_wire IS NULL AND response_wire IS NULL AND result_json IS NULL
         AND result_digest IS NULL AND rrn IS NOT NULL AND original_rrn=rrn AND amount_minor IS NOT NULL)
        OR
        (action<>'EXPIRY' AND replay_key IS NOT NULL AND mti IS NOT NULL AND response_code IS NOT NULL
         AND scenario IS NOT NULL AND request_wire IS NOT NULL AND response_wire IS NOT NULL
         AND result_json IS NOT NULL AND result_digest IS NOT NULL
         AND ((mti='0800' AND rrn IS NULL AND amount_minor IS NULL)
              OR (mti<>'0800' AND rrn IS NOT NULL AND amount_minor IS NOT NULL))))
) STRICT;
CREATE INDEX idx_iso8583_operations_rrn ON iso8583_operations(rrn,revision);
