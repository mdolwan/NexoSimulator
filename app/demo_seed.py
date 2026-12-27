"""Crée une NOUVELLE base de présentation exclusivement fictive via l'API ASGI."""
import argparse
import asyncio
import os
from pathlib import Path
import sys
import tempfile

import httpx
from app.db_backup import backup
from app.scenario_cases import NEXO, ISO, payment, reversal, batch
from app.storage import DATABASE_PATH_ENV


class DemoError(Exception):
    pass


def expect(actual, expected):
    if actual != expected:
        raise DemoError("DEMO_EXPECTATION_FAILED")


async def populate(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://localhost", trust_env=False) as client:
        async def send(method, path, **kwargs):
            response = await client.request(method, path, **kwargs)
            expect(response.status_code, 200)
            result = response.json()
            expect(result["simulation"], True)
            return result

        async def retailer(req, scenario="approved"):
            result = await send("POST", NEXO, params={"scenario": scenario}, json=req)
            category = req["SaleToPOIRequest"]["MessageHeader"]["MessageCategory"]
            return result["SaleToPOIResponse"][category+"Response"]["PaymentStatus"]

        first = await retailer(payment("P1", "TX-DEMO-1", "100.00"))
        expect(first["State"], "APPROVED")
        refunded = await retailer(reversal(first["POITransactionID"], "R1"))
        expect(refunded["State"], "PARTIALLY_REFUNDED")
        expect(refunded["RemainingRefundableAmount"], "75.00")
        expect((await retailer(payment("P2", "TX-DEMO-2", "65.00")))["State"], "APPROVED")
        expect((await retailer(payment("P3", "TX-DEMO-3", "30.00"), "declined"))["State"], "DECLINED")
        expect((await retailer(payment("P4", "TX-DEMO-4", "2500", "JPY")))["State"], "APPROVED")
        cancelled = await retailer(payment("P6", "TX-DEMO-6", "20.00"))
        expect((await retailer(reversal(cancelled["POITransactionID"], "R6", None,
                                       "MerchantCancel")))["State"], "REVERSED")
        expect((await retailer(payment("P5", "TX-DEMO-5", "48.00"), "pending"))["State"], "PENDING")

        async def flow(suffix, amounts, action, stage):
            result = await send("POST", ISO+"/pain001", json=batch(amounts, suffix))
            expect(result["stage"], "ACCEPTED")
            if action is None:
                return
            path = ISO+"/"+result["flowId"]+"/advance"
            expect((await send("POST", path, json={"ActionID":"DEMO-DISPATCH","Action":"dispatch"}))["stage"], "DISPATCHED")
            expect((await send("POST", path, json={"ActionID":"DEMO-FINAL","Action":action}))["stage"], stage)

        await flow("SEED1", ("100.00",), "settle", "SETTLED")
        await flow("SEED2", ("100.00","50.00"), "partial", "PARTIAL")
        await flow("SEED3", ("1200.00",), "settle", "REJECTED")
        await flow("SEED4", ("50.00",), None, "ACCEPTED")
        for account in ("DEMO-A", "DEMO-B"):
            await send("GET", ISO+"/statements/"+account)
        result = await send("GET", "/api/storage/overview")
        expect(result["counts"]["nexo_payments"], 6)
        expect(result["counts"]["iso_flows"], 4)
        expect(result["counts"]["iso_transfers"], 5)
        expect([a["balance"] for a in result["accounts"]], ["800.00","700.00"])


def create_demo(output):
    # Le CLI s'exécute dans un processus neuf. Il est interdit de réutiliser un serveur importé.
    if "main" in sys.modules:
        raise DemoError("DEMO_REQUIRES_FRESH_PROCESS")
    output = Path(output).expanduser().absolute()
    if output.exists() or output.is_symlink():
        raise DemoError("DEMO_DESTINATION_EXISTS")
    # Ne jamais créer une démo à l'emplacement de la base configurée, même absente.
    from app.storage import BASE
    original = os.environ.get(DATABASE_PATH_ENV)
    active = Path(original if original is not None else BASE/"data"/"nexosimulator.db").expanduser().resolve()
    if output.resolve() == active:
        raise DemoError("DEMO_DESTINATION_IS_ACTIVE_DATABASE")
    with tempfile.TemporaryDirectory(prefix="nexosim-demo-") as root:
        os.environ[DATABASE_PATH_ENV] = str(Path(root)/"seed.db")
        try:
            import main
            asyncio.run(populate(main.app))
            output.parent.mkdir(parents=True, exist_ok=True)
            return backup(main.database, output)
        finally:
            # Aucun accès à la base configurée avant le changement d'environnement.
            sys.modules.pop("main", None)
            if original is None:
                os.environ.pop(DATABASE_PATH_ENV, None)
            else:
                os.environ[DATABASE_PATH_ENV] = original


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="Nouveau fichier SQLite distinct de la base active")
    args = parser.parse_args()
    try:
        create_demo(args.output)
    except Exception as exc:
        # Pas de chemin utilisateur ni de corps de message dans une erreur.
        print("Échec : "+(str(exc) if isinstance(exc, DemoError) else getattr(exc, "code", "DEMO_CREATION_FAILED")), file=sys.stderr)
        return 1
    print("Démo créée : 6 paiements NEXO, 4 lots ISO (5 virements), 2 relevés.")
    return 0


if __name__ == "__main__":
    sys.exit(cli())
