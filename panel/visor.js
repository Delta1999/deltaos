// DeltaOS: el visor a pantalla completa (informes, webs, mapas) y el reloj de arena de puntos de la espera.
// Script clásico (no módulo): comparte con el script de index.html sus globales ($, esc, S, cmd, fit, enviarWS…)
// y se carga después de él; index.html solo llama a lo de aquí al pintar, cuando ya está cargado.
let VID=null,VTOK=0;
function abrirVisor(v){const tok=++VTOK,t0=performance.now();
  document.body.classList.add('espera');$('espera').classList.add('on');arena();
  $('etxt').textContent=v.titulo;$('vtit').textContent=v.titulo;
  const listo=()=>{if(tok!==VTOK)return;VTOK++;try{const vf=$('vif');if(vf&&vf.contentDocument&&vf.contentDocument.documentElement){vf.contentDocument.documentElement.setAttribute('data-tema',S.tema||'nothing')}if(vf&&vf.contentWindow){vf.contentWindow.postMessage({tema:S.tema||'nothing'},'*')}}catch(e){}setTimeout(()=>{document.body.classList.add('visor');document.body.classList.remove('espera');$('espera').classList.remove('on')},Math.max(0,1800-(performance.now()-t0)))};
  $('vif').onload=listo;setTimeout(listo,9000);$('vif').src=v.url}
function cerrarVisor(){VTOK++;document.body.classList.remove('visor','espera');$('espera').classList.remove('on');$('vif').src='about:blank';setTimeout(fit,50)}
addEventListener('keydown',e=>{if(e.key==='Escape'&&document.body.classList.contains('visor')){cmd('cerrar_visor');cerrarVisor()}});

// reloj de arena de puntos: autómata de arena (cada grano cae, si no puede resbala en diagonal); al vaciarse, se da la vuelta
const AW=17,AH=29,AM=14,hw=y=>Math.round(7*Math.abs(y-AM)/(AM-1)),dentro=(x,y)=>y>=1&&y<=AH-2&&Math.abs(x-8)<=hw(y);
let AG=null,AB=null,AV=null,Aon=false,Aquieto=0,Agiro=false;
const VIDRIO=[];for(let y=0;y<AH;y++)for(let x=0;x<AW;x++)if(!dentro(x,y)&&(y===0||y===AH-1||[-1,0,1].some(a=>[-1,0,1].some(b=>dentro(x+a,y+b)))))VIDRIO.push([x,y]);
function arena(){if(Aon)return;Aon=true;AG=new Uint8Array(AW*AH);AB=new Float32Array(AW*AH);AV=new Uint8Array(AW*AH);
  for(let y=4;y<AM;y++)for(let x=0;x<AW;x++)if(dentro(x,y)){AG[y*AW+x]=1;AB[y*AW+x]=.55+.45*Math.random()}
  let ult=0;(function f(t){if(!$('espera').classList.contains('on')){Aon=false;return}
    if(t-ult>65&&!Agiro){ult=t;paso()}pintaArena(t/1000);requestAnimationFrame(f)})(0)}
function mover(i,j){AG[j]=1;AB[j]=AB[i];AG[i]=0;AV[j]=1}
function paso(){AV.fill(0);let mov=0;
  for(let y=AH-2;y>=1;y--){const xs=[...Array(AW).keys()].sort(()=>Math.random()-.5);
    for(const x of xs){const i=y*AW+x;if(!AG[i]||AV[i])continue;
      if(dentro(x,y+1)&&!AG[i+AW]){mover(i,i+AW);mov++;continue}
      const d=Math.random()<.5?[-1,1]:[1,-1];
      for(const k of d)if(dentro(x+k,y+1)&&!AG[i+AW+k]){mover(i,i+AW+k);mov++;break}}}
  Aquieto=mov?0:Aquieto+1;
  if(Aquieto>12){Agiro=true;const c=$('arena');c.style.transform='rotate(180deg)';
    setTimeout(()=>{const G=AG.slice(),B=AB.slice();for(let y=0;y<AH;y++)for(let x=0;x<AW;x++){AG[y*AW+x]=G[(AH-1-y)*AW+(AW-1-x)];AB[y*AW+x]=B[(AH-1-y)*AW+(AW-1-x)]}
      c.style.transition='none';c.style.transform='';void c.offsetWidth;c.style.transition='';Agiro=false;Aquieto=0},950)}}
function pintaArena(t){const c=$('arena'),k=devicePixelRatio||1,h=Math.round(c.getBoundingClientRect().height*k),u=h/AH;
  if(c.height!==h){c.height=h;c.width=Math.round(u*AW)}
  const x=c.getContext('2d');x.clearRect(0,0,c.width,c.height);const dot=(i,j,r,col)=>{x.fillStyle=col;x.beginPath();x.arc(i*u+u/2,j*u+u/2,u*r,0,7);x.fill()};
  for(const [i,j] of VIDRIO)dot(i,j,.28,'rgba(242,242,242,.55)');
  for(let j=0;j<AH;j++)for(let i=0;i<AW;i++){if(!dentro(i,j))continue;const n=j*AW+i;
    if(AG[n]){const b=AB[n]*(.8+.2*Math.sin(t*4+n*1.7));dot(i,j,AV[n]?.44:.38,`rgba(215,25,33,${AV[n]?1:b})`)}else dot(i,j,.11,'#1c1c1c')}
  $('ehora').textContent=new Date().toLocaleTimeString('es-ES',{hour:'2-digit',minute:'2-digit'})}
const elBCerrar = $('b-cerrar'); if(elBCerrar) elBCerrar.addEventListener('click', cerrarVisor);
// lo llama pintar(d) con cada estado: abre o cierra el visor cuando cambia el que manda Delta
function pintaVisor(d){const v=d.visor||null;
  if((v&&v.id)!==VID){VID=v&&v.id;v?abrirVisor(v):cerrarVisor()}}
