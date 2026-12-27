/* Contrôleur du cycle de paiement pédagogique, sans réseau bancaire. */
(() => {
    const $ = id => document.getElementById(id);
    const base="/api/iso20022/flow";
    const accounts={A:"FR9200000000000000000000100",B:"FR1100000000000000000000200"};
    const controls=["flow-new","flow-submit","flow-dispatch","flow-settle","flow-reject","flow-partial","flow-refresh","flow-statement-a","flow-statement-b"];
    let flow=null, statement=null, docs=[], busy=false, pending=null;
    const id=() => Array.from(crypto.getRandomValues(new Uint8Array(8)),v=>v.toString(16).padStart(2,"0")).join("").toUpperCase();
    const eur=v=>v+" EUR";
    function buttons() {
        for(const name of controls) $(name).disabled=busy;
        $("flow-dispatch").disabled=busy||flow?.stage!=="ACCEPTED";
        for(const name of ["flow-settle","flow-reject","flow-partial"]) $(name).disabled=busy||flow?.stage!=="DISPATCHED";
        $("flow-partial").disabled=$("flow-partial").disabled || (flow?.summary?.transactionCount||0)<2;
        $("flow-refresh").disabled=busy||!flow;
    }
    function sample(){
        const selected=$("flow-example-type").value, tag=id();
        const values=selected==="multiple"?["100.00","50.00"]:selected==="insufficient"?["1200.00"]:["100.00"];
        const total=(values.reduce((sum,v)=>sum+Math.round(Number(v)*100),0)/100).toFixed(2);
        const acct=iban=>({Id:{IBAN:iban}});
        const party=Nm=>({Nm});
        const list=values.map((amount,i)=>({
            PmtId:{InstrId:"DEMO-I-"+tag+"-"+i,EndToEndId:"DEMO-E-"+tag+"-"+i},
            Amt:{InstdAmt:{"@Ccy":"EUR","#text":amount}},Cdtr:party("DEMO CLIENT B"),CdtrAcct:acct(accounts.B)
        }));
        const req={CstmrCdtTrfInitn:{GrpHdr:{MsgId:"DEMO-MSG-"+tag,CreDtTm:new Date().toISOString(),
            NbOfTxs:list.length,CtrlSum:total,InitgPty:party("DEMO CLIENT A")},
            PmtInf:{PmtInfId:"DEMO-PMT-"+tag,PmtMtd:"TRF",NbOfTxs:list.length,CtrlSum:total,
                Dbtr:party("DEMO CLIENT A"),DbtrAcct:acct(accounts.A),CdtTrfTxInf:list}}};
        $("flow-json").value=JSON.stringify(req,null,2); $("flow-error").textContent="";
    }
    function showDoc(){
        const doc=docs[Number($("flow-document").value)];
        $("flow-output").value=doc?($("flow-format").value==="xml"?doc.xml:JSON.stringify(doc.document,null,2)):"";
        $("flow-document-meta").textContent=doc?doc.referenceVersion+" · "+doc.sender+" → "+doc.receiver+" · Profil DEMO privé":"";
        $("flow-download").disabled=!doc;
    }
    function showDocs(selectStatement=false){
        docs=[...(flow?.messages||[]),...(statement?[statement.message]:[])];
        const sel=$("flow-document"); sel.replaceChildren();
        for(const [i,d] of docs.entries()){
            const option=document.createElement("option"); option.value=String(i);
            option.textContent=(i+1)+" · "+d.type+" · "+d.messageId; sel.appendChild(option);
        }
        sel.disabled=!docs.length;
        sel.value=String(Math.max(0,docs.length-1)); showDoc();
    }
    function update(data){
        flow=data; statement=null; $("flow-statement-summary").textContent="Relevé à actualiser après chaque décision.";
        const labels={ACCEPTED:"Lot accepté (ACCP) — pas encore réglé",DISPATCHED:"En attente interbancaire (PDNG)",SETTLED:"Règlement simulé terminé (ACSC)",REJECTED:"Lot rejeté (RJCT)",PARTIAL:"Lot partiellement réglé (PART)"};
        $("flow-status").textContent=labels[data.stage]+" · "+data.originalMessageId+(data.replayed?" · Rejeu sans nouvelle écriture":"");
        for(const [name,key] of [["requested","requestedAmount"],["settled","settledAmount"],["rejected","rejectedAmount"],["open","openAmount"]])
            $("flow-"+name).textContent=eur(data.summary[key]);
        showDocs(); buttons();
    }
    async function request(url,method="GET",body=null){
        busy=true; buttons(); $("flow-error").textContent="";
        try{
            const res=await fetch(url,method==="GET"?{}:{method,headers:{"Content-Type":"application/json"},body});
            const data=await res.json();
            if(!res.ok){$("flow-error").textContent="HTTP "+res.status+" · "+(data.code||"ERREUR")+"\n"+(data.detail||"");return {error:true};}
            return {data};
        }catch{
            $("flow-error").textContent="Réponse indisponible : actualisez le statut ou renvoyez la même commande avant toute nouvelle opération.";
            return {network:true};
        }finally{busy=false;buttons();}
    }
    async function submit(){
        try{JSON.parse($("flow-json").value);}catch{$("flow-error").textContent="JSON invalide.";return;}
        const r=await request(base+"/pain001?scenario="+encodeURIComponent($("flow-scenario").value),"POST",$("flow-json").value);
        if(r.data){pending=null;update(r.data);}
    }
    async function advance(action){
        if(!flow)return;
        if(!pending||pending.flowId!==flow.flowId||pending.action!==action)
            pending={flowId:flow.flowId,action,command:{ActionID:"DEMO-ACT-"+id(),Action:action}};
        const r=await request(base+"/"+encodeURIComponent(flow.flowId)+"/advance","POST",JSON.stringify(pending.command));
        if(r.data){pending=null;update(r.data);}
        else if(r.error){pending=null;}
    }
    async function refresh(){
        if(!flow)return;
        const r=await request(base+"/"+encodeURIComponent(flow.flowId));
        if(r.data){update(r.data);if(flow.stage!=="DISPATCHED" && flow.stage!=="ACCEPTED")pending=null;}
    }
    async function getStatement(account){
        const r=await request(base+"/statements/DEMO-"+account);
        if(r.data){statement=r.data;
            $("flow-statement-summary").textContent=statement.accountId+" · Ouverture "+eur(statement.openingBalance)+
                " · Débits "+eur(statement.totalDebits)+" · Crédits "+eur(statement.totalCredits)+
                " · Clôture "+eur(statement.closingBalance)+" · "+statement.entryCount+" écriture(s)";
            showDocs(true);}
    }
    window.resumeIsoFlow = async flowId => {
        if(busy) return;
        pending=null;
        window.switchTab($("flow-tab"),"flow");
        const r=await request(base+"/"+encodeURIComponent(flowId));
        if(r.data){
            update(r.data);
            const original=r.data.messages.find(m=>m.type==="pain.001");
            if(original) $("flow-json").value=JSON.stringify(original.document,null,2);
            $("flow-scenario").value=(r.data.stage==="REJECTED" && r.data.messages.length===2)?"reject_at_bank":"accept";
        }
    };
    $("flow-example-type").addEventListener("change",sample);
    $("flow-new").addEventListener("click",sample);
    $("flow-submit").addEventListener("click",submit);
    for(const action of ["dispatch","settle","reject","partial"]) $("flow-"+action).addEventListener("click",()=>advance(action));
    $("flow-refresh").addEventListener("click",refresh);
    $("flow-statement-a").addEventListener("click",()=>getStatement("A"));
    $("flow-statement-b").addEventListener("click",()=>getStatement("B"));
    $("flow-document").addEventListener("change",showDoc);
    $("flow-format").addEventListener("change",showDoc);
    $("flow-download").addEventListener("click",()=>{
        const doc=docs[Number($("flow-document").value)];if(!doc)return;
        const url=URL.createObjectURL(new Blob([doc.xml],{type:"application/xml"}));
        const link=document.createElement("a");link.href=url;link.download=doc.type+"_"+doc.messageId+".xml";
        link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    });
    sample();buttons();
})();
