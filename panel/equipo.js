// Pantalla completa «Equipo» (fase 4): el equipo de agentes de programación (equipo.py vía equipo_delta.py).
// Tarjetas de los 5 agentes con su cuota, chat con el coordinador (propone un plan → «Adelante» lo ejecuta),
// las últimas tareas con su pizarra y su resultado, y un salvapantallas cuando nadie la toca.
// Todo va por el WebSocket del panel: {equipo:1} → equipo_res, {equipo_pedir} → equipo_plan, {equipo_lanzar} → equipo_lanzado.
// Se abre con el botón «Equipo» de la cabecera o por voz (herramienta equipo_agentes → S.equipo_abrir); se cierra con Esc, × o «quita eso».
const $ = i => document.getElementById(i);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const corto = (s, n) => { s = String(s ?? ''); return s.length > n ? s.slice(0, n - 1) + '…' : s; };

const AG = {
  gemini: ['Gemini', 'coordina', '#A78BFA'], claude: ['Claude', 'implementa y planifica', '#D97757'],
  codex: ['Codex', 'revisa', '#5FD38D'], antigravity: ['Antigravity', 'verifica la interfaz', '#3CC8C8'],
  omniroute: ['OmniRoute', 'lo pesado', '#5B9BF6'],
};
const ORDEN = Object.keys(AG);
const ESTADOS = {nueva: 'nueva', en_marcha: 'en marcha', hecha: 'hecha', parada: 'parada', al_usuario: 'te toca decidir',
                 cerrada: 'cerrada', interrumpida: 'interrumpida'};
const REPOSO = 90_000;  // sin tocar nada → salvapantallas

let D = null, abierto = false, timer = 0, vigia = 0, raf = 0, ultToque = 0, abierta = null, ultAbrir = null, ultCompleta = null;
const chat = [];  // {de: 'tu'|'coord'|'info', html}

const css = `
#equipo{position:fixed;inset:0;z-index:21;background:var(--bg);color:var(--text-primary);display:none;flex-direction:column;font-family:var(--sans)}
body.equipo #equipo{display:flex}
#equipo .eq-top{display:flex;align-items:center;gap:16px;padding:14px 22px;border-bottom:1px solid var(--border)}
#equipo h2{margin:0;font-family:var(--mono);font-size:26px;letter-spacing:.12em;text-transform:uppercase;color:var(--text-display)}
#equipo .eq-est{font-family:var(--mono);font-size:13px;color:var(--text-secondary);text-transform:uppercase;letter-spacing:.08em;flex:1}
#equipo .eq-est b{color:var(--accent);font-weight:400}
#equipo .eq-x{background:none;border:1px solid var(--border-visible);color:var(--text-primary);width:38px;height:38px;font-size:20px;cursor:pointer}
#equipo .eq-cuerpo{flex:1;display:grid;grid-template-columns:minmax(300px,1fr) minmax(340px,1.15fr);gap:18px;padding:18px 22px;min-height:0}
#equipo .eq-col{display:flex;flex-direction:column;gap:12px;min-height:0;overflow:auto}
#equipo .eq-lbl{font-family:var(--mono);font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--text-disabled)}
#equipo .eq-ag{border:1px solid var(--border);background:var(--surface);padding:12px 14px;display:grid;grid-template-columns:auto 1fr;gap:4px 12px;position:relative}
#equipo .eq-ag.trab{border-color:var(--c)}
#equipo .eq-ag.trab::after{content:'TRABAJANDO';position:absolute;top:10px;right:12px;font-family:var(--mono);font-size:10px;letter-spacing:.14em;color:var(--c);animation:eqLat 1.4s infinite}
#equipo .eq-pt{width:12px;height:12px;border-radius:50%;background:var(--c);margin-top:6px;grid-row:span 2}
#equipo .eq-ag.trab .eq-pt{box-shadow:0 0 0 0 var(--c);animation:eqPulso 1.4s infinite}
#equipo .eq-nom{font-size:18px;color:var(--text-display)}
#equipo .eq-rol{font-size:12px;color:var(--text-secondary)}
#equipo .eq-mods{grid-column:1/-1;display:flex;flex-direction:column;gap:5px;margin-top:6px}
#equipo .eq-mod{display:grid;grid-template-columns:1fr 92px 64px;gap:8px;align-items:center;font-family:var(--mono);font-size:11px;color:var(--text-secondary)}
#equipo .eq-mod.no{color:var(--text-disabled);text-decoration:line-through}
#equipo .eq-bar{height:6px;background:var(--border);position:relative;overflow:hidden}
#equipo .eq-bar i{position:absolute;inset:0 auto 0 0;background:var(--c)}
#equipo .eq-mod.no .eq-bar i{background:var(--text-disabled)}
#equipo .eq-num{text-align:right}
#equipo .eq-chat{border:1px solid var(--border);background:var(--surface);display:flex;flex-direction:column;min-height:260px;flex:1}
#equipo .eq-msgs{flex:1;overflow:auto;padding:12px 14px;display:flex;flex-direction:column;gap:10px}
#equipo .eq-m{max-width:88%;padding:8px 12px;font-size:14px;line-height:1.4;white-space:pre-wrap}
#equipo .eq-m.tu{align-self:flex-end;background:var(--surface-raised);border:1px solid var(--border-visible)}
#equipo .eq-m.coord{align-self:flex-start;border-left:3px solid #A78BFA;background:color-mix(in srgb,#A78BFA 7%,transparent)}
#equipo .eq-m.info{align-self:center;font-family:var(--mono);font-size:11px;color:var(--text-secondary);text-transform:uppercase;letter-spacing:.06em}
#equipo .eq-pasos{margin:8px 0 2px;padding:0;list-style:none;display:flex;flex-direction:column;gap:4px}
#equipo .eq-pasos li{font-size:13px;display:flex;gap:8px;align-items:baseline}
#equipo .eq-pasos li b{font-family:var(--mono);font-size:11px;font-weight:400;padding:1px 6px;border:1px solid var(--c);color:var(--c);text-transform:uppercase;white-space:nowrap}
#equipo .eq-ok{margin-top:8px;background:var(--accent);color:#fff;border:none;padding:7px 16px;font-family:var(--mono);text-transform:uppercase;letter-spacing:.08em;cursor:pointer}
#equipo .eq-ok:disabled{opacity:.4;cursor:default}
#equipo form{display:flex;gap:8px;border-top:1px solid var(--border);padding:10px}
#equipo form textarea{flex:1;resize:none;height:44px;background:var(--bg);color:var(--text-primary);border:1px solid var(--border-visible);padding:8px 10px;font:14px var(--sans)}
#equipo form button{background:var(--text-display);color:var(--bg);border:none;padding:0 16px;font-family:var(--mono);text-transform:uppercase;cursor:pointer}
#equipo .eq-t{border:1px solid var(--border);background:var(--surface);padding:10px 12px;cursor:pointer}
#equipo .eq-t-cab{display:flex;gap:10px;align-items:baseline}
#equipo .eq-t-cab span:first-child{flex:1;font-size:14px}
#equipo .eq-t-e{font-family:var(--mono);font-size:10px;letter-spacing:.1em;text-transform:uppercase;padding:2px 6px;border:1px solid var(--border-visible);white-space:nowrap}
#equipo .eq-t-e.hecha{color:#5FD38D;border-color:#5FD38D}
#equipo .eq-t-e.en_marcha{color:var(--accent);border-color:var(--accent)}
#equipo .eq-t-e.parada,#equipo .eq-t-e.interrumpida,#equipo .eq-t-e.al_usuario{color:#E8A33D;border-color:#E8A33D}
#equipo .eq-t-meta{font-family:var(--mono);font-size:11px;color:var(--text-disabled);margin-top:4px}
#equipo .eq-t-res{font-size:13px;color:var(--text-secondary);margin-top:6px}
#equipo .eq-t pre{white-space:pre-wrap;font:12px/1.45 var(--mono);background:var(--bg);border:1px solid var(--border);padding:8px;margin:8px 0 0;max-height:260px;overflow:auto;color:var(--text-primary)}
#equipo .eq-vacio{font-size:13px;color:var(--text-disabled)}
#eq-salva{position:absolute;inset:0;display:none;background:var(--bg);cursor:none}
#equipo.reposo #eq-salva{display:block}
#eq-salva canvas{width:100%;height:100%;display:block}
#eq-salva div{position:absolute;left:0;right:0;bottom:9%;text-align:center;font-family:var(--mono);letter-spacing:.14em;text-transform:uppercase;color:var(--text-secondary);font-size:14px}
@keyframes eqPulso{0%{box-shadow:0 0 0 0 var(--c)}70%{box-shadow:0 0 0 10px transparent}100%{box-shadow:0 0 0 0 transparent}}
@keyframes eqLat{50%{opacity:.35}}
[data-tema="ios"] #equipo h2{font-family:var(--sans);letter-spacing:0;text-transform:none;font-weight:700}
[data-tema="ios"] #equipo .eq-top{background:color-mix(in srgb,var(--surface) 75%,transparent);backdrop-filter:blur(22px) saturate(160%);-webkit-backdrop-filter:blur(22px) saturate(160%)}
[data-tema="ios"] #equipo .eq-ag,[data-tema="ios"] #equipo .eq-chat,[data-tema="ios"] #equipo .eq-t{border-radius:18px;border-color:transparent;box-shadow:0 1px 3px rgba(0,0,0,.12)}
[data-tema="ios"] #equipo .eq-ag.trab{border-color:var(--c)}
[data-tema="ios"] #equipo .eq-x{border-radius:50%;border:none;background:var(--surface-raised)}
[data-tema="ios"] #equipo .eq-bar{border-radius:3px}
[data-tema="ios"] #equipo .eq-m{border-radius:16px}
[data-tema="ios"] #equipo .eq-m.tu{background:var(--accent);color:#fff;border:none}
[data-tema="ios"] #equipo .eq-m.coord{border-left:none;background:var(--surface-raised)}
[data-tema="ios"] #equipo .eq-ok,[data-tema="ios"] #equipo form button{border-radius:12px;text-transform:none;font-family:var(--sans);font-weight:600}
[data-tema="ios"] #equipo form textarea{border-radius:12px}
[data-tema="ios"] #equipo .eq-t-e{border-radius:8px}
[data-tema="ios"] #equipo .eq-lbl{font-family:var(--sans);letter-spacing:.02em}
@media (max-width:820px){#equipo .eq-cuerpo{grid-template-columns:1fr;overflow:auto}#equipo .eq-col{overflow:visible}}
`;
document.head.insertAdjacentHTML('beforeend', `<style>${css}</style>`);
document.body.insertAdjacentHTML('beforeend', `
<div id="equipo" role="dialog" aria-label="Equipo de agentes">
  <div class="eq-top"><h2>Equipo</h2><div class="eq-est" id="eq-est">…</div><button class="eq-x" id="eq-x" title="Cerrar (Esc)">×</button></div>
  <div class="eq-cuerpo">
    <div class="eq-col"><div class="eq-lbl">Agentes · cuota de las últimas 24 h</div><div id="eq-ags"></div></div>
    <div class="eq-col">
      <div class="eq-lbl">Habla con el coordinador</div>
      <div class="eq-chat"><div class="eq-msgs" id="eq-msgs"></div>
        <form id="eq-f"><textarea id="eq-in" placeholder="Qué quieres que haga el equipo… (o díselo a Delta: «que el equipo…»)"></textarea><button>Pedir</button></form></div>
      <div class="eq-lbl">Últimas tareas</div><div id="eq-tareas"></div>
    </div>
  </div>
  <div id="eq-salva"><canvas id="eq-cv"></canvas><div id="eq-sv-t"></div></div>
</div>`);

// ---------- pintar ----------
const trabajando = () => {
  const t = D && D.ocupado && (D.tareas || []).find(t => t.estado === 'en_marcha');
  if (!t || !t.ahora) return null;
  return (D.agentes || []).find(a => a.capacidades.includes(t.ahora))?.nombre || null;
};

function pintaAgentes() {
  const quien = trabajando();
  const ags = [...(D.agentes || [])].sort((a, b) => ORDEN.indexOf(a.nombre) - ORDEN.indexOf(b.nombre));
  $('eq-ags').innerHTML = ags.map(a => {
    const [nom, rol, c] = AG[a.nombre] || [a.nombre, '', '#8A8A8A'];
    const mods = a.modelos.map(m => {
      const tope = m.tope_dia, usos = m.usos_24h || 0;
      const pct = tope ? Math.min(100, usos / tope * 100) : (m.disponible ? 100 : 0);
      const num = tope ? `${usos}/${tope}` : (m.disponible ? `${usos} usos` : 'agotado');
      return `<div class="eq-mod${m.disponible ? '' : ' no'}" title="${esc(m.proveedor)}"><span>${esc(corto(m.modelo.split('/').pop(), 34))}</span>`
        + `<span class="eq-bar"><i style="width:${pct}%"></i></span><span class="eq-num">${esc(num)}</span></div>`;
    }).join('');
    return `<div class="eq-ag${quien === a.nombre ? ' trab' : ''}" style="--c:${c}"><span class="eq-pt"></span><span class="eq-nom">${esc(nom)}</span>`
      + `<span class="eq-rol">${esc(rol)} · ${esc(a.capacidades.join(', '))}</span><div class="eq-mods">${mods}</div></div>`;
  }).join('');
}

function pintaTareas() {
  const ts = D.tareas || [];
  $('eq-tareas').innerHTML = ts.length ? ts.map(t => {
    const meta = [t.repo ? 'repo ' + t.repo : 'sin repo', `${t.turnos || 0} turnos`, `${Math.round((t.tokens || 0) / 1000)}k tokens`,
                  t.rondas ? `${t.rondas} rondas` : '', t.ahora ? 'ahora: ' + t.ahora : ''].filter(Boolean).join(' · ');
    const det = abierta === t.id ? `<pre>${esc(t.pizarra || '(pizarra vacía)')}</pre>${t.resultado ? `<pre>${esc(t.resultado)}</pre>` : ''}` : '';
    return `<div class="eq-t" data-id="${esc(t.id)}"><div class="eq-t-cab"><span>${esc(corto(t.peticion, 120))}</span>`
      + `<span class="eq-t-e ${esc(t.estado)}">${esc(ESTADOS[t.estado] || t.estado)}</span></div><div class="eq-t-meta">${esc(meta)}</div>`
      + (t.resumen ? `<div class="eq-t-res">${esc(corto(t.resumen, 300))}</div>` : '') + det + '</div>';
  }).join('') : '<div class="eq-vacio">Aún no hay tareas.</div>';
}

function pintaEstado() {
  const oc = D && D.ocupado;
  $('eq-est').innerHTML = !D ? '…' : oc ? `Trabajando en <b>«${esc(corto(oc.peticion, 70))}»</b> · ${Math.round((Date.now() / 1000 - oc.desde) / 60)} min`
    : 'Libre';
}

function pintaChat() {
  const el = $('eq-msgs');
  el.innerHTML = chat.length ? chat.map(m => `<div class="eq-m ${m.de}">${m.html}</div>`).join('')
    : '<div class="eq-m info">El coordinador propone un plan; no se ejecuta nada hasta que pulses «Adelante».</div>';
  el.scrollTop = el.scrollHeight;
}

function pinta() { if (!D) return; pintaEstado(); pintaAgentes(); pintaTareas(); }

const htmlPlan = r => {
  const p = r.plan || {};
  let h = esc(p.respuesta || '');
  if (p.tipo === 'tarea' && (p.pasos || []).length) {
    h += `<ul class="eq-pasos">${p.pasos.map(s => {
      const ag = s.asignado ? s.asignado.agente : null, c = (AG[ag] || [0, 0, '#8A8A8A'])[2];
      return `<li style="--c:${c}"><b>${esc(s.capacidad)}</b><span>${esc(corto(s.que, 160))}${s.asignado ? '' : ' <em>(sin cuota)</em>'}</span></li>`;
    }).join('')}</ul><div class="eq-t-meta">repo ${esc(p.repo || '—')} · ${esc(p.coordinador || '')}</div>`
      + `<button class="eq-ok" data-plan="${esc(r.id)}">Adelante</button>`;
  } else if (p.tipo === 'error') h += `<div class="eq-t-meta">${esc((p.errores || []).join(' · '))}</div>`;
  return h;
};

// ---------- WebSocket ----------
const pide = () => window.enviarWS && window.enviarWS({equipo: 1});
addEventListener('equipo_res', e => { D = e.detail; if (abierto) pinta(); });
addEventListener('equipo_plan', e => {
  const r = e.detail || {};
  const i = chat.findIndex(m => m.pensando); if (i >= 0) chat.splice(i, 1);
  chat.push(r.error ? {de: 'info', html: esc(r.error)} : {de: 'coord', html: htmlPlan(r)});
  pintaChat();
});
addEventListener('equipo_lanzado', e => {
  const r = e.detail || {};
  chat.push({de: 'info', html: r.ok ? `En marcha: «${esc(corto(r.peticion, 80))}». Delta avisará al terminar.` : esc(r.error || 'No se pudo lanzar.')});
  pintaChat(); pide();
});

$('eq-f').addEventListener('submit', e => {
  e.preventDefault();
  const t = $('eq-in').value.trim(); if (!t) return;
  if (!(window.enviarWS && window.enviarWS({equipo_pedir: t}))) { chat.push({de: 'info', html: 'Sin conexión con el panel.'}); pintaChat(); return; }
  chat.push({de: 'tu', html: esc(t)}, {de: 'info', pensando: 1, html: 'El coordinador lo está pensando…'});
  $('eq-in').value = ''; pintaChat();
});
$('eq-in').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('eq-f').requestSubmit(); } });
$('eq-msgs').addEventListener('click', e => {
  const b = e.target.closest('[data-plan]'); if (!b) return;
  b.disabled = true; b.textContent = 'Lanzado';
  window.enviarWS && window.enviarWS({equipo_lanzar: b.dataset.plan});
});
$('eq-tareas').addEventListener('click', e => {
  const t = e.target.closest('.eq-t'); if (!t || e.target.closest('pre')) return;
  abierta = abierta === t.dataset.id ? null : t.dataset.id; pintaTareas();
});
$('eq-x').onclick = () => cerrar();

// ---------- salvapantallas: un punto por agente orbitando; el que trabaja late y deja estela ----------
function salva(t) {
  const cv = $('eq-cv'), r = devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
  if (cv.width !== w * r) { cv.width = w * r; cv.height = h * r; }
  const g = cv.getContext('2d'); g.setTransform(r, 0, 0, r, 0, 0);
  g.fillStyle = getComputedStyle(document.body).getPropertyValue('--bg') || '#000'; g.globalAlpha = .18; g.fillRect(0, 0, w, h); g.globalAlpha = 1;
  const quien = trabajando(), R = Math.min(w, h) * .28, cx = w / 2, cy = h * .45;
  ORDEN.forEach((n, i) => {
    const a = t / 9000 * (1 + i * .13) + i * Math.PI * 2 / 5, rr = R * (.55 + i * .11);
    const x = cx + Math.cos(a) * rr, y = cy + Math.sin(a) * rr * .62, vivo = quien === n;
    g.fillStyle = AG[n][2]; g.beginPath(); g.arc(x, y, vivo ? 7 + 3 * Math.sin(t / 180) : 4, 0, 7); g.fill();
    if (vivo) { g.strokeStyle = AG[n][2]; g.globalAlpha = .35; g.beginPath(); g.moveTo(cx, cy); g.lineTo(x, y); g.stroke(); g.globalAlpha = 1; }
  });
  g.fillStyle = AG.gemini[2]; g.beginPath(); g.arc(cx, cy, 3, 0, 7); g.fill();
  const oc = D && D.ocupado;
  $('eq-sv-t').textContent = oc ? `${AG[quien]?.[0] || 'El equipo'} trabaja · ${corto(oc.peticion, 60)}` : `Equipo libre · ${new Date().toLocaleTimeString('es-ES', {hour: '2-digit', minute: '2-digit'})}`;
  raf = requestAnimationFrame(salva);
}
const toque = () => {
  ultToque = Date.now();
  if ($('equipo').classList.contains('reposo')) { $('equipo').classList.remove('reposo'); cancelAnimationFrame(raf); }
};
['pointermove', 'pointerdown', 'keydown', 'wheel'].forEach(ev => $('equipo').addEventListener(ev, toque, {passive: true}));
addEventListener('keydown', e => { if (abierto) toque(); });

// ---------- abrir / cerrar ----------
function abrir() {
  if (abierto) return;
  abierto = true; ultToque = Date.now();
  if (window.Agentes && window.Agentes.abierto()) window.Agentes.cerrar();
  document.body.classList.add('equipo');
  pintaChat(); pinta(); pide();
  timer = setInterval(() => {
    pide();
    if (!$('equipo').classList.contains('reposo') && Date.now() - ultToque > REPOSO) { $('equipo').classList.add('reposo'); raf = requestAnimationFrame(salva); }
  }, 3000);
}
function cerrar() {
  if (!abierto) return;
  abierto = false; clearInterval(timer); cancelAnimationFrame(raf);
  $('equipo').classList.remove('reposo'); document.body.classList.remove('equipo');
}
addEventListener('keydown', e => { if (e.key === 'Escape' && abierto) cerrar(); });

// Por voz: equipo_agentes pone S.equipo_abrir; «quita eso» manda completa.que='salir'. Se vigila el estado
// del panel (ESTADO, del script principal); lo que ya estaba al cargar la página no cuenta.
vigia = setInterval(() => {
  const E = typeof ESTADO !== 'undefined' ? ESTADO : {};
  const a = E.equipo_abrir ? E.equipo_abrir.id : 0, c = E.completa && E.completa.que === 'salir' ? E.completa.id : 0;
  if (ultAbrir === null) { if (!E.v) return; ultAbrir = a; ultCompleta = c; return; }
  if (a !== ultAbrir) { ultAbrir = a; if (a) abrir(); }
  if (c !== ultCompleta) { ultCompleta = c; if (c) cerrar(); }
}, 500);

window.Equipo = {abrir, cerrar, alternar: () => (abierto ? cerrar() : abrir()), abierto: () => abierto};
const btn = $('b-equipo'); if (btn) btn.onclick = () => window.Equipo.alternar();
