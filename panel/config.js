// Pantalla «Configuración»: nombre de activación, claves, tarjetas visibles, funciones (con sus datos) y botones del ratón.
// Va por el WebSocket del panel y solo desde este PC: {config:1} → config_res, {config_guardar} → config_guardada,
// {config_detectar:1} → config_detectado. Las funciones y datos se aplican al reiniciar; las tarjetas, al momento.
const $ = i => document.getElementById(i);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

const css = `
#config{position:fixed;inset:0;z-index:22;background:var(--bg);color:var(--text-primary);display:none;flex-direction:column;font-family:var(--sans)}
body.config #config{display:flex}
#config *{box-sizing:border-box}
#config .cf-top{display:flex;align-items:center;gap:16px;padding:16px 28px;border-bottom:1px solid var(--border)}
#config h2{margin:0;flex:1;font:700 24px/1.1 var(--sans);color:var(--text-display)}
#config .cf-aviso{font:500 13px/1.3 var(--mono);color:var(--text-secondary)}
#config .cf-aviso.mal{color:var(--red)}
#config button{font:600 13px var(--sans);cursor:pointer;color:var(--text-primary);background:var(--surface);border:1px solid var(--border-visible);border-radius:999px;padding:8px 16px}
#config button:hover{border-color:var(--text-secondary)}
#config button.si{background:var(--text-display);color:var(--bg);border-color:var(--text-display)}
#config button:disabled{opacity:.45;cursor:default}
#config .cf-cuerpo{flex:1;overflow:auto;padding:8px 28px 40px}
#config .cf-col{max-width:820px;margin:0 auto}
#config h3{margin:28px 0 10px;font:600 11px/1 var(--mono);letter-spacing:.12em;text-transform:uppercase;color:var(--text-secondary)}
#config .cf-nota{margin:0 0 10px;font-size:13px;color:var(--text-secondary)}
#config label.cf-campo{display:block;margin:10px 0;font-size:13px;color:var(--text-secondary)}
#config input:not([type=checkbox]),#config select,#config textarea{display:block;width:100%;margin-top:5px;padding:9px 12px;font:400 14px var(--sans);
  color:var(--text-primary);background:var(--surface);border:1px solid var(--border-visible);border-radius:10px;outline:none}
#config input:focus,#config select:focus{border-color:var(--text-secondary)}
#config input[type=checkbox]{width:17px;height:17px;flex:none;accent-color:var(--text-display);margin:2px 0 0}
#config .cf-tarjetas{display:flex;flex-wrap:wrap;gap:10px 22px}
#config .cf-chk{display:flex;gap:9px;align-items:flex-start;font-size:14px;cursor:pointer}
#config .cf-fun{border:1px solid var(--border);border-radius:14px;background:var(--surface);padding:14px 16px;margin:10px 0}
#config .cf-fun b{display:block;font-size:15px;color:var(--text-display)}
#config .cf-fun p{margin:3px 0 0;font-size:13px;color:var(--text-secondary)}
#config .cf-fun .cf-como{font-family:var(--mono);font-size:12px}
#config .cf-fun .cf-datos{display:none;margin-left:26px}
#config .cf-fun.on .cf-datos{display:block}
#config .cf-bot{display:grid;grid-template-columns:90px 1fr 1fr auto;gap:10px;align-items:end;margin:8px 0}
#config .cf-bot code{font:500 13px var(--mono);padding-bottom:10px}
#config .cf-bot label{font-size:12px;color:var(--text-secondary)}
#config .cf-botones{display:flex;gap:10px;margin-top:10px}`;

document.head.appendChild(Object.assign(document.createElement('style'), {textContent: css}));
document.body.insertAdjacentHTML('beforeend', `<div id="config">
  <div class="cf-top"><h2>Configuración</h2><span class="cf-aviso" id="cf-aviso"></span>
    <button id="cf-reiniciar" hidden>Reiniciar Delta</button><button class="si" id="cf-guardar" disabled>Guardar</button>
    <button id="cf-cerrar" title="Cerrar (Esc)">×</button></div>
  <div class="cf-cuerpo"><div class="cf-col" id="cf-col"></div></div></div>`);

let D = null, abierto = false, botones = [], dispositivo = '', visibles = {};

const aviso = (t, mal) => { $('cf-aviso').textContent = t; $('cf-aviso').classList.toggle('mal', !!mal); };

function campo(c) {
  const secreto = !!c.env, puesta = secreto && D.secretos[c.env];
  if (c.clave === 'instruccion_extra') return `<label class="cf-campo">${esc(c.etiqueta)}<textarea rows="4" data-dato="${esc(c.clave)}" placeholder="${esc(c.ejemplo)}">${esc(D.config.datos[c.clave])}</textarea></label>`;
  return `<label class="cf-campo">${esc(c.etiqueta)}${secreto
    ? `<input type="password" autocomplete="off" data-env="${esc(c.env)}" placeholder="${puesta ? 'Ya puesta; escribe solo para cambiarla' : 'Sin poner'}">`
    : `<input type="text" autocomplete="off" spellcheck="false" data-dato="${esc(c.clave)}" value="${esc(D.config.datos[c.clave])}" placeholder="${esc(c.ejemplo)}">`}</label>`;
}

const opciones = valor => Object.entries(D.acciones_raton).map(([k, v]) => `<option value="${esc(k)}"${k === valor ? ' selected' : ''}>${esc(v)}</option>`).join('');

function pintaBotones() {
  $('cf-botones').innerHTML = botones.map((b, i) => `<div class="cf-bot"><code>botón ${b.codigo}</code>
    <label>Pulsación corta<select data-i="${i}" data-k="corta">${opciones(b.corta)}</select></label>
    <label>Pulsación larga<select data-i="${i}" data-k="larga">${opciones(b.larga)}</select></label>
    <button type="button" data-quitar="${i}">Quitar</button></div>`).join('') || '<p class="cf-nota">Ningún botón configurado.</p>';
}

function pinta() {
  const c = D.config;
  botones = c.raton.botones.map(b => ({...b})); dispositivo = c.raton.dispositivo;
  visibles = Object.fromEntries(Object.keys(D.tarjetas).map(t => [t, !D.ocultas.includes(t)]));
  $('cf-col').innerHTML = `
    <h3>Cómo se llama</h3>
    <label class="cf-campo">Palabra para activarlo (solo letras; mejor de dos sílabas o más)
      <input type="text" id="cf-nombre" maxlength="24" value="${esc(c.nombre)}"></label>
    <h3>Claves y trato</h3>${D.generales.map(campo).join('')}
    <h3>Ventanas del panel</h3><p class="cf-nota">Las que apagues desaparecen del panel. Se aplica al guardar.</p>
    <div class="cf-tarjetas">${Object.entries(D.tarjetas).map(([t, n]) =>
      `<label class="cf-chk"><input type="checkbox" data-tarjeta="${esc(t)}"${visibles[t] ? ' checked' : ''}>${esc(n[0].toUpperCase() + n.slice(1))}</label>`).join('')}</div>
    <h3>Funciones</h3><p class="cf-nota">Marca las que quieras. Las que piden datos los muestran al marcarlas.</p>
    ${D.funciones.map(f => `<div class="cf-fun${c.funciones[f.id] ? ' on' : ''}">
      <label class="cf-chk"><input type="checkbox" data-fun="${esc(f.id)}"${c.funciones[f.id] ? ' checked' : ''}>
        <span><b>${esc(f.nombre)}</b><p>${esc(f.descripcion)}</p><p class="cf-como">${esc(f.como)}</p></span></label>
      ${f.campos.length ? `<div class="cf-datos">${f.campos.map(campo).join('')}</div>` : ''}</div>`).join('')}
    <h3>Botones del ratón o del mando</h3>
    <p class="cf-nota">Pulsa «Añadir botón» y luego el botón físico que quieras usar. Todos tienen que ser del mismo aparato.</p>
    <div id="cf-botones"></div>
    <div class="cf-botones"><button type="button" id="cf-detectar">Añadir botón</button></div>`;
  pintaBotones();
  $('cf-detectar').onclick = e => {
    if (!window.enviarWS || !window.enviarWS({config_detectar: 1})) return aviso('Sin conexión con el panel.', true);
    e.target.disabled = true; e.target.textContent = 'Pulsa el botón ahora (10 s)…';
  };
}

function guardar() {
  const datos = {}, secretos = {}, funciones = {}, ocultas = {};
  $('cf-col').querySelectorAll('[data-dato]').forEach(i => datos[i.dataset.dato] = i.value);
  $('cf-col').querySelectorAll('[data-env]').forEach(i => { if (i.value.trim()) secretos[i.dataset.env] = i.value.trim(); });
  $('cf-col').querySelectorAll('[data-fun]').forEach(i => funciones[i.dataset.fun] = i.checked);
  $('cf-col').querySelectorAll('[data-tarjeta]').forEach(i => { if (i.checked !== visibles[i.dataset.tarjeta]) ocultas[i.dataset.tarjeta] = !i.checked; });
  const config = {nombre: $('cf-nombre').value, funciones, datos, raton: {dispositivo, botones}};
  if (!window.enviarWS || !window.enviarWS({config_guardar: {config, secretos, ocultas}})) return aviso('Sin conexión con el panel.', true);
  $('cf-guardar').disabled = true; aviso('Guardando…');
}

$('cf-col').addEventListener('change', e => {
  const t = e.target;
  if (t.dataset.fun) t.closest('.cf-fun').classList.toggle('on', t.checked);
  if (t.dataset.k) botones[+t.dataset.i][t.dataset.k] = t.value;
});
$('cf-col').addEventListener('click', e => {
  const q = e.target.closest('[data-quitar]');
  if (q) { botones.splice(+q.dataset.quitar, 1); pintaBotones(); }
});
$('cf-guardar').onclick = guardar;
$('cf-cerrar').onclick = cerrar;
$('cf-reiniciar').onclick = () => {
  if (window.enviarWS && window.enviarWS({deck: {a: 'reiniciar'}})) { $('cf-reiniciar').hidden = true; aviso('Reiniciando…'); }
};

addEventListener('config_res', e => {
  if (!abierto) return;
  const recarga = D && e.detail.recarga;
  D = e.detail; pinta(); $('cf-guardar').disabled = false; $('cf-reiniciar').hidden = !D.pendiente;
  if (!recarga) aviso('');
});
addEventListener('config_guardada', e => {
  const r = e.detail;
  $('cf-guardar').disabled = false;
  if (!r.ok) return aviso(r.error || 'No se ha podido guardar.', true);
  D = r; pinta(); $('cf-reiniciar').hidden = !r.pendiente;
  aviso(r.aviso || (r.pendiente ? 'Guardado. Reinicia Delta para aplicarlo.' : 'Guardado.'), !!r.aviso);
});
addEventListener('config_detectado', e => {
  const b = $('cf-detectar');
  if (!b) return;
  b.disabled = false; b.textContent = 'Añadir botón';
  const r = e.detail;
  if (!r) return aviso('No he detectado ninguna pulsación.', true);
  if (r.dispositivo !== dispositivo) { botones = []; dispositivo = r.dispositivo; }
  if (!botones.some(x => x.codigo === r.codigo)) botones.push({codigo: r.codigo, corta: 'nada', larga: 'nada'});
  pintaBotones(); aviso('Botón detectado. Elige qué hace y guarda.');
});

function abrir() {
  abierto = true; D = null; document.body.classList.add('config');
  $('cf-col').innerHTML = ''; $('cf-guardar').disabled = true; aviso('Cargando…');
  if (!window.enviarWS || !window.enviarWS({config: 1})) aviso('Sin conexión con el panel.', true);
}
function cerrar() { abierto = false; document.body.classList.remove('config'); $('cf-col').innerHTML = ''; }

addEventListener('keydown', e => { if (abierto && e.key === 'Escape') cerrar(); });
const btn = $('b-config'); if (btn) btn.onclick = () => (abierto ? cerrar() : abrir());
