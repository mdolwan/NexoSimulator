/* Private virtual card: explicit APDU exchanges; no financial API calls. */
(() => {
    "use strict";
    const $=name=>document.getElementById("smartcard-"+name),api="/api/smartcard";
    const pretty=v=>JSON.stringify(v,null,2);
    const next={POWERED:"select",SELECTED:"gpo",GPO_DONE:"read_record",RECORD_READ:"generate_ac",AC_GENERATED:"select"};
    let session=null,profile=null,busy=false;
    function status(text,kind="neutral",detail=""){
        $("status").textContent=text;$("status").className="status-pill state-"+kind;
        $("detail").textContent=detail;
    }
    function row(parent,values){const tr=document.createElement("tr");for(const v of values){const td=document.createElement("td");td.textContent=v??"—";tr.append(td);}parent.append(tr);}
    function update(){
        for(const id of ["new","refresh","atr","atr-decode","action","apdu","inspect"])$(id).disabled=busy;
        for(const id of ["reset","prepare"])$(id).disabled=busy||!session;
        for(const id of ["amount","currency"])$(id).disabled=busy||$("action").value!=="gpo";
        $("tvr").disabled=busy||$("action").value!=="generate_ac";
        $("inspect").disabled=busy||!$("apdu").value.trim();
        $("exchange").disabled=busy||!session||!$("apdu").value.trim();
        $("export").disabled=busy||!session?.emv?.de55Ready;
    }
    async function request(url,body){
        const r=await fetch(api+url,body===undefined?undefined:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
        const data=await r.json();if(!r.ok){const e=new Error(data.detail||"La requête a été rejetée.");e.code=data.code;throw e;}return data;
    }
    function clearIO(){
        $("apdu").value="";$("command").textContent="—";$("response").textContent="—";
        $("sw").textContent="—";$("sw").className="status-pill state-neutral";
    }
    function showATR(data){
        $("atr-result").textContent=pretty(data);$("atr-status").textContent="ATR valide · TCK "+data.tckStatus;
    }
    function apply(data,advance=false){
        session=data;
        for(const key of ["state","atc","revision","aid"])$(key).textContent=data?.[key]===undefined?"—":String(data[key]);
        $("history").replaceChildren();
        for(const e of data?.history||[])row($("history"),[e.revision,e.name,e.sw,e.state,e.response?.hex]);
        $("export-hex").textContent=data?.emv?.hex||"—";
        if(advance&&data)$("action").value=next[data.state];
        update();
    }
    function digits(text,scale){
        const s=text.trim().replace(",",".");
        if(!(scale===0?/^[0-9]{1,12}$/:/^[0-9]{1,10}(?:\.[0-9]{1,2})?$/).test(s))throw Error("Montant invalide.");
        const [whole,fraction=""]=s.split("."),n=(whole+fraction.padEnd(scale,"0")).padStart(12,"0");
        if(/^0+$/.test(n))throw Error("Montant strictement positif requis.");
        return n;
    }
    function revision(){return {sessionId:session.sessionId,revision:session.revision};}
    async function run(fn){
        if(busy)return;busy=true;update();
        try{await fn();}
        catch(e){
            if(e.code==="CARD_REVISION_CONFLICT"&&session){
                try{apply(await request("/session?sessionId="+encodeURIComponent(session.sessionId)),true);clearIO();}
                catch(_err){apply(null);clearIO();}
            }else if(e.code==="CARD_SESSION_NOT_FOUND"){apply(null);clearIO();}
            status(e.code||"Erreur","bad",e.message);
        }finally{busy=false;update();}
    }
    async function create(){
        const data=await request("/session",{});
        clearIO();apply(data,true);$("atr").value=data.atr.hex;showATR(data.atr);
        status("Carte virtuelle active","good","Nouvelle carte : état POWERED, ATC à zéro.");
    }
    function refresh(){return run(async()=>{
        if(!profile){profile=await request("/profile");$("catalog").replaceChildren();for(const t of profile.statusWords)row($("catalog"),[t.sw,t.label]);}
        if(!session){await create();return;}
        apply(await request("/session?sessionId="+encodeURIComponent(session.sessionId)));
        status("Session actualisée","good","Aucun paiement ni échange exécuté.");
    });}
    $("new").addEventListener("click",()=>run(create));
    $("refresh").addEventListener("click",refresh);
    $("reset").addEventListener("click",()=>run(async()=>{
        const data=await request("/reset",revision());clearIO();apply(data,true);$("atr").value=data.atr.hex;showATR(data.atr);
        status("Carte réinitialisée","good","ATC conservé. Aucun effet sur les soldes financiers.");
    }));
    $("atr-decode").addEventListener("click",()=>run(async()=>{
        $("atr-result").textContent="—";$("atr-status").textContent="Validation…";
        try{showATR(await request("/atr/decode",{hex:$("atr").value}));}
        catch(e){$("atr-status").textContent=e.code||"ATR invalide";throw e;}
    }));
    $("prepare").addEventListener("click",()=>run(async()=>{
        const action=$("action").value,payload={...revision(),action};
        if(action==="gpo"){payload.currency=$("currency").value;payload.amountMinor=digits($("amount").value,payload.currency==="392"?0:2);}
        if(action==="generate_ac")payload.tvr=$("tvr").value;
        clearIO();const data=await request("/prepare",payload);
        $("apdu").value=data.apdu;$("command").textContent=pretty(data.command);
        status("APDU préparée","good","Aucun échange exécuté. Cliquez sur Envoyer APDU.");
    }));
    $("inspect").addEventListener("click",()=>run(async()=>{
        $("command").textContent="—";const data=await request("/apdu/decode",{hex:$("apdu").value});
        $("command").textContent=pretty(data.command);status("Structure APDU valide","good","Décodage de l’en-tête ; données non vérifiées.");
    }));
    $("exchange").addEventListener("click",()=>run(async()=>{
        const data=await request("/exchange",{...revision(),apdu:$("apdu").value}),e=data.exchange;
        apply(data.state,e.sw==="9000");
        $("command").textContent=e.command?pretty(e.command):"Structure APDU invalide";
        $("response").textContent=e.response.hex+"\n\n"+pretty(e.response);$("sw").textContent=e.sw+" · "+e.response.label;
        $("sw").className="status-pill state-"+(e.sw==="9000"?"good":"bad");
        status(e.name+(e.sw==="9000"?" réussi":" refusé"),e.sw==="9000"?"good":"bad","SW "+e.sw+" · "+e.response.label+" · Aucun effet financier.");
    }));
    for(const id of ["action","currency","amount","tvr"])$(id).addEventListener(id==="amount"?"input":"change",()=>{clearIO();update();});
    $("apdu").addEventListener("input",()=>{$("command").textContent="—";$("response").textContent="—";$("sw").textContent="—";$("sw").className="status-pill state-neutral";update();});
    $("atr").addEventListener("input",()=>{$("atr-result").textContent="—";$("atr-status").textContent="Décoder l’ATR modifié.";});
    $("export").addEventListener("click",()=>{if(!busy&&session?.emv?.de55Ready){window.gotoPage("emv");window.useEmvTlv(session.emv);}});
    window.refreshSmartcard=refresh;update();
})();
