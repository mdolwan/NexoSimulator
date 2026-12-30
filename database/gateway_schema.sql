-- Schema v3: immutable mapping from a NEXO request to one ISO decision.
-- The card laboratory owns all balances. Reset cascades with the ISO decision.
CREATE TABLE gateway_operations (
  revision INTEGER PRIMARY KEY REFERENCES iso8583_operations(revision) ON DELETE CASCADE,
  sale_id TEXT NOT NULL,
  poi_id TEXT NOT NULL,
  service_id TEXT NOT NULL,
  category TEXT NOT NULL CHECK(category IN ('Payment','Reversal')),
  sale_transaction_id TEXT,
  poi_transaction_id TEXT NOT NULL CHECK(length(poi_transaction_id)=36),
  original_revision INTEGER REFERENCES gateway_operations(revision) ON DELETE CASCADE,
  fingerprint TEXT NOT NULL CHECK(length(fingerprint)=64),
  request_json TEXT NOT NULL,
  response_json TEXT NOT NULL,
  result_digest TEXT NOT NULL CHECK(length(result_digest)=64),
  created_at TEXT NOT NULL,
  UNIQUE(poi_id,sale_id,service_id),
  CHECK((category='Payment' AND sale_transaction_id IS NOT NULL AND original_revision IS NULL)
        OR (category='Reversal' AND sale_transaction_id IS NULL AND original_revision IS NOT NULL AND original_revision<revision))
) STRICT;
CREATE UNIQUE INDEX idx_gateway_sale_tx ON gateway_operations(poi_id,sale_id,sale_transaction_id) WHERE category='Payment';
CREATE UNIQUE INDEX idx_gateway_poi_tx ON gateway_operations(poi_transaction_id) WHERE category='Payment';
