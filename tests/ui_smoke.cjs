/*
 * Harnais DOM minimal : vérifie les interactions JavaScript et les vraies requêtes
 * HTTP du serveur isolé. Ce n'est PAS un moteur de rendu de navigateur.
 * Ne pas lancer directement sur une base habituelle ; utiliser ui_smoke.py.
 */
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const {webcrypto}=require("node:crypto");

const base=process.argv[2];
const tree=JSON.parse(fs.readFileSync(0,"utf8"));
const all=new Map();
class Element {
    constructor(spec={tag:"div",attrs:{},children:[]}){
        this.tagName=spec.tag.toUpperCase();this.attrs={...spec.attrs};
        this.id=this.attrs.id||"";this.className=this.attrs.class||"";this.dataset={};
        for(const [key,val] of Object.entries(this.attrs))if(key.startsWith("data-"))this.dataset[key.slice(5)]=val;
        this.hidden=("hidden" in this.attrs);this.disabled=("disabled" in this.attrs);
        this.checked=("checked" in this.attrs);this.style={};this.events={};this.children=[];
        this._text=spec.text||"";this._value=this.attrs.value;
        this.classList={
            contains:name=>this.className.split(/\s+/).includes(name),
            toggle:(name,force)=>{
                const set=new Set(this.className.split(/\s+/).filter(Boolean));
                const active=force===undefined?!set.has(name):!!force;
                if(active)set.add(name);else set.delete(name);this.className=[...set].join(" ");return active;
            },
            add:name=>this.classList.toggle(name,true),remove:name=>this.classList.toggle(name,false)
        };
        if(this.id)all.set(this.id,this);
        for(const child of spec.children||[])this.append(new Element(child));
    }
    get value(){
        if(this._value!==undefined)return this._value;
        if(this.tagName==="SELECT"){const opt=this.children.find(c=>c.tagName==="OPTION");return opt?opt.value:"";}
        return this.tagName==="TEXTAREA"||this.tagName==="OPTION"?this.textContent:"";
    }
    set value(v){this._value=String(v);}
    get textContent(){return this._text+this.children.map(c=>c.textContent).join("");}
    set textContent(v){this._text=String(v);this.children=[];}
    append(...items){for(const item of items){item.parent=this;this.children.push(item);}}
    appendChild(item){this.append(item);return item;}
    replaceChildren(...items){this._text="";this.children=[];this.append(...items);this._value=undefined;}
    showModal(){assert.equal(this.tagName,"DIALOG");this.open=true;}
    scrollIntoView(){this.scrolled=true;}
    focus(){this.focused=true;}
    close(){this.open=false;}
    setAttribute(k,v){this.attrs[k]=String(v);}
    removeAttribute(k){delete this.attrs[k];}
    addEventListener(type,fn){(this.events[type]??=[]).push(fn);}
    async fire(type){for(const fn of this.events[type]||[])await fn({target:this});}
    querySelectorAll(selector){
        const result=[];
        function walk(node){
            for(const child of node.children){
                if(selector==="input"&&child.tagName==="INPUT")result.push(child);
                walk(child);
            }
        }
        walk(this);return result;
    }
    closest(selector){return selector==="[data-go]"&&this.dataset.go?this:null;}
}
const root=new Element(tree);
const document={
    title:"",body:new Element({tag:"body",attrs:{},children:[]}),
    getElementById:id=>all.get(id)||null,
    createElement:tag=>new Element({tag,attrs:{},children:[]}),
    querySelectorAll:selector=>selector===".tab[data-page]"?[...all.values()].filter(e=>e.classList.contains("tab")&&e.dataset.page):[],
    addEventListener(){}
};
const windowEvents={};
const location={hash:""};
const window={
    addEventListener:(type,fn)=>{(windowEvents[type]??=[]).push(fn);},
    scrollTo(){},
    confirm(){return true;},
};
const sandbox={document,window,location,history:{pushState:(_a,_b,hash)=>{location.hash=hash;}},
    console,crypto:webcrypto,Date,Intl,Math,URL,Blob,setTimeout,clearTimeout,fetch:(url,opts)=>fetch(base+url,opts)};
vm.createContext(sandbox);
for(const script of ["app.js","retailer.js","iso_flow.js","storage.js","scenarios.js","dashboard.js","iso8583.js","iso8583_simulator.js","gateway.js","emv.js","smartcard.js","contactless.js","journey.js"]){
    vm.runInContext(fs.readFileSync(path.join(process.cwd(),"static",script),"utf8"),sandbox,{filename:script});
}
const $=id=>{const el=all.get(id);assert.ok(el,"missing #"+id);return el;};
const wait=async(fn,why)=>{
    for(let i=0;i<200;i++){if(fn())return;await new Promise(r=>setTimeout(r,25));}
    throw new Error("Timeout: "+why);
};
const click=async id=>{assert.equal($(id).disabled,false,id+" disabled");await $(id).fire("click");};
(async()=>{
    for(const fn of windowEvents.DOMContentLoaded||[])fn();
    await wait(()=>!$("dashboard-body").hidden,"initial dashboard");
    assert.equal($("dash-payments").textContent,"0");
    assert.equal($("dashboard-activity-table").children.length,7);
    await click("retailer-tab");
    $("retailer-amount").value="100,00";await $("retailer-amount").fire("input");
    assert.equal($("retailer-send").disabled,true);
    await click("retailer-example");
    let payload=JSON.parse($("retailer-json").value);
    assert.equal(payload.SaleToPOIRequest.PaymentRequest.PaymentTransaction.AmountsReq.RequestedAmount,"100.00");
    await click("retailer-send");
    assert.match($("retailer-response").textContent,/APPROVED/);
    $("retailer-operation").value="refund";await $("retailer-operation").fire("change");
    $("retailer-amount").value="25";await $("retailer-amount").fire("input");await click("retailer-example");
    payload=JSON.parse($("retailer-json").value);
    assert.equal(payload.SaleToPOIRequest.ReversalRequest.ReversedAmount,"25");
    await click("retailer-send");
    assert.match($("retailer-response").textContent,/PARTIALLY_REFUNDED/);
    assert.match($("retailer-reference").textContent,/75.00 EUR/);
    await click("dashboard-tab");await wait(()=>!$("dashboard-refresh").disabled,"dashboard after payment");
    assert.equal($("dash-payments").textContent,"1");
    assert.match($("dashboard-currencies").textContent,/75,00 EUR/);
    assert.equal($("dashboard-recent").children.length,1);
    // Reprendre l'opération depuis le tableau.
    const action=$("dashboard-recent").children[0].children[4].children[0];
    await action.fire("click");
    assert.equal($("retailer-operation").value,"status");
    await click("retailer-send");assert.match($("retailer-response").textContent,/PARTIALLY_REFUNDED/);
    await click("flow-tab");await click("flow-submit");await click("flow-dispatch");await click("flow-settle");
    assert.match($("flow-status").textContent,/ACSC/);
    await click("dashboard-tab");await wait(()=>!$("dashboard-refresh").disabled,"dashboard after settlement");
    assert.equal($("dash-transfers").textContent,"1");assert.equal($("dash-ledger").textContent,"2");
    assert.match($("dash-settled").textContent,/100,00 EUR/);
    assert.match($("dashboard-accounts").textContent,/900,00 EUR/);
    assert.match($("dashboard-accounts").textContent,/600,00 EUR/);
    $("dashboard-period").value="30";await $("dashboard-period").fire("change");
    assert.equal($("dashboard-activity-table").children.length,30);
    assert.equal($("dashboard-chart").children[1].children[0].children.length,30);
    await click("scenario-tab");await wait(()=>$("scenario-list").querySelectorAll("input").length===33,"catalog");
    await click("scenario-clear");
    const option=$("scenario-list").children.find(e=>e.textContent.includes("NEX-06"));
    const cb=option.children[0];cb.checked=true;await cb.fire("change");
    await click("scenario-run");
    assert.equal($("scenario-report").hidden,false);
    assert.match($("scenario-status").textContent,/tous les scénarios ont réussi/);
    await click("dashboard-tab");await wait(()=>!$("dashboard-refresh").disabled,"dashboard after campaign");
    assert.equal($("dash-payments").textContent,"1");
    assert.equal($("dash-ledger").textContent,"2");
    await click("storage-tab");await wait(()=>!$("storage-refresh").disabled,"read storage");
    assert.equal($("storage-nexo").children.length,1);
    await click("nexo-tab");await click("nexo-send");assert.match($("nexo-response").textContent,/HTTP 200/);
    await click("iso-tab");await click("iso-send");assert.match($("iso-response").textContent,/HTTP 200/);
    await click("iso8583-tab");
    await wait(()=>!$("iso8583-encode").disabled,"ISO 8583 profile");
    await click("iso8583-encode");
    assert.equal($("iso8583-primary").textContent,"7220000108818000");
    assert.equal($("iso8583-bits").children.length,64);
    await click("iso8583-decode");
    assert.equal(JSON.parse($("iso8583-json").value).fields["4"],"000000010000");
    $("iso8583-mti").value="0800";await $("iso8583-mti").fire("change");
    await click("iso8583-example");await click("iso8583-encode");
    assert.equal($("iso8583-secondary").textContent,"0400000000000000");
    assert.equal($("iso8583-bits").children.length,128);
    $("iso8583-wire").value+="0";await $("iso8583-wire").fire("input");await click("iso8583-decode");
    assert.match($("iso8583-response").textContent,/ISO8583_TRAILING_DATA/);
    assert.equal($("iso8583-result").hidden,true);
    await wait(()=>!$("iso8583-sim-prepare").disabled,"ISO 8583 simulator session");
    assert.equal($("iso8583-sim-cards").children.length,5);
    assert.equal($("iso8583-sim-send").disabled,true);
    await click("iso8583-sim-prepare");
    assert.match($("iso8583-sim-request").textContent,/0100/);
    await click("iso8583-sim-send");
    assert.match($("iso8583-sim-status").textContent,/DE39 00/);
    assert.match($("iso8583-sim-impact").textContent,/500.00 EUR → 400.00 EUR/);
    assert.equal($("iso8583-sim-count").textContent,"1 / 1000");
    await click("iso8583-sim-send");
    assert.match($("iso8583-sim-status").textContent,/rejeu/);
    assert.equal($("iso8583-sim-count").textContent,"1 / 1000");
    $("iso8583-sim-mti").value="0200";await $("iso8583-sim-mti").fire("change");
    $("iso8583-sim-amount").value="25,50";await $("iso8583-sim-amount").fire("input");
    assert.equal($("iso8583-sim-send").disabled,true);
    await click("iso8583-sim-prepare");await click("iso8583-sim-send");
    assert.match($("iso8583-sim-impact").textContent,/374.50 EUR/);
    $("iso8583-sim-card").value="DEMO-LOW";await $("iso8583-sim-card").fire("change");
    $("iso8583-sim-amount").value="100";await $("iso8583-sim-amount").fire("input");
    await click("iso8583-sim-prepare");await click("iso8583-sim-send");
    assert.match($("iso8583-sim-status").textContent,/DE39 51/);
    $("iso8583-sim-mti").value="0800";await $("iso8583-sim-mti").fire("change");
    $("iso8583-sim-network-code").value="002";await $("iso8583-sim-network-code").fire("change");
    assert.equal($("iso8583-sim-card-wrap").hidden,true);
    await click("iso8583-sim-prepare");await click("iso8583-sim-send");
    assert.equal($("iso8583-sim-network").textContent,"Déconnecté");
    await click("iso8583-sim-reset");
    assert.equal($("iso8583-sim-network").textContent,"Connecté");
    assert.equal($("iso8583-sim-count").textContent,"0 / 1000");
    assert.equal($("iso8583-sim-send").disabled,true);
    // Full ISO 8583 lifecycle, starting with a fresh persistent session.
    $("iso8583-sim-mti").value="0100";await $("iso8583-sim-mti").fire("change");
    $("iso8583-sim-card").value="DEMO-ACTIVE";await $("iso8583-sim-card").fire("change");
    $("iso8583-sim-amount").value="100";await $("iso8583-sim-amount").fire("input");
    await click("iso8583-sim-prepare");await click("iso8583-sim-send");
    assert.equal($("iso8583-sim-transactions").children.length,1);
    $("iso8583-sim-mti").value="capture";await $("iso8583-sim-mti").fire("change");
    assert.equal($("iso8583-sim-original-wrap").hidden,false);
    assert.equal($("iso8583-sim-card-wrap").hidden,true);
    $("iso8583-sim-amount").value="80";await $("iso8583-sim-amount").fire("input");
    await click("iso8583-sim-prepare");assert.match($("iso8583-sim-request").textContent,/"90"/);
    await click("iso8583-sim-send");
    assert.match($("iso8583-sim-impact").textContent,/420.00 EUR/);
    assert.match($("iso8583-sim-transactions").textContent,/Capturée/);
    await click("iso8583-sim-send");assert.match($("iso8583-sim-status").textContent,/rejeu/);
    $("iso8583-sim-mti").value="refund";await $("iso8583-sim-mti").fire("change");
    $("iso8583-sim-amount").value="25";await $("iso8583-sim-amount").fire("input");
    await click("iso8583-sim-prepare");await click("iso8583-sim-send");
    assert.match($("iso8583-sim-impact").textContent,/55.00 EUR/);
    assert.match($("iso8583-sim-transactions").textContent,/Partiellement remboursée/);
    $("iso8583-sim-amount").value="100";await $("iso8583-sim-amount").fire("input");
    await click("iso8583-sim-prepare");await click("iso8583-sim-send");
    assert.match($("iso8583-sim-status").textContent,/DE39 13/);
    assert.match($("iso8583-sim-impact").textContent,/55.00 EUR/);
    $("iso8583-sim-amount").value="55";await $("iso8583-sim-amount").fire("input");
    await click("iso8583-sim-prepare");await click("iso8583-sim-send");
    assert.match($("iso8583-sim-impact").textContent,/500.00 EUR/);
    $("iso8583-sim-mti").value="0100";await $("iso8583-sim-mti").fire("change");
    $("iso8583-sim-amount").value="50";await $("iso8583-sim-amount").fire("input");
    await click("iso8583-sim-prepare");await click("iso8583-sim-send");
    $("iso8583-sim-mti").value="0400";await $("iso8583-sim-mti").fire("change");
    $("iso8583-sim-original").value=$("iso8583-sim-original").children[0].value;
    await $("iso8583-sim-original").fire("change");
    assert.equal($("iso8583-sim-amount-wrap").hidden,true);
    await click("iso8583-sim-prepare");await click("iso8583-sim-send");
    assert.match($("iso8583-sim-transactions").textContent,/Annulée/);
    $("iso8583-sim-mti").value="0100";await $("iso8583-sim-mti").fire("change");
    $("iso8583-sim-amount").value="20";await $("iso8583-sim-amount").fire("input");
    await click("iso8583-sim-prepare");await click("iso8583-sim-send");
    $("iso8583-sim-mti").value="expire";await $("iso8583-sim-mti").fire("change");
    $("iso8583-sim-original").value=$("iso8583-sim-original").children[0].value;
    await $("iso8583-sim-original").fire("change");
    await click("iso8583-sim-expire");
    assert.match($("iso8583-sim-transactions").textContent,/Expirée/);
    assert.match($("iso8583-sim-history").textContent,/Expiration/);
    // Load the latest wire from SQLite, then explicitly replay it.
    const historyCount=$("iso8583-sim-history").children.length;
    const saved=$("iso8583-sim-history").children.find(r=>r.children[8]?.children[0]);
    assert.ok(saved);
    await saved.children[8].children[0].fire("click");
    assert.match($("iso8583-sim-request").textContent,/Demande conservée/);
    await click("iso8583-sim-send");
    assert.match($("iso8583-sim-status").textContent,/rejeu/);
    assert.equal($("iso8583-sim-history").children.length,historyCount);
    await click("storage-tab");await wait(()=>!$("storage-refresh").disabled,"read persistent ISO 8583 storage");
    assert.match($("storage-status").textContent,/Schéma 5/);
    assert.ok($("storage-iso8583").children.length>0);
    assert.match($("storage-counts").textContent,/Transactions ISO 8583/);
    await click("dashboard-tab");await wait(()=>!$("dashboard-refresh").disabled,"dashboard after ISO 8583");
    assert.equal($("dash-payments").textContent,"1");
    assert.equal($("dash-ledger").textContent,"2");
    // Gateway consumes the very same card lab and retains NEXO/ISO correlations.
    await click("gateway-tab");await wait(()=>!$("gateway-prepare").disabled,"gateway ready");
    await click("gateway-prepare");assert.match($("gateway-json").value,/PaymentRequest/);
    await click("gateway-send");assert.match($("gateway-status").textContent,/Success.*00/);
    assert.equal($("gateway-mti").textContent,"0200 → 0210");
    assert.match($("gateway-impact").textContent,/500.00 EUR → 400.00 EUR/);
    assert.match($("gateway-nexo-response").textContent,/SaleToPOIResponse/);
    assert.equal($("gateway-history").children.length,1);
    await click("gateway-send");assert.match($("gateway-status").textContent,/Rejeu/);
    assert.equal($("gateway-history").children.length,1);
    $("gateway-action").value="refund";await $("gateway-action").fire("change");
    $("gateway-amount").value="25";await $("gateway-amount").fire("input");
    await click("gateway-prepare");await click("gateway-send");
    assert.match($("gateway-impact").textContent,/425.00 EUR/);
    assert.match($("gateway-payments").textContent,/PARTIALLY_REFUNDED/);
    assert.match($("gateway-iso-request").textContent,/"90"/);
    $("gateway-amount").value="100";await $("gateway-amount").fire("input");
    await click("gateway-prepare");await click("gateway-send");
    assert.match($("gateway-status").textContent,/Failure.*13/);
    assert.match($("gateway-impact").textContent,/425.00 EUR → 425.00 EUR/);
    const gh=$("gateway-history").children[0].children[4].children[0];
    await gh.fire("click");assert.match($("gateway-status").textContent,/Demande conservée/);
    await click("gateway-send");assert.match($("gateway-status").textContent,/Rejeu/);
    assert.equal($("gateway-history").children.length,3);
    $("gateway-amount").value="75";await $("gateway-amount").fire("input");
    await click("gateway-prepare");await click("gateway-send");
    assert.match($("gateway-impact").textContent,/500.00 EUR/);
    $("gateway-action").value="payment";await $("gateway-action").fire("change");
    $("gateway-amount").value="50";await $("gateway-amount").fire("input");
    await click("gateway-prepare");await click("gateway-send");
    $("gateway-action").value="cancel";await $("gateway-action").fire("change");
    $("gateway-origin").value=$("gateway-origin").children[0].value;await $("gateway-origin").fire("change");
    await click("gateway-prepare");await click("gateway-send");
    assert.equal($("gateway-mti").textContent,"0400 → 0410");
    assert.match($("gateway-payments").textContent,/REVERSED/);
    assert.match($("gateway-impact").textContent,/500.00 EUR/);
    await click("storage-tab");await wait(()=>!$("storage-refresh").disabled,"gateway write visible in storage");
    assert.match($("storage-counts").textContent,/Décisions passerelle NEXO/);
    await click("dashboard-tab");await wait(()=>!$("dashboard-refresh").disabled,"legacy dashboard unchanged");
    assert.equal($("dash-payments").textContent,"1");
    // EMV lab is a real TLV parser and integrates with the same ISO and gateway sessions.
    await click("emv-tab");await wait(()=>!$("emv-prepare").disabled,"EMV lab ready");
    assert.equal($("emv-elements").children.length,12);
    assert.equal($("emv-byte-length").textContent,"74 octets");
    assert.match($("emv-ready").textContent,/Liste complète/);
    $("emv-template").value="77";await $("emv-template").fire("change");
    await click("emv-example");assert.equal($("emv-elements").children.length,13);
    assert.equal($("emv-prepare").disabled,true);
    $("emv-template").value="";await $("emv-template").fire("change");
    await click("emv-example");assert.equal($("emv-elements").children.length,12);
    await click("emv-encode");assert.match($("emv-status").textContent,/TLV valide/);
    await click("emv-decode");assert.equal($("emv-prepare").disabled,false);
    $("emv-isoamount").value="120";await $("emv-isoamount").fire("input");
    await click("emv-prepare");assert.match($("emv-iso-status").textContent,/EMV_DE55_AMOUNT_MISMATCH/);
    assert.equal($("emv-send").disabled,true);
    $("emv-isoamount").value="100";await $("emv-isoamount").fire("input");
    await click("emv-prepare");assert.match($("emv-iso-request").textContent,/"55"/);
    await click("emv-send");assert.match($("emv-iso-status").textContent,/DE39 00/);
    assert.equal($("emv-posted").textContent,"500.00 EUR");
    assert.equal($("emv-reserved").textContent,"100.00 EUR");
    assert.equal($("emv-available").textContent,"400.00 EUR");
    assert.doesNotMatch($("emv-iso-response").textContent,/"55":/);
    const count=$("emv-processed").textContent;
    await click("emv-send");assert.match($("emv-iso-status").textContent,/Rejeu/);
    assert.equal($("emv-processed").textContent,count);
    await click("emv-gateway");await wait(()=>!$("gateway-prepare").disabled,"EMV data imported in gateway");
    assert.match($("gateway-emv").value,/9F0206/);
    assert.equal($("gateway-amount").value,"100.00");
    await click("gateway-prepare");assert.ok(JSON.parse($("gateway-json").value).emvData);
    await click("gateway-send");assert.match($("gateway-status").textContent,/Success.*00/);
    assert.match($("gateway-iso-request").textContent,/"55"/);
    assert.match($("gateway-impact").textContent,/500.00 EUR → 400.00 EUR/);
    await click("storage-tab");await wait(()=>!$("storage-refresh").disabled,"storage upgraded");
    assert.match($("storage-status").textContent,/Schéma 5/);
    // Virtual card: a rejected out-of-order APDU, then a complete closed profile.
    await click("smartcard-tab");await wait(()=>!$("smartcard-prepare").disabled,"card ready");
    assert.equal($("smartcard-state").textContent,"POWERED");
    assert.match($("smartcard-atr-status").textContent,/TCK PASS/);
    $("smartcard-apdu").value="00B2010C00";await $("smartcard-apdu").fire("input");
    await click("smartcard-exchange");assert.match($("smartcard-sw").textContent,/6985/);
    assert.equal($("smartcard-state").textContent,"POWERED");
    for(const state of ["SELECTED","GPO_DONE","RECORD_READ","AC_GENERATED"]){
        await click("smartcard-prepare");await click("smartcard-exchange");
        assert.match($("smartcard-sw").textContent,/9000/);assert.equal($("smartcard-state").textContent,state);
    }
    assert.equal($("smartcard-atc").textContent,"1");
    assert.match($("smartcard-export-hex").textContent,/9F36020001/);
    await click("smartcard-exchange");assert.match($("smartcard-sw").textContent,/6985/);
    assert.equal($("smartcard-atc").textContent,"1");
    await click("smartcard-export");await wait(()=>!$("emv-prepare").disabled,"card TLV imported");
    assert.equal($("emv-elements").children.length,12);
    assert.equal($("emv-posted").textContent,"400.00 EUR");
    assert.equal($("emv-reserved").textContent,"100.00 EUR");
    assert.match($("emv-hex").value,/9F36020001/);
    $("emv-mti").value="0200";await $("emv-mti").fire("change");
    await click("emv-prepare");assert.equal($("emv-posted").textContent,"400.00 EUR");
    await click("emv-send");assert.match($("emv-iso-status").textContent,/DE39 00/);
    assert.equal($("emv-posted").textContent,"300.00 EUR");
    await click("smartcard-tab");await wait(()=>!$("smartcard-reset").disabled,"card session restored");
    await click("smartcard-reset");assert.equal($("smartcard-atc").textContent,"1");
    assert.equal($("smartcard-state").textContent,"POWERED");assert.equal($("smartcard-export").disabled,true);
    // Type A virtual field: empty field, single UID, and a real bit-prefix collision branch.
    await click("contactless-tab");await wait(()=>!$("cl-prepare").disabled,"contactless ready");
    assert.equal($("cl-state").textContent,"FIELD_READY");
    $("cl-mode").value="empty";await click("cl-new");await click("cl-prepare");await click("cl-send");
    assert.match($("cl-result").textContent,/NO_CARD/);assert.equal($("cl-state").textContent,"FIELD_READY");
    $("cl-mode").value="single";await click("cl-new");
    await click("cl-prepare");assert.equal($("cl-hex").value,"26");assert.equal($("cl-bits").value,"7");
    await click("cl-send");assert.equal($("cl-atqa").textContent,"0400");
    await click("cl-prepare");await click("cl-send");assert.equal($("cl-resolved").textContent,"08A1B2C3");
    $("cl-mode").value="collision";await click("cl-new");
    $("cl-layer").value="APDU";await $("cl-layer").fire("change");
    $("cl-hex").value="00B2010C00";await $("cl-hex").fire("input");await click("cl-send");
    assert.match($("cl-result").textContent,/NOT_ACTIVATED/);
    await click("cl-prepare");await click("cl-send");
    await click("cl-prepare");await click("cl-send");
    assert.equal($("cl-state").textContent,"COLLISION");assert.equal($("cl-collision").textContent,"27");
    $("cl-target").value="08A1B2C7";await $("cl-target").fire("change");
    await click("cl-prepare");assert.equal($("cl-bits").value,"43");await click("cl-send");
    assert.equal($("cl-resolved").textContent,"08A1B2C7");
    await click("cl-prepare");$("cl-hex").value=$("cl-hex").value.slice(0,-2)+"00";await $("cl-hex").fire("input");
    await click("cl-send");assert.match($("cl-result").textContent,/CRC_ERROR/);
    for(const state of ["SELECTED","ACTIVATED","PPSE_SELECTED","AID_SELECTED","GPO_DONE","RECORD_READ","AC_GENERATED"]){
        await click("cl-prepare");await click("cl-send");assert.equal($("cl-state").textContent,state);
        assert.match($("cl-result").textContent,/OK/);
    }
    assert.equal($("cl-uid").textContent,"08A1B2C7");assert.equal($("cl-sak").textContent,"20");
    assert.match($("cl-ats").textContent,/"fscBytes": 64/);assert.equal($("cl-atc").textContent,"1");
    assert.match($("cl-export-hex").textContent,/9F36020001/);
    await click("cl-send");assert.match($("cl-result").textContent,/6985/);assert.equal($("cl-atc").textContent,"1");
    await click("cl-export");await wait(()=>!$("emv-prepare").disabled,"contactless TLV imported");
    assert.equal($("emv-elements").children.length,12);assert.equal($("emv-posted").textContent,"300.00 EUR");
    assert.equal($("emv-reserved").textContent,"100.00 EUR");
    await click("emv-prepare");assert.equal($("emv-posted").textContent,"300.00 EUR");
    await click("emv-send");assert.match($("emv-iso-status").textContent,/DE39 00/);assert.equal($("emv-posted").textContent,"200.00 EUR");
    await click("contactless-tab");await wait(()=>!$("cl-reset").disabled,"contactless field restored");
    await click("cl-reset");assert.equal($("cl-state").textContent,"FIELD_READY");
    assert.equal($("cl-export").disabled,true);assert.match($("cl-cards").textContent,/08A1B2C7.*1/);
    // End-to-end journey: actual card lab -> private NEXO -> ISO decision.
    await click("journey-tab");await wait(()=>!$("jr-prepare").disabled,"journey ready");
    assert.equal($("jr-posted").textContent,"200.00 EUR");assert.equal($("jr-count").textContent,"0");
    $("jr-amount").value="25.00";await $("jr-amount").fire("input");
    await click("jr-prepare");assert.match($("jr-status").textContent,/Prêt pour envoi/);
    assert.match($("jr-timeline").textContent,/ATR/);assert.match($("jr-timeline").textContent,/GENERATE AC/);
    assert.equal($("jr-posted").textContent,"200.00 EUR");assert.equal($("jr-de39").textContent,"—");
    await click("jr-send");assert.equal($("jr-de39").textContent,"00");
    assert.equal($("jr-posted").textContent,"175.00 EUR");assert.equal($("jr-count").textContent,"1");
    assert.match($("jr-timeline").textContent,/PaymentResponse/);assert.match($("jr-timeline").textContent,/0210/);
    assert.equal($("jr-send").disabled,true);
    await click("jr-replay");assert.match($("jr-status").textContent,/Rejeu/);
    assert.equal($("jr-posted").textContent,"175.00 EUR");assert.equal($("jr-count").textContent,"1");
    const jrow=$("jr-history").children[0];await jrow.children[7].children[0].fire("click");
    assert.equal($("jr-history-dialog").open,true);assert.equal($("jr-history-details").hidden,false);
    assert.equal($("jr-hist-de39").textContent,"00");
    assert.match($("jr-hist-iso-response").textContent,/"39": "00"/);
    assert.match($("jr-hist-nexo-response").textContent,/Success/);
    assert.match($("jr-history-feedback").textContent,/Lecture seule/);
    assert.equal($("jr-count").textContent,"1");assert.equal($("jr-posted").textContent,"175.00 EUR");
    await click("jr-load-history");
    assert.equal($("jr-history-dialog").open,false);
    assert.equal($("jr-result-panel").scrolled,true);assert.equal($("jr-result-panel").focused,true);
    assert.match($("jr-status").textContent,/Décision conservée/);assert.match($("jr-source").textContent,/reconstruite/);
    const stepRow=$("jr-timeline").children.find(r=>r.children[3]?.textContent==="0200");
    await stepRow.children[5].children[0].fire("click");assert.match($("jr-request").textContent,/"55"/);
    assert.equal($("jr-step-dialog").open,true);assert.match($("jr-message-title").textContent,/0200/);
    await click("jr-close-step");assert.equal($("jr-step-dialog").open,false);
    const firstRow=$("jr-timeline").children[0];
    await firstRow.children[5].children[0].fire("click");assert.match($("jr-request").textContent,/"amount"/);
    assert.match($("jr-message-title").textContent,/Étape 1/);await click("jr-close-step");
    $("jr-mode").value="contactless";await $("jr-mode").fire("change");
    assert.equal($("jr-replay").disabled,true);await click("jr-prepare");
    assert.match($("jr-timeline").textContent,/SELECT PPSE/);assert.equal($("jr-posted").textContent,"175.00 EUR");
    await click("jr-send");assert.equal($("jr-de39").textContent,"00");assert.equal($("jr-posted").textContent,"150.00 EUR");
    for(const mode of ["no_card","collision"]){
        $("jr-mode").value=mode;await $("jr-mode").fire("change");await click("jr-prepare");
        assert.match($("jr-status").textContent,/interrompu/);assert.equal($("jr-send").disabled,true);
        assert.equal($("jr-count").textContent,"2");assert.equal($("jr-posted").textContent,"150.00 EUR");
    }
    $("jr-mode").value="contactless";await $("jr-mode").fire("change");
    $("jr-scenario").value="general_decline";await $("jr-scenario").fire("change");
    await click("jr-prepare");await click("jr-send");assert.equal($("jr-de39").textContent,"05");
    assert.equal($("jr-posted").textContent,"150.00 EUR");assert.equal($("jr-count").textContent,"3");
    await click("jr-refresh");assert.equal($("jr-count").textContent,"3");
    assert.ok($("jr-scenario").children.some(o=>o.value==="insufficient_funds"));
    $("jr-scenario").value="insufficient_funds";await $("jr-scenario").fire("change");
    await click("jr-prepare");await click("jr-send");assert.equal($("jr-de39").textContent,"51");
    assert.match($("jr-impact").textContent,/Solde insuffisant simulé/);
    assert.equal($("jr-posted").textContent,"150.00 EUR");assert.equal($("jr-count").textContent,"4");
    const refusal=$("jr-timeline").children.find(r=>r.children[3]?.textContent==="0210");
    await refusal.children[5].children[0].fire("click");assert.match($("jr-response").textContent,/"39": "51"/);
    assert.equal($("jr-step-dialog").open,true);await click("jr-close-step");
    await click("jr-replay");assert.equal($("jr-count").textContent,"4");assert.match($("jr-status").textContent,/Rejeu/);
    // Consultation is read-only and never replaces an unsent draft until explicit load.
    $("jr-scenario").value="normal";await $("jr-scenario").fire("change");
    $("jr-amount").value="10.00";await $("jr-amount").fire("input");await click("jr-prepare");
    assert.equal($("jr-send").disabled,false);
    const latest=$("jr-history").children[0].children[7].children[0];
    await latest.fire("click");assert.equal($("jr-history-dialog").open,true);
    assert.equal($("jr-hist-de39").textContent,"51");assert.equal($("jr-hist-amount").textContent,"25.00 EUR");
    assert.match($("jr-hist-draft-note").textContent,/brouillon/);
    assert.equal($("jr-count").textContent,"4");
    await click("jr-close-history");assert.equal($("jr-send").disabled,false);
    assert.equal($("jr-amount").value,"10.00");assert.equal($("jr-de39").textContent,"—");
    await latest.fire("click");await click("jr-load-history");
    assert.equal($("jr-de39").textContent,"51");assert.equal($("jr-send").disabled,true);
    assert.equal($("jr-replay").disabled,false);assert.equal($("jr-amount").value,"25.00");
    await click("jr-replay");assert.equal($("jr-count").textContent,"4");assert.equal($("jr-posted").textContent,"150.00 EUR");
    // Simulate an external reset: stale history must fail visibly in the inspector.
    const state=await (await fetch(base+"/api/journey")).json();
    const reset=await fetch(base+"/api/iso8583/simulator/reset",{method:"POST",
        headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:state.sessionId,confirm:true})});
    assert.equal(reset.status,200);
    await $("jr-history").children[0].children[7].children[0].fire("click");
    assert.equal($("jr-history-dialog").open,true);assert.equal($("jr-history-details").hidden,true);
    assert.match($("jr-history-feedback").textContent,/Consultation impossible/);assert.equal($("jr-load-history").disabled,true);
    assert.equal($("jr-count").textContent,"0");await click("jr-close-history");

    console.log("UI logic smoke PASS: navigation, amount/refund, resume, ISO flow, charts, campaign, history, validators, ISO 8583 codec, issuer/acquirer decisions, replay, network, reset and lifecycle (capture, refunds, over-refund, reversal, expiry), saved replay, SQLite storage and gateway purchase/refund/over-refund/cancel/replay, EMV TLV decode/encode, template, amount check, DE55 send/replay and gateway import; virtual ATR, APDU sequence, failure, ATC, DE55 export, explicit payment and reset; Type A empty/single/collision field, prefix branch, CRC rejection, RATS/ATS, PPSE and APDU, DE55 export and explicit payment; end-to-end contact/contactless purchase, abort, declined decision, exact replay and durable history.");
})().catch(err=>{console.error(err);process.exitCode=1;});
