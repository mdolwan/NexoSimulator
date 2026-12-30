/* Atelier ISO 8583 : toutes les valeurs métier sont fictives et validées côté API. */
(() => {
    "use strict";
    const $=id=>document.getElementById(id);
    let profile=null,busy=false,loading=null;
    const controls=["iso8583-example","iso8583-encode","iso8583-decode"];
    function updateControls(){for(const id of controls) $(id).disabled=busy||!profile;$("iso8583-mti").disabled=busy||!profile;$("iso8583-json").readOnly=busy;$("iso8583-wire").readOnly=busy;}
    function selected(){return profile?.mtis.find(x=>x.mti===$("iso8583-mti").value);}
    function clearResult(){ $("iso8583-result").hidden=true; $("iso8583-response").textContent="En attente de validation…";$("iso8583-status").textContent="En attente";$("iso8583-status").className="status-pill state-neutral"; }
    function showRules(){const m=selected();if(m)$("iso8583-rules").textContent=`DE obligatoires : ${m.required.join(", ")} · DE optionnels : ${m.optional.join(", ")||"aucun"}. Des règles conditionnelles s’appliquent aux réponses.`;}
    function example(){const m=selected();if(!m)return;$("iso8583-json").value=JSON.stringify(m.example,null,2);$("iso8583-wire").value="";showRules();clearResult();}
    function appendRow(parent,values){const row=document.createElement("tr");for(const value of values){const td=document.createElement("td");td.textContent=String(value);row.appendChild(td);}parent.appendChild(row);}
    async function loadProfile(){
        if(profile||loading)return loading;
        loading=(async()=>{
            try{
                const resp=await fetch("/api/iso8583/profile");if(!resp.ok)throw Error();profile=await resp.json();
                const select=$("iso8583-mti");select.replaceChildren();for(const m of profile.mtis){const option=document.createElement("option");option.value=m.mti;option.textContent=m.mti+" — "+m.label;select.appendChild(option);}select.value="0100";
                const codes=$("iso8583-codes");codes.replaceChildren();for(const c of profile.responseCodes)appendRow(codes,[c.code,c.label]);example();
            }catch(_err){profile=null;$("iso8583-rules").textContent="Profil indisponible. Rouvrez l’onglet pour réessayer.";}finally{loading=null;updateControls();}
        })();return loading;
    }
    function display(data){
        $("iso8583-result").hidden=false;
        $("iso8583-result-mti").textContent=data.mti;
        $("iso8583-primary").textContent=data.primaryBitmap;
        $("iso8583-secondary").textContent=data.secondaryBitmap||"Aucun";
        $("iso8583-length").textContent=data.byteLength+" octets";
        const bits=$("iso8583-bits");bits.replaceChildren();
        for(const [index,b] of Array.from(data.bitmap,c=>parseInt(c,16).toString(2).padStart(4,"0")).join("").split("").entries()){
            const el=document.createElement("span");el.className=b==="1"?"iso8583-bit set":"iso8583-bit";el.textContent=String(index+1);el.setAttribute("aria-label",`Bit ${index+1} : ${b}`);bits.appendChild(el);
        }
        const elements=$("iso8583-elements");elements.replaceChildren();for(const e of data.elements)appendRow(elements,[e.number,e.label,e.format,e.value]);
    }
    async function send(action){
        if(busy||!profile)return;busy=true;updateControls();clearResult();$("iso8583-status").textContent="Validation…";
        try{
            // Envoyer JSON original pour conserver la détection des clés dupliquées.
            const body=action==="encode"?$("iso8583-json").value:JSON.stringify({wire:$("iso8583-wire").value});
            const resp=await fetch("/api/iso8583/"+action,{method:"POST",headers:{"Content-Type":"application/json"},body});
            const data=await resp.json();
            $("iso8583-response").textContent=(resp.ok?"Structure et usage : PASS":"Rejet du profil")+" · HTTP "+resp.status+"\n\n"+JSON.stringify(data,null,2);
            $("iso8583-status").textContent=resp.ok?"Valide (démo)":"Rejeté";$("iso8583-status").className="status-pill "+(resp.ok?"state-good":"state-bad");
            if(resp.ok){if(action==="encode")$("iso8583-wire").value=data.wire;else $("iso8583-json").value=JSON.stringify({mti:data.mti,fields:data.fields},null,2);$("iso8583-mti").value=data.mti;showRules();display(data);}
        }catch(_error){$("iso8583-response").textContent="Réponse indisponible ou erreur de communication.";$("iso8583-status").textContent="Erreur";$("iso8583-status").className="status-pill state-bad";}finally{busy=false;updateControls();}
    }
    $("iso8583-mti").addEventListener("change",showRules);
    $("iso8583-example").addEventListener("click",example);
    $("iso8583-encode").addEventListener("click",()=>send("encode"));
    $("iso8583-decode").addEventListener("click",()=>send("decode"));
    // Eviter qu'un résultat ancien paraisse correspondre à un message modifié.
    $("iso8583-json").addEventListener("input",clearResult);$("iso8583-wire").addEventListener("input",clearResult);
    window.loadIso8583Profile=loadProfile;
    updateControls();
})();
