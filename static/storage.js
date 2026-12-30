/* Historique en lecture seule et reprise par identifiants persistés. */
(() => {
    const $=id=>document.getElementById(id);
    const refresh=$("storage-refresh");
    function cards(id,items) {
        const parent=$(id); parent.replaceChildren();
        for(const [label,value] of items) {
            const box=document.createElement("div");
            const heading=document.createElement("span"); heading.textContent=label;
            const number=document.createElement("strong"); number.textContent=value;
            box.append(heading,number); parent.append(box);
        }
    }
    function table(id,items,columns,content,resume) {
        const body=$(id);body.replaceChildren();
        if(!items.length) {
            const tr=document.createElement("tr"),td=document.createElement("td");
            td.colSpan=columns;td.textContent="Aucune opération enregistrée.";tr.append(td);body.append(tr);return;
        }
        for(const row of items) {
            const tr=document.createElement("tr");
            for(const value of content(row)) {
                const td=document.createElement("td");td.textContent=value;tr.append(td);
            }
            if(resume) {
                const td=document.createElement("td"),button=document.createElement("button");
                button.type="button";button.className="secondary-btn";button.textContent="Ouvrir";
                button.addEventListener("click",()=>resume(row));td.append(button);tr.append(td);
            }
            body.append(tr);
        }
    }
    window.refreshStorage=async()=>{
        if(refresh.disabled)return;
        refresh.disabled=true;$("storage-status").textContent="Lecture de la base…";
        try {
            const response=await fetch("/api/storage/overview",{cache:"no-store"});
            const data=await response.json();
            if(!response.ok) throw new Error("Stockage indisponible (HTTP "+response.status+").");
            $("storage-status").textContent="SQLite disponible · Schéma "+data.schemaVersion+" · Historique persistant";
            cards("storage-counts",[
                ["Paiements Retailer",data.counts.nexo_payments],["Requêtes Retailer",data.counts.nexo_requests],
                ["Cycles ISO 20022",data.counts.iso_flows],["Messages ISO",data.counts.iso_messages],
                ["Écritures comptables",data.counts.iso_ledger_entries],["Relevés camt.053",data.counts.iso_statements],
                ["Transactions ISO 8583",data.counts.iso8583_transactions],["Décisions / événements ISO 8583",data.counts.iso8583_operations],
                ["Décisions passerelle NEXO / ISO 8583",data.counts.gateway_operations],["Événements d’audit",data.counts.audit_events]]);
            cards("storage-accounts",data.accounts.map(a=>[a.accountId,a.balance+" "+a.currency]));
            cards("storage-iso8583-cards",data.iso8583Cards.map(a=>[a.cardId,a.available===null?"—":a.available+" EUR disponibles"]));
            table("storage-iso8583",data.recentIso8583Transactions,7,r=>[
                r.rrn+" / "+r.cardId,r.mti,r.state,r.amount+" EUR",r.refunded+" EUR",r.parentRrn||"—"],
                ()=>window.gotoPage("iso8583"));
            table("storage-nexo",data.recentNexoPayments,5,r=>[
                r.saleTransactionId+" / "+r.ServiceID,r.state,r.amount+" "+r.currency,r.refunded+" "+r.currency],
                r=>window.resumeRetailerPayment(r));
            table("storage-iso",data.recentIsoFlows,4,r=>[r.originalMessageId,r.stage,r.requestedAmount+" EUR"],
                r=>window.resumeIsoFlow(r.flowId));
            table("storage-audit",data.recentAuditEvents,4,r=>[r.occurred_at,r.protocol,r.outcome,r.http_status]);
        } catch(e) {
            $("storage-status").textContent="Lecture de l’historique impossible. Vérifiez le service et réessayez.";
            for(const id of ["storage-counts","storage-accounts","storage-iso8583-cards","storage-nexo","storage-iso","storage-iso8583","storage-audit"])
                $(id).replaceChildren();
        } finally {refresh.disabled=false;}
    };
    refresh.addEventListener("click",window.refreshStorage);
})();
