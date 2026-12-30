/* Navigation locale et validateurs historiques. Les contrôleurs métier restent indépendants. */
(() => {
    "use strict";
    const $=id=>document.getElementById(id);
    const pages = new Map(Array.from(document.querySelectorAll(".tab[data-page]")).map(button=>[button.dataset.page,button]));
    let activePage=null;

    function closeMobileMenu(){
        $("sidebar").classList.remove("nav-open");$("nav-toggle").setAttribute("aria-expanded","false");
    }
    function openPage(name,writeHash=true){
        const button=pages.get(name);
        if(!button)return;
        for(const [key,control] of pages){
            control.classList.toggle("active",key===name);
            if(key===name)control.setAttribute("aria-current","page");
            else control.removeAttribute("aria-current");
            $(key+"-content").classList.toggle("active",key===name);
        }
        $("current-page").textContent=button.dataset.title;
        document.title=button.dataset.title+" — NexoSimulator";
        const changed=activePage!==name;
        if(changed&&activePage==="journey")window.closeJourneyDialogs?.();
        activePage=name;
        if(writeHash && location.hash!=="#"+name)history.pushState(null,"","#"+name);
        closeMobileMenu();
        if(changed)window.scrollTo({top:0,behavior:"auto"});
        if(changed||!writeHash){
            if(name==="dashboard")window.refreshDashboard?.();
            if(name==="storage")window.refreshStorage?.();
            if(name==="scenario")window.loadScenarios?.();
            if(name==="emv")window.refreshEmv?.();
            if(name==="smartcard")window.refreshSmartcard?.();
            if(name==="contactless")window.refreshContactless?.();
            if(name==="journey")window.refreshJourney?.();
            if(name==="gateway")window.refreshGateway?.();
            if(name==="iso8583"){window.loadIso8583Profile?.();window.refreshIso8583Simulator?.();}
        }
    }
    window.switchTab=(_button,name)=>openPage(name);
    window.gotoPage=name=>openPage(name);
    for(const [name,button] of pages)button.addEventListener("click",()=>openPage(name));
    document.addEventListener("click",event=>{
        const target=event.target.closest("[data-go]");
        if(target)openPage(target.dataset.go);
    });
    $("nav-toggle").addEventListener("click",()=>{
        const opened=$("sidebar").classList.toggle("nav-open");
        $("nav-toggle").setAttribute("aria-expanded",String(opened));
    });
    function fromHash(){
        const name=location.hash.slice(1);
        // Le lien d'évitement ne change pas la page active.
        if(name==="main-content")return;
        if(pages.has(name))openPage(name,false);
        else openPage("dashboard",false);
    }
    window.addEventListener("hashchange",fromHash);
    window.addEventListener("popstate",()=>{const name=location.hash.slice(1)||"dashboard";if(name!==activePage)fromHash();});
    window.addEventListener("DOMContentLoaded",fromHash,{once:true});

    async function sendJsonRequest(url,textareaId,outputId){
        const output=$(outputId),editor=$(textareaId);
        output.style.display="block";output.style.color="#dce8f8";
        output.textContent="Validation XSD en cours…";
        try{
            JSON.parse(editor.value);
            // Envoyer le texte original (préserve les décimaux et les détections serveur de clés dupliquées).
            const response=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:editor.value});
            const data=await response.json();
            output.style.color=response.ok?"#9ff0c7":"#ffc0b8";
            output.textContent=(response.ok?"Validation acceptée":"Requête rejetée")+" · HTTP "+response.status+"\n\n"+JSON.stringify(data,null,2);
        }catch(error){
            output.style.color="#ffc0b8";
            output.textContent=error instanceof SyntaxError?"JSON invalide ou réponse non JSON.":"Erreur de communication.";
        }
    }
    window.sendNexoRequest=()=>sendJsonRequest("/api/nexo/sale","nexo-json","nexo-response");
    window.sendIsoRequest=()=>sendJsonRequest("/api/iso20022/pain001","iso-json","iso-response");
    $("nexo-send").addEventListener("click",window.sendNexoRequest);
    $("iso-send").addEventListener("click",window.sendIsoRequest);
})();
