# User guide — NexoSimulator 3.0.0 (English)

## 1. What is electronic payment processing?

A point of sale (POS) records a price. A terminal exchanges data with a card. An acquirer serves the merchant and routes the request; an issuer decides for the cardholder. An authorization may hold funds without debiting them, whereas a direct purchase debits in this simulator. Capture consumes an authorization; refund credits a previous purchase; reversal cancels an eligible original operation. Authorization does not mean that interbank clearing or settlement has completed.

NexoSimulator is a local educational simulation with private, simplified profiles. Its standalone Retailer ledger, shared ISO 8583 card/bridge/journey ledger, and ISO 20022 transfer accounts are independent. There is no real bank, card network, reader, NFC radio, EMV cryptographic verification or certification. Never enter real account/card information.

## 2. Start on Windows

Extract into a new folder. Open CMD or PowerShell next to main.py; use Python 3.12.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001 --no-access-log
```

Open http://127.0.0.1:8001/. The application interface is French. Stop it with Ctrl+C. Tests are not needed every time you start, but run them before release. HTTP 200 means the request was technically processed; the business response may still be a decline.

## 3. All thirteen navigation tabs

### Tableau de bord — Dashboard
Monitor daily activity, payment/transfer states, Retailer amounts by currency, simulated settlement balances and recent operations. Actualiser refreshes the snapshot. Shortcuts lead to statements, payment or transfer simulations, and test campaigns. Do not mix currency totals or separate financial ledgers.

### Historique & audit — History and audit
Refresh to view simulated account and card balances, recent Retailer payments, ISO 20022 flows, ISO 8583 transactions and technical events (latest 20 per table). An audit entry shows a technical request ID, protocol, outcome and HTTP status, not the complete business message. Use the payment journey tab for detailed journey history.

### Parcours de paiement — End-to-end payment journey
1. Configure card presentation (contact, contactless, no card or collision), card profile, EUR amount and scenario. The KPIs show current posted, held and available funds, and the number of financial decisions.
2. **Préparer le parcours** executes the virtual-card steps, constructs EMV/DE55 and a NEXO draft only. **Envoyer le paiement** explicitly sends a direct purchase through the shared gateway.
3. Read the financial result: DE39, NEXO result, 0200/0210 and original ledger effect. ServiceID, STAN, RRN and POITransactionID correlate messages. Original before/after amounts are not necessarily the current balance after later transactions.
4. **Voir** opens the selected timeline step immediately: actor/protocol, result, detail and request/response (HEX, ASCII or JSON depending on the step). Close with Fermer or Escape.
5. **Consulter** opens a saved decision in a read-only window with amount, code, reason, references, original balances and expandable original ISO/NEXO request/response panels. Closing it retains the active draft. Reconstructed virtual card steps are explicitly labelled, never presented as a recorded physical trace.
6. **Afficher le parcours et le rejeu** explicitly loads the selected decision into the main timeline and scrolls to the result. **Rejouer la décision conservée** checks exact persistent replay. Neither inspection nor replay creates another debit. No-card/collision stops locally before financial transmission, so it creates no financial decision.

### NEXO Retailer — Standalone POS/terminal
Choose payment, status inquiry, Abort of a pending payment, refund or MerchantCancel. Set the scenario and amount, reference the original payment for follow-up operations. Generate a JSON request with a new ServiceID, then send. Read Response.Result, ErrorCondition, PaymentStatus and RemainingRefundableAmount. Resend the exact same JSON and scenario to test replay rather than generating a new identifier. This ledger is separate from the shared card ledger.

### Atelier ISO 8583 — Card message and financial laboratory
The first section is the acquirer/issuer simulator: choose the operation, card, amount, scenario and/or original transaction; prepare and send. 0100/0110 authorizes a hold; direct 0200/0210 debits; linked 0200 captures or refunds via DE90; 0400/0410 and 0420/0430 reverse eligible originals; 0800/0810 models network management. Expirer la réservation releases an active hold in a confirmed local event. Inspect response, processing trace, transaction states and impact. Charger pour rejeu loads a saved decision and returns to the visible status; explicitly send to replay.

The lower codec section builds and decodes demo ASCII messages. Select an MTI, load an example, edit fields, encode/decode and view the primary/secondary bitmap and data elements. Codec validation alone has no financial effect. It is not an official network packager. Resetting the ISO 8583 session destructively removes its records and the linked gateway/journey history; it retains standalone Retailer and ISO 20022.

### Passerelle NEXO / ISO 8583 — Bridge
Select purchase, refund or cancellation; Nouvelle demande NEXO; Envoyer via la passerelle. Observe ISO request, ISO response and NEXO response plus correlations. Current correlated purchases show remaining refundable amounts. Purchase 100 EUR then refund 25 EUR leaves 75 EUR refundable. A 100 EUR follow-up refund is rejected entirely; no partial refund is silently substituted. Load a saved request for replay and send intentionally. The bridge shares the card ledger and never adds a second debit.

### Atelier EMV / BER-TLV — Synthetic card data
A TLV is Tag (identifier), Length (byte count), Value (content). Build 12 synthetic tags, generate/encode and decode. The table shows offsets, length and values. 9F02 represents amount in minor units; 5F2A is currency (978 for EUR); 9F26 and 9F37 are synthetic constants. The ASCII hex DE55 may be carried in supported ISO 8583 requests. Prepare and send separately, or import into the NEXO bridge. A mismatch between DE4/DE49 and the TLV is rejected before a decision. No real cryptogram generation or verification.

### Atelier ISO 7816 / APDU — Virtual contact card
Create a virtual card and decode the ATR (Answer To Reset: TS, T0, interface bytes, historical bytes, optional TCK). Prepare/send short APDUs in sequence: SELECT application, GPO, READ RECORD and GENERATE AC. Inspect the command, response, SW1/SW2 and ATC. 9000 means an APDU completed successfully, not that a bank approved the payment. The history is volatile. Export the synthetic EMV data; only a separate financial send can affect balances.

### Atelier ISO 14443 / NFC — Virtual Type A radio/selection
Create an empty, one-card or two-card collision field. REQA/ATQA discovers; ANTICOLLISION CL1 and SELECT choose the UID; RATS/ATS activates the logical conversation. This workshop permits collision resolution using prefix commands. Then send SELECT PPSE, SELECT AID, GPO, READ RECORD, GENERATE AC. Inspect RF and APDU histories, BCC and CRC_A (frame integrity only). Export synthetic EMV without financial transmission. It is a logical simulation, not physical RF or a certified contactless kernel.

### Cycle ISO 20022 — Bank transfer lifecycle
Use this for transfers, not cards. Configure an instruction or batch; Soumettre pain.001 (with pain.002 status); Émettre pacs.008; Simuler règlement or select a rejection/partial settlement, with pacs.002. Read transfer lifecycle, generated XML messages, camt.054 notifications and camt.053 account statements. A settled 100 EUR transfer changes fresh A=1,000/B=500 to A=900/B=600. Other stages do not post settled entries. The profile does not implement full SWIFT CBPR+ usage rules.

### Validation NEXO — Validate SaleRequest
Edit the demo JSON and Envoyer et valider. Examine the converted XML, private XSD validation and business-rule checks. XSD validity alone is not business acceptance. This validation does not send a payment.

### Validation ISO — Validate pain.001
Edit the demo transfer JSON and validate. Examine XML and structural/business controls, such as control sum and transfer count. No transfer or financial ledger movement is created: use Cycle ISO 20022 for simulation.

### Campagnes de test — Acceptance campaigns
Catalogue 2.0 contains 33 normal/exception cases. Filter by protocol or category; select cases and run the selection or the full catalogue. The report lists PASS/FAIL/ERROR, expected/observed values, error codes, elapsed time and JSON/CSV downloads. Each scenario invokes the genuine simulator API against its own temporary SQLite database. An expected business refusal can be PASS. This is not official certification.

## 4. Guided exercises

On a fresh database with network online, DEMO-ACTIVE has EUR 500 posted/available.
- Contact and normal scenario, EUR 100: 00/Success/DEBIT, EUR 400 remains. Consulter and replay: same result; one decision, no extra debit.
- Contactless and Solde insuffisant simulé (51), EUR 100: 51/Failure/NONE, still EUR 400 even though funds suffice. This is a deliberately forced issuer refusal.
- Normal scenario on DEMO-LOW (opening EUR 30), EUR 100: genuine *fictional* insufficient balance gives 51. Network and card state can take precedence.
- No card/collision: BLOCKED, no financial decision added.
- ISO 8583 0100 hold EUR 60, capture EUR 40: hold fully released and EUR 40 debited. Refund the debit up to its remaining refundable amount.
- ISO 20022 settled transfer EUR 100: check both account statements.

After an uncertain transmission, inspect the saved identifiers/decisions before creating a new purchase. Exact replay is not a new sale.

## 5. Test, demo and upgrade

The default DB is data/nexosimulator.db. Keep the old folder and a coherent backup when upgrading. Schema 5 is unchanged since 9.1; schema versions 1–4 migrate on opening a copy. Do not open the migrated DB with an older release. Never commit data/ or .venv/.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m app.scenarios --output campaign-report.json
.\.venv\Scripts\python.exe -m app.demo_seed --output data\portfolio_demo.db
```

Commands refuse to overwrite existing output files. To use the separate demo, stop the server, set `$env:NEXOSIM_DB_PATH = "data\portfolio_demo.db"`, start again. The demo has two journey decisions (00 and 51), a partial gateway refund, and an authorization hold; DEMO-ACTIVE EUR 425 posted, 50 held, 375 available. To return to the original database, stop, `Remove-Item Env:NEXOSIM_DB_PATH`, restart.

If the old UI appears, check version 3.0.0, stop the old server and use Ctrl+F5. If the port is occupied, stop the preceding demo process. Optional graphical tests use requirements-browser.txt and Chromium. See README and the GitHub publication guide. Complete owner acceptance and CI before publishing.
