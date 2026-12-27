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
};
const sandbox={document,window,location,history:{pushState:(_a,_b,hash)=>{location.hash=hash;}},
    console,crypto:webcrypto,Date,Intl,Math,URL,Blob,setTimeout,clearTimeout,fetch:(url,opts)=>fetch(base+url,opts)};
vm.createContext(sandbox);
for(const script of ["app.js","retailer.js","iso_flow.js","storage.js","scenarios.js","dashboard.js"]){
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
    await click("scenario-tab");await wait(()=>$("scenario-list").querySelectorAll("input").length===27,"catalog");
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
    console.log("UI logic smoke PASS: navigation, amount/refund, resume, ISO flow, charts, campaign, history and validators.");
})().catch(err=>{console.error(err);process.exitCode=1;});
