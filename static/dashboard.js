/* Dashboard : données persistées, agrégats en lecture seule, aucune dépendance externe. */
(() => {
    "use strict";
    const $ = id=>document.getElementById(id);
    let busy=false;
    const STATE={
        APPROVED:["Approuvé","good"],PARTIALLY_REFUNDED:["Remb. partiel","info"],
        REFUNDED:["Remboursé","info"],PENDING:["En attente","warn"],
        DECLINED:["Refusé","bad"],ABORTED:["Abandonné","neutral"],REVERSED:["Annulé","neutral"],
        ACCP:["Accepté","info"],PDNG:["En cours","warn"],ACSC:["Réglé","good"],RJCT:["Rejeté","bad"],
        ACCEPTED:["Accepté","info"],DISPATCHED:["Émis","warn"],SETTLED:["Réglé","good"],
        REJECTED:["Rejeté","bad"],PARTIAL:["Partiel","warn"]
    };
    const make=(tag,text,cls)=>{
        const node=document.createElement(tag);
        if(text!==undefined && text!==null)node.textContent=String(text);
        if(cls)node.className=cls;
        return node;
    };
    const set=(id,value)=>{$(id).textContent=String(value);};
    const int=v=>Number.isSafeInteger(v)&&v>=0?v:0;
    const count=v=>new Intl.NumberFormat("fr-FR").format(int(v));
    // Les chaînes décimales du serveur restent exactes, même au-delà de Number.MAX_SAFE_INTEGER.
    function money(value,currency){
        const m=/^(-?)(\d+)(?:\.(\d+))?$/.exec(String(value));
        if(!m)return "—";
        return m[1]+m[2].replace(/\B(?=(\d{3})+(?!\d))/g,"\u202f")+(m[3]?","+m[3]:"")+" "+currency;
    }
    function dateTime(value){
        const date=new Date(value);
        return Number.isNaN(date.getTime())?"—":new Intl.DateTimeFormat("fr-FR",{
            dateStyle:"short",timeStyle:"short",timeZone:"UTC"}).format(date);
    }
    function serviceStatus(services){
        const ready=!!services&&["nexo","iso20022","retailer","isoFlow","database"].every(key=>services[key]===true);
        $("service-status").classList.toggle("degraded",!ready);
        set("service-status-text",ready?"Services disponibles":"Services dégradés");
        $("service-status").title=ready?"Validation et stockage disponibles":"Vérifiez /health et la configuration locale";
    }
    function emptyRow(tbody,cols,text){
        const tr=make("tr"),td=make("td",text,"empty-cell");
        td.colSpan=cols;tr.append(td);tbody.append(tr);
    }
    function badge(state){
        const info=STATE[state]||[state,"neutral"];
        const node=make("span",info[0],"status-pill state-"+info[1]);
        node.title=state;return node;
    }
    function chart(activity){
        const root=$("dashboard-chart"),table=$("dashboard-activity-table");
        root.replaceChildren();table.replaceChildren();
        const maximum=Math.max(0,...activity.flatMap(d=>[int(d.payments),int(d.transfers)]));
        // Échelle entière, au moins quatre intervalles ; aucune barre inventée à zéro.
        const step=Math.max(1,Math.ceil(maximum/4)),max=step*4;
        const axis=make("div",undefined,"chart-axis");
        for(let i=4;i>=0;i--)axis.append(make("span",count(i*step)));
        const graph=make("div",undefined,"chart-main");
        const plot=make("div",undefined,"chart-plot"),labels=make("div",undefined,"chart-labels");
        const gridStyle="repeat("+activity.length+",minmax(0,1fr))";
        plot.style.gridTemplateColumns=gridStyle;
        activity.forEach((day,index)=>{
            const pair=make("div",undefined,"chart-bar-pair");
            const payments=make("div",undefined,"chart-bar blue"),transfers=make("div",undefined,"chart-bar violet");
            payments.style.height=(int(day.payments)/max*100)+"%";transfers.style.height=(int(day.transfers)/max*100)+"%";
            payments.title=day.date+" · "+count(day.payments)+" paiement(s)";
            transfers.title=day.date+" · "+count(day.transfers)+" virement(s)";
            pair.append(payments,transfers);plot.append(pair);
            if(activity.length===7||index%6===0||index===activity.length-1){
                const tick=make("span",day.date.slice(8,10)+"/"+day.date.slice(5,7));
                if(index===0){tick.style.left="0";tick.style.transform="none";}
                else if(index===activity.length-1){tick.style.right="0";tick.style.transform="none";}
                else tick.style.left=((index+.5)/activity.length*100)+"%";
                labels.append(tick);
            }
            const row=make("tr");row.append(make("td",day.date),make("td",count(day.payments)),make("td",count(day.transfers)));table.append(row);
        });
        graph.append(plot,labels);root.append(axis,graph);
        if(maximum===0)root.append(make("p","Aucune nouvelle opération sur cette période.","chart-empty"));
    }
    function stateDistribution(id,states){
        const root=$(id);root.replaceChildren();
        const total=states.reduce((sum,row)=>sum+int(row.count),0);
        const bar=make("div",undefined,"distribution-track");
        bar.setAttribute("aria-hidden","true");
        for(const row of states){
            const info=STATE[row.state]||[row.state,"neutral"];
            if(row.count>0){
                const segment=make("span",undefined,"state-bg-"+info[1]);
                segment.style.flexGrow=String(row.count);segment.title=info[0]+" : "+row.count;bar.append(segment);
            }
        }
        root.append(bar);
        if(!total)root.append(make("p","Aucune opération enregistrée.","muted compact"));
        const legend=make("div",undefined,"distribution-list");
        for(const row of states){
            const info=STATE[row.state]||[row.state,"neutral"];
            const line=make("div",undefined,"distribution-item");
            const label=make("span",undefined,"distribution-label");
            const dot=make("i",undefined,"swatch state-bg-"+info[1]);dot.setAttribute("aria-hidden","true");
            label.append(dot,make("span",info[0]));
            line.append(label,make("strong",count(row.count)),make("small",total?Math.round(int(row.count)/total*100)+" %":"—"));
            legend.append(line);
        }
        root.append(legend);
    }
    function accounts(rows){
        const root=$("dashboard-accounts");root.replaceChildren();
        for(const a of rows){
            const card=make("div",undefined,"account-card"),head=make("div",undefined,"account-head");
            head.append(make("strong",a.accountId),make("small","Solde actuel"));
            const value=make("div",money(a.balance,a.currency),"account-balance");
            const detail=make("div",undefined,"account-detail");
            for(const [label,amount] of [["Ouverture",a.openingBalance],["Débits",a.debits],["Crédits",a.credits]]){
                const item=make("div");item.append(make("span",label),make("strong",money(amount,a.currency)));detail.append(item);
            }
            card.append(head,value,detail);root.append(card);
        }
        if(!rows.length)root.append(make("p","Aucun compte disponible.","muted"));
    }
    function currencies(rows){
        const tbody=$("dashboard-currencies");tbody.replaceChildren();
        if(!rows.length){emptyRow(tbody,5,"Aucun paiement Retailer enregistré.");return;}
        for(const row of rows){
            const tr=make("tr");tr.append(make("td",row.currency,"table-emphasis"),make("td",count(row.paymentCount)),
              make("td",money(row.grossApproved,row.currency)),make("td",money(row.refunded,row.currency)),
              make("td",money(row.netApproved,row.currency),"table-emphasis"));tbody.append(tr);
        }
    }
    function recent(rows){
        const tbody=$("dashboard-recent");tbody.replaceChildren();
        if(!rows.length){emptyRow(tbody,5,"Aucune opération enregistrée. Lancez une simulation pour commencer.");return;}
        for(const row of rows){
            const tr=make("tr"),name=make("td");
            name.append(make("span",row.protocol,"table-protocol"),make("strong",row.reference,"table-ref"));
            const state=make("td");state.append(badge(row.state));
            const action=make("td"),button=make("button","Ouvrir","table-action");
            button.type="button";button.addEventListener("click",()=>{
                if(row.protocol==="NEXO")window.resumeRetailerPayment?.(row);
                else window.resumeIsoFlow?.(row.flowId);
            });
            action.append(button);tr.append(name,state,make("td",money(row.amount,row.currency),"table-emphasis"),
                make("td",dateTime(row.updatedAt)),action);tbody.append(tr);
        }
    }
    function render(data){
        const t=data.totals;
        set("dash-payments",count(t.payments));
        const pending=data.retailerStates.find(s=>s.state==="PENDING")?.count||0;
        set("dash-payments-detail",count(pending)+" en attente");
        set("dash-transfers",count(t.transfers));
        set("dash-transfers-detail",count(t.flows)+" lot(s) enregistré(s)");
        set("dash-settled",money(t.settledAmount,t.currency));
        set("dash-settled-detail",count(t.settledTransfers)+" virement(s) réglé(s)");
        set("dash-ledger",count(t.ledgerEntries));
        chart(data.activity);accounts(data.accounts);
        stateDistribution("dashboard-retailer-states",data.retailerStates);
        stateDistribution("dashboard-iso-states",data.isoStates);
        const amounts=$("dashboard-iso-amounts");amounts.replaceChildren();
        for(const [label,value] of [["Demandé",t.requestedAmount],["Rejeté",t.rejectedAmount],["Non finalisé",t.openAmount]]){
            const row=make("div");row.append(make("span",label),make("strong",money(value,t.currency)));amounts.append(row);
        }
        currencies(data.retailerAmounts);recent(data.recent);serviceStatus(data.services);
        $("dashboard-body").hidden=false;
        $("dashboard-status").className="dashboard-status";
        set("dashboard-status","Dernière actualisation : "+dateTime(data.generatedAt)+" UTC · Indicateurs cumulés, hors campagnes de test.");
    }
    window.refreshDashboard=async function(){
        if(busy)return;
        busy=true;$("dashboard-refresh").disabled=true;$("dashboard-period").disabled=true;
        $("dashboard-status").className="dashboard-status";
        set("dashboard-status","Actualisation en cours…");
        try{
            const r=await fetch("/api/dashboard?days="+encodeURIComponent($("dashboard-period").value),{cache:"no-store"});
            const data=await r.json();
            if(!r.ok)throw new Error();
            render(data);
        }catch{
            $("dashboard-body").hidden=true;
            $("dashboard-status").className="dashboard-status error-banner";
            set("dashboard-status","Lecture impossible. Vérifiez le stockage SQLite et réessayez.");
            serviceStatus(null);
        }finally{
            busy=false;$("dashboard-refresh").disabled=false;$("dashboard-period").disabled=false;
        }
    };
    $("dashboard-refresh").addEventListener("click",window.refreshDashboard);
    $("dashboard-period").addEventListener("change",window.refreshDashboard);
})();
