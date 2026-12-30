/* Private bridge console. All effects occur at the server, not in this UI. */
(() => {
    "use strict";
    const $=name=>document.getElementById("gateway-"+name),url="/api/gateway";
    let state=null,busy=false;
    const currency=n=>n===null||n===undefined?"—":n+" EUR";
    const pretty=v=>JSON.stringify(v,null,2);
    function status(text,kind="neutral"){$("status").textContent=text;$("status").className="status-pill state-"+kind;}
    function row(parent,values){
        const tr=document.createElement("tr");
        for(const v of values){const td=document.createElement("td");td.textContent=v??"—";tr.append(td);}
        parent.append(tr);return tr;
    }
    function fill(select,items,previous){
        select.replaceChildren();
        for(const [value,label] of items){const o=document.createElement("option");o.value=value;o.textContent=label;select.append(o);}
        if(items.some(([v])=>v===previous))select.value=previous;
        else if(items.length)select.value=items[0][0];
    }
    function update(){
        const op=$("action").value,payment=op==="payment";
        const funds=[...$("scenario").children].find(o=>o.value==="insufficient_funds");
        if(funds)funds.disabled=!payment;
        if(!payment&&$("scenario").value==="insufficient_funds")$("scenario").value="normal";
        $("card-wrap").hidden=!payment;$("emv-wrap").hidden=!payment;$("origin-wrap").hidden=payment;$("amount-wrap").hidden=op==="cancel";
        $("prepare").disabled=busy||!state||(!payment&&!$("origin").value);
        $("send").disabled=busy||!state||!$("json").value.trim();
        $("refresh").disabled=busy;
        for(const id of ["action","scenario","card","amount","origin","json","emv"])$(id).disabled=busy;
    }
    function clearDecision(){
        for(const id of ["service","poi","stan","rrn","mti","result","iso-request","iso-response","nexo-response"])$(id).textContent="—";
        $("de39").textContent="DE39 —";$("impact").textContent="Aucune décision.";$("trace").replaceChildren();
    }
    function invalidate(){
        $("json").value="";clearDecision();status("Préparez une demande");update();
    }
    function applyState(data){
        const changed=state&&state.sessionId!==data.sessionId;state=data;
        if(changed)invalidate();
        $("state").textContent=(data.networkOnline?"Réseau connecté":"Réseau déconnecté")+" · "+data.operationCount+" décision(s) · SQLite";
        $("cards").replaceChildren();
        for(const c of data.cards)row($("cards"),[c.label,c.status,currency(c.posted),currency(c.reserved),currency(c.available)]);
        fill($("card"),data.cards.map(c=>[c.cardId,c.label]),$("card").value);
        const origins=data.payments.filter(p=>p.State!=="DECLINED");
        fill($("origin"),origins.map(p=>[p.POITransactionID,p.rrn+" · "+p.RequestedAmount+" EUR · "+p.State]),$("origin").value);
        $("payments").replaceChildren();
        for(const p of data.payments)row($("payments"),[p.serviceId+" / "+p.rrn,p.POITransactionID,p.cardId,p.State,currency(p.RequestedAmount),currency(p.RefundedAmount),currency(p.RemainingRefundableAmount)]);
        $("history").replaceChildren();
        for(const h of data.recentOperations){
            const tr=row($("history"),[h.action,h.serviceId,h.rrn,h.responseCode]);
            const td=document.createElement("td"),button=document.createElement("button");
            button.type="button";button.className="secondary-btn";button.textContent="Charger pour rejeu";
            button.addEventListener("click",()=>loadSaved(h.revision));td.append(button);tr.append(td);
        }
    }
    async function request(path="",body){
        const response=await fetch(url+path,body===undefined?undefined:{method:"POST",headers:{"Content-Type":"application/json"},body});
        const data=await response.json();
        if(!response.ok){const e=new Error(data.detail||"Erreur HTTP");e.code=data.code;throw e;}
        return data;
    }
    async function refresh(){
        if(busy)return;busy=true;update();
        try{applyState(await request());}
        catch(e){state=null;invalidate();$("state").textContent="Session indisponible";}
        finally{busy=false;update();}
    }
    function prepare(){
        if(busy||!state)return;
        const op=$("action").value,card=$("card").value;
        const id=Array.from(crypto.getRandomValues(new Uint8Array(5)),x=>x.toString(16).padStart(2,"0")).join("");
        const header={ProtocolVersion:"3.1",MessageClass:"Service",MessageCategory:op==="payment"?"Payment":"Reversal",MessageType:"Request",ServiceID:id,SaleID:"DEMO-GATEWAY-SALE",POIID:"DEMO-GATEWAY-POI"};
        const message={MessageHeader:header};
        const payload={sessionId:state.sessionId,scenario:$("scenario").value,nexo:{SaleToPOIRequest:message}};
        const amount=$("amount").value.trim().replace(",",".");
        if(op==="payment"){
            payload.cardId=card;
            if($("emv").value.trim())payload.emvData=$("emv").value.trim();
            message.PaymentRequest={SaleData:{SaleTransactionID:{TransactionID:"TX-"+id.toUpperCase(),TimeStamp:new Date().toISOString()}},PaymentTransaction:{AmountsReq:{Currency:"EUR",RequestedAmount:amount}},PaymentData:{PaymentType:"Normal"}};
        }else{
            const p=state.payments.find(p=>p.POITransactionID===$("origin").value);
            if(!p){status("Paiement original requis","bad");return;}
            header.SaleID=p.saleId;header.POIID=p.poiId;
            message.ReversalRequest={OriginalPOITransaction:{POITransactionID:{TransactionID:p.POITransactionID}},ReversalReason:op==="refund"?"Refund":"MerchantCancel"};
            if(op==="refund")message.ReversalRequest.ReversedAmount=amount;
        }
        $("json").value=pretty(payload);clearDecision();status("Demande prête");update();
    }
    function describe(m){return m.mti+" · ASCII · "+m.byteLength+" octets\n"+m.wire+"\n\n"+pretty({mti:m.mti,fields:m.fields,primaryBitmap:m.primaryBitmap,secondaryBitmap:m.secondaryBitmap});}
    function show(data,reading=false){
        const iso=data.iso8583,c=data.correlation,res=data.nexoResponse.SaleToPOIResponse;
        const r=res[res.MessageHeader.MessageCategory+"Response"].Response;
        $("service").textContent=c.serviceId;$("poi").textContent=c.poiTransactionId;$("stan").textContent=c.stan;$("rrn").textContent=c.rrn;
        $("mti").textContent=iso.request.mti+" → "+iso.response.mti;$("de39").textContent="DE39 "+iso.responseCode;$("result").textContent=r.Result;
        $("iso-request").textContent=describe(iso.request);$("iso-response").textContent=describe(iso.response);
        $("nexo-response").textContent=pretty(data.nexoResponse);
        $("trace").replaceChildren();
        for(const t of [{actor:"POS",detail:"Message NEXO validé."},...iso.trace,{actor:"PASSERELLE",detail:"DE39 "+iso.responseCode+" → NEXO "+r.Result}]){
            const li=document.createElement("li");li.textContent=t.actor+" · "+t.detail;$("trace").append(li);
        }
        status(reading?"Demande conservée":data.replayed?"Rejeu — "+r.Result:r.Result+" · DE39 "+iso.responseCode,r.Result==="Success"?"good":"bad");
        const impact=iso.before&&iso.after?"Solde comptable : "+currency(iso.before.posted)+" → "+currency(iso.after.posted)+". ":"";
        $("impact").textContent=(reading?"Lecture seule. ":data.replayed?"Rejeu sans nouvel effet. ":"")+impact+(reading||data.replayed?"Impact original enregistré ; les soldes actuels figurent ci-dessus.":"Effet : "+iso.effect+".");
    }
    async function loadSaved(revision){
        if(busy||!state)return;busy=true;update();
        try{
            const data=await request("/operations/"+revision+"?sessionId="+encodeURIComponent(state.sessionId));
            const p=data.request, m=p.nexo.SaleToPOIRequest;
            $("scenario").value=p.scenario;$("emv").value=p.emvData||"";
            if(m.PaymentRequest){
                $("action").value="payment";$("card").value=p.cardId;
                $("amount").value=m.PaymentRequest.PaymentTransaction.AmountsReq.RequestedAmount;
            }else{
                $("action").value=m.ReversalRequest.ReversalReason==="Refund"?"refund":"cancel";
                $("origin").value=m.ReversalRequest.OriginalPOITransaction.POITransactionID.TransactionID;
                if(m.ReversalRequest.ReversedAmount!==undefined)$("amount").value=m.ReversalRequest.ReversedAmount;
            }
            $("json").value=pretty(p);show(data,true);
        }catch(e){status(e.code||"Erreur","bad");$("impact").textContent=e.message;}
        finally{busy=false;update();$("status").scrollIntoView({block:"center",behavior:"auto"});}
    }
    async function send(){
        if(busy||!state)return;busy=true;update();status("Transmission…");
        try{
            JSON.parse($("json").value);
            const data=await request("",$("json").value);
            applyState(data.state);show(data);
        }catch(e){
            clearDecision();status(e.code||"Erreur","bad");$("impact").textContent=e.code?e.message:"JSON invalide ou réponse indisponible. Réessayez la même demande.";
            if(e.code==="ISO8583_SESSION_CHANGED"){try{applyState(await request());}catch(_error){state=null;}invalidate();status("Session modifiée","bad");}
        }finally{busy=false;update();}
    }
    for(const id of ["action","scenario","card","origin","amount"]){$(id).addEventListener(id==="amount"?"input":"change",invalidate);}
    $("emv").addEventListener("input",invalidate);
    $("json").addEventListener("input",()=>{clearDecision();status("Demande modifiée");update();});
    $("prepare").addEventListener("click",prepare);$("send").addEventListener("click",send);$("refresh").addEventListener("click",refresh);
    window.useGatewayEmv=(hex,amount)=>{
        $("action").value="payment";$("amount").value=amount;$("emv").value=hex;
        invalidate();status("DE55 importé — préparez la demande");
    };
    window.refreshGateway=refresh;update();
})();
