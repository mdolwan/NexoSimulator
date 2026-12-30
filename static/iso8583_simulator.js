/* Le simulateur bancaire est séparé du codec et des opérations NEXO/ISO 20022. */
(() => {
    "use strict";
    const $=id=>document.getElementById("iso8583-sim-"+id);
    const url="/api/iso8583/simulator";
    let session=null,draft=null,busy=false;
    const reasons={
        APPROVED:"Carte et solde vérifiés",SIMULATED_GENERAL_DECLINE:"Refus général simulé",
        ISSUER_UNAVAILABLE:"Émetteur indisponible",SIMULATED_SYSTEM_ERROR:"Erreur système simulée",
        NETWORK_OFFLINE:"Liaison fictive déconnectée",UNSUPPORTED_TRANSACTION:"Opération ou devise non prise en charge (profil moteur)",
        UNKNOWN_CARD:"Carte inconnue du registre",CARD_EXPIRED:"Carte expirée",CARD_BLOCKED:"Carte bloquée",
        DEMO_AMOUNT_LIMIT:"Plafond pédagogique dépassé",INSUFFICIENT_FUNDS:"Solde disponible insuffisant",SIMULATED_INSUFFICIENT_FUNDS:"Solde insuffisant simulé (aucun débit ni réservation)",
        NETWORK_SIGN_ON:"Liaison connectée",NETWORK_SIGN_OFF:"Liaison déconnectée",NETWORK_ECHO:"Echo réussi",
        CAPTURED:"Capture finale : débit et libération du solde réservé",REFUNDED:"Remboursement crédité",
        REVERSED:"Annulation intégrale appliquée",AUTHORIZATION_EXPIRED:"Réservation expirée (événement local)",
        ORIGINAL_NOT_FOUND:"Référence DE90 introuvable",ORIGINAL_CARD_MISMATCH:"Carte différente de l’origine",
        INVALID_TRANSITION:"Transition interdite dans cet état",CAPTURE_EXCEEDS_HOLD:"Capture supérieure à la réservation",
        REFUND_EXCEEDS_BALANCE:"Remboursement supérieur au montant encore remboursable",
        REVERSAL_AMOUNT_MISMATCH:"L’annulation doit porter sur le montant original intégral"
    };
    const actors={TERMINAL:"Terminal",ACQUIRER:"Acquéreur",ISSUER:"Émetteur"};
    const controls=["mti","card","amount","scenario","network-code","original"];
    const states={AUTHORIZED:"Autorisée",CAPTURED:"Capturée",DEBITED:"Débitée",PARTIALLY_REFUNDED:"Partiellement remboursée",
        REFUNDED:"Remboursée",REVERSED:"Annulée",EXPIRED:"Expirée"};
    const actions={AUTHORIZE:"Autorisation",PURCHASE:"Achat direct",CAPTURE:"Capture",REFUND:"Remboursement",
        REVERSAL:"Annulation",NETWORK:"Réseau",EXPIRY:"Expiration"};
    const effects={HOLD:"Réservation",DEBIT:"Débit",CAPTURE:"Débit + libération",CREDIT:"Crédit",RELEASE:"Libération",
        REVERSAL_CREDIT:"Crédit d’annulation",NONE:"Aucun",NETWORK_ON:"Connexion",NETWORK_OFF:"Déconnexion"};
    function status(message,type="neutral"){
        $("status").textContent=message;$("status").className="status-pill state-"+type;
    }
    function clearDecision(){
        $("response").textContent="Envoyez la demande…";$("impact").textContent="Aucune décision.";
        $("trace").replaceChildren();status("En attente");
    }
    function invalidate(){
        draft=null;$("request").textContent="Préparez une nouvelle demande…";clearDecision();update();
    }
    function isLinked(op){return ["capture","refund","0400","0420","expire"].includes(op);}
    function updateOriginals(){
        const op=$("mti").value;
        const eligible=(session?.transactions||[]).filter(t=>
            (op==="capture"||op==="expire")?t.mti==="0100":op==="refund"?t.mti==="0200":true);
        selectOptions($("original"),eligible.map(t=>[t.rrn,t.rrn+" · "+t.cardId+" · "+(states[t.state]||t.state)+" · "+(op==="refund"?t.remainingRefundable+" EUR remboursables":t.amount+" EUR")]));
    }
    function update(){
        const op=$("mti").value,network=op==="0800",linked=isLinked(op),expiry=op==="expire";
        const funds=[...$("scenario").children].find(o=>o.value==="insufficient_funds");
        const allowFunds=op==="0100"||op==="0200";
        if(funds)funds.disabled=!allowFunds;
        if(!allowFunds&&$("scenario").value==="insufficient_funds")$("scenario").value="normal";
        const amountNeeded=!network&&!expiry&&!["0400","0420"].includes(op);
        $("card-wrap").hidden=network||linked;$("amount-wrap").hidden=!amountNeeded;$("network-wrap").hidden=!network;
        $("original-wrap").hidden=!linked;$("scenario-wrap").hidden=expiry;
        const instructions={
            "0100":"0100 réserve le montant : le solde comptable reste inchangé.",
            "0200":"0200 sans DE90 débite directement le solde comptable ; ce n’est pas une capture du 0100.",
            capture:"Capture finale : 0200 lié au 0100 par DE90. Le montant peut être inférieur à la réservation ; le reste est libéré.",
            refund:"0200 · code traitement 200000. Remboursez un débit approuvé, au maximum son reste remboursable.",
            "0400":"Annulation intégrale d’une réservation active ou d’un débit non remboursé. Le montant est repris de l’origine.",
            "0420":"Avis d’annulation : même effet intégral que 0400 dans le profil démo.",
            expire:"Événement local : libère une réservation encore active, sans générer de MTI.",
            "0800":"001 connecte, 002 déconnecte, 301 vérifie la liaison fictive."
        };
        $("help").textContent=instructions[op]||"";
        for(const id of controls)$(id).disabled=busy||!session;
        if(!linked||!$("original").value)$("original").disabled=true;
        $("refresh").disabled=busy;$("reset").disabled=busy||!session;
        $("prepare").hidden=expiry;$("send").hidden=expiry;$("expire").hidden=!expiry;
        $("prepare").disabled=busy||!session||expiry||(linked&&!$("original").value);
        $("send").disabled=busy||!draft||!session||expiry;
        $("expire").disabled=busy||!session||!expiry||!$("original").value;
    }
    function row(parent,values){
        const tr=document.createElement("tr");
        for(const v of values){const td=document.createElement("td");td.textContent=v;tr.appendChild(td);}
        parent.appendChild(tr);
    }
    const currency=v=>v===null?"—":v+" EUR";
    function selectOptions(el,entries){
        const old=el.value;el.replaceChildren();
        for(const [value,label] of entries){const opt=document.createElement("option");opt.value=value;opt.textContent=label;el.appendChild(opt);}
        el.value=entries.some(([v])=>v===old)?old:(entries[0]?.[0]||"");
    }
    function applySession(data){
        if(!session||session.sessionId!==data.sessionId){
            invalidate();
            selectOptions($("card"),data.cards.map(c=>[c.cardId,c.label]));
            selectOptions($("scenario"),data.scenarios.map(s=>[s.id,s.label]));
        }
        session=data;
        $("network").textContent=data.networkOnline?"Connecté":"Déconnecté";
        $("count").textContent=data.processedCount+" / "+data.capacity;
        $("limit").textContent=data.maxAmountEUR+" EUR";
        $("cards").replaceChildren();
        for(const c of data.cards)row($("cards"),[c.label,c.status,currency(c.posted),currency(c.reserved),currency(c.available)]);
        $("state-status").textContent="Session SQLite persistante · révision "+data.revision+" · aucun solde réel.";
        $("transactions").replaceChildren();
        for(const t of data.transactions)row($("transactions"),[t.rrn+" · "+t.cardId,t.mti,states[t.state]||t.state,currency(t.amount),
            t.parentRrn||t.captureRrn||"—",currency(t.reserved),currency(t.captured),currency(t.refunded),currency(t.remainingRefundable)]);
        $("tx-empty").hidden=data.transactions.length>0;
        $("history").replaceChildren();
        for(const h of data.recentOperations){
            const tr=document.createElement("tr");
            for(const v of [actions[h.action]||h.action,h.rrn||"—",h.originalRrn||"—",h.mti||"—",
                currency(h.amount),h.responseCode||"—",effects[h.effect]||h.effect,reasons[h.reason]||h.reason]){
                const td=document.createElement("td");td.textContent=v;tr.appendChild(td);
            }
            const td=document.createElement("td");
            if(h.mti&&h.revision){
                const button=document.createElement("button");button.type="button";button.className="secondary-btn";
                button.textContent="Charger pour rejeu";button.addEventListener("click",()=>loadSaved(h.revision));td.appendChild(button);
            }else td.textContent="—";
            tr.appendChild(td);$("history").appendChild(tr);
        }
        updateOriginals();
    }
    async function request(action,body){
        const res=await fetch(url+action,body===undefined?undefined:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
        const data=await res.json();
        if(!res.ok){
            const err=new Error(data.code||"ERREUR_HTTP");
            err.detail=data.detail||"La requête a été rejetée.";err.code=data.code;err.status=res.status;throw err;
        }
        return data;
    }
    async function refresh(){
        if(busy)return;busy=true;update();
        try{applySession(await request(""));}
        catch(_err){session=null;invalidate();$("state-status").textContent="Session indisponible. Actualisez pour réessayer.";}
        finally{busy=false;update();}
    }
    function describe(message){return "ASCII · "+message.byteLength+" octets\n"+message.wire+"\n\n"+JSON.stringify({mti:message.mti,fields:message.fields,primaryBitmap:message.primaryBitmap,secondaryBitmap:message.secondaryBitmap},null,2);}
    async function reportError(err){
        status("Erreur","bad");
        $("response").textContent=(err.code?err.code+"\n"+err.detail:"Réponse indisponible. Réessayez la même demande pour éviter un nouvel effet.");
        if(err.code==="ISO8583_SESSION_CHANGED"){
            // Never retry a stale prepared message in a new session.
            try{applySession(await request(""));}catch(_error){session=null;invalidate();}
            status("Session modifiée","bad");$("response").textContent="Préparez impérativement une nouvelle demande.";
        }
    }
    async function loadSaved(revision){
        if(busy||!session)return;
        busy=true;update();clearDecision();
        try{
            const data=await request("/operations/"+revision+"?sessionId="+encodeURIComponent(session.sessionId));
            const r=data.decision,f=r.request.fields;
            $("mti").value=r.action==="CAPTURE"?"capture":r.action==="REFUND"?"refund":r.request.mti;
            updateOriginals();
            if(r.originalRrn)$("original").value=r.originalRrn;
            if(f["2"]){const card=session.cards.find(c=>c.demoPan===f["2"]);if(card)$("card").value=card.cardId;}
            if(f["4"]){const n=f["4"];$("amount").value=String(Number(n.slice(0,-2)))+"."+n.slice(-2);}
            if(f["70"])$("network-code").value=f["70"];
            $("scenario").value=r.scenario;
            draft={sessionId:data.sessionId,wire:r.request.wire,scenario:r.scenario};
            $("request").textContent="Demande conservée · "+data.recordedAt+"\n"+describe(r.request);
            $("response").textContent="Réponse originale (lecture seule)\n"+describe(r.response);
            status("Demande chargée pour rejeu");
            $("impact").textContent="Cliquez sur Envoyer au simulateur pour vérifier le rejeu sans effet supplémentaire.";
        }catch(err){draft=null;await reportError(err);}
        finally{busy=false;update();$("status").scrollIntoView({block:"center",behavior:"auto"});}
    }
    async function prepare(){
        if(busy||!session)return;
        invalidate();busy=true;update();status("Préparation…");
        try{
            const op=$("mti").value,mti=["capture","refund"].includes(op)?"0200":op;
            const body={sessionId:session.sessionId,mti};
            if(mti==="0800")body.networkCode=$("network-code").value;
            else if(isLinked(op)){
                body.originalRrn=$("original").value;
                if(["capture","refund"].includes(op)){body.linkedAction=op;body.amount=$("amount").value.trim();}
            }else {body.cardId=$("card").value;body.amount=$("amount").value.trim();}
            const data=await request("/prepare",body);
            draft={sessionId:data.sessionId,wire:data.request.wire,scenario:$("scenario").value};
            $("request").textContent=describe(data.request);status("Prête");
        }catch(err){await reportError(err);}
        finally{busy=false;update();}
    }
    async function send(){
        if(busy||!draft||!session)return;busy=true;update();clearDecision();status("Traitement…");
        try{
            const data=await request("/send",draft);
            applySession(data.session);
            const approved=data.responseCode==="00";
            status("DE39 "+data.responseCode+" · "+data.responseLabel+(data.replayed?" (rejeu)":""),approved?"good":"bad");
            $("response").textContent="HTTP 200 · "+data.decision+" · "+data.reason+"\n\n"+describe(data.response);
            let impact=reasons[data.reason]||data.reason;
            if(data.replayed)impact+=" — Rejeu sans nouvel effet ; chiffres avant/après de la décision originale.";
            if(data.before&&data.after&&data.before.available!==null){
                impact+=" · Comptable : "+currency(data.before.posted)+" → "+currency(data.after.posted)+
                    " · Réservé : "+currency(data.before.reserved)+" → "+currency(data.after.reserved)+
                    " · Disponible : "+currency(data.before.available)+" → "+currency(data.after.available);
            }
            if(data.originalTransaction){
                const t=data.originalTransaction;
                impact+=" · Origine "+t.rrn+" : "+(states[t.state]||t.state)+" · Reste remboursable "+currency(t.remainingRefundable);
            }
            $("impact").textContent=impact;
            $("trace").replaceChildren();
            for(const step of data.trace){
                const li=document.createElement("li"),label=document.createElement("strong"),detail=document.createElement("span");
                label.textContent=actors[step.actor]||step.actor;detail.textContent=step.detail;li.append(label,detail);$("trace").appendChild(li);
            }
        }catch(err){await reportError(err);}
        finally{busy=false;update();}
    }
    async function expire(){
        if(busy||!session||!$("original").value)return;
        if(!window.confirm("Simuler l’expiration de cette autorisation ? La réservation sera libérée."))return;
        busy=true;update();clearDecision();
        try{
            const data=await request("/expire",{sessionId:session.sessionId,originalRrn:$("original").value,confirm:true});
            applySession(data.session);
            $("request").textContent="Événement local : aucun message ISO 8583.";
            $("response").textContent=JSON.stringify(data.transaction,null,2);
            status("Expiration"+(data.replayed?" (rejeu)":""),"good");
            $("impact").textContent=data.transaction.rrn+" · "+(data.replayed?"Expiration déjà effectuée, aucun nouvel effet.":"Réservation libérée : "+currency(data.transaction.amount));
        }catch(err){await reportError(err);}
        finally{busy=false;update();}
    }
    async function reset(){
        if(busy||!session)return;
        if(!window.confirm("Réinitialiser uniquement la session ISO 8583 ? Les réservations, soldes modifiés et décisions ISO 8583 enregistrés seront effacés définitivement de cette base. Les correspondances NEXO / ISO 8583 de la passerelle seront aussi effacées. Les données NEXO Retailer autonome et ISO 20022 seront conservées."))return;
        busy=true;update();
        try{applySession(await request("/reset",{sessionId:session.sessionId,confirm:true}));$("state-status").textContent="Session ISO 8583 réinitialisée.";}
        catch(err){await reportError(err);}
        finally{busy=false;update();}
    }
    for(const id of controls)$(id).addEventListener(id==="amount"?"input":"change",()=>{
        if(id==="mti")updateOriginals();
        invalidate();
    });
    $("prepare").addEventListener("click",prepare);$("send").addEventListener("click",send);
    $("expire").addEventListener("click",expire);
    $("refresh").addEventListener("click",refresh);$("reset").addEventListener("click",reset);
    window.refreshIso8583Simulator=refresh;update();
})();
