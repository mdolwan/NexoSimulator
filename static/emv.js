/* EMV / BER-TLV lab. No card computation or financial mutation in JS. */
(() => {
    "use strict";
    const $=name=>document.getElementById("emv-"+name),api="/api/emv",sim="/api/iso8583/simulator";
    let profile=null,session=null,parsed=null,draft=null,busy=false;
    const pretty=v=>JSON.stringify(v,null,2);
    function status(text,kind="neutral"){$("status").textContent=text;$("status").className="status-pill state-"+kind;}
    function row(parent,values){const tr=document.createElement("tr");for(const v of values){const td=document.createElement("td");td.textContent=v??"—";tr.append(td);}parent.append(tr);}
    function ready(){return parsed?.de55Ready&&parsed.tags["5F2A"]==="0978";}
    function update(){
        for(const id of ["example","encode","decode","refresh"])$(id).disabled=busy;
        for(const id of ["amount","currency","template","tvr","json","hex","mti","card","isoamount","scenario"])$(id).disabled=busy;
        $("prepare").disabled=busy||!session||!ready();$("send").disabled=busy||!draft||!session;$("gateway").disabled=busy||!ready();
    }
    function clearWire(){
        draft=null;$("iso-request").textContent="—";$("iso-response").textContent="—";
        $("iso-status").textContent="Préparez une demande ISO 8583.";update();
    }
    function clearParsed(){
        parsed=null;$("elements").replaceChildren();$("byte-length").textContent="—";
        $("tag-count").textContent="—";$("ready").textContent="—";
        $("detail").textContent="Validez les données modifiées.";status("En attente");clearWire();
    }
    function digits(text,scale){
        const s=text.trim().replace(",",".");
        if(!(scale===0?/^[0-9]{1,12}$/:/^[0-9]{1,10}(?:\.[0-9]{1,2})?$/).test(s))throw Error("Montant invalide.");
        const [whole,fraction=""]=s.split(".");
        const n=(whole+fraction.padEnd(scale,"0")).padStart(12,"0");
        if(/^0+$/.test(n)||n.length!==12)throw Error("Montant strictement positif requis.");
        return n;
    }
    function euroAmount(tags){
        const h=tags["9F02"];return h.slice(0,-2).replace(/^0+(?=[0-9])/,"")+"."+h.slice(-2);
    }
    async function request(url,body){
        const r=await fetch(url,body===undefined?undefined:{method:"POST",headers:{"Content-Type":"application/json"},body:typeof body==="string"?body:JSON.stringify(body)});
        const data=await r.json();if(!r.ok){const e=new Error(data.detail||"La requête a été rejetée.");e.code=data.code;throw e;}return data;
    }
    function showParsed(data){
        clearWire();parsed=data;
        $("hex").value=data.hex;
        $("json").value=pretty({elements:Object.entries(data.tags).map(([tag,value])=>({tag,value})),
                              ...(data.flat?{}:{template:data.elements[0].tag})});
        $("elements").replaceChildren();
        const render=(nodes,level)=>{for(const n of nodes){
            row($("elements"),[n.offset,(level?"↳ ":"")+n.tag,n.length,n.constructed?"Template construit":n.value,n.label+(n.meaning?" — "+n.meaning:"")]);
            if(n.children)render(n.children,level+1);
        }};
        render(data.elements,0);
        $("byte-length").textContent=data.byteLength+" octets";$("tag-count").textContent=String(Object.keys(data.tags).length);
        $("ready").textContent=data.de55Ready?"Liste complète":"Non éligible";
        $("detail").textContent=data.de55Ready?(ready()?"DE55 EUR prêt. Le montant doit correspondre au DE4.":"Liste complète, mais le simulateur financier utilise EUR uniquement."):(data.missingTags.length?"Tags manquants : "+data.missingTags.join(", "):"Template construit valide ; DE55 requiert une liste plate.");
        status("TLV valide (démo)","good");
        if(ready())$("isoamount").value=euroAmount(data.tags);
        update();
    }
    async function process(action){
        if(busy)return;
        const body=action==="encode"?$("json").value:action==="decode"?{hex:$("hex").value}:null;
        busy=true;clearParsed();update();status("Validation…");
        try{
            let payload=body;
            if(action==="example"){
                const currency=$("currency").value;
                payload={amountMinor:digits($("amount").value,currency==="392"?0:2),currency,template:$("template").value||null,tvr:$("tvr").value};
            }else if(action==="encode"){JSON.parse(payload);}
            showParsed(await request(api+"/"+action,payload));
        }catch(e){status(e.code||"Erreur","bad");$("detail").textContent=e.code?e.code+" · "+e.message:e.message||"Erreur de communication.";}
        finally{busy=false;update();}
    }
    function fillCards(data){
        const previous=$("card").value;$("card").replaceChildren();
        for(const c of data.cards){const o=document.createElement("option");o.value=c.cardId;o.textContent=c.label;$("card").append(o);}
        if(data.cards.some(c=>c.cardId===previous))$("card").value=previous;
        else $("card").value=data.cards[0].cardId;
    }
    function balances(){
        const c=session?.cards.find(x=>x.cardId===$("card").value);
        for(const key of ["posted","reserved","available"])$(key).textContent=c?.[key]===null||c?.[key]===undefined?"—":c[key]+" EUR";
        $("processed").textContent=session?String(session.processedCount):"—";
    }
    function applySession(data){
        if(session&&session.sessionId!==data.sessionId)clearWire();
        session=data;fillCards(data);balances();
        $("session").textContent=(data.networkOnline?"Réseau connecté":"Réseau déconnecté")+" · SQLite";
    }
    async function refresh(){
        if(busy)return;busy=true;update();
        try{
            if(!profile){
                profile=await request(api+"/profile");
                $("catalog").replaceChildren();for(const t of profile.tags)row($("catalog"),[t.tag,t.label,t.length,t.meaning]);
                if(!parsed&&!$("hex").value)showParsed(profile.example);
            }
            applySession(await request(sim));
        }catch(_err){session=null;clearWire();balances();$("session").textContent="Session indisponible";}
        finally{busy=false;update();}
    }
    function describe(m){return m.mti+" · ASCII · "+m.byteLength+" octets\n"+m.wire+"\n\n"+pretty({mti:m.mti,fields:m.fields,primaryBitmap:m.primaryBitmap,secondaryBitmap:m.secondaryBitmap});}
    async function prepare(){
        if(busy||!session||!ready())return;
        busy=true;clearWire();update();$("iso-status").textContent="Préparation…";
        try{
            const payload={sessionId:session.sessionId,mti:$("mti").value,cardId:$("card").value,
                           amount:$("isoamount").value.trim(),emvData:parsed.hex};
            const data=await request(sim+"/prepare",payload);
            draft={sessionId:data.sessionId,wire:data.request.wire,scenario:$("scenario").value};
            $("iso-request").textContent=describe(data.request);
            $("iso-status").textContent="DE55 présent · demande prête, aucun effet financier.";
        }catch(e){$("iso-status").textContent=(e.code||"Erreur")+" · "+e.message;}
        finally{busy=false;update();}
    }
    async function send(){
        if(busy||!draft||!session)return;busy=true;update();$("iso-status").textContent="Envoi…";
        try{
            const data=await request(sim+"/send",draft);
            applySession(data.session);$("iso-response").textContent=describe(data.response);
            $("iso-status").textContent=(data.replayed?"Rejeu — ":"")+"DE39 "+data.responseCode+" · "+data.reason+
                (data.replayed?" · Aucun nouvel effet.":" · "+data.effect);
        }catch(e){
            $("iso-status").textContent=(e.code||"Erreur")+" · "+e.message;
            if(e.code==="ISO8583_SESSION_CHANGED"){draft=null;try{applySession(await request(sim));}catch(_error){session=null;} }
        }finally{busy=false;update();}
    }
    for(const id of ["amount","currency","template","tvr","hex","json"]){
        $(id).addEventListener(["amount","hex","json"].includes(id)?"input":"change",clearParsed);
    }
    for(const id of ["mti","card","isoamount","scenario"]){
        $(id).addEventListener(id==="isoamount"?"input":"change",()=>{clearWire();balances();});
    }
    $("example").addEventListener("click",()=>process("example"));
    $("encode").addEventListener("click",()=>process("encode"));
    $("decode").addEventListener("click",()=>process("decode"));
    $("refresh").addEventListener("click",refresh);
    $("prepare").addEventListener("click",prepare);
    $("send").addEventListener("click",send);
    $("gateway").addEventListener("click",()=>{if(ready()&&!busy){window.gotoPage("gateway");window.useGatewayEmv(parsed.hex,euroAmount(parsed.tags));}});
    window.useEmvTlv=data=>{if(data?.de55Ready){showParsed(data);status("Données de carte virtuelle importées","good");}};
    window.refreshEmv=refresh;update();
})();
