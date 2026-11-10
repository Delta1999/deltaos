// La tarjeta que pone Delta (panel.tarjeta): en la tira del orbe flotante (#t-card, y #t-web para el visor) y en el panel entero (#p-card).
// Script clásico (no módulo): comparte con el script de index.html sus globales ($, esc, S, cmd, fit, enviarWS…)
// y se carga después de él; index.html solo llama a lo de aquí al pintar, cuando ya está cargado.
let TJ=null,WB=null,PT=null;
// la tira del orbe flotante: la tarjeta y, si no hay, la web del visor
function pintaTarjetaTira(d){
  const tar=d.tarjeta,card=$('t-card'),foto=$('t-foto');
  if(card){
    card.className=tar?'on':'';
    if(tar&&TJ!==JSON.stringify([tar.titulo,tar.lineas,tar.img])){TJ=JSON.stringify([tar.titulo,tar.lineas,tar.img]);
      const tc=card.querySelector('.tcab b'),cu=card.querySelector('.cuerpo');
      if(tc)tc.textContent=tar.titulo||'DELTA';
      if(cu)cu.innerHTML=tar.lineas.map(l=>`<div><span>·</span><span>${esc(l)}</span></div>`).join('');
      if(foto){if(tar.img){foto.src=tar.img;foto.style.display='block'}else{foto.removeAttribute('src');foto.style.display='none'}}
    }
    if(!tar&&foto){TJ=null;foto.removeAttribute('src');foto.style.display='none'}
  }

  const vw=(!tar&&d.visor)?d.visor:null,web=$('t-web');
  if(web){
    web.className=vw?'on':'';
    const ifr=web.querySelector('iframe'),tc=web.querySelector('.tcab b');
    if(vw&&WB!==vw.id){WB=vw.id;
      if(tc)tc.textContent=vw.titulo||'VISOR';
      if(ifr)ifr.src=vw.url;}
    if(!vw&&WB!==null){WB=null;if(ifr)ifr.removeAttribute('src');}
  }
}
// el panel entero: la tarjeta flota a la derecha con su barra de tiempo
function pintaTarjeta(d,inv){
  const pt=!inv?d.tarjeta:null,pc=$('p-card'),pf=$('p-foto');
  if(pc){
    pc.className=pt?'on':'';
    if(pt&&PT!==JSON.stringify([pt.titulo,pt.lineas,pt.img])){PT=JSON.stringify([pt.titulo,pt.lineas,pt.img]);
      const tc=pc.querySelector('.tcab b'),cu=pc.querySelector('.cuerpo'),br=pc.querySelector('.barra');
      if(tc)tc.textContent=pt.titulo||'DELTA';
      if(cu){cu.innerHTML=pt.lineas.map(l=>`<div><span>·</span><span>${esc(l)}</span></div>`).join('');cu.style.display=pt.lineas.length?'':'none';}
      if(pf){if(pt.img){pf.src=pt.img;pf.style.display='block'}else{pf.removeAttribute('src');pf.style.display='none'}}
      if(br){br.style.animation='none';br.offsetWidth;br.style.animation='';br.style.animationDuration=(pt.quedan||40)+'s'}
    }
    if(!pt&&PT!==null){PT=null;if(pf){pf.removeAttribute('src');pf.style.display='none'}}
  }
}
