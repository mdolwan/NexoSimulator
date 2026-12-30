/* Type A logical field. Never calls a financial endpoint. */
(() => {
    "use strict";
    const $=n=>document.getElementById("cl-"+n), api="/api/contactless", pretty=v=>JSON.stringify(v,null,2);
    const next={FIELD_READY:"reqa",READY:"anticollision",COLLISION:"resolve",UID_RESOLVED:"select_uid",SELECTED:"rats",
        ACTIVATED:"ppse",PPSE_SELECTED:"select_aid",AID_SELECTED:"gpo",GPO_DONE:"read_record",RECORD_READ:"generate_ac",AC_GENERATED:"ppse"};
    let session=null,profile=null,busy=false;
    function status(text,kind="neutral",detail="") {
        $("status").textContent=text;$("status").className="status-pill state-"+kind;$("detail").textContent=detail;
    }
    function row(parent,values){
        const tr=document.createElement("tr");for(const v of values){const td=document.createElement("td");td.textContent=v??"—";tr.append(td);}
        parent.append(tr);
    }
    function update(){
        for(const id of ["new","mode","refresh","action","layer","hex"])$(id).disabled=busy;
        for(const id of ["reset","prepare"])$(id).disabled=busy||!session;
        $("send").disabled=busy||!session||!$("hex").value.trim();
        $("target").disabled=busy||!session||$("action").value!=="resolve";
        for(const id of ["amount","currency"])$(id).disabled=busy||$("action").value!=="gpo";
        $("tvr").disabled=busy||$("action").value!=="generate_ac";
        $("bits").disabled=busy||$("layer").value!=="RF";
        $("export").disabled=busy||!session?.emv?.de55Ready;
    }
    function clearIO(){
        $("hex").value="";$("response").textContent="—";$("request").textContent="—";$("result").textContent="—";
        $("result").className="status-pill state-neutral";
    }
    function apply(data,advance=false){
        const oldTarget=$("target").value;
        session=data;
        for(const [id,key] of Object.entries({state:"state",uid:"selectedUid",atc:"atc",revision:"revision",
            atqa:"atqa",resolved:"resolvedUid",sak:"sak",collision:"collisionBit"}))
            $(id).textContent=data?.[key]==null?"—":String(data[key]);
        $("ats").textContent=data?.ats?pretty(data.ats):"—";
        $("cards").replaceChildren();$("target").replaceChildren();
        for(const c of data?.cards||[]){
            row($("cards"),[c.uid,c.atc,c.uid===data.selectedUid?"Sélectionnée":c.uid===data.resolvedUid?"UID résolu":"Non sélectionnée"]);
            const option=document.createElement("option");option.value=c.uid;option.textContent=c.uid;$("target").append(option);
        }
        if(data?.uids.includes(oldTarget))$("target").value=oldTarget;
        else if(data?.uids.length)$("target").value=data.uids[0];
        $("history").replaceChildren();
        for(const e of data?.history||[])row($("history"),[e.revision,e.layer,e.name,e.sw?e.result+" · "+e.sw:e.result,e.state,
            e.response?.hex?(e.response.hex+(e.response.bitLength!=null?" ("+e.response.bitLength+" bits)":"")):"—"]);
        $("export-hex").textContent=data?.emv?.hex||"—";
        if(advance&&data)$("action").value=next[data.state];
        update();
    }
    function revision(){return {sessionId:session.sessionId,revision:session.revision};}
    async function request(url,body){
        const r=await fetch(api+url,body===undefined?undefined:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
        const data=await r.json();if(!r.ok){const e=new Error(data.detail||"La requête a été rejetée.");e.code=data.code;throw e;}return data;
    }
    async function run(fn){
        if(busy)return;busy=true;update();
        try{await fn();}
        catch(e){
            if(e.code==="CL_REVISION_CONFLICT"&&session){
                try{apply(await request("/session?sessionId="+encodeURIComponent(session.sessionId)),true);clearIO();}
                catch(_err){apply(null);clearIO();}
            }else if(e.code==="CL_SESSION_NOT_FOUND"){apply(null);clearIO();}
            status(e.code||"Erreur","bad",e.message);
        }finally{busy=false;update();}
    }
    function digits(text,scale){
        const s=text.trim().replace(",",".");
        if(!(scale===0?/^[0-9]{1,12}$/:/^[0-9]{1,10}(?:\.[0-9]{1,2})?$/).test(s))throw Error("Montant invalide.");
        const [whole,fraction=""]=s.split("."),n=(whole+fraction.padEnd(scale,"0")).padStart(12,"0");
        if(/^0+$/.test(n))throw Error("Montant strictement positif requis.");
        return n;
    }
    async function create(){
        const data=await request("/session",{mode:$("mode").value});clearIO();apply(data,true);
        $("layer").value="RF";$("bits").value="7";
        status("Champ virtuel créé","good",data.uids.length+" carte(s) fictive(s). Préparez REQA.");
    }
    function refresh(){return run(async()=>{
        if(!profile){profile=await request("/profile");$("catalog").replaceChildren();for(const [k,v] of Object.entries(profile.results))row($("catalog"),[k,v]);}
        if(!session){await create();return;}
        apply(await request("/session?sessionId="+encodeURIComponent(session.sessionId)));
        status("Champ actualisé","good","Aucun échange ni paiement exécuté.");
    });}
    $("new").addEventListener("click",()=>run(create));
    $("refresh").addEventListener("click",refresh);
    $("reset").addEventListener("click",()=>run(async()=>{
        const data=await request("/reset",revision());clearIO();apply(data,true);$("layer").value="RF";$("bits").value="7";
        status("Champ réinitialisé","good","ATC individuels conservés ; liaison et données de transaction effacées.");
    }));
    $("prepare").addEventListener("click",()=>run(async()=>{
        const action=$("action").value,payload={...revision(),action};
        if(action==="resolve")payload.target=$("target").value;
        if(action==="gpo"){payload.currency=$("currency").value;payload.amountMinor=digits($("amount").value,payload.currency==="392"?0:2);}
        if(action==="generate_ac")payload.tvr=$("tvr").value;
        clearIO();const p=await request("/prepare",payload);
        $("layer").value=p.layer;
        $("hex").value=p.layer==="RF"?p.frame.hex:p.apdu;
        if(p.frame)$("bits").value=String(p.frame.bitLength);
        $("request").textContent=pretty(p.frame||{apdu:p.apdu});
        status("Commande préparée","good","Aucun échange effectué. Cliquez sur Envoyer commande.");
    }));
    $("send").addEventListener("click",()=>run(async()=>{
        const layer=$("layer").value;
        const payload=layer==="RF"?{...revision(),hex:$("hex").value,bitLength:Number($("bits").value)}:{...revision(),apdu:$("hex").value};
        const data=await request(layer==="RF"?"/rf/exchange":"/apdu/exchange",payload),e=data.exchange;
        apply(data.state,["OK","COLLISION","NO_CARD"].includes(e.result));
        $("request").textContent=e.request?pretty(e.request):"Commande non conservée";
        $("response").textContent=e.response?((e.response.hex||"—")+"\n\n"+pretty({response:e.response,detail:e.detail})):(e.detail?pretty(e.detail):"Aucune réponse");
        const kind=e.result==="OK"?"good":e.result==="COLLISION"||e.result==="NO_CARD"?"neutral":"bad";
        $("result").textContent=e.result+(e.sw?" · SW "+e.sw:"");$("result").className="status-pill state-"+kind;
        status(e.name+" · "+e.result,kind,(profile?.results[e.result]||e.result)+" · Aucun effet financier.");
    }));
    for(const id of ["action","target","amount","currency","tvr","layer"]){
        $(id).addEventListener(id==="amount"?"input":"change",()=>{clearIO();update();});
    }
    for(const id of ["hex","bits"])$(id).addEventListener("input",()=>{
        $("request").textContent="—";$("response").textContent="—";$("result").textContent="—";
        $("result").className="status-pill state-neutral";update();
    });
    $("export").addEventListener("click",()=>{if(!busy&&session?.emv?.de55Ready){window.gotoPage("emv");window.useEmvTlv(session.emv);}});
    window.refreshContactless=refresh;update();
})();
