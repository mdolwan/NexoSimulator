/* One explicit financial send. Card trace comes from the actual backend labs. */
(() => {
    "use strict";
    const $=n=>document.getElementById("jr-"+n), api="/api/journey", pretty=v=>JSON.stringify(v,null,2);
    let state=null,view=null,busy=false,selectedHistory=null;
    const euro=x=>x==null?"—":x+" EUR";
    const label=(mode)=>state?.modes[mode]||mode;
    function status(text,kind="neutral",detail=""){
        $("status").textContent=text;$("status").className="status-pill state-"+kind;$("detail").textContent=detail;
    }
    function row(parent,values){
        const tr=document.createElement("tr");for(const v of values){const td=document.createElement("td");td.textContent=v??"—";tr.append(td);}
        parent.append(tr);return tr;
    }
    function action(tr,title,handler){
        const td=document.createElement("td"),b=document.createElement("button");
        b.type="button";b.className="secondary-btn";b.textContent=title;b.setAttribute("aria-haspopup","dialog");b.addEventListener("click",handler);td.append(b);tr.append(td);
    }
    function update(){
        for(const id of ["mode","card","amount","scenario","refresh"])$(id).disabled=busy;
        $("prepare").disabled=busy||!state||!$("card").value;
        $("send").disabled=busy||!state||!view?.canSend||view.sessionId!==state.sessionId;
        $("replay").disabled=busy||!state||!view?.canReplay||view.sessionId!==state.sessionId;
        $("load-history").disabled=busy||!state||!selectedHistory||selectedHistory.sessionId!==state.sessionId;
        for(const tr of $("history").children){const b=tr.lastElementChild?.firstElementChild||tr.children[7]?.children[0];if(b)b.disabled=busy||!state;}
    }
    function balances(){
        const c=state?.cards.find(c=>c.cardId===$("card").value);
        for(const key of ["posted","reserved","available"])$(key).textContent=euro(c?.[key]);
        $("count").textContent=state?String(state.operationCount):"—";
    }
    function fillCards(data){
        const previous=$("card").value;$("card").replaceChildren();
        for(const c of data.cards){const o=document.createElement("option");o.value=c.cardId;o.textContent=c.label;$("card").append(o);}
        if(data.cards.some(c=>c.cardId===previous))$("card").value=previous;
        else if(data.cards.length)$("card").value=data.cards[0].cardId;
    }
    function applyState(data){
        const changed=state&&data.sessionId!==state.sessionId;
        state=data;fillCards(data);balances();
        $("session").textContent=(data.networkOnline?"Réseau connecté":"Réseau déconnecté")+" · SQLite";
        $("history").replaceChildren();
        for(const h of data.recent){
            const tr=row($("history"),[h.revision,label(h.mode),euro(h.amount),h.cardId,h.rrn,h.responseCode,h.recordedAt]);
            action(tr,"Consulter",()=>consult(h.revision));
        }
        $("history-status").textContent=data.recent.length?data.recent.length+" décision(s) affichée(s).":"Aucune décision enregistrée pour ce parcours.";
        if(changed||view&&view.sessionId!==data.sessionId){
            selectedHistory=null;render(null);status("Session financière changée","bad","Le brouillon ou la décision de l’ancienne session ne peut plus être envoyé.");
        }
        update();
        return changed;
    }
    function formatMessage(v){
        if(v==null)return "—";
        if(v.wire)return v.wire+"\n\n"+pretty(v);
        if(v.hex)return v.hex+"\n\n"+pretty(v);
        return pretty(v);
    }
    function reasonText(reason){
        return reason==="SIMULATED_INSUFFICIENT_FUNDS"?"Solde insuffisant simulé (51) : aucun débit ni réservation.":
            reason==="INSUFFICIENT_FUNDS"?"Solde disponible insuffisant (51).":reason||"—";
    }
    function originalImpact(d){
        return "Solde comptable : "+euro(d.before?.posted)+" → "+euro(d.after?.posted)+
            " ; réservé : "+euro(d.before?.reserved)+" → "+euro(d.after?.reserved)+
            " ; disponible : "+euro(d.before?.available)+" → "+euro(d.after?.available)+". "+reasonText(d.reason);
    }
    function showStep(e,index){
        $("message-title").textContent=e?"Étape "+(index+1)+" · "+e.protocol+" · "+e.name:"Détails de l’étape";
        $("message-result").textContent=e?e.actor+" · Résultat : "+e.result:"";
        $("message-detail").textContent=e?.detail||"—";
        $("request").textContent=formatMessage(e?.request);$("response").textContent=formatMessage(e?.response);
        const dialog=$("step-dialog");
        if(e&&!dialog.open)dialog.showModal();
        else if(!e&&dialog.open)dialog.close();
    }
    function render(data){
        view=data;
        const d=data?.decision,c=d?.correlation;
        for(const [id,v] of Object.entries({de39:d?.responseCode,nexo:d?.nexoResult,mti:d?d.requestMti+" → "+d.responseMti:null,
                effect:d?.effect,service:c?.serviceId||data?.gatewayRequest?.nexo?.SaleToPOIRequest?.MessageHeader?.ServiceID,
                stan:c?.stan,rrn:c?.rrn,poi:c?.poiTransactionId}))$(id).textContent=v??"—";
        $("source").textContent=data?.traceSource==="RECONSTRUCTED_VIRTUAL"?"Carte reconstruite · finance enregistrée":
            data?"Carte virtuelle exécutée":"—";
        $("impact").textContent=d?(data.replayed?"Rejeu sans nouvel effet. ":data.readOnly?"Lecture seule. ":"")+
            "Impact original — "+originalImpact(d):
            data?.blockReason?"Arrêt avant envoi · "+data.blockReason+" · aucun effet financier.":"Aucune décision enregistrée pour ce parcours.";
        $("timeline").replaceChildren();
        for(const [i,e] of (data?.steps||[]).entries()){
            const tr=row($("timeline"),[i+1,e.actor,e.protocol,e.name,e.result]);
            action(tr,"Voir",()=>showStep(e,i));
        }
        showStep(null);update();
    }
    function describe(data){
        if(data.status==="READY")status("Prêt pour envoi","good","Échanges carte terminés. Le registre financier est inchangé ; envoyez explicitement.");
        else if(data.status==="BLOCKED")status("Parcours interrompu","bad",data.blockReason+" · aucun message financier envoyé.");
        else status((data.readOnly?"Décision conservée · ":data.replayed?"Rejeu · ":"")+data.status+" · DE39 "+data.decision.responseCode,
            data.status==="APPROVED"?"good":"bad",
            data.readOnly?"Lecture seule. Les messages carte sont reconstruits ; la décision financière est originale.":data.replayed?"Aucun nouvel effet financier.":"Décision unique conservée dans SQLite.");
    }
    async function request(path="",body){
        const r=await fetch(api+path,body===undefined?undefined:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
        const data=await r.json();if(!r.ok){const e=new Error(data.detail||"La requête a été rejetée.");e.code=data.code;throw e;}return data;
    }
    async function run(fn,onError){
        if(busy)return;busy=true;update();
        try{await fn();}
        catch(e){
            if(e.code==="ISO8583_SESSION_CHANGED"){
                render(null);try{applyState(await request());}catch(_error){state=null;balances();}
            }
            status(e.code||"Erreur","bad",e.message);
            if(onError)onError(e);
        }finally{busy=false;update();}
    }
    function refresh(){return run(async()=>{
        const changed=applyState(await request());
        if(!view&&!changed)status("Session prête","good","Préparez un parcours fictif.");
    },()=>{
        state=null;balances();$("session").textContent="Session indisponible";
        $("history-status").textContent="Actualisation impossible. Réessayez.";
    });}
    async function refreshAfterDecision(){
        try{applyState(await request());}
        catch(_error){$("session").textContent="Actualisation indisponible · décision conservée";$("posted").textContent="—";$("reserved").textContent="—";$("available").textContent="—";}
    }
    $("close-step").addEventListener("click",()=>$("step-dialog").close());
    $("refresh").addEventListener("click",refresh);
    $("prepare").addEventListener("click",()=>run(async()=>{
        render(null);
        const data=await request("/prepare",{sessionId:state.sessionId,mode:$("mode").value,cardId:$("card").value,
            amount:$("amount").value.trim(),scenario:$("scenario").value});
        render(data);describe(data);
    }));
    $("send").addEventListener("click",()=>run(async()=>{
        if(!view?.canSend)return;
        // On an uncertain transport failure keep the same immutable draft.
        let data;
        try{data=await request("/send",{sessionId:state.sessionId,journeyId:view.journeyId});}
        catch(e){
            if(!e.code||e.code==="INTERNAL_ERROR"){
                status("Résultat incertain","bad","Ne préparez pas un nouvel achat. Réessayez le même envoi ou consultez l’historique avant toute nouvelle demande.");
                return;
            }
            throw e;
        }
        render(data);describe(data);await refreshAfterDecision();
    }));
    $("replay").addEventListener("click",()=>run(async()=>{
        if(!view?.canReplay)return;
        const data=await request("/replay",{sessionId:state.sessionId,revision:view.revision});
        render(data);describe(data);await refreshAfterDecision();
    }));
    function closeHistory(){
        selectedHistory=null;
        if($("history-dialog").open)$("history-dialog").close();
        update();
    }
    $("close-history").addEventListener("click",closeHistory);
    $("history-dialog").addEventListener("close",()=>{if(!$("history-dialog").open)selectedHistory=null;update();});
    function renderHistory(data){
        const d=data.decision,c=d.correlation;
        $("history-title").textContent="Décision conservée · révision "+data.revision;
        $("history-subtitle").textContent=label(data.mode)+" · "+data.cardId+" · "+data.recordedAt;
        $("history-feedback").textContent="Lecture seule : messages financiers originaux. Les échanges carte sont reconstruits à partir du profil virtuel.";
        $("hist-de39").textContent=d.responseCode;
        $("hist-nexo").textContent=d.nexoResult;
        $("hist-amount").textContent=euro(data.amount);
        $("hist-effect").textContent=d.effect;
        $("hist-meta").replaceChildren();
        for(const [k,v] of Object.entries({"RRN":c.rrn,"STAN":c.stan,"ServiceID":c.serviceId,
            "POITransactionID":c.poiTransactionId,"Scénario":data.scenario,"Décision":data.status})){
            const group=document.createElement("div"),dt=document.createElement("dt"),dd=document.createElement("dd");
            dt.textContent=k;dd.textContent=v??"—";group.append(dt,dd);$("hist-meta").append(group);
        }
        $("hist-impact").textContent="Impact original — "+originalImpact(d);
        for(const [id,name,key] of [["iso-request","0200","request"],["iso-response","0210","response"],
            ["nexo-request","PaymentRequest","request"],["nexo-response","PaymentResponse","response"]]){
            const e=data.steps.find(s=>s.name===name);
            $("hist-"+id).textContent=formatMessage(e?.[key]);
        }
        $("hist-draft-note").textContent=view?.canSend?
            "Un brouillon est prêt à être envoyé. Afficher cette décision remplace le brouillon affiché ; vérifiez ses références si son résultat est incertain.":
            "Afficher le parcours charge la chronologie et rend le rejeu disponible. Aucun paiement ne sera envoyé.";
        $("history-details").hidden=false;
    }
    function consult(revision){
        if(busy||!state)return;
        selectedHistory=null;
        $("history-title").textContent="Décision conservée · révision "+revision;
        $("history-subtitle").textContent="";
        $("history-feedback").textContent="Chargement de la décision…";
        $("history-details").hidden=true;
        $("history-dialog").showModal();
        return run(async()=>{
            const data=await request("/operations/"+revision+"?sessionId="+encodeURIComponent(state.sessionId));
            // Closing the modal while loading must not replace the current draft.
            if(!$("history-dialog").open)return;
            selectedHistory=data;renderHistory(data);
            $("history-status").textContent="Révision "+revision+" consultée, sans nouvel effet financier.";
        },e=>{
            selectedHistory=null;
            $("history-feedback").textContent="Consultation impossible : "+e.message;
            $("history-status").textContent="Consultation impossible : "+e.message;
            $("history-details").hidden=true;
        });
    }
    $("load-history").addEventListener("click",()=>{
        if(busy||!state||!selectedHistory||selectedHistory.sessionId!==state.sessionId)return;
        const data=selectedHistory;
        $("mode").value=data.mode;$("card").value=data.cardId;$("amount").value=data.amount;$("scenario").value=data.scenario;
        balances();render(data);describe(data);closeHistory();
        $("result-panel").scrollIntoView({block:"start",behavior:"auto"});
        $("result-panel").focus({preventScroll:true});
    });
    window.closeJourneyDialogs=()=>{closeHistory();showStep(null);};
    for(const id of ["mode","card","amount","scenario"])$(id).addEventListener(id==="amount"?"input":"change",()=>{
        render(null);balances();status("Préparez un nouveau parcours","neutral","Le formulaire modifié ne peut pas envoyer l’ancien brouillon.");
    });
    window.refreshJourney=refresh;update();
})();
