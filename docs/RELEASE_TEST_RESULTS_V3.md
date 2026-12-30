# V3.0.0 — Final acceptance report / Bilan de recette

Date: 2026-12-30. Tested on the local Linux development environment, with exclusively fictitious data and isolated temporary SQLite databases. No official certification is implied.

| Check | Result | Scope |
|---|---|---|
| Python regression suite | PASS — 474 tests | API, parsing, business rules, SQLite persistence, migration, backup/restore, replay, virtual card, contactless, journey, campaign and demo |
| Isolated acceptance campaign | PASS — 33/33 scenarios, 751/751 assertions | Catalog 2.0, fresh temporary SQLite database per scenario |
| JavaScript UI logic smoke | PASS | Real local HTTP backend; Node DOM harness, not a graphical browser |
| Historical decision inspection | PASS in UI logic smoke | Approved/declined, immediate dialog, original messages, explicit load/replay, draft preservation, session changed error |
| Prior v3.0.0-alpha.9.1 SQLite compatibility | PASS | A genuine database populated through the Phase 9 corrected application's APIs. Schema 5, integrity and foreign key checks; all 16 tables' rows unchanged after opening with V3.0.0, reading and replaying both historical purchases (00 and 51). The read/replay indicator changes, not the original financial decision. |
| Separate demo seed | PASS | 6 autonomous NEXO payments, 4 ISO 20022 batches (5 transfers), 2 statements, 4 ISO 8583 decisions, 3 gateway decisions and 2 historical journeys; original active DB unchanged; refuses overwrite |
| Real headless Chromium test | NOT RUN locally | Test provided; Chromium executable absent on this machine. A dedicated GitHub Actions job installs Chromium and runs the desktop/mobile journey dialog check. |
| GitHub Actions / Windows / owner browser acceptance | PENDING | Publish after the checks pass on the owner's repository and real browser. |

## Reproduce

From the repository root in an isolated Python environment:

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
python -m app.scenarios --output campaign-report.json
python -m tests.ui_smoke
```

The UI logic check requires Node.js. Optional real-browser test:

```sh
python -m pip install -r requirements-browser.txt
python -m playwright install chromium
python -m tests.journey_browser_smoke
```

On Linux CI, install Chromium with dependencies (`python -m playwright install --with-deps chromium`).

Machine-readable local campaign report: [v3_release_campaign.json](v3_release_campaign.json).
The report records simulation results only; the bundled source contains no active database or real account/card data. The historical compatibility check was performed separately against a temporary prior-version database, not against the owner's personal data.

## Manual acceptance — Parcours de paiement

1. Prepare and send a fictitious purchase with the insufficient funds scenario. Observe DE39 51, NEXO Failure and no new debit.
2. Select **Voir** on 0200, 0210 and PaymentResponse: the dialog shows the selected step immediately.
3. Scroll to the history and choose **Consulter**: an immediately visible read-only dialog shows the saved decision, original monetary impact, original NEXO / ISO 8583 messages, and correlations.
4. Close the dialog; the active draft is unchanged. Reopen, select **Afficher le parcours et le rejeu**, and verify the timeline scrolls into view.
5. Select **Rejouer la décision conservée**. The historical decision is returned; balance and operation count do not increase.
6. Repeat for an approved contact purchase (00).
7. Validate on Windows/Chrome and a narrow browser viewport. The automatic graphical check is in the GitHub workflow; do not describe the product as certified on the basis of simulation tests.
