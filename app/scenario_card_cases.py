"""Release 3.0.0: card/gateway/EMV/journey regression cases using the isolated ASGI API."""
CARD="/api/iso8583/simulator"
GATEWAY="/api/gateway"
JOURNEY="/api/journey"
EMV="/api/emv"

def active(state):
    return next(x for x in state["cards"] if x["cardId"]=="DEMO-ACTIVE")

async def card_send(c,sid,mti,**fields):
    p=await c.send("POST",CARD+"/prepare",json={"sessionId":sid,"mti":mti,**fields})
    return await c.send("POST",CARD+"/send",json={"sessionId":sid,"wire":p["request"]["wire"]})

async def card_lifecycle(c):
    starting=await c.send("GET",CARD);sid=starting["sessionId"]
    c.eq("Solde initial","500.00",active(starting)["posted"])
    hold=await card_send(c,sid,"0100",cardId="DEMO-ACTIVE",amount="100")
    c.eq("Autorisation DE39","00",hold["responseCode"],fatal=True)
    c.eq("MTI réponse","0110",hold["response"]["mti"])
    c.eq("Réservé après autorisation","100.00",hold["after"]["reserved"])
    c.eq("Comptable inchangé","500.00",hold["after"]["posted"])
    capture=await card_send(c,sid,"0200",originalRrn=hold["transaction"]["rrn"],linkedAction="capture",amount="80")
    c.eq("Capture acceptée","00",capture["responseCode"],fatal=True)
    c.eq("Montant débité","420.00",capture["after"]["posted"])
    c.eq("Réservation entièrement libérée","0.00",capture["after"]["reserved"])
    c.eq("Référence originale DE90",hold["transaction"]["originalData"],capture["request"]["fields"]["90"])
    refund=await card_send(c,sid,"0200",originalRrn=capture["transaction"]["rrn"],linkedAction="refund",amount="25")
    c.eq("Remboursement accepté","00",refund["responseCode"])
    c.eq("Solde après remboursement","445.00",refund["after"]["posted"])
    c.eq("Reste remboursable","55.00",refund["originalTransaction"]["remainingRefundable"])
    await c.count("iso8583_operations",3)

async def gateway_overrefund(c):
    # Local import avoids a cyclic dependency while catalog handlers are loaded.
    from app.scenario_cases import payment,reversal
    sid=(await c.send("GET",GATEWAY))["sessionId"]
    p={"sessionId":sid,"cardId":"DEMO-ACTIVE","nexo":payment(amount="100")}
    d=await c.send("POST",GATEWAY,json=p)
    iso=d["iso8583"]
    c.eq("Achat accepté","00",iso["responseCode"],fatal=True)
    c.eq("Solde après achat","400.00",iso["after"]["posted"])
    c.eq("RRN corrélé",iso["request"]["fields"]["37"],d["correlation"]["rrn"])
    poi=d["correlation"]["poiTransactionId"]
    r={"sessionId":sid,"nexo":reversal(poi,amount="25")}
    refund=await c.send("POST",GATEWAY,json=r)
    c.eq("Remboursement accepté","00",refund["iso8583"]["responseCode"],fatal=True)
    excess=await c.send("POST",GATEWAY,json={"sessionId":sid,"nexo":reversal(poi,"R2","100")})
    c.eq("Refus intégral","13",excess["iso8583"]["responseCode"])
    c.eq("Motif","REFUND_EXCEEDS_BALANCE",excess["iso8583"]["reason"])
    c.eq("Solde inchangé","425.00",excess["iso8583"]["after"]["posted"])
    c.reopen()
    replay=await c.send("POST",GATEWAY,json=r)
    c.eq("Rejeu durable",True,replay["replayed"])
    c.eq("Solde après rejeu","425.00",active(await c.send("GET",GATEWAY))["posted"])
    await c.count("gateway_operations",3)

async def emv_amount(c):
    e=await c.send("POST",EMV+"/example",json={"amountMinor":"000000010000","currency":"978","tvr":"zero"})
    decoded=await c.send("POST",EMV+"/decode",json={"hex":e["hex"]})
    c.eq("12 tags fictifs",12,len(decoded["tags"]))
    c.eq("9F02","000000010000",decoded["tags"]["9F02"])
    encoded=await c.send("POST",EMV+"/encode",json={"elements":[{"tag":k,"value":v} for k,v in decoded["tags"].items()]})
    c.eq("Round-trip BER-TLV exact",True,encoded["hex"]==e["hex"])
    sid=(await c.send("GET",CARD))["sessionId"]
    body={"sessionId":sid,"mti":"0200","cardId":"DEMO-ACTIVE","amount":"101","emvData":e["hex"]}
    invalid=await c.send("POST",CARD+"/prepare",http=400,json=body)
    c.eq("Refus de cohérence","EMV_DE55_AMOUNT_MISMATCH",invalid["code"])
    await c.count("iso8583_operations",0)
    body["amount"]="100"
    p=await c.send("POST",CARD+"/prepare",json=body)
    d=await c.send("POST",CARD+"/send",json={"sessionId":sid,"wire":p["request"]["wire"]})
    c.eq("Demande cohérente acceptée","00",d["responseCode"])
    c.eq("DE55 identique",True,d["request"]["fields"]["55"]==e["hex"])
    c.eq("Pas de cryptogramme émetteur simulé",False,"55" in d["response"]["fields"])
    c.eq("Solde après achat","400.00",d["after"]["posted"])

def get_step(data,name):
    return next(e for e in data["steps"] if e["name"]==name)

async def journey_decision(c,mode,scenario,code,ending):
    state=await c.send("GET",JOURNEY);sid=state["sessionId"]
    c.eq("Session neuve",0,state["operationCount"])
    c.eq("Solde initial","500.00",active(state)["posted"])
    draft=await c.send("POST",JOURNEY+"/prepare",json={"sessionId":sid,"mode":mode,"cardId":"DEMO-ACTIVE","amount":"100","scenario":scenario})
    c.eq("Préparation sans décision","READY",draft["status"],fatal=True)
    c.eq("Étape carte attendue",True,any(e["name"]==("ATR" if mode=="contact" else "SELECT PPSE") for e in draft["steps"]))
    c.eq("DE55 prêt",True,draft["emv"]["de55Ready"])
    c.eq("Préparation sans achat",0,(await c.send("GET",JOURNEY))["operationCount"])
    d=await c.send("POST",JOURNEY+"/send",json={"sessionId":sid,"journeyId":draft["journeyId"]})
    c.eq("DE39 attendu",code,d["decision"]["responseCode"],fatal=True)
    c.eq("Résultat NEXO","Success" if code=="00" else "Failure",d["decision"]["nexoResult"])
    c.eq("Solde comptable après décision",ending,d["decision"]["after"]["posted"])
    c.eq("Effet original","DEBIT" if code=="00" else "NONE",d["decision"]["effect"])
    c.eq("DE55 transmis",True,get_step(d,"0200")["request"]["fields"]["55"]==draft["emv"]["hex"])
    if code=="51":
        c.eq("Motif forcé","SIMULATED_INSUFFICIENT_FUNDS",d["decision"]["reason"])
        c.eq("Réservé inchangé","0.00",d["decision"]["after"]["reserved"])
    c.reopen()
    before=await c.send("GET",JOURNEY)
    saved=await c.send("GET",JOURNEY+"/operations/"+str(d["revision"]),params={"sessionId":sid})
    c.eq("Lecture seule",True,saved["readOnly"])
    c.eq("Reconstruction carte signalée","RECONSTRUCTED_VIRTUAL",saved["traceSource"])
    c.eq("Même RRN",d["decision"]["correlation"]["rrn"],saved["decision"]["correlation"]["rrn"])
    for name,key in (("0200","request"),("0210","response"),("PaymentRequest","request"),("PaymentResponse","response")):
        c.eq(name+" original intact",True,get_step(saved,name)[key]==get_step(d,name)[key])
    after=await c.send("GET",JOURNEY)
    c.eq("Consultation sans changement",True,before==after)
    replay=await c.send("POST",JOURNEY+"/replay",json={"sessionId":sid,"revision":d["revision"]})
    c.eq("Rejeu reconnu",True,replay["replayed"])
    c.eq("Même code",code,replay["decision"]["responseCode"])
    current=await c.send("GET",JOURNEY)
    c.eq("Une seule décision",1,current["operationCount"])
    c.eq("Solde final",ending,active(current)["posted"])
    await c.count("gateway_operations",1)
    await c.count("iso8583_operations",1)

async def journey_contact(c):
    await journey_decision(c,"contact","normal","00","400.00")

async def journey_contactless_decline(c):
    await journey_decision(c,"contactless","insufficient_funds","51","500.00")

async def journey_blocked(c):
    state=await c.send("GET",JOURNEY);sid=state["sessionId"]
    for mode,reason in (("no_card","NO_CARD"),("collision","COLLISION")):
        draft=await c.send("POST",JOURNEY+"/prepare",json={"sessionId":sid,"mode":mode,"cardId":"DEMO-ACTIVE","amount":"100","scenario":"normal"})
        c.eq("Interruption "+mode,"BLOCKED",draft["status"])
        c.eq("Motif "+mode,reason,draft["blockReason"])
        c.eq("Envoi interdit",False,draft["canSend"])
        blocked=await c.send("POST",JOURNEY+"/send",http=409,json={"sessionId":sid,"journeyId":draft["journeyId"]})
        c.eq("Protection API","JOURNEY_NOT_READY",blocked["code"])
    end=await c.send("GET",JOURNEY)
    c.eq("Aucune décision",0,end["operationCount"])
    c.eq("Solde inchangé","500.00",active(end)["posted"])
    await c.count("iso8583_operations",0)
    await c.count("gateway_operations",0)

HANDLERS={
    "C8583-01":card_lifecycle,"GW-01":gateway_overrefund,"EMV-01":emv_amount,
    "JNY-01":journey_contact,"JNY-02":journey_contactless_decline,"JNY-03":journey_blocked,
}
