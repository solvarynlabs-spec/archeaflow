/* ===== Home: one travelling 3D DNA helix per CAZyme class ===== */
const H=(()=>{
const KEYS=['GH','GT','CE','PL','AA','CBM'],N=KEYS.length,BH=2.4;
const ONE='#0b7073',COL={GH:ONE,GT:ONE,CE:ONE,PL:ONE,AA:ONE,CBM:ONE};
const NAME={GH:'Glycoside hydrolases',GT:'Glycosyl transferases',CE:'Carbohydrate esterases',PL:'Polysaccharide lyases',AA:'Auxiliary activities',CBM:'Carbohydrate-binding modules'};
const DO={GH:'They cut sugar chains apart.',GT:'They build new sugar chains.',CE:'They strip esters off sugars.',PL:'They split sugars without water.',AA:'They help the other enzymes.',CBM:'They hold on to sugars.'};
const CLS={};(D.stats.classes||[]).forEach(c=>CLS[c.k]=c);
const clamp=(v,a=0,b=1)=>Math.min(b,Math.max(a,v)),lerp=(a,b,t)=>a+(b-a)*t,mod=(a,n)=>((a%n)+n)%n;
const io3=t=>t<.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2,sine=t=>-(Math.cos(Math.PI*t)-1)/2;
function bez(x1,y1,x2,y2){const A=(a,b)=>1-3*b+3*a,B=(a,b)=>3*b-6*a,C=a=>3*a,f=(t,a,b)=>((A(a,b)*t+B(a,b))*t+C(a))*t,d=(t,a,b)=>3*A(a,b)*t*t+2*B(a,b)*t+C(a);
  return x=>{if(x<=0)return 0;if(x>=1)return 1;let t=x;for(let i=0;i<8;i++){const e=f(t,x1,x2)-x,s=d(t,x1,x2);if(Math.abs(e)<1e-5)break;if(Math.abs(s)<1e-6)break;t-=e/s}
    if(t<0||t>1){let lo=0,hi=1;t=x;for(let i=0;i<30;i++){const v=f(t,x1,x2);if(Math.abs(v-x)<1e-5)break;if(x>v)lo=t;else hi=t;t=(lo+hi)/2}}return f(t,y1,y2)}}
const glide=bez(.25,.75,.2,1),sweep=bez(.16,1,.3,1);
const hx2=h=>[1,3,5].map(i=>parseInt(h.slice(i,i+2),16)),toHex=a=>'#'+a.map(v=>Math.round(clamp(v,0,255)).toString(16).padStart(2,'0')).join('');
const mix=(a,b,w)=>{const p=hx2(a),q=hx2(b);return toHex(p.map((v,i)=>v*w+q[i]*(1-w)))};
const tint=k=>theme()==='dark'?'#0e2427':'#dcecea';
const rgba=(h,a)=>{const p=hx2(h);return`rgba(${p[0]},${p[1]},${p[2]},${a})`};
const coarse=matchMedia('(pointer:coarse)').matches,fine=matchMedia('(pointer:fine)').matches;

/* ---------- 2D art: helix sprites (cards, thumbs, fallback) and storm bits ---------- */
/* B-DNA model: 10.5 bp per turn, two sugar-phosphate backbones, stacked bases (purines A/G longer than pyrimidines T/C).
   Each class is drawn from the first 21 bases of a real sample1 gene of that class. */
const NBP=21,R0=.40,RS=.31,RSUG=.355,TURNS=NBP/10.5,PH2=2.5,SPAN=.9,TUBE=.034,FALLBACK='ATGAACCCGCTCACCACCACCGCG';
const DNA={bb:'#0b4f57',ph:'#15878a',sug:'#0e6b70'};
const BASE={A:'#0d5a60',T:'#5cbab4',G:'#16878a',C:'#a9ded9'},PAIR={A:'T',T:'A',G:'C',C:'G'};
const pur=c=>c==='A'||c==='G';
const geneOf=k=>(CLS[k]||{}).gene||null;
const seqOf=k=>((geneOf(k)||{}).dna||FALLBACK).replace(/[^ACGT]/g,'').padEnd(NBP,'A').slice(0,NBP);
const SPR={};
function helixSprite(k){
  if(SPR[k])return SPR[k];const seq=seqOf(k);
  const W=240,Hh=576,c=document.createElement('canvas');c.width=W;c.height=Hh;const x=c.getContext('2d'),s=W,top=Hh*(1-SPAN)/2,span=Hh*SPAN,cx=W/2;
  const P=(t,ph,r)=>{const a=t*TURNS*2*Math.PI+ph;return[cx+Math.cos(a)*r*s,top+t*span,Math.sin(a)]};
  const it=[];
  for(const ph of [0,PH2])for(let i=0;i<240;i++){const a=P(i/240,ph,R0),b=P((i+1)/240,ph,R0);it.push({z:(a[2]+b[2])/2,k:'l',w:TUBE*2*s,c:DNA.bb,a,b})}
  for(let i=0;i<NBP;i++){const t=(i+.5)/NBP,b1=seq[i],b2=PAIR[b1],f=pur(b1)?.56:.44;
    for(const ph of [0,PH2]){const p=P(t,ph,R0),g=P(t,ph,RSUG);it.push({z:p[2]+.02,k:'c',r:.06*s,c:DNA.ph,a:p});it.push({z:g[2]+.01,k:'c',r:.04*s,c:DNA.sug,a:g})}
    const s1=P(t,0,RS),s2=P(t,PH2,RS),m=[s1[0]+(s2[0]-s1[0])*f,s1[1],s1[2]+(s2[2]-s1[2])*f];
    it.push({z:(s1[2]+m[2])/2-.03,k:'l',w:.05*s,c:BASE[b1],a:s1,b:[m[0]-(s2[0]-s1[0])*.02,m[1]]});
    it.push({z:(s2[2]+m[2])/2-.03,k:'l',w:.05*s,c:BASE[b2],a:[m[0]+(s2[0]-s1[0])*.02,m[1]],b:s2})}
  it.sort((p,q)=>p.z-q.z);x.lineCap='round';
  for(const o of it){const col=mix(o.c,'#04161a',.6+.4*(o.z+1)/2);
    if(o.k==='l'){x.strokeStyle=col;x.lineWidth=o.w;x.beginPath();x.moveTo(o.a[0],o.a[1]);x.lineTo(o.b[0],o.b[1]);x.stroke()}
    else{const g=x.createRadialGradient(o.a[0]-o.r*.35,o.a[1]-o.r*.35,o.r*.1,o.a[0],o.a[1],o.r);g.addColorStop(0,mix(col,'#ffffff',.55));g.addColorStop(1,col);x.fillStyle=g;x.beginPath();x.arc(o.a[0],o.a[1],o.r,0,7);x.fill()}}
  return SPR[k]=c.toDataURL();
}
const BITS={};
function bit(type,col){const key=type+col;if(BITS[key])return BITS[key];const c=document.createElement('canvas');c.width=c.height=160;const x=c.getContext('2d');
  if(type==='hex'){x.translate(80,80);x.beginPath();for(let i=0;i<6;i++){const a=Math.PI/3*i+Math.PI/6;x.lineTo(Math.cos(a)*58,Math.sin(a)*58)}x.closePath();x.fillStyle=col;x.fill();x.lineWidth=10;x.strokeStyle='rgba(255,255,255,.85)';x.stroke();
    x.fillStyle='#fff';x.beginPath();x.arc(0,-58,11,0,7);x.fill();x.beginPath();x.arc(50,29,9,0,7);x.fill()}
  else{x.fillStyle=col;x.beginPath();x.arc(80,80,64,0,7);x.fill();x.fillStyle='#fff';x.font='900 78px "Archivo Black","Arial Black",sans-serif';x.textAlign='center';x.textBaseline='middle';x.fillText(type,80,86)}
  return BITS[key]=c.toDataURL()}
const LETCOL={A:'#0b5e63',T:'#14878a',G:'#3fa6a2',C:'#7cc4bf'};

/* ---------- WebGL (three.js) with a 2D fallback ---------- */
let G=null,glTry=null;
async function initGL(){
  try{
    const T=await import('three'),{RoomEnvironment}=await import('three/addons/environments/RoomEnvironment.js');
    const canvas=$('#gl'),r=new T.WebGLRenderer({canvas,antialias:true,alpha:true});
    r.outputColorSpace=T.SRGBColorSpace;r.toneMapping=T.NoToneMapping;
    const scene=new T.Scene(),pm=new T.PMREMGenerator(r);scene.environment=pm.fromScene(new RoomEnvironment(),.04).texture;
    scene.add(new T.AmbientLight(0xffffff,.55));const dl=new T.DirectionalLight(0xffffff,1.1);dl.position.set(-.6,.9,1.4);scene.add(dl);
    const cam=new T.PerspectiveCamera(30,1,10,4000);
    class HC extends T.Curve{constructor(ph,r){super();this.ph=ph;this.r=r}getPoint(t,o=new T.Vector3()){const a=t*TURNS*2*Math.PI+this.ph;return o.set(Math.cos(a)*this.r,(.5-t)*BH*SPAN,Math.sin(a)*this.r)}}
    const c1=new HC(0,R0),c2=new HC(PH2,R0),q1=new HC(0,RS),q2=new HC(PH2,RS),u1=new HC(0,RSUG),u2=new HC(PH2,RSUG);
    const g1=new T.TubeGeometry(c1,320,TUBE,12,false),g2=new T.TubeGeometry(c2,320,TUBE,12,false),sph=new T.SphereGeometry(1,20,14),box=new T.BoxGeometry(1,1,1,1,1,1);
    const PHM=[],SUM=[],ex=new T.Vector3(1,0,0),one=new T.Quaternion(),cap=[],BM={};
    for(let i=0;i<NBP;i++){const t=(i+.5)/NBP;for(const [c,u] of [[c1,u1],[c2,u2]]){PHM.push(new T.Matrix4().compose(c.getPoint(t),one,new T.Vector3(.06,.06,.06)));SUM.push(new T.Matrix4().compose(u.getPoint(t),one,new T.Vector3(.04,.04,.04)))}}
    for(const k of KEYS){const seq=seqOf(k),M={A:[],T:[],G:[],C:[]};
      for(let i=0;i<NBP;i++){const t=(i+.5)/NBP,b1=seq[i],b2=PAIR[b1],f=pur(b1)?.56:.44;
        const s1=q1.getPoint(t),s2=q2.getPoint(t),d=s2.clone().sub(s1),L=d.length(),dir=d.clone().normalize(),q=new T.Quaternion().setFromUnitVectors(ex,dir),gap=.012;
        const h1=L*f-gap,h2=L*(1-f)-gap;
        M[b1].push(new T.Matrix4().compose(s1.clone().addScaledVector(dir,h1/2),q,new T.Vector3(h1,.026,.08)));
        M[b2].push(new T.Matrix4().compose(s2.clone().addScaledVector(dir,-h2/2),q,new T.Vector3(h2,.026,.08)))}
      BM[k]=M}
    for(const c of [c1,c2])for(const t of [0,1])cap.push(new T.Matrix4().compose(c.getPoint(t),one,new T.Vector3(TUBE,TUBE,TUBE)));
    const sc=document.createElement('canvas');sc.width=sc.height=128;const sx=sc.getContext('2d'),gr=sx.createRadialGradient(64,64,0,64,64,64);gr.addColorStop(0,'rgba(8,40,44,.5)');gr.addColorStop(1,'rgba(8,40,44,0)');sx.fillStyle=gr;sx.fillRect(0,0,128,128);
    const stex=new T.CanvasTexture(sc),sgeo=new T.PlaneGeometry(1.25,1.04*BH);
    const phys=(c,r=.42,cc=.35)=>new T.MeshPhysicalMaterial({color:c,roughness:r,metalness:0,clearcoat:cc,clearcoatRoughness:.35,envMapIntensity:.55,transparent:true});
    const inst=(geo,mat,M)=>{const m=new T.InstancedMesh(geo,mat,Math.max(1,M.length));m.count=M.length;M.forEach((x,k)=>m.setMatrixAt(k,x));return m};
    const bars=[];
    for(let i=0;i<12;i++){
      const grp=new T.Group(),mBB=phys(DNA.bb,.38,.5),mPH=phys(DNA.ph,.3,.6),mSU=phys(DNA.sug,.45,.3),mB={};for(const n in BASE)mB[n]=phys(BASE[n],.5,.25);
      grp.add(new T.Mesh(g1,mBB),new T.Mesh(g2,mBB),inst(sph,mBB,cap),inst(sph,mPH,PHM),inst(sph,mSU,SUM));
      const v={};for(const k of KEYS){const g=new T.Group();for(const n in BASE)if(BM[k][n].length)g.add(inst(box,mB[n],BM[k][n]));g.visible=false;grp.add(g);v[k]=g}
      grp.rotation.order='ZYX';
      const sm=new T.MeshBasicMaterial({map:stex,transparent:true,depthWrite:false}),sh=new T.Mesh(sgeo,sm);sh.renderOrder=-1;
      scene.add(sh,grp);bars.push({grp,sh,sm,v,mats:[mBB,mPH,mSU,...Object.values(mB)],k:null})}
    G={T,r,scene,cam,bars};resize();$('#glfb').hidden=true;$('#gl').hidden=!S;document.body.classList.add('gl');return true;
  }catch(e){console.warn('ArcheaFlow: 3D unavailable, using 2D helices.',e);return false}
}
function setK(b,k){if(b.k===k)return;b.k=k;if(G&&b.v){for(const n in b.v)b.v[n].visible=n===KEYS[k]}else if(!G)b.img.src=helixSprite(KEYS[k])}
function hideAll(){if(G)G.bars.forEach(b=>{b.grp.visible=b.sh.visible=false});else $$('#glfb img').forEach(i=>i.style.opacity=0)}
function place(i,k,s){
  if(G){const b=G.bars[i],vis=s.op>.01;b.grp.visible=vis;b.sh.visible=vis&&(s.shadow??1)>0;if(!vis)return;setK(b,k);
    const sc=s.h/BH,vw=S.vw,vh=S.vh;b.grp.position.set(s.x-vw/2,vh/2-s.y,s.z||0);b.grp.scale.set(sc*(s.sx||1),sc*(s.sy||1),sc);
    b.grp.rotation.set((s.rx||0)*Math.PI/180,(s.ry||0)*Math.PI/180,-(s.rz||0)*Math.PI/180);b.mats.forEach(m=>{m.opacity=s.op;m.transparent=s.op<.999;m.depthWrite=true});
    b.sh.position.set(s.x-vw/2,vh/2-(s.y+.05*s.h),(s.z||0)-.32*s.h);b.sh.rotation.set(0,0,-(s.rz||0)*Math.PI/180);
    b.sh.scale.set(sc*Math.max(.3,Math.abs(Math.cos((s.ry||0)*Math.PI/180))),sc,1);b.sm.opacity=.5*s.op*(s.shadow??1);return}
  const b=S.fb[i];setK(b,k);const w=s.h/BH;b.img.style.width=w+'px';b.img.style.height=s.h+'px';b.img.style.opacity=s.op;b.img.style.zIndex=Math.round(1000+(s.z||0));
  b.img.style.transform=`translate(${s.x-w/2}px,${s.y-s.h/2}px) rotate(${s.rz||0}deg) perspective(1400px) rotateX(${s.rx||0}deg) rotateY(${s.ry||0}deg) scale(${s.sx||1},${s.sy||1})`;
}

/* ---------- page ---------- */
const ICO={dna:'M7 3c0 7 10 7 10 18M17 3c0 7-10 7-10 18M8 6h8M8 18h8',genes:'M4 6h16M4 12h10M4 18h13',enz:'M12 3l7.8 4.5v9L12 21l-7.8-4.5v-9zM12 8v8M8.5 10l7 4',star:'M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.5 6.7 19.4l1.2-6L3.4 9.3l6-.7z',
  report:'M4 4h11l5 5v11H4zM15 4v5h5M8 13h8M8 17h5',atlas:'M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3zM9 3v15M15 6v15',ai:'M12 3v3M12 18v3M3 12h3M18 12h3M7 7h10v10H7zM10 10h4v4h-4z'};
const svg=(p,vb='0 0 24 24')=>`<svg viewBox="${vb}" aria-hidden="true"><path d="${p}"/></svg>`;
function steps(){const St=D.stats,c=CLS[KEYS[S.cur]]||{};return[
  {h:'Read the<br>genome',c:'Checked for quality.<br>Close to Halarchaeum.',ry:0,ic:'dna'},
  {h:'Find the<br>genes',c:`${nf(St.proteins)} proteins.<br>Mostly acidic, built for salt.`,ry:180,ic:'genes'},
  {h:'Spot the<br>enzymes',c:`${St.cazymes} confirmed observations.<br>${St.clusters} gene clusters.`,ry:360,ic:'enz'},
  {h:NAME[KEYS[S.cur]].split(' ').map(w=>w.length>9?`<small>${w}</small>`:w).join('<br>'),c:`${c.confirmed??'–'} confirmed in sample1.<br>${DO[KEYS[S.cur]]}`,ry:720,ic:'star'}]}
function html(){
  const St=D.stats;
  return`<div class="hx" id="hx">
  <section id="flavors" aria-label="The six enzyme classes"><div class="reveal"></div><div class="rings"></div><div class="bits"></div><div class="arc" aria-hidden="true"></div>
    <button id="play" type="button" aria-label="Next class"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M2.5 9h12.5M10 4l5 5-5 5"/></svg></button>
    <h1 id="title" class="disp" aria-live="polite"></h1><div id="count" class="disp" aria-hidden="true">01</div><div class="hint" id="hint" aria-hidden="true"></div>
    <button id="auto" type="button" aria-pressed="true"><i><svg class="pa" viewBox="0 0 10 10"><rect x="1.5" y="1" width="2.4" height="8" rx="1"/><rect x="6.1" y="1" width="2.4" height="8" rx="1"/></svg><svg class="pl" viewBox="0 0 10 10"><path d="M2.5 1.2v7.6L9 5z"/></svg></i>AUTOPLAY</button></section>
  <section id="inside" aria-label="How ArcheaFlow works"><div class="pin"><div class="in-dark"></div><div class="inF"><div class="in-num disp" aria-hidden="true">01</div><div id="inBar"></div></div></div></section>
  <div id="inFront"><div class="inF"><h2 class="in-head disp"></h2><div class="in-icons">${['dna','genes','enz','star'].map((k,i)=>`<button type="button" data-i="${i}" aria-label="Step ${i+1}">${svg(ICO[k])}</button>`).join('')}</div><p class="in-cap"></p></div><div class="storm"></div></div>
  <section id="shop" aria-label="Enzyme classes in sample1"><h2 class="disp"><span class="rv-l"><span>Six enzyme</span></span><span class="rv-l"><span>classes</span></span></h2>
    <p class="shop-cap">Carbohydrate enzymes come in six classes.<br>Counted when two tools agree.<br>Open one in the CAZyme report.</p>
    <div class="cards6">${KEYS.map((k,i)=>{const c=CLS[k]||{};return`<article class="c6" data-i="${i}" style="transition-delay:${i*80}ms"><div class="code disp">${k}</div><img class="pk" alt="" draggable="false" src="${helixSprite(k)}"><div class="nm">${NAME[k]}<span>${c.confirmed??0} confirmed · ${c.total??0} in total</span></div><a class="add" href="#report/families" aria-label="Open ${NAME[k]} in the CAZyme report">${svg('M5 12h14M13 6l6 6-6 6')}</a></article>`}).join('')}</div>
    <div class="seqv" id="seqv" aria-live="polite"></div></section>
  <section id="range" aria-label="Three views of one genome"><h2 class="disp"><span class="rv-l"><span>Open</span></span><span class="rv-l"><span><span class="box3">3</span> views of</span></span><span class="rv-l"><span>one genome</span></span></h2>
    <p class="range-cap">The two reports are shown whole, exactly as ArcheaFlow made them. Pick a class to see its count.</p>
    <div class="thumbs">${KEYS.map((k,i)=>`<button class="th" type="button" data-i="${i}" aria-pressed="false" aria-label="Show ${NAME[k]}"><span class="sq"><img alt="" src="${helixSprite(k)}"><span class="rg">✓</span></span><span class="nm">${k}</span></button>`).join('')}</div>
    <a id="buy" href="#report">Open the CAZyme report <em>${St.cazymes} enzymes</em></a>
    <div class="glow">${[['report','CAZyme report','Enzymes · clusters','50.2%','37%'],['atlas','Genomic atlas','Quality · taxonomy','34.8%','59.3%'],['ai','AI model','Sugar predictions','64.8%','59.3%']].map(x=>`<a class="slot" href="#${x[0]}" style="left:${x[3]};top:${x[4]}"><i>${svg(ICO[x[0]])}</i><b>${x[1]}</b><small>${x[2]}</small></a>`).join('')}</div></section></div>`;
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
    const top=[...sq].map((b,q)=>o+q<NBP?`<mark>${b}</mark>`:b).join('');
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
  <p class="sv-note">First ${dna.length} of ${nf(g.bp)} bp, read 5′→3′ from the start codon. Shaded: the ${NBP} base pairs drawn on the helix. Translation with the standard bacterial and archaeal code (table 11). Source: Prodigal gene calls and dbCAN for sample1.</p>`;
}
let svK=null;function showSeq(k,anim){if(svK===k)return;svK=k;soft($('#seqv'),seqHTML(k),anim?{out:180,gap:30,inn:420}:{out:1,gap:0,inn:1})}

/* ---------- state ---------- */
let S=null;
const SLOT=[[0,0,430,0,0],[245,24,330,4,16],[452,44,312,8,26],[660,80,296,12,34],[860,118,280,15,40]];
function resize(){if(!S)return;const vw=document.documentElement.clientWidth,vh=innerHeight;S.vw=vw;S.vh=vh;S.phone=vw<820;
  if(G){G.r.setPixelRatio(Math.min(devicePixelRatio||1,S.phone?1.75:2));G.r.setSize(vw,vh,false);const D0=clamp(1500*Math.min(vw/1440,vh/900),1000,2200);
    G.cam.position.set(0,0,D0);G.cam.fov=2*Math.atan(vh/2/D0)*180/Math.PI;G.cam.aspect=vw/vh;G.cam.near=10;G.cam.far=4*D0;G.cam.updateProjectionMatrix()}
  for(const id of ['gl','glfb']){const e=$('#'+id);e.style.height=vh+'px'}
  const k=S.phone?Math.min(vw/390,vh/780):Math.min(vw/1440,vh/900);$$('.inF').forEach(e=>e.style.setProperty('--k',k));
  fitTitle();}
function fitTitle(){if(!S||S.cur<0)return;const t=$('#title'),name=NAME[KEYS[S.cur]].toUpperCase(),x=document.createElement('canvas').getContext('2d');x.font='900 100px "Archivo Black","Arial Black",sans-serif';
  const hero=$('#flavors').getBoundingClientRect(),u=Math.min(S.vw/1440,hero.height/900);
  if(S.phone){const lw=Math.max(...name.split(' ').map(w=>x.measureText(w).width));t.style.fontSize=Math.min(clamp(S.vw*.125,40,64),(S.vw-36)*100/lw)+'px'}
  else t.style.fontSize=Math.min(96*u,760*u*100/x.measureText(name).width)+'px'}
const words=n=>n.toUpperCase().split(' ').map(w=>`<span class="w">${[...w].map(c=>`<span class="l">${esc(c)}</span>`).join('')}</span>`).join('<span class="sp"> </span>');
function setTitle(dir,anim){const t=$('#title'),name=NAME[KEYS[S.cur]];fitTitle();
  if(!anim||calm){t.innerHTML=`<span class="tl">${words(name)}</span>`;return}
  const old=t.querySelector('.tl:last-child');if(old){old.style.cssText='position:absolute;left:0;right:0;top:0';$$('.l',old).forEach((l,i)=>l.animate([{transform:'translateY(0)',opacity:1},{transform:`translateY(${-110*dir}%)`,opacity:0}],{duration:300,delay:11*i,easing:'cubic-bezier(.45,0,.75,.3)',fill:'forwards'}));setTimeout(()=>old.remove(),300+11*30)}
  const nw=document.createElement('span');nw.className='tl';nw.innerHTML=words(name);t.append(nw);
  $$('.l',nw).forEach((l,i)=>l.animate([{transform:`translateY(${110*dir}%)`,opacity:0},{transform:'translateY(0)',opacity:1}],{duration:620,delay:120+22*i,easing:'cubic-bezier(.22,1,.36,1)',fill:'backwards'}))}
function soft(el,html,o={}){if(!el)return;if(calm){el.innerHTML=html;return}const out=o.out||220,gap=o.gap||60,inn=o.inn||380;
  el.animate([{translate:'0 0',opacity:1},{translate:'0 -10px',opacity:0}],{duration:out,easing:'cubic-bezier(.5,0,.75,0)',fill:'forwards'});
  setTimeout(()=>{el.innerHTML=html;el.animate([{translate:'0 14px',opacity:0},{translate:'0 0',opacity:1}],{duration:inn,easing:'cubic-bezier(.22,1,.36,1)',fill:'forwards'})},out+gap)}
const hintHTML=()=>{const k=KEYS[S.cur],c=CLS[k]||{};return`${c.confirmed??0} confirmed · ${c.total??0} in total<b>${DO[k]}</b>`};

function flavour(i,dir,anim){
  if(!S)return;const prev=S.cur;S.cur=mod(i,N);const k=KEYS[S.cur],col=tint(k);
  setFlav(col);
  if(prev!==S.cur||!anim){setTitle(dir,anim&&prev!==S.cur);soft($('#count'),String(S.cur+1).padStart(2,'0'));soft($('#hint'),hintHTML(),{out:200,gap:40,inn:420})}
  $$('.c6').forEach((c,j)=>c.classList.toggle('live',j===S.cur));showSeq(k,anim);$$('.th').forEach((b,j)=>b.setAttribute('aria-pressed',j===S.cur));
  const gw=$('#range .glow');gw.style.setProperty('--g',rgba(COL[k],.72));gw.classList.remove('pulse');void gw.offsetWidth;gw.classList.add('pulse');
  if(S.step===3)softIn(3);
}
function setFlav(col){document.documentElement.style.setProperty('--flav',col);const m=$('meta[name=theme-color]');if(m)m.content=col}
function finishReveal(){if(!S.rev)return;setFlav(S.rev.col);const r=$('#flavors .reveal');r.style.setProperty('--rv','transparent');r.style.maskImage=r.style.webkitMaskImage='';S.rev=null}
function goTo(t,dur){
  const from=S.pos,d=Math.abs(t-from);S.target=t;
  if(calm){S.pos=t;S.tw=null;flavour(t,Math.sign(t-from)||1,false);return}
  S.tw={from,to:t,t0:performance.now(),dur:dur||650+160*Math.max(0,d-1),ease:glide,fired:false};
}
function centreNow(){return mod(Math.round(S.target),N)}

/* ---------- hero arc ---------- */
function arcState(k,j,now,hero){
  const u=S.phone?Math.min(S.vw/560,hero.height/980):Math.min(S.vw/1440,hero.height/900),sp=S.phone?1.02:1,cx=S.vw/2,cy=hero.top+(S.phone?hero.height*.4:hero.height/2-78*u);
  const a=Math.min(Math.abs(k),4),i=Math.floor(a),f=a-i,r0=SLOT[i],r1=SLOT[Math.min(i+1,4)],row=r0.map((v,n)=>lerp(v,r1[n],f)),sg=Math.sign(k);
  const st={x:cx+sg*row[0]*u*sp,y:cy+row[1]*u,h:row[2]*u,rz:sg*row[3],ry:-sg*row[4],rx:0,z:-a*34*u,op:a<=3.3?1:clamp(1-(a-3.3)/.6),shadow:1};
  if(!calm){const b=Math.sin(now/4600*2*Math.PI+1.37*j);st.y-=(.5*b+.5)*9*u;st.rz+=.4*b;st.ry+=now/14000*360%360}
  S.u=u;S.slotPx=245*u*sp;S.cx=cx;S.cy=cy;return st;
}
const blend=(A,B,t)=>{const o={};for(const k of ['x','y','h','rz','ry','rx','z','op','shadow','sx','sy'])o[k]=lerp(A[k]??(k==='sx'||k==='sy'?1:0),B[k]??(k==='sx'||k==='sy'?1:0),t);return o};
function poke(now){const t=(now-S.poke)/500;if(!S.poke||t>=1)return[1,1];const K=[[0,1,1],[.3,1.06,.93],[.6,.97,1.04],[1,1,1]];for(let i=1;i<K.length;i++)if(t<=K[i][0]){const f=(t-K[i-1][0])/(K[i][0]-K[i-1][0]);return[lerp(K[i-1][1],K[i][1],f),lerp(K[i-1][2],K[i][2],f)]}return[1,1]}

/* ---------- section 2 ---------- */
function softIn(i){const s=steps()[i];soft($('.in-head'),s.h,{out:240,gap:40,inn:460});soft($('.in-num'),String(i+1).padStart(2,'0'),{out:240,gap:40,inn:460});soft($('.in-cap'),s.c,{out:240,gap:40,inn:460})}
function setStep(i,instant){
  const prev=S.step;S.step=i;$$('.in-icons button').forEach((b,j)=>j===i?b.setAttribute('aria-current','step'):b.removeAttribute('aria-current'));
  const to=steps()[i].ry;
  if(instant||calm||prev<0){S.ang=to;S.flip=null;const s=steps()[i];$('.in-head').innerHTML=s.h;$('.in-num').textContent=String(i+1).padStart(2,'0');$('.in-cap').innerHTML=s.c;return}
  const half=clamp(Math.abs(to-S.ang)/180,.4,2),dur=720*half;S.flip={from:S.ang,to,t0:performance.now(),dur};
  clearTimeout(S.swapT);S.swapT=setTimeout(()=>softIn(S.step),.38*Math.min(dur,720));
}
function stormInit(){const L=$('.storm');L.innerHTML='';S.storm=[];let seed=7;const rnd=()=>(seed=(seed*16807)%2147483647)/2147483647;
  for(let i=0;i<20;i++){const own=rnd()<.7,img=document.createElement('img');img.alt='';const typ=own?'hex':'ATGC'[Math.floor(rnd()*4)];
    S.storm.push({img,own,typ,a:rnd()*Math.PI*2,ph:i/20+rnd()*.03,spin:(rnd()<.5?-1:1)*360,size:.7+rnd()*.7});L.append(img)}}

/* ---------- loop ---------- */
function frame(now){
  if(!S)return;S.raf=requestAnimationFrame(frame);const dt=Math.min(64,now-(S.last||now));S.last=now;
  const vw=S.vw,vh=S.vh;
  if(S.sw.on){S.sw.cur+=(S.sw.tgt-S.sw.cur)*(1-Math.exp(-dt/120));if(Math.abs(S.sw.tgt-S.sw.cur)<.5){S.sw.cur=S.sw.tgt;S.sw.on=false}scrollTo(0,S.sw.cur)}
  if(S.tw){const w=S.tw,t=clamp((now-w.t0)/w.dur);S.pos=lerp(w.from,w.to,w.ease(t));
    if(!w.fired&&t>=.12&&w.flav!==false){w.fired=true;const nc=mod(Math.round(w.to),N);if(nc!==S.cur)flavour(nc,Math.sign(w.to-w.from)||1,true)}
    if(t>=1){S.pos=w.to;S.tw=null;if(w.done)w.done()}}
  const hero=$('#flavors').getBoundingClientRect();
  if(S.rev){const t=clamp((now-S.rev.t0)/420),R=1.45*Math.max(...[[0,hero.top],[vw,hero.top],[0,hero.bottom],[vw,hero.bottom]].map(([x,y])=>Math.hypot(x-S.cx,y-S.cy))),r=R*glide(t),f=Math.max(60,.35*r);
    const el=$('#flavors .reveal'),cy=S.cy-hero.top,m=`radial-gradient(circle at ${S.cx}px ${cy}px,#000 ${Math.max(0,r-f)}px,transparent ${r}px)`;el.style.webkitMaskImage=el.style.maskImage=m;if(t>=1)finishReveal()}
  const ins=$('#inside').getBoundingClientRect(),shop=$('#shop').getBoundingClientRect();
  const p1=clamp(1-ins.top/vh),p3=clamp((vh-shop.top)/(.7*vh)),p=clamp(-ins.top/(ins.height-vh)),q=clamp((p-.76)/.24);
  const step=Math.floor(Math.min(p,.759)/.19);if(step!==S.step)setStep(step);
  if(S.flip){const f=S.flip,t=clamp((now-f.t0)/f.dur);S.ang=lerp(f.from,f.to,sine(t));if(t>=1)S.flip=null}
  /* front layer that mimics sticky above the canvas */
  const fr=$('#inFront'),vis=ins.bottom>0&&ins.top<vh;fr.style.visibility=vis?'visible':'hidden';
  if(vis){const pinY=ins.top>0?ins.top:ins.bottom<vh?ins.bottom-vh:0;fr.style.transform=`translateY(${pinY}px)`;const fo=1-clamp(4*q);fr.querySelector('.inF').style.opacity=fo;$('.in-num').style.opacity=fo;$('.in-dark').style.opacity=clamp(3.5*q)*.42}
  if(S.storm){const Rr=.55*Math.hypot(vw,vh),base=.085*Math.min(vw,vh),k=KEYS[S.cur];
    for(const s of S.storm){const sv=clamp((q-.45*s.ph)/.55);if(calm||q<=0||q>=1||sv<=0||sv>=1){s.img.style.opacity=0;continue}
      const src=s.own?bit('hex',COL[k]):bit(s.typ,LETCOL[s.typ]);if(s.src!==src){s.img.src=src;s.src=src}
      const rad=(.06+Math.pow(sv,1.5)*.95)*Rr,x=vw/2+Math.cos(s.a)*rad,y=vh/2+Math.sin(s.a)*rad*.8,sz=base*s.size,sc=.2+1.7*sv;
      s.img.style.width=s.img.style.height=sz+'px';s.img.style.transform=`translate(${x-sz/2}px,${y-sz/2}px) rotate(${s.spin*sv}deg) scale(${sc})`;
      s.img.style.opacity=Math.sin(Math.PI*sv)*clamp(5*q)*clamp(6*(1-q))}}
  /* bars */
  const jT=Math.round(S.target),fl=Math.floor(S.pos),others=1-clamp(1.6*p1);let n=0;S.hits=[];
  for(let j=fl-5;j<=fl+5;j++){if(j===jT)continue;const st=arcState(j-S.pos,j,now,hero);st.op*=others*S.enter;place(n,mod(j,N),st);if(st.op>.05&&hero.bottom>0)S.hits.push({j,st});n++}
  for(;n<11;n++)place(n,0,{op:0});
  const A=arcState(jT-S.pos,jT,now,hero);A.op*=S.enter;if(p1<=0)S.hits.push({j:jT,st:A});
  let st=A;
  if(p1>0||p3>0){const b=$('#inBar').getBoundingClientRect(),bob=calm?0:Math.sin(now/2600*2*Math.PI)*6;
    const B={x:b.left+b.width/2,y:b.top+b.height/2+bob,h:b.height,rz:14,ry:S.ang+(calm?0:720*q),rx:0,z:0,op:1,shadow:1};
    st=p3>0?B:blend(A,B,io3(p1));
    if(p3>0){const c=$$('.c6')[S.cur],pk=c.querySelector('.pk').getBoundingClientRect(),tl=S.tilt[S.cur]||{x:0,y:0};
      const C={x:pk.left+pk.width/2,y:pk.top+pk.height/2,h:pk.height,rz:0,ry:Math.round(B.ry/360)*360+tl.x*14,rx:-tl.y*14,z:30,op:1,shadow:.7};
      st=blend(B,C,io3(p3));const [px,py]=poke(now);st.sx=px;st.sy=py;
      if(S.phone&&!S.stripDone){S.stripDone=true;const strip=$('.cards6');strip.scrollTo({left:c.offsetLeft-(strip.clientWidth-c.clientWidth)/2,behavior:calm?'auto':'smooth'})}}}
  place(11,mod(jT,N),st);
  if(G)G.r.render(G.scene,G.cam);
  /* autoplay */
  const heroIn=Math.max(0,Math.min(hero.bottom,vh)-Math.max(hero.top,0))/hero.height;S.heroIn=heroIn;
  if(S.auto&&!S.drag&&!S.tw&&S.entered&&heroIn>=.6&&!document.hidden&&now-S.lastI>3200){S.lastI=now;goTo(S.target+1)}
  /* nav tone */
  const top=$('.top'),rg=$('#range').getBoundingClientRect();top.classList.toggle('light',shop.top<64&&shop.bottom>64);top.classList.toggle('dark',rg.top<64&&rg.bottom>64);
}

/* ---------- input ---------- */
function hitAt(x,y){let best=null;for(const h of S.hits){const s=h.st,w=s.h/BH*.5;if(Math.abs(x-s.x)<w&&Math.abs(y-s.y)<s.h/2){if(!best||s.z>best.st.z)best=h}}return best}
function bindArc(){
  const arc=$('#flavors .arc');
  arc.addEventListener('pointerdown',e=>{if(e.button!==0)return;S.press={x:e.clientX,y:e.clientY,pos:S.pos,id:e.pointerId,t:performance.now(),moved:false};S.vel=0;S.lastI=performance.now()});
  arc.addEventListener('pointermove',e=>{
    if(S.press&&e.pointerId===S.press.id){const dx=e.clientX-S.press.x;
      if(!S.drag&&Math.abs(dx)>6){S.drag=true;S.press.moved=true;S.tw=null;arc.setPointerCapture(e.pointerId);document.body.classList.add('dragging');S.press.lx=e.clientX;S.press.lt=performance.now()}
      if(S.drag){const now=performance.now(),np=S.press.pos-dx/S.slotPx,v=(np-S.pos)/Math.max(1,now-S.press.lt);S.vel=lerp(S.vel,v,.4);S.press.lt=now;S.pos=np;S.target=Math.round(np);S.lastI=now}}
    else if(fine){arc.style.cursor=hitAt(e.clientX,e.clientY)?'pointer':'grab'}});
  const end=(e,cancel)=>{if(!S.press)return;const pr=S.press;S.press=null;
    if(S.drag){S.drag=false;document.body.classList.remove('dragging');const to=Math.round(S.pos+clamp(S.vel*220,-2,2));
      if(cancel&&Math.abs(S.pos-Math.round(S.pos))<.02){S.pos=Math.round(S.pos);S.target=S.pos;return}
      settle(to);return}
    if(!cancel&&!pr.moved){const h=hitAt(e.clientX,e.clientY);if(h){const k=h.j-Math.round(S.target);if(k)goTo(S.target+k)}}};
  arc.addEventListener('pointerup',e=>end(e,false));arc.addEventListener('pointercancel',e=>end(e,true));
}
function settle(to){const d=Math.abs(to-S.pos);S.target=to;const from=S.pos;
  if(calm){S.pos=to;flavour(to,1,false);return}
  S.tw={from,to,t0:performance.now(),dur:Math.max(380,650*Math.min(1,d+.35)),ease:glide,fired:true};
  const nc=mod(to,N);if(nc!==S.cur)flavour(nc,Math.sign(to-from)||1,true)}
function bindCards(){
  $$('.c6').forEach((c,i)=>{
    if(fine){c.addEventListener('pointermove',e=>{const r=c.getBoundingClientRect(),x=(e.clientX-r.left)/r.width-.5,y=(e.clientY-r.top)/r.height-.5;S.tilt[i]={x,y};
      c.style.transform=`translateY(-8px) rotateX(${-y*12}deg) rotateY(${x*12}deg)${c._down?' scale(.97)':''}`;c.style.boxShadow='0 24px 40px -18px rgba(40,30,20,.35)'});
      c.addEventListener('pointerleave',()=>{S.tilt[i]={x:0,y:0};c._down=false;c.style.transform='';c.style.boxShadow=''})}
    c.addEventListener('pointerdown',()=>{c._down=true;if(!fine)c.style.transform='scale(.97)'});c.addEventListener('pointerup',()=>{c._down=false;if(!fine)c.style.transform=''});
    c.addEventListener('click',e=>{if(e.target.closest('.add'))return;c.classList.remove('poke');void c.offsetWidth;c.classList.add('poke');if(i===S.cur)S.poke=performance.now();else pick(i)})});
}
function pick(i){const t=Math.round(S.target),d=mod(i-mod(t,N)+3,N)-3;if(d)goTo(t+d);S.lastI=performance.now()}

const L={};
function on(t,ev,f,o){t.addEventListener(ev,f,o);(L.list||(L.list=[])).push([t,ev,f,o])}
function bindGlobal(){
  on(window,'resize',()=>{resize()});
  on(window,'keydown',e=>{S.sw.on=false;if(S.heroIn<.5||e.target.closest('input,textarea'))return;if(e.key==='ArrowRight'){goTo(Math.round(S.target)+1);S.lastI=performance.now()}else if(e.key==='ArrowLeft'){goTo(Math.round(S.target)-1);S.lastI=performance.now()}});
  on(window,'pointerdown',()=>{S.sw.on=false});
  if(!coarse&&!calm)on(window,'wheel',e=>{if(e.ctrlKey||Math.abs(e.deltaX)>Math.abs(e.deltaY)||document.body.classList.contains('locked'))return;e.preventDefault();
    if(!S.sw.on){S.sw.cur=S.sw.tgt=scrollY;S.sw.on=true}const d=e.deltaY*(e.deltaMode===1?32:e.deltaMode===2?innerHeight:1);S.sw.tgt=clamp(S.sw.tgt+d,0,document.documentElement.scrollHeight-innerHeight)},{passive:false});
  on(document,'visibilitychange',()=>{S.lastI=performance.now()});
}

/* ---------- intro and entrance ---------- */
let introShown=false;
function intro(done){
  if(introShown||calm){done();return}introShown=true;document.body.classList.add('locked');
  const el=document.createElement('div');el.id='intro';el.innerHTML=`<canvas class="dnaI" aria-hidden="true"></canvas><div class="stamp"><svg viewBox="0 0 40 40" fill="none" stroke-width="1.8" aria-hidden="true"><circle cx="20" cy="20" r="18.5"/><path d="M14 6c0 9 12 9 12 14s-12 5-12 14M26 6c0 9-12 9-12 14s12 5 12 14M15 10h10M15 30h10"/></svg><b>ARCHEAFLOW</b></div><button id="skip" type="button">Skip intro</button>`;
  el.style.setProperty('--u',Math.min(innerWidth/1440,innerHeight/900)+'px');document.body.append(el);
  let fin=false;const go=()=>{if(fin)return;fin=true;el.animate([{opacity:1},{opacity:0}],{duration:350,fill:'forwards'}).onfinish=()=>el.remove();document.body.classList.remove('locked');done()};
  $('#skip',el).onclick=go;
  /* a short burst of bases toward the camera, drawn in 2D */
  const c=$('.dnaI',el),x=c.getContext('2d'),w=c.width=innerWidth,h=c.height=innerHeight,P=[...Array(70)].map(()=>({a:Math.random()*6.28,r:Math.random()*.2,s:.4+Math.random()*.9,t:'ATGC'[Math.floor(Math.random()*4)]}));
  const t0=performance.now();(function burst(now){if(fin||!el.isConnected)return;const t=(now-t0)/1000;x.clearRect(0,0,w,h);
    for(const p of P){const d=(p.r+t*p.s*.55)%1.2,R=d*Math.hypot(w,h)*.6,sz=8+d*70;x.globalAlpha=Math.min(1,d*3)*Math.max(0,1-d);x.fillStyle=LETCOL[p.t];x.beginPath();x.arc(w/2+Math.cos(p.a)*R,h/2+Math.sin(p.a)*R*.8,sz/2,0,7);x.fill()}
    if(t<1.7)requestAnimationFrame(burst);else{x.clearRect(0,0,w,h);$('.stamp',el).classList.add('go');setTimeout(go,380+650)}})(t0);
  setTimeout(go,6000);
}
function enter(){
  if(!S)return;const ease='cubic-bezier(.22,.9,.24,1)';
  if(!calm){$('.top').animate([{transform:'translateY(-110%)'},{transform:'none'}],{duration:900,easing:ease});
    $('#flavors .rings').animate([{opacity:0,transform:'translate(-50%,-50%) scale(.85)'},{opacity:1,transform:'translate(-50%,-50%) scale(1)'}],{duration:1100,easing:'ease-out',fill:'forwards'})}
  else $('#flavors .rings').style.opacity=1;
  [['#play',500],['#count',620],['#auto',740],['#hint',800]].forEach(([q,d])=>$(q).animate([{opacity:0},{opacity:1}],{duration:calm?1:600,delay:calm?0:d,fill:'forwards'}));
  S.enter=1;S.entered=true;S.lastI=performance.now();
  if(calm){S.pos=S.target}else{S.tw={from:S.target-3.6,to:S.target,t0:performance.now(),dur:1700,ease:sweep,fired:true};S.pos=S.target-3.6}
  $$('#flavors .bits img').forEach((b,i)=>{if(calm){b.style.opacity=.55;return}b.animate([{opacity:0},{opacity:.6}],{duration:900,delay:300+90*i,fill:'forwards'});
    const sx=(i%2?1:-1)*(12+i%3),r=(i%2?-1:1)*(10+i%3);b.animate([{transform:'translate(0,0) rotate(0deg)'},{transform:`translate(${sx}px,${-(22+3*i)}px) rotate(${r}deg)`},{transform:'translate(0,0) rotate(0deg)'}],{duration:7000+900*i,iterations:Infinity,easing:'ease-in-out',composite:'add'})});
}

/* ---------- public ---------- */
function start(){
  if(S)stop();document.body.classList.add('home');
  S={pos:0,target:0,cur:-1,enter:0,step:-1,ang:0,tilt:{},sw:{on:false,tgt:0,cur:0},auto:!calm,lastI:0,hits:[],fb:[],u:1,cx:0,cy:0,slotPx:245};
  svK=null;M.innerHTML=html();
  /* fallback layer: 12 helix images */
  const fb=$('#glfb');fb.innerHTML='';for(let i=0;i<12;i++){const img=document.createElement('img');img.alt='';fb.append(img);S.fb.push({img,k:null})}
  $('#gl').hidden=!G;fb.hidden=!!G;document.body.classList.toggle('gl',!!G);
  const bits=$('#flavors .bits');[[.12,.2,120,-18,'hex','#d8435c'],[.86,.18,96,22,'G',LETCOL.G],[.07,.74,84,12,'hex','#0f938f'],[.655,.15,78,-10,'A',LETCOL.A],[.205,.885,70,30,'C',LETCOL.C]].forEach(([x,y,s,r,t,c],i)=>{
    const im=document.createElement('img');im.alt='';im.src=bit(t,c);im.style.cssText=`left:${x*100}%;top:${y*100}%;width:calc(${s}*var(--u)*${innerWidth<820?1.3:1});rotate:${r}deg`;if(innerWidth<820&&[1,3,4].includes(i))im.hidden=true;bits.append(im)});
  stormInit();resize();
  S.target=0;flavour(0,1,false);retint();setStep(0,true);
  $('#auto').setAttribute('aria-pressed',String(S.auto));
  $('#auto').onclick=()=>{S.auto=!S.auto;$('#auto').setAttribute('aria-pressed',String(S.auto));S.lastI=performance.now()};
  $('#play').onclick=()=>{goTo(Math.round(S.target)+1);S.lastI=performance.now()};
  $$('.in-icons button').forEach(b=>b.onclick=()=>{const r=$('#inside'),top=r.getBoundingClientRect().top+scrollY,i=+b.dataset.i;scrollTo({top:top+(i+.5)*.19*(r.offsetHeight-innerHeight),behavior:calm?'auto':'smooth'})});
  $$('.th').forEach(b=>b.onclick=()=>pick(+b.dataset.i));
  bindArc();bindCards();bindGlobal();
  const ioS=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){e.target.classList.add('seen');ioS.unobserve(e.target)}}),{threshold:.18});ioS.observe($('#shop'));
  const ioR=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){e.target.classList.add('seen');$$('.slot',e.target).forEach((s,i)=>setTimeout(()=>s.classList.add('on'),calm?0:250+160*i));ioR.unobserve(e.target)}}),{threshold:.3});ioR.observe($('#range'));
  S.io=[ioS,ioR];
  S.raf=requestAnimationFrame(frame);
  if(!glTry)glTry=initGL();
  intro(enter);
}
function stop(){
  if(!S)return;cancelAnimationFrame(S.raf);clearTimeout(S.swapT);(L.list||[]).forEach(([t,ev,f,o])=>t.removeEventListener(ev,f,o));L.list=[];S.io.forEach(o=>o.disconnect());
  hideAll();if(G)G.r.render(G.scene,G.cam);$('#gl').hidden=true;$('#glfb').hidden=true;document.body.classList.remove('home','dragging','locked','gl');
  const t=$('.top');t.classList.remove('light','dark');document.documentElement.style.removeProperty('--flav');const it=$('#intro');if(it)it.remove();S=null;
}
function retint(){if(!S)return;setFlav(tint(KEYS[S.cur]));$$('.c6').forEach((c,i)=>c.style.setProperty('--tint',tint(KEYS[i])));$$('.th .sq').forEach((s,i)=>s.style.setProperty('--tint',tint(KEYS[i])))}
return{start,stop,retint,get active(){return!!S}};
})();
