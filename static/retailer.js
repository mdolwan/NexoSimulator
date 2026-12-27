/* Contrôles de simulation : pas de PAN, CVV ni données de carte. */
(() => {
    const operation = document.getElementById("retailer-operation");
    const scenario = document.getElementById("retailer-scenario");
    const editor = document.getElementById("retailer-json");
    const reference = document.getElementById("retailer-reference");
    const output = document.getElementById("retailer-response");
    const send = document.getElementById("retailer-send");
    const example = document.getElementById("retailer-example");
    const amount=document.getElementById("retailer-amount");
    const currency=document.getElementById("retailer-currency");
    const moneyControls=document.getElementById("retailer-money-controls");
    const moneyHint=document.getElementById("retailer-money-hint");
    const amountLabel=document.getElementById("retailer-amount-label");
    let last = null, sending=false, dirty=false;
    function setMoneyHint() {
        moneyHint.textContent=dirty
            ?"Montant ou devise modifié : générez un nouveau JSON avant l’envoi."
            :"Le JSON est la requête envoyée. Modifiez le montant du modèle, puis générez le JSON (nouveau ServiceID).";
        moneyHint.classList.toggle("input-warning",dirty);
        send.disabled=sending||dirty;
    }
    function markDirty() {
        dirty=true;setMoneyHint();
    }
    function selectOperation() {
        const op=operation.value;
        if(op==="payment") {amount.value="25.50";currency.value="EUR";}
        else if(op==="refund") {currency.value=last?.currency||"EUR";amount.value=currency.value==="JPY"?"10":"10.00";}
        buildExample();
    }
    function remember(status,identity) {
        last={...identity,state:status?.State||"UNKNOWN (timeout)",poiTxn:status?.POITransactionID||null,
              currency:status?.Currency,amount:status?.RequestedAmount,refunded:status?.RefundedAmount,
              remaining:status?.RemainingRefundableAmount};
    }


    function id() {
        const bytes = new Uint8Array(5);
        crypto.getRandomValues(bytes);
        return Array.from(bytes, x => x.toString(16).padStart(2, "0")).join("").slice(0,10);
    }

    function showReference() {
        reference.textContent = last
            ? "Référence de vente : " + last.ServiceID + " · État : " + last.state +
              (last.poiTxn ? " · POI : " + last.poiTxn : " · POI inconnu — interroger le statut.")+
              (last.amount!==undefined?"\nAchat : "+last.amount+" "+(last.currency||""):"")+
              (last.refunded!==undefined?" · Remboursé : "+last.refunded+" "+(last.currency||""):"")+
              (last.remaining!==undefined?" · Reste remboursable : "+last.remaining+" "+(last.currency||""):"")
            : "Aucune transaction de référence. Commencez par un paiement.";
    }

    function messageRef(sale, poi) {
        return { MessageCategory: "Payment", ServiceID: last ? last.ServiceID : "UNKNOWN",
                 SaleID: sale, POIID: poi };
    }

    function buildExample() {
        const op = operation.value;
        scenario.disabled = op !== "payment";
        moneyControls.hidden=!(op==="payment"||op==="refund");moneyHint.hidden=moneyControls.hidden;
        currency.disabled=op!=="payment";
        amount.disabled=moneyControls.hidden;
        amountLabel.textContent=op==="refund"?"Montant du remboursement":"Montant de l’achat";
        dirty=false;setMoneyHint();
        const amountValue=amount.value.trim().replace(",",".");
        const service = id();
        const sale = op !== "payment" && last ? last.SaleID : "DEMO-SALE";
        const poi = op !== "payment" && last ? last.POIID : "DEMO-POI";
        const category = {payment:"Payment",status:"TransactionStatus",abort:"Abort",
                          cancel:"Reversal",refund:"Reversal"}[op];
        const header = {ProtocolVersion:"3.1", MessageClass:"Service", MessageCategory:category,
                        MessageType:"Request", ServiceID:service, SaleID:sale, POIID:poi};
        const body = { MessageHeader: header };
        if (op === "payment") {
            body.PaymentRequest = {
                SaleData:{SaleTransactionID:{TransactionID:"TX-"+id().toUpperCase(),TimeStamp:new Date().toISOString()}},
                PaymentTransaction:{AmountsReq:{Currency:currency.value,RequestedAmount:amountValue}},
                PaymentData:{PaymentType:"Normal"}
            };
        } else if (op === "status") {
            body.TransactionStatusRequest = { MessageReference:messageRef(sale,poi) };
        } else if (op === "abort") {
            body.AbortRequest = { MessageReference:messageRef(sale,poi), AbortReason:"CashierCancel" };
        } else {
            body.ReversalRequest = {
                OriginalPOITransaction:{POITransactionID:{TransactionID:last && last.poiTxn
                    ? last.poiTxn : "POI-00000000000000000000000000000000"}},
                ReversalReason: op === "cancel" ? "MerchantCancel" : "Refund"
            };
            if (op === "refund") body.ReversalRequest.ReversedAmount = amountValue;
        }
        editor.value = JSON.stringify({SaleToPOIRequest:body},null,2);
        showReference();
    }

    async function sendRequest() {
        if(dirty||sending)return;
        let request;
        try {
            request = JSON.parse(editor.value);
        } catch {
            output.style.display="block"; output.style.color="#ff8585";
            output.textContent="JSON local invalide."; return;
        }
        sending=true; send.disabled=true; example.disabled=true;operation.disabled=true;scenario.disabled=true;amount.disabled=true;currency.disabled=true;
        output.style.display="block"; output.style.color="#eee";
        output.textContent="Validation et traitement du message démo…";
        try {
            const header=request?.SaleToPOIRequest?.MessageHeader;
            const selected=header?.MessageCategory==="Payment"?scenario.value:"approved";
            const response=await fetch("/api/nexo/retailer?scenario="+encodeURIComponent(selected),
                {method:"POST", headers:{"Content-Type":"application/json"}, body:editor.value});
            const data=await response.json();
            const payload=data.SaleToPOIResponse;
            const responseBody=payload?.[header?.MessageCategory+"Response"];
            const status=responseBody?.PaymentStatus;
            const decision=responseBody?.Response?.Result;
            if (header?.MessageCategory==="Payment" && (status || data.code==="SIMULATED_TIMEOUT")) {
                remember(status,{ServiceID:header.ServiceID,SaleID:header.SaleID,POIID:header.POIID});
            } else if (header?.MessageCategory==="TransactionStatus" && status) {
                const ref=request.SaleToPOIRequest.TransactionStatusRequest.MessageReference;
                remember(status,{ServiceID:ref.ServiceID,SaleID:ref.SaleID,POIID:ref.POIID});
            } else if (status && last && status.POITransactionID === last.poiTxn) {
                remember(status,{ServiceID:last.ServiceID,SaleID:last.SaleID,POIID:last.POIID});
            }
            showReference();
            output.style.color=response.ok && decision==="Success" ? "#8bffb1" : "#ffd08b";
            const reversal=request?.SaleToPOIRequest?.ReversalRequest;
            const summary=status
                ? "\nAchat original : "+status.RequestedAmount+" "+status.Currency+
                  (reversal?.ReversalReason==="Refund" ? "\nRemboursement demandé : "+String(reversal.ReversedAmount)+" "+status.Currency:"")+
                  "\nTotal remboursé : "+status.RefundedAmount+" "+status.Currency+
                  "\nSolde remboursable : "+status.RemainingRefundableAmount+" "+status.Currency+"\n"
                : "";
            output.textContent="HTTP "+response.status+(decision ? " · Result: "+decision:"")+
                (data.replayed?" · Réponse rejouée":"")+summary+"\n"+JSON.stringify(data,null,2);
        } catch {
            output.style.color="#ff8585";
            output.textContent="Erreur réseau ou réponse non JSON. Vérifiez le statut de la transaction avant de réessayer.";
        } finally {
            sending=false;example.disabled=false;operation.disabled=false;
            scenario.disabled=operation.value!=="payment";amount.disabled=moneyControls.hidden;
            currency.disabled=operation.value!=="payment";setMoneyHint();
        }
    }

    window.resumeRetailerPayment = row => {
        if(sending) return;
        last={ServiceID:row.ServiceID,SaleID:row.SaleID,POIID:row.POIID,state:row.state,poiTxn:row.poiTransactionId,
              currency:row.currency,amount:row.amount,refunded:row.refunded,remaining:row.remainingRefundable};
        operation.value="status"; buildExample();
        output.textContent="Référence restaurée. Envoyez la requête de statut pour vérifier son état actuel.";
        window.switchTab(document.getElementById("retailer-tab"),"retailer");
    };
    operation.addEventListener("change",selectOperation);
    amount.addEventListener("input",markDirty);
    currency.addEventListener("change",markDirty);
    scenario.addEventListener("change",buildExample);
    example.addEventListener("click",buildExample);
    send.addEventListener("click",sendRequest);
    buildExample();
})();
