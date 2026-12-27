/* Laboratoire de tests: aucune requête métier n'est construite depuis le navigateur. */
(() => {
    "use strict";
    const $ = id => document.getElementById(id);
    const list = $("scenario-list");
    const selection = new Set();
    let catalog = [];
    let report = null;
    let loaded = false;
    let busy = false;

    const create = (tag, text, cls) => {
        const node = document.createElement(tag);
        if (text !== undefined) node.textContent = text;
        if (cls) node.className = cls;
        return node;
    };
    const displayed = () => catalog.filter(s =>
        ($("scenario-protocol").value === "ALL" || s.protocol === $("scenario-protocol").value) &&
        ($("scenario-category").value === "ALL" || s.category === $("scenario-category").value));
    const category = s => s.category === "NORMAL" ? "Normal" : "Exception";
    function status(message,kind="") {
        $("scenario-status").textContent=message;
        $("scenario-status").className="retailer-state"+(kind?" scenario-"+kind:"");
    }
    function controls() {
        $("scenario-selection").textContent=selection.size+" / "+catalog.length+" sélectionné(s)";
        $("scenario-run").disabled=busy || !selection.size;
        $("scenario-all").disabled=busy || !catalog.length;
        ["scenario-protocol","scenario-category","scenario-select-visible","scenario-clear"].forEach(id => {
            $(id).disabled=busy || !loaded;
        });
        list.querySelectorAll("input").forEach(cb => {cb.disabled=busy;});
    }
    function renderCatalog() {
        list.replaceChildren();
        const visible=displayed();
        if (!visible.length) list.append(create("p","Aucun scénario pour ce filtre.","retailer-note"));
        for(const s of visible) {
            const row=create("label",undefined,"scenario-option");
            const cb=create("input"); cb.type="checkbox";cb.checked=selection.has(s.id);
            cb.addEventListener("change",()=>{
                if(cb.checked)selection.add(s.id);else selection.delete(s.id);
                controls();
            });
            const copy=create("span",undefined,"scenario-option-text");
            const head=create("strong",s.id+" · "+s.title);
            const desc=create("small",s.objective);
            copy.append(head,desc);
            const badge=create("span",s.protocol+" · "+category(s),"scenario-tag");
            row.append(cb,copy,badge);
            list.append(row);
        }
        controls();
    }
    window.loadScenarios = async function() {
        if(loaded || busy)return;
        busy=true;controls();status("Chargement du catalogue…");
        try {
            const res=await fetch("/api/scenarios/catalog");
            if(!res.ok)throw new Error();
            const data=await res.json();
            catalog=data.scenarios;
            for(const protocol of new Set(catalog.map(s=>s.protocol))) {
                const option=create("option",protocol);option.value=protocol;
                $("scenario-protocol").append(option);
            }
            catalog.forEach(s=>selection.add(s.id));
            loaded=true;
            status("Catalogue "+data.catalogVersion+" · "+catalog.length+" scénarios disponibles.");
        } catch {
            status("Impossible de charger le catalogue. Rouvrez l’onglet pour réessayer.","fail");
        } finally {
            busy=false;renderCatalog();
        }
    };
    $("scenario-protocol").addEventListener("change",renderCatalog);
    $("scenario-category").addEventListener("change",renderCatalog);
    $("scenario-clear").addEventListener("click",()=>{selection.clear();renderCatalog();});
    $("scenario-select-visible").addEventListener("click",()=>{displayed().forEach(s=>selection.add(s.id));renderCatalog();});

    function showValue(value) {
        if(value===null)return "null";
        if(typeof value==="string")return value;
        return JSON.stringify(value);
    }
    function stateLabel(value) {
        return value==="PASS"?"PASS":value==="FAIL"?"FAIL":"ERROR";
    }
    function renderResults() {
        if(!report)return;
        const root=$("scenario-results");root.replaceChildren();
        let cases=report.cases;
        if($("scenario-only-fail").checked)cases=cases.filter(r=>r.status!=="PASS");
        if(!cases.length) {
            root.append(create("p","Aucun scénario en échec ou en erreur.","retailer-note"));return;
        }
        for(const c of cases) {
            const item=create("details",undefined,"scenario-result");
            item.open=c.status!=="PASS";
            const head=create("summary");
            const mark=create("span",stateLabel(c.status),"scenario-verdict scenario-"+c.status.toLowerCase());
            const title=create("span",c.id+" · "+c.title,"scenario-result-title");
            const meta=create("small",c.checks.length+" contrôles · "+c.durationMs+" ms");
            head.append(mark,title,meta);item.append(head);
            if(c.errorCode)item.append(create("p","Erreur technique : "+c.errorCode,"scenario-error"));
            const tableWrap=create("div",undefined,"storage-table-wrap");
            const table=create("table",undefined,"storage-table scenario-table");
            const thead=create("thead"),tr=create("tr");
            ["Contrôle","Attendu","Constaté","Résultat"].forEach(text=>tr.append(create("th",text)));
            thead.append(tr);table.append(thead);
            const body=create("tbody");
            for(const check of c.checks) {
                const row=create("tr",undefined,check.status==="FAIL"?"scenario-check-fail":"");
                row.append(create("td",check.label),create("td",showValue(check.expected)),create("td",showValue(check.actual)),
                           create("td",check.status,"scenario-check-"+check.status.toLowerCase()));
                body.append(row);
            }
            table.append(body);tableWrap.append(table);item.append(tableWrap);root.append(item);
        }
    }
    function renderReport() {
        $("scenario-report").hidden=false;
        $("scenario-meta").textContent="Campagne "+report.runId+" · "+report.startedAt+
            " · "+(report.durationMs/1000).toFixed(2)+" s (exécution des cas) · Catalogue "+report.catalogVersion;
        const counts=$("scenario-counters");counts.replaceChildren();
        [["Scénarios",report.summary.total,""],["PASS",report.summary.passed,"pass"],
         ["FAIL",report.summary.failed,"fail"],["ERROR",report.summary.errors,"error"],
         ["Contrôles",report.summary.checks,""]].forEach(([label,value,kind])=>{
            const tile=create("div",undefined,kind?"scenario-counter-"+kind:"");
            tile.append(create("span",label),create("strong",String(value)));counts.append(tile);
        });
        $("scenario-only-fail").checked=false;
        renderResults();
    }
    async function run(ids) {
        if(busy||!ids.length)return;
        report=null;$("scenario-report").hidden=true;
        busy=true;controls();status("Exécution de "+ids.length+" scénario(s) dans des bases temporaires…");
        try {
            const res=await fetch("/api/scenarios/run",{
                method:"POST",headers:{"Content-Type":"application/json"},
                body:JSON.stringify({scenarioIds:ids})
            });
            const data=await res.json();
            if(!res.ok) {
                status("Campagne non terminée : "+(data.detail||data.code||"Erreur HTTP "+res.status),"fail");return;
            }
            report=data;renderReport();
            status(data.status==="PASS"?"Campagne terminée : tous les scénarios ont réussi.":
                "Campagne terminée : consulter les écarts et erreurs dans le rapport.",
                data.status==="PASS"?"pass":"fail");
        } catch {
            status("Erreur de communication. Aucun rapport complet n’a été reçu.","fail");
        } finally {busy=false;controls();}
    }
    $("scenario-run").addEventListener("click",()=>run(catalog.filter(s=>selection.has(s.id)).map(s=>s.id)));
    $("scenario-all").addEventListener("click",()=>run(catalog.map(s=>s.id)));
    $("scenario-only-fail").addEventListener("change",renderResults);
    function save(content,type,extension) {
        if(!report)return;
        const blob=new Blob([content],{type});
        const href=URL.createObjectURL(blob);
        const a=create("a");a.href=href;a.download="nexosimulator-campagne-"+report.runId+"."+extension;
        document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(href),1000);
    }
    $("scenario-export-json").addEventListener("click",()=>save(JSON.stringify(report,null,2),"application/json","json"));
    function csvCell(value) {
        let text=value===null||value===undefined?"":typeof value==="string"?value:JSON.stringify(value);
        // Neutraliser les préfixes de formule pour les lecteurs de tableurs.
        if(/^[\s]*[=+\-@]/.test(text))text="'"+text;
        return '"'+text.replaceAll('"','""')+'"';
    }
    $("scenario-export-csv").addEventListener("click",()=>{
        if(!report)return;
        const rows=[["run_id","version","catalogue","date_utc","scenario","protocole","type","titre","statut_scenario","controle","attendu","constate","statut_controle","erreur"]];
        for(const c of report.cases) {
            const prefix=[report.runId,report.applicationVersion,report.catalogVersion,report.startedAt,
                c.id,c.protocol,c.category,c.title,c.status];
            for(const check of c.checks)rows.push([...prefix,check.label,check.expected,check.actual,check.status,c.errorCode||""]);
            if(!c.checks.length)rows.push([...prefix,"","","","",c.errorCode||""]);
        }
        save("\uFEFF"+rows.map(row=>row.map(csvCell).join(";")).join("\r\n"),"text/csv;charset=utf-8","csv");
    });
    controls();
})();
