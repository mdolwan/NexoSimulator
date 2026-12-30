# NexoSimulator v3.0.0 — Payment simulation and learning lab

**Mohammad OLWAN — local educational portfolio project.**

## What's new since v2.0.0

- ISO 8583: private ASCII codec, bitmaps, authorization/hold, direct purchase, capture, refund, reversal, network and persistent decision replay.
- NEXO / ISO 8583 bridge: correlated ServiceID, POITransactionID, STAN and RRN; one financial ledger, no duplicate debit.
- EMV / BER-TLV: 12 synthetic tags; DE55 construction and amount/currency consistency.
- ISO 7816 / APDU: virtual contact card; ATR and short APDU exchanges.
- ISO 14443 Type A / NFC: virtual selection, anticollision and activation followed by APDU; no physical RF device.
- Integrated journey: contact/contactless purchase or local interruption; genuine simulator decision, trace and durable historical lookup.
- New release UI: **Voir** immediate step details, **Consulter** read-only historical inspector, explicit load and replay, visible errors, simulated insufficient funds (DE39 51).
- Expanded isolated acceptance campaign: 33 scenarios / 751 checks. A separate generated portfolio database now includes V3 decisions.
- SQLite schema 5 retained; earlier schema 1–4 migration remains available. Back up the original DB before upgrading.

## Verification and release

Local checks: see [V3 final acceptance report](RELEASE_TEST_RESULTS_V3.md).
Full user guides: [FR](USER_GUIDE_FR.md), [EN](USER_GUIDE_EN.md), [AR](USER_GUIDE_AR.md).
Remote GitHub Actions (Linux, Windows and Chromium) and owner acceptance must still be completed before publishing the release/tag.

This is a private simplified educational profile, not a certified NEXO, ISO or EMV implementation, not a PCI DSS assessment, and not a production payment system. Use synthetic data only. No real card reader, cryptographic authorization, bank or network connection.

## Suggested publication title

NexoSimulator v3.0.0 — End-to-End Payment Simulation & Virtual Card Lab
