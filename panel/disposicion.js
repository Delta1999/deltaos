/* Panel personalizable: oculta y reordena las tarjetas según S.disposicion = {ocultas, orden, perfil}.
   Solo toca `display`, `order` y el ancho de las columnas; no cambia nada si no hay nada guardado. Script clásico (comparte ámbito con index.html). */
const DISP_PRINCIPAL=['hero','frases'],DISP_PIE={imp:'.75fr',agenda:'1.15fr',sis:'.75fr',clima:'1.3fr'};
let DISP_FIRMA='';
function pintaDisposicion(d){
  const c=d&&d.disposicion;if(!c)return;
  const firma=JSON.stringify([c.ocultas,c.orden,String(document.body.className).includes('sinagenda')]);
  if(firma===DISP_FIRMA)return;DISP_FIRMA=firma;
  const oc=new Set(c.ocultas||[]);
  const hay=oc.size||(c.orden||[]).join()!==['hero','frases','imp','agenda','sis','clima'].join();
  (c.orden||[]).forEach((id,i)=>{
    const el=$(id);if(!el)return;
    el.style.order=hay?String(i):'';
    el.style.display=oc.has(id)?'none':'';
  });
  const cols=(ids,ancho)=>{
    const vis=(c.orden||[]).filter(id=>ids.includes(id)&&$(id)&&$(id).style.display!=='none'&&!(typeof getComputedStyle==='function'&&getComputedStyle($(id)).display==='none'));
    return vis.map(id=>ancho[id]).join(' ');
  };
  const q=t=>typeof document.querySelector==='function'?document.querySelector(t):null,m=q('main'),f=q('footer');
  if(m)m.style.gridTemplateColumns=hay?cols(DISP_PRINCIPAL,{hero:'minmax(0,1fr)',frases:'minmax(0,1.3fr)'}):'';
  if(f)f.style.gridTemplateColumns=hay?cols(Object.keys(DISP_PIE),Object.fromEntries(Object.entries(DISP_PIE).map(([k,v])=>[k,'minmax(0,'+v+')']))):'';
}
