"""Ajoute l'outil « Tester une séquence » dans la section Prédictions ESM-2 du rapport.

Le design du rapport n'est pas modifié : l'outil reprend ses classes et ses couleurs.
Relancer après build_esm2_report_section.py, qui réécrit cette section :
    .\\modele_sucres\\.venv\\Scripts\\python.exe modele_sucres\\7_outil_rapport.py
"""

import re
import sys

from commun import ICI

RAPPORT = ICI.parent / "rapports_execution" / "rapport_cazymes.html"
DEBUT, FIN = "<!-- archeaflow-esm2-outil:start -->", "<!-- archeaflow-esm2-outil:end -->"
ANCRE = "</section>\n<!-- archeaflow-esm2:end -->"

OUTIL = r"""
  <h3>Tester une séquence</h3>
  <p>Colle une séquence protéique (FASTA ou lettres seules). Le modèle tourne sur ce PC : lance d'abord le serveur local, dans PowerShell, depuis le dossier <code>archeaflow</code> :</p>
  <pre class="esm2-cmd"><code>.\modele_sucres\.venv\Scripts\python.exe modele_sucres\serveur_site.py</code></pre>
  <style>
  #esm2-outil{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:16px;margin:12px 0 4px}
  #esm2-outil textarea{width:100%;min-height:150px;box-sizing:border-box;padding:10px 12px;border:1px solid var(--line-strong);border-radius:var(--radius);background:var(--surface);color:var(--ink);font:13px/1.45 var(--mono);resize:vertical}
  #esm2-outil textarea:focus{outline:2px solid var(--acc-substrate);outline-offset:1px}
  #esm2-outil .esm2-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
  #esm2-res{border:1px solid var(--line);border-left:3px solid var(--acc-substrate);border-radius:var(--radius);background:var(--surface);padding:12px 14px;font-size:14px;color:var(--ink-soft)}
  #esm2-res .esm2-top{font-size:22px;font-weight:700;color:var(--ink);margin:2px 0 8px}
  #esm2-res .esm2-l{display:grid;grid-template-columns:80px 1fr 52px;gap:8px;align-items:center;margin:4px 0}
  #esm2-res .esm2-t{height:10px;background:var(--line);border-radius:var(--radius-sm);overflow:hidden}
  #esm2-res .esm2-t i{display:block;height:100%;background:var(--acc-substrate)}
  #esm2-res .esm2-l b{text-align:right;font-variant-numeric:tabular-nums}
  .esm2-cmd{background:var(--code-bg);border-radius:var(--radius-sm);padding:8px 12px;overflow-x:auto}
  @media (max-width:760px){#esm2-outil{grid-template-columns:minmax(0,1fr)}}
  </style>
  <div id="esm2-outil">
    <div><textarea id="esm2-in" spellcheck="false" aria-label="Séquence protéique" placeholder=">mon_enzyme&#10;MKTLLV…"></textarea>
    <div class="esm2-actions"><button class="dl primary" id="esm2-go">Prédire le substrat</button><button class="dl" id="esm2-ex">Charger l'exemple</button><button class="dl" id="esm2-clr">Effacer</button></div></div>
    <div id="esm2-res" aria-live="polite">Le substrat le plus probable s'affiche ici, avec un score pour chacune des cinq classes.</div>
  </div>
  <script>
  (function(){
    var N={starch:'Amidon',cellulose:'Cellulose',xylan:'Xylane',pectin:'Pectine',mannan:'Mannane'};
    var local=/^(127\.0\.0\.1|localhost)$/.test(location.hostname)&&location.port==='8770';
    var BASE=local?'':'http://127.0.0.1:8770';
    var $=function(i){return document.getElementById(i)},inp=$('esm2-in'),res=$('esm2-res'),go=$('esm2-go');
    var pc=function(v){return (v*100).toLocaleString('fr-FR',{maximumFractionDigits:1})+' %'};
    var esc=function(s){return String(s).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})};
    var hors=function(){res.innerHTML='<b>Le serveur local ne répond pas.</b><br>Lance la commande ci-dessus dans PowerShell, puis réessaie.'};
    function api(u,o){return fetch(BASE+u,o).then(function(r){return r.json().catch(function(){return{}}).then(function(j){if(!r.ok){var e=new Error(j.erreur||r.status);e.code=r.status;throw e}return j})})}
    $('esm2-clr').onclick=function(){inp.value='';inp.focus()};
    $('esm2-ex').onclick=function(){api('/api/exemple').then(function(j){inp.value=j.fasta}).catch(hors)};
    go.onclick=function(){
      if(!inp.value.trim()){inp.focus();return}
      go.disabled=true;res.textContent='ESM‑2 lit la séquence… La première fois prend quelques secondes.';
      api('/api/predire',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fasta:inp.value})}).then(function(j){
        var t=j.scores[0];
        res.innerHTML=(j.classe?'Substrat le plus probable':'Score trop faible. Meilleur candidat')+
          '<div class="esm2-top"'+(j.classe?'':' style="color:var(--muted)"')+'>'+esc(N[t.substrat]||t.substrat)+'</div>'+
          j.scores.map(function(s){return '<div class="esm2-l"><span>'+esc(N[s.substrat]||s.substrat)+'</span><span class="esm2-t"><i style="width:'+(s.score*100).toFixed(1)+'%"></i></span><b>'+pc(s.score)+'</b></div>'}).join('')+
          '<p style="margin:8px 0 0">'+j.longueur.toLocaleString('fr-FR')+' acides aminés · calcul sur '+(j.appareil==='cuda'?'la carte graphique':'le processeur')+'. '+
          (j.classe?'':'Aucun score n\'atteint '+pc(j.seuil)+'. ')+'Le modèle ne connaît que ces cinq classes : c\'est une hypothèse à vérifier.</p>';
      }).catch(function(e){
        if(e.code===400)res.innerHTML='<b>Ce texte ne ressemble pas à une seule séquence protéique.</b><br>'+esc(e.message);else hors();
      }).then(function(){go.disabled=false});
    };
    inp.onkeydown=function(e){if(e.key==='Enter'&&(e.ctrlKey||e.metaKey))go.click()};
  })();
  </script>
"""


def main():
    chemin = RAPPORT if len(sys.argv) < 2 else ICI.parent / sys.argv[1]
    html = chemin.read_bytes().decode("utf-8")
    bloc = DEBUT + OUTIL + "  " + FIN + "\n"
    if DEBUT in html:
        html = re.sub(re.escape(DEBUT) + ".*?" + re.escape(FIN) + "\n", lambda _: bloc, html, count=1, flags=re.S)
    else:
        if html.count(ANCRE) != 1:
            raise SystemExit("Section Prédictions ESM-2 introuvable dans " + str(chemin))
        html = html.replace(ANCRE, bloc + ANCRE)
    chemin.write_bytes(html.encode("utf-8"))
    print(f"Outil ajouté dans {chemin}")


if __name__ == "__main__":
    main()
