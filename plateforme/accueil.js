/* ===== Home: full-screen DNA hero (from the user's brief) with ArcheaFlow's own content ===== */
const H=(()=>{
const VID='https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20261201_153246_e82ad014-d624-4cfb-8c32-fa968f07f47f.mp4';
const img=(p,w)=>`https://images.higgs.ai/?default=1&output=webp&url=${encodeURIComponent(p)}&w=${w}&q=85`;
const PLATE=img('https://d2ol7oe51mr4n9.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/adf7bc8c-e291-4faa-93f6-582944da24ee.png',1920);
const PHOTOS=img('https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20261201_094757_95ba2255-48b2-4933-9e86-8adfe7a072ca.png',1000);
const KEYS=['GH','GT','CE','PL','AA','CBM'];
const NAME={GH:'Glycoside hydrolases',GT:'Glycosyl transferases',CE:'Carbohydrate esterases',PL:'Polysaccharide lyases',AA:'Auxiliary activities',CBM:'Carbohydrate-binding modules'};
const PAIR={A:'T',T:'A',G:'C',C:'G'};
const CLS={};(D.stats.classes||[]).forEach(c=>CLS[c.k]=c);
const geneOf=k=>(CLS[k]||{}).gene||null;
const OUT='cubic-bezier(.16,1,.3,1)',IO='cubic-bezier(.65,0,.35,1)',FADE=1.2;

/* ---------- page ---------- */
const MARK='<svg viewBox="0 0 34 34" fill="none" aria-hidden="true"><circle cx="17" cy="17" r="15.5" stroke="#e9f6f4" stroke-width="2.2"/><path d="M3 17c4.7-6 9.3-6 14 0s9.3 6 14 0" stroke="#e9f6f4" stroke-width="2.2" stroke-linecap="round"/><circle cx="17" cy="9" r="2.6" fill="#6fd6cf"/></svg>';
const ARROW='<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M6 14 14 6M7 6h7v7"/></svg>';
const LINES=[['Reading'],['Sugar','Enzymes','Hidden','in'],['Salt','Archaea.']];
const HEAD=LINES.map((l,i)=>`<span class="ln ln${i+1}" aria-hidden="true">${l.map(w=>`<span class="w"><span>${w}</span></span>`).join('<span class="sp"> </span>')}</span>`).join('');
function html(){
  const E=D.ai.eval.par_groupes_cosinus.esm2.exactitude,v=`muted playsinline preload="auto" crossorigin="anonymous" aria-hidden="true" src="${VID}"`;
  return`<section class="hero" aria-label="ArcheaFlow">
  <div class="bg"><video id="vid" ${v}></video><video id="vid2" ${v}></video></div><div class="shade"></div>
  <a class="h-logo fade" href="#home" aria-label="ArcheaFlow home">${MARK}ArcheaFlow</a><span class="h-logo tone fade" aria-hidden="true">${MARK}ArcheaFlow</span>
  <nav class="h-nav fade" aria-label="Main"><a href="#report">Report</a><a href="#atlas">Atlas</a><a href="#ai">AI model</a>
    <button class="burger" type="button" aria-label="Menu" aria-expanded="false" aria-controls="hmenu"><i></i><i></i></button>
    <div class="h-menu" id="hmenu" hidden><a href="#report">CAZyme report</a><a href="#atlas">Genomic atlas</a><a href="#ai">AI model</a><button type="button" data-seq>Gene sequences</button>
      <small>ArcheaFlow, by Mohammed Tayyib Benaissa · MIT license. Version 0.1.0-dev, still being validated: not for production yet.</small></div></nav>
  <h1 class="head" aria-label="Reading Sugar Enzymes Hidden in Salt Archaea.">${HEAD}</h1><div class="head tone" aria-hidden="true">${HEAD}</div>
  <button class="h-card fade" type="button" data-seq><span class="ph lab" role="img" aria-label="Scientist at a microscope"></span><span class="tx">Six classes,<br>real sequences.</span><span class="sq">${ARROW}</span></button>
  <div class="rule"></div>
  <div class="duo-card fade"><div class="ph dish" role="img" aria-label="Pipette over a Petri dish"></div></div>
  <div class="stat s1 fade"><b>${Math.round(E*100)}%</b><small>AI accuracy</small><p>On new enzymes,<br>for five plant sugars.</p><a class="sq" href="#ai/quality" aria-label="How the AI accuracy was tested">${ARROW}</a></div>
  <div class="vsep fade"></div>
  <div class="stat s2 fade"><b>${D.stats.cazymes}</b><small>CAZyme hits</small><p>Confirmed by two tools<br>in the genome sample1.</p><a class="sq" href="#report/families" aria-label="CAZyme families in the report">${ARROW}</a></div>
  <p class="copy fade"><u>One genome, ${nf(D.stats.proteins)} proteins.</u> ArcheaFlow finds the enzymes that build and break sugars.</p>
  <a class="cta fade" href="#report">Open the CAZyme Report<span class="sq">${ARROW}</span></a></section>
  <dialog id="seqd" data-theme="dark" aria-label="Gene sequences of the six enzyme classes"><div class="sd-bar">${KEYS.map(k=>`<button type="button" data-k="${k}" title="${NAME[k]}">${k}</button>`).join('')}<button class="x" type="button" data-close>Close</button></div><div class="seqv" id="seqv"></div></dialog>`;
}

/* ---------- sequence viewer ---------- */
const AA3={A:'Ala',R:'Arg',N:'Asn',D:'Asp',C:'Cys',Q:'Gln',E:'Glu',G:'Gly',H:'His',I:'Ile',L:'Leu',K:'Lys',M:'Met',F:'Phe',P:'Pro',S:'Ser',T:'Thr',W:'Trp',Y:'Tyr',V:'Val','*':'Stop'};
function seqHTML(k){
  const g=geneOf(k);if(!g)return`<p class="sv-none">No gene sequence was found for ${NAME[k]}.</p>`;
  const dna=g.dna,prot=g.protein,W=30,ctg=g.gene.replace(/_\d+$/,''),rev=g.strand!=='+';
  /* GenBank-style block: ruler, coding strand, partner strand, translation */
  const blocks=[];
  for(let o=0;o<dna.length;o+=W){const sq=dna.slice(o,o+W);
    let ru=' '.repeat(sq.length);for(let p=o+10;p<=o+sq.length;p+=10){const t=String(p);ru=ru.slice(0,p-o-t.length)+t+ru.slice(p-o)}
    const top=sq;
    const bot=[...sq].map(b=>PAIR[b]).join('');
    let aa='';for(let c=0;c+2<sq.length;c+=3){const n=(o+c)/3,a=prot[n]||'';aa+=`<span class="${n%2?'o':''}" title="${AA3[a]||''} · codon ${n+1} · ${sq.slice(c,c+3)}">${(AA3[a]||'---').padEnd(3)}</span>`}
    const pad=String(o+1).padStart(5);
    blocks.push(`<pre>${'         '}${ru}\n<b>5′</b>${pad}  ${top}  ${o+sq.length} <b>3′</b>\n<b>3′</b>${' '.repeat(5)}  ${bot}  ${' '.repeat(String(o+sq.length).length)} <b>5′</b>\n${'         '}<i>${aa}</i></pre>`)}
  /* gene map */
  const L=g.bp,x0=40,x1=560,sx=v=>x0+(x1-x0)*v/L,shown=Math.min(dna.length,L);
  const hl=rev?[sx(L-shown),sx(L)]:[sx(0),sx(shown)],ar=rev?`M${x0+10},14 L${x1},14 L${x1},30 L${x0+10},30 L${x0},22 Z`:`M${x0},14 L${x1-10},14 L${x1},22 L${x1-10},30 L${x0},30 Z`;
  const step=L>1500?500:250,ticks=[];for(let v=0;v<=L;v+=step){const x=rev?sx(L-v):sx(v);ticks.push(`<line x1="${x}" x2="${x}" y1="36" y2="40"/><text x="${x}" y="52">${nf(v)}</text>`)}
  const map=`<svg class="sv-map" viewBox="0 0 600 58" role="img" aria-label="Gene map: ${nf(L)} bp on the ${rev?'reverse':'forward'} strand; the first ${shown} bp are shown below">
    <line class="ax" x1="0" x2="600" y1="22" y2="22"/><path class="gn" d="${ar}"/><rect class="hl" x="${hl[0]}" y="14" width="${Math.max(2,hl[1]-hl[0])}" height="16"/>
    <g class="tk">${ticks.join('')}</g><text class="ed" x="${x0}" y="9">${nf(rev?g.end:g.start)}</text><text class="ed" x="${x1}" y="9" text-anchor="end">${nf(rev?g.start:g.end)}</text></svg>`;
  return`<div class="sv-top"><div><span class="sv-k">${k} · ${esc(NAME[k])}</span><h3>${esc(g.gene)}</h3></div>
    <dl class="sv-meta"><div><dt>Locus</dt><dd>${esc(ctg)}:${nf(g.start)}–${nf(g.end)} (${rev?'−':'+'})</dd></div><div><dt>CAZy family</dt><dd>${esc(g.family)} · ${g.tools}/3 dbCAN tools</dd></div>
    <div><dt>Length</dt><dd>${nf(g.bp)} bp · ${nf(g.aa)} aa</dd></div><div><dt>GC content</dt><dd>${g.gc}%</dd></div></dl></div>
  ${map}
  <div class="sv-seq">${blocks.join('')}</div>
  <p class="sv-note">First ${dna.length} of ${nf(g.bp)} bp, read 5′→3′ from the start codon. Translation with the standard bacterial and archaeal code (table 11). Source: Prodigal gene calls and dbCAN for sample1.</p>`;
}

function showSeq(k){$('#seqv').innerHTML=seqHTML(k);$$('#seqd [data-k]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.k===k));$('#seqd').scrollTop=0}

/* ---------- state: everything started here is undone by stop() ---------- */
let S=null,seen=false;
/* two copies of the clip, crossfaded for a loop without a cut */
function loop(s){
  let cur=$('#vid'),nxt=$('#vid2'),busy=false;s.looping=true;s.cur=()=>cur;nxt.style.transition='none';
  const tick=()=>{if(S!==s)return;s.raf=requestAnimationFrame(tick);
    if(busy||!cur.duration||cur.currentTime<cur.duration-FADE)return;
    busy=true;cur.style.transition='none';nxt.getAnimations().forEach(a=>a.cancel());
    nxt.style.opacity='0';nxt.currentTime=0;nxt.style.zIndex=2;cur.style.zIndex=1;
    nxt.play().then(()=>{if(S!==s)return;const a=nxt.animate([{opacity:0},{opacity:1}],{duration:FADE*1000,easing:'ease-in-out',fill:'forwards'});
      a.onfinish=()=>{if(S!==s)return;nxt.style.opacity='1';cur.pause();[cur,nxt]=[nxt,cur];busy=false}}).catch(()=>{busy=false})};
  tick();
}
function play(s){if(S!==s)return;(s.cur?s.cur():$('#vid')).play().then(()=>{if(S===s&&!s.looping)loop(s)}).catch(()=>{})}
function intro(s){
  const root=document.documentElement,first=!seen;seen=true;root.classList.add('js-intro');
  let ld=null;if(first){ld=document.createElement('div');ld.className='loader';ld.setAttribute('aria-hidden','true');ld.innerHTML=MARK+'<span>ArcheaFlow</span>';document.body.append(ld);s.ld=ld}
  /* back on the home page later: same entrance, without the loader */
  const off=first?0:1350,A=[],add=(el,kf,delay,duration,easing)=>{const a=el.animate(kf,{delay:Math.max(0,delay-off),duration,easing,fill:'forwards'});a.pause();A.push(a);return a};
  if(ld)add(ld,[{clipPath:'inset(0 0 0 0)'},{clipPath:'inset(100% 0 0 0)'}],1050,600,IO).onfinish=()=>ld.remove();
  $$('.head .w>span').forEach((w,i)=>add(w,[{transform:'translateY(112%)'},{transform:'translateY(0)'}],[1450,1750,1950,2100,2250,2450,2600][i%7],700,OUT));
  ['.h-logo','.h-nav','.h-card','.duo-card','.s1','.vsep','.s2','.copy','.cta'].forEach((q,i)=>$$('.hero '+q).forEach(e=>add(e,[{opacity:0,transform:'translateY(14px)'},{opacity:1,transform:'translateY(0)'}],1700+i*80,800,OUT)));
  add($('.hero .rule'),[{transform:'scaleX(0)'},{transform:'scaleX(1)'}],2050,900,IO);
  s.anims=A;let on=false;
  const go=()=>{if(on||S!==s)return;on=true;A.forEach(a=>a.play());s.t.push(setTimeout(()=>play(s),first?1050:0));
    const end=()=>{if(S!==s)return;root.classList.remove('js-intro');A.forEach(a=>a.cancel());if(ld)ld.remove()};
    Promise.all(A.map(a=>a.finished)).then(end).catch(()=>{});
    s.t.push(setTimeout(end,5500))}; /* never leave the page empty if the browser holds animations back */
  Promise.race([document.fonts.ready,new Promise(r=>setTimeout(r,1200))]).then(go);s.t.push(setTimeout(go,2500));
}
function start(){
  if(S)stop();const s=S={t:[],raf:0,anims:[],ab:new AbortController()},sig={signal:s.ab.signal};
  document.body.classList.add('home');M.innerHTML=html();
  $('.hero .bg').style.backgroundImage=`url("${PLATE}")`;$$('.hero .ph').forEach(e=>e.style.backgroundImage=`url("${PHOTOS}")`);
  const b=$('.burger'),m=$('#hmenu'),d=$('#seqd'),menu=o=>{m.hidden=!o;b.setAttribute('aria-expanded',String(o))};
  b.onclick=()=>menu(m.hidden);
  document.addEventListener('click',e=>{if(!e.target.closest('.h-nav'))menu(false)},sig);
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!m.hidden){menu(false);b.focus()}},sig);
  $$('[data-seq]').forEach(x=>x.onclick=()=>{menu(false);showSeq('GH');d.showModal()});
  $$('[data-k]',d).forEach(x=>x.onclick=()=>showSeq(x.dataset.k));$('[data-close]',d).onclick=()=>d.close();d.onclick=e=>{if(e.target===d)d.close()};
  if(calm)return;
  $$('.hero video').forEach(v=>v.muted=true);
  const v=$('#vid');v.addEventListener('loadeddata',()=>v.classList.add('on'),{once:true});
  /* the browser may pause the clip in a hidden tab: start it again on return */
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)play(s)},sig);
  intro(s);
}
function stop(){
  if(!S)return;const s=S;S=null;cancelAnimationFrame(s.raf);s.t.forEach(clearTimeout);s.ab.abort();s.anims.forEach(a=>a.cancel());if(s.ld)s.ld.remove();
  $$('.hero video').forEach(v=>{v.pause();v.removeAttribute('src');v.load()});
  document.documentElement.classList.remove('js-intro');document.body.classList.remove('home');
}
return{start,stop,get active(){return!!S}};
})();
