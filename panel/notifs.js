// Notificaciones del móvil: clic en una de la agenda → ventana con su texto y, si admite respuesta, para contestarla.
// Script clásico (no módulo): comparte con el script de index.html sus globales ($, esc, S, cmd, fit, enviarWS…)
// y se carga después de él; index.html solo llama a lo de aquí al pintar, cuando ya está cargado.
let NID=null;
const notifCerrar=()=>{document.body.classList.remove('notif');NID=null};
const notifAbrir=n=>{if(!n){$('ninfo').textContent='Ya no está (o hay privacidad).';return}
  NID=n.id;$('ntit').textContent=`${n.app} · ${n.quien}`;$('ntxt').textContent=n.texto||'(sin texto)';$('nresp').value='';$('ninfo').textContent='';
  $('nresp').style.display=$('n-enviar').style.display=n.resp?'':'none';document.body.classList.add('notif');if(n.resp)$('nresp').focus()};
const notifEnviar=()=>{const t=$('nresp').value.trim();if(!t||NID==null||!enviarWS({notif_responder:{id:NID,texto:t}}))return;
  $('ninfo').textContent='Enviando…'};
window.addEventListener('click',e=>{const r=e.target.closest('.nt');if(r)enviarWS({notif_abrir:r.dataset.nid})});
$('n-cerrar').addEventListener('click',notifCerrar);$('n-enviar').addEventListener('click',notifEnviar);
$('nresp').addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();notifEnviar()}});
$('notif').addEventListener('click',e=>{if(e.target===$('notif'))notifCerrar()});
window.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.body.classList.contains('notif'))notifCerrar()});
