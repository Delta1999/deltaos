// Pantalla completa «Equipo»: el equipo de agentes de programación (equipo.py vía equipo_delta.py), con estética sobria:
// lienzo negro, grises y acentos solo de estado (gris en espera, luz que respira trabajando, blanco bien, naranja-rojo error).
// · Cabecera: título, estado, una tira de puntos con los agentes (la cuota sale al pasar el ratón) y el botón «Cuotas» (cajón con las barras).
// · Centro (protagonista): el plan que espera tu «Adelante», la decisión que te toca o el paso que se está ejecutando;
//   debajo, el hilo vertical de la tarea elegida: quién hizo qué, cuándo, cuánto tardó, con qué modelo y tokens,
//   y «¿por qué?» (motivo de la elección, el orden de candidatos del reparto y el razonamiento del director).
// · Izquierda: las últimas tareas (elige cuál ver). Derecha: chat con el equipo (el coordinador propone; nada corre sin «Adelante»).
// Todo va por el WebSocket del panel: {equipo:1} → equipo_res, {equipo_pedir} → equipo_plan, {equipo_lanzar} → equipo_lanzado,
// {equipo_reanudar} para las decisiones. Se abre con el botón «Equipo» o por voz (S.equipo_abrir); se cierra con Esc, × o «quita eso».
const $ = i => document.getElementById(i);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const ahoraS = () => Date.now() / 1000;
const hace = t => { const s = Math.max(0, ahoraS() - t);
  return s < 60 ? 'hace un momento' : s < 3600 ? `hace ${Math.round(s / 60)} min` : s < 86400 ? `hace ${Math.round(s / 3600)} h` : `hace ${Math.round(s / 86400)} d`; };
const corto = (s, n) => { s = String(s ?? ''); return s.length > n ? s.slice(0, n - 1) + '…' : s; };
const hora = t => new Date(t * 1000).toLocaleTimeString('es-ES', {hour: '2-digit', minute: '2-digit', second: '2-digit'});
const dur = s => { s = Math.max(0, Math.round(s));
  return s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} min` : `${Math.floor(s / 3600)} h ${String(Math.floor(s % 3600 / 60)).padStart(2, '0')}`; };
const tok = n => n >= 1000 ? `${(n / 1000).toFixed(1).replace('.', ',')}k tok` : `${n} tok`;
const modCorto = m => String(m || '').split('/').pop();

const AG = {
  gemini: ['Gemini', 'coordina', '#A78BFA'], claude: ['Claude', 'implementa y planifica', '#D97757'],
  codex: ['Codex', 'revisa', '#5FD38D'], antigravity: ['Antigravity', 'verifica la interfaz', '#3CC8C8'],
  omniroute: ['OmniRoute', 'lo pesado', '#5B9BF6'],
};
// Quien no es un agente sino un papel dentro de la tarea
const PAPEL = {coordinador: 'Coordinador', equipo: 'Equipo', juez: 'Juez'};
const nombre = q => (AG[q] || [])[0] || PAPEL[q] || (q ? q[0].toUpperCase() + q.slice(1) : '—');
const CAP = {coordinar: 'coordina', planificar: 'planifica', dirigir: 'dirige', explorar: 'explora', implementar: 'implementa',
             revisar: 'revisa', verificar_ui: 'verifica la interfaz', pesado: 'lo pesado'};
// qué lista del reparto explica cada papel
const LISTA = {dirigir: 'planificar', coordinador: 'coordinar'};
const BOTONES = {paralelo: [['Que compitan', {paralelo: true}], ['Sin competir', {paralelo: false}]], puerta: [['Adelante', {}]]};
const ORDEN = Object.keys(AG);
const ESTADOS = {nueva: 'nueva', en_marcha: 'en marcha', hecha: 'hecha', parada: 'parada', al_usuario: 'te toca decidir',
                 cerrada: 'cerrada', interrumpida: 'interrumpida', espera_por_ti: 'espera por ti'};
const TONO = {en_marcha: 'vivo', hecha: 'ok', parada: 'mal', interrumpida: 'mal', al_usuario: 'tuyo', espera_por_ti: 'tuyo'};
const REPOSO = 90_000;  // sin tocar nada → salvapantallas

let D = null, abierto = false, timer = 0, vigia = 0, raf = 0, ultToque = 0, abierta = null, ultAbrir = null, ultCompleta = null;
let planVivo = null;          // último plan del coordinador sin lanzar (va al centro con su «Adelante»)
const chat = [];              // {de: 'tu'|'coord'|'info', html}
const pqAbiertos = new Set(); // «¿por qué?» desplegados (sobreviven al repintado cada 3 s)
const ultHtml = {};

const css = `
/* mismos colores y letras que el resto de ventanas de Delta: siguen el tema (Nothing u iOS) */
#equipo{--k:var(--bg);--g1:var(--surface);--g2:var(--surface-raised);--g3:var(--border-visible);--t1:var(--text-display);--t2:var(--text-secondary);
  --t3:var(--text-disabled);--err:var(--red);--linea:var(--border);--cristal:var(--surface);--ease:cubic-bezier(.25,.1,.25,1);--ease2:cubic-bezier(.2,.8,.2,1);
  --sf:var(--sans);--sfm:var(--mono);
  position:fixed;inset:0;z-index:21;background:var(--k);color:var(--text-primary);display:none;flex-direction:column;font-family:var(--sf);
  -webkit-font-smoothing:antialiased}
body.equipo #equipo{display:flex}
#equipo *{box-sizing:border-box}
#equipo button{font-family:var(--sf);cursor:pointer;transition:transform .22s var(--ease2),background-color .3s var(--ease),color .3s var(--ease),border-color .3s var(--ease),opacity .3s var(--ease)}
#equipo button:active:not(:disabled){transform:scale(.98)}
#equipo button:focus-visible,#equipo summary:focus-visible,#equipo .eq-ag:focus-visible,#equipo .eq-t:focus-visible{outline:2px solid var(--t2);outline-offset:2px}
#equipo .eq-lbl{font:500 11px/1 var(--sfm);letter-spacing:.12em;text-transform:uppercase;color:var(--t2)}

/* cabecera */
#equipo .eq-top{position:relative;z-index:4;display:flex;align-items:center;gap:22px;padding:18px 28px;border-bottom:1px solid var(--linea)}
#equipo header{background:none;border:0;border-radius:0;box-shadow:none}
#equipo .eq-tit{display:flex;flex-direction:column;gap:5px;min-width:0}
#equipo h2{margin:0;font:700 26px/1.1 var(--sf);color:var(--t1)}
#equipo .eq-est{font:600 13px/1.3 var(--sfm);letter-spacing:.08em;text-transform:uppercase;color:var(--t1);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#equipo .eq-est .tuyo{color:var(--err)}
#equipo .eq-tira{flex:1;display:flex;justify-content:center;gap:6px;flex-wrap:wrap}
#equipo .eq-ag{position:relative;display:flex;align-items:center;gap:8px;padding:8px 12px;border-radius:999px;font-size:15px;font-weight:500;color:var(--t1);cursor:default;outline:none}
#equipo .eq-ag:hover,#equipo .eq-ag:focus{background:var(--g2);color:var(--t1)}
#equipo .eq-ag.trab{color:var(--t1)}
#equipo .eq-pt{width:10px;height:10px;border-radius:50%;background:var(--g3);flex:none}
#equipo .eq-ag.trab .eq-pt{background:var(--c);animation:eqRespira 2.8s cubic-bezier(.45,0,.55,1) infinite}
#equipo .eq-ag.sin .eq-pt{background:transparent;border:1px solid var(--t3)}
#equipo .eq-tip{position:absolute;top:calc(100% + 10px);left:50%;width:390px;transform:translate(-50%,-4px);opacity:0;pointer-events:none;z-index:3;
  transition:opacity .25s var(--ease),transform .25s var(--ease);padding:16px 18px;border-radius:16px;background:var(--g2);
  border:1px solid var(--linea);backdrop-filter:blur(24px) saturate(140%);-webkit-backdrop-filter:blur(24px) saturate(140%);
  box-shadow:0 18px 50px rgba(0,0,0,.3);color:var(--t1);cursor:default}
#equipo .eq-ag:hover .eq-tip,#equipo .eq-ag:focus .eq-tip{opacity:1;transform:translate(-50%,0)}
#equipo .eq-tip h4{margin:0 0 4px;font:700 17px/1.2 var(--sf);letter-spacing:-.01em}
#equipo .eq-tip p{margin:0 0 12px;font-size:14px;line-height:1.45;color:var(--t1)}
#equipo .eq-bt{height:36px;padding:0 16px;border-radius:999px;border:1px solid var(--linea);background:var(--g1);color:var(--t1);font-size:15px;font-weight:600}
#equipo .eq-bt:hover,#equipo .eq-bt[aria-expanded="true"]{background:var(--g3)}
#equipo .eq-x{width:36px;height:36px;border-radius:50%;border:1px solid var(--linea);background:var(--g1);color:var(--t1);font-size:22px;line-height:1;padding:0}
#equipo .eq-x:hover{color:var(--t1);background:var(--g3)}

/* cuerpo: tareas · escenario + hilo · chat */
#equipo .eq-cuerpo{flex:1;display:grid;grid-template-columns:250px minmax(0,1fr) 360px;gap:32px;padding:22px 28px 28px;min-height:0}
#equipo .eq-col{display:flex;flex-direction:column;gap:14px;min-height:0;overflow:auto;scrollbar-width:thin;scrollbar-color:var(--g3) transparent}
#equipo .eq-t{display:grid;grid-template-columns:10px 1fr;gap:4px 12px;padding:12px 14px;border-radius:14px;cursor:pointer;border:1px solid transparent;transition:background-color .3s var(--ease),border-color .3s var(--ease),transform .22s var(--ease2)}
#equipo .eq-t:hover{background:var(--g1)}
#equipo .eq-t:active{transform:scale(.98)}
#equipo .eq-t.sel{background:var(--g2);border-color:var(--linea)}
#equipo .eq-t .eq-pt{margin-top:6px}
#equipo .eq-t-p{font-size:14px;line-height:1.35;color:var(--t1);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
#equipo .eq-t-m{grid-column:2;font:11px/1.3 var(--sfm);color:var(--t2)}
#equipo .eq-pt.vivo{background:var(--t1);animation:eqRespira 2.8s cubic-bezier(.45,0,.55,1) infinite}
#equipo .eq-pt.ok{background:var(--t1)}
#equipo .eq-pt.mal{background:var(--err)}
#equipo .eq-pt.tuyo{background:transparent;border:1.5px solid var(--err)}
#equipo .eq-t-m .tuyo,#equipo .eq-t-m .mal{color:var(--err)}

/* escenario */
#equipo .eq-centro{gap:44px;padding-right:6px}
#equipo .eq-esc{padding:6px 0 4px}
#equipo .eq-kick{display:flex;align-items:center;gap:10px;font:500 11px/1 var(--sfm);letter-spacing:.12em;text-transform:uppercase;color:var(--t2);margin-bottom:16px}
#equipo .eq-kick.tuyo{color:var(--err)}
#equipo .eq-h{margin:0;font:600 34px/1.12 var(--sf);letter-spacing:-.028em;color:var(--t1);max-width:30ch}
#equipo .eq-h.gris{color:var(--t3)}
#equipo .eq-sub{margin:14px 0 0;font-size:16px;line-height:1.5;color:var(--t2);max-width:62ch;white-space:pre-wrap}
#equipo .eq-pasos{margin:28px 0 0;padding:0;list-style:none;display:flex;flex-direction:column;border-top:1px solid var(--linea)}
#equipo .eq-pasos li{display:grid;grid-template-columns:28px 120px 1fr auto;gap:14px;align-items:baseline;padding:13px 0;border-bottom:1px solid var(--linea);font-size:14px;line-height:1.45;color:var(--t1)}
#equipo .eq-pasos .n{font:12px var(--sfm);color:var(--t3)}
#equipo .eq-pasos .c{font:500 11px var(--sfm);letter-spacing:.08em;text-transform:uppercase;color:var(--t2)}
#equipo .eq-pasos .a{font:12px var(--sfm);color:var(--t2);white-space:nowrap}
#equipo .eq-pasos .a.mal{color:var(--err)}
#equipo .eq-pasos li.hecho{color:var(--t2)}
#equipo .eq-pasos li.hecho .n{color:var(--t1)}
#equipo .eq-pasos li.ahora .n::before{content:'';display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--t1);animation:eqRespira 2.8s cubic-bezier(.45,0,.55,1) infinite}
#equipo .eq-pasos li.ahora .n{font-size:0}
#equipo .eq-pasos li.luego{color:var(--t3)}
#equipo .eq-acc{display:flex;gap:10px;align-items:center;margin-top:28px;flex-wrap:wrap}
#equipo .eq-ok{height:44px;padding:0 26px;border-radius:999px;border:none;background:var(--t1);color:var(--k);font-size:15px;font-weight:600}
#equipo .eq-ok:hover{opacity:.86}
#equipo .eq-ok.dos{background:var(--g2);color:var(--t1);border:1px solid var(--linea)}
#equipo .eq-ok:disabled{opacity:.35;cursor:default}
#equipo .eq-pista{font:11px var(--sfm);color:var(--t2);letter-spacing:.04em}
#equipo .eq-ahora{display:flex;gap:14px;align-items:flex-start;margin-top:26px;padding:18px 20px;border-radius:18px;background:var(--cristal);border:1px solid var(--linea);
  backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);max-width:760px}
#equipo .eq-ahora .eq-pt{width:10px;height:10px;margin-top:6px;background:var(--c,var(--t1));animation:eqRespira 2.8s cubic-bezier(.45,0,.55,1) infinite}
#equipo .eq-ahora b{display:block;font-size:16px;font-weight:600;letter-spacing:-.01em;margin-bottom:4px}
#equipo .eq-ahora span{display:block;font-size:14px;line-height:1.45;color:var(--t2)}
#equipo .eq-ahora i{display:block;font:normal 11px var(--sfm);color:var(--t3);margin-top:8px}

/* hilo de la tarea */
#equipo .eq-hilo-cab{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 16px;margin-bottom:22px}
#equipo .eq-hilo-cab h3{margin:0;flex:1 1 100%;font:600 22px/1.25 var(--sf);letter-spacing:-.02em}
#equipo .eq-chip{font:500 10px/1 var(--sfm);letter-spacing:.1em;text-transform:uppercase;padding:5px 9px;border-radius:999px;border:1px solid var(--linea);color:var(--t2)}
#equipo .eq-chip.vivo,#equipo .eq-chip.ok{color:var(--t1);border-color:var(--t2)}
#equipo .eq-chip.mal,#equipo .eq-chip.tuyo{color:var(--err);border-color:color-mix(in srgb,var(--err) 45%,transparent)}
#equipo .eq-meta{font:11px/1.4 var(--sfm);color:var(--t2)}
#equipo .eq-tl{list-style:none;margin:0;padding:0;position:relative}
#equipo .eq-tl::before{content:'';position:absolute;left:5px;top:10px;bottom:10px;width:1px;background:var(--g3)}
#equipo .eq-n{color:var(--t1);position:relative;display:grid;grid-template-columns:11px 1fr;gap:0 20px;padding:0 0 26px}
#equipo .eq-n:last-child{padding-bottom:0}
#equipo .eq-n>.eq-pt{width:11px;height:11px;margin-top:5px;background:var(--k);border:1.5px solid var(--t3);position:relative}
#equipo .eq-n.ok>.eq-pt{background:var(--t1);border-color:var(--t1)}
#equipo .eq-n.mal>.eq-pt{background:var(--err);border-color:var(--err)}
#equipo .eq-n.vivo>.eq-pt{background:var(--t1);border-color:var(--t1);animation:eqRespira 2.8s cubic-bezier(.45,0,.55,1) infinite}
#equipo .eq-n.cierre>.eq-pt{border-radius:3px}
#equipo .eq-n-cab{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
#equipo .eq-n-cab b{font-size:15px;font-weight:600;letter-spacing:-.01em}
#equipo .eq-n-cab .rol{font:500 10px/1 var(--sfm);letter-spacing:.1em;text-transform:uppercase;color:var(--t2)}
#equipo .eq-n-cab .h{margin-left:auto;font:11px var(--sfm);color:var(--t3)}
#equipo .eq-n-q{font-size:14px;line-height:1.5;color:var(--t2);margin-top:4px;max-width:70ch;overflow-wrap:anywhere}
#equipo .eq-n.vivo .eq-n-q{color:var(--t1)}
#equipo .eq-n-q.mal{color:var(--err)}
#equipo .eq-n .eq-meta{margin-top:6px}
#equipo .eq-n .eq-meta span+span::before{content:'·';margin:0 7px;color:var(--t3)}
#equipo details.eq-pq{margin-top:8px}
#equipo details.eq-pq summary{display:inline-flex;align-items:center;gap:6px;list-style:none;cursor:pointer;font-size:12px;color:var(--t2);padding:4px 10px;border-radius:999px;border:1px solid var(--linea);transition:color .3s var(--ease),background-color .3s var(--ease)}
#equipo details.eq-pq summary::-webkit-details-marker{display:none}
#equipo details.eq-pq summary::after{content:'›';transition:transform .3s var(--ease)}
#equipo details.eq-pq[open] summary::after{transform:rotate(90deg)}
#equipo details.eq-pq summary:hover{color:var(--t1);background:var(--g1)}
#equipo .eq-pq-c{margin-top:10px;padding:16px 18px;border-radius:14px;background:var(--g1);border:1px solid var(--linea);max-width:680px}
#equipo .eq-pq-c p{margin:0 0 12px;font-size:13px;line-height:1.5;color:var(--t1)}
#equipo .eq-esc-l{margin:0;padding:0;list-style:none;counter-reset:c}
#equipo .eq-esc-l li{counter-increment:c;display:grid;grid-template-columns:22px 1fr auto;gap:10px;padding:5px 0;font:12px/1.4 var(--sfm);color:var(--t2)}
#equipo .eq-esc-l li::before{content:counter(c);color:var(--t3)}
#equipo .eq-esc-l li.el{color:var(--t1)}
#equipo .eq-esc-l li.sin span:first-child{text-decoration:line-through;color:var(--t3)}
#equipo .eq-esc-l em{font-style:normal;color:var(--t3)}
#equipo .eq-esc-l li.el em{color:var(--t1)}
#equipo pre{white-space:pre-wrap;font:12px/1.55 var(--sfm);background:var(--g1);border:1px solid var(--linea);border-radius:12px;padding:14px 16px;margin:10px 0 0;max-height:320px;overflow:auto;color:var(--t1)}
#equipo details.eq-doc{margin-top:14px}
#equipo .eq-docs{margin-top:34px;padding-top:4px;border-top:1px solid var(--linea)}
#equipo .eq-vacio{font-size:14px;color:var(--t3)}

/* chat */
#equipo .eq-chat{display:flex;flex-direction:column;min-height:0;gap:14px}
#equipo .eq-msgs{flex:1;overflow:auto;display:flex;flex-direction:column;gap:12px;padding:4px 2px;scrollbar-width:thin;scrollbar-color:var(--g3) transparent}
#equipo .eq-m{max-width:90%;padding:10px 14px;font-size:14px;line-height:1.45;white-space:pre-wrap;border-radius:18px;overflow-wrap:anywhere}
#equipo .eq-m.tu{align-self:flex-end;background:var(--g3);border-bottom-right-radius:6px}
#equipo .eq-m.coord{align-self:flex-start;background:var(--g1);border:1px solid var(--linea);border-bottom-left-radius:6px}
#equipo .eq-m.info{align-self:center;max-width:100%;text-align:center;font:500 10.5px/1.5 var(--sfm);color:var(--t2);text-transform:uppercase;letter-spacing:.08em;padding:4px 8px}
#equipo .eq-m .eq-meta{margin-top:6px}
#equipo form{display:flex;gap:8px;align-items:flex-end;padding:8px;border-radius:22px;background:var(--g1);border:1px solid var(--linea);transition:border-color .3s var(--ease)}
#equipo form:focus-within{border-color:var(--t2)}
#equipo form textarea{flex:1;resize:none;height:44px;max-height:140px;background:transparent;color:var(--t1);border:none;outline:none;padding:11px 10px;font:14px/1.4 var(--sf)}
#equipo form textarea::placeholder{color:var(--t3)}
#equipo form button{height:36px;margin:4px;padding:0 16px;border-radius:999px;border:none;background:var(--t1);color:var(--k);font-size:13px;font-weight:600}

/* cajón de cuotas */
#equipo .eq-cuotas{position:absolute;top:78px;right:24px;bottom:24px;width:min(440px,calc(100% - 48px));z-index:4;overflow:auto;padding:22px 24px;border-radius:22px;
  background:var(--g2);border:1px solid var(--g3);backdrop-filter:blur(28px) saturate(140%);-webkit-backdrop-filter:blur(28px) saturate(140%);
  box-shadow:0 30px 80px rgba(0,0,0,.3);opacity:0;transform:translateX(16px) scale(.99);pointer-events:none;transition:opacity .35s var(--ease),transform .35s var(--ease)}
#equipo.cuotas .eq-cuotas{opacity:1;transform:none;pointer-events:auto}
#equipo .eq-cuotas h4{margin:22px 0 4px;font:600 15px/1.2 var(--sf);display:flex;align-items:center;gap:8px}
#equipo .eq-cuotas h4 small{font:12px var(--sf);color:var(--t2);font-weight:400}
#equipo .eq-mods{display:flex;flex-direction:column;gap:7px;margin-top:8px}
#equipo .eq-mod{display:grid;grid-template-columns:1fr 84px 70px;gap:10px;align-items:center;font:13px var(--sfm);color:var(--t1)}
#equipo .eq-mod.no{color:var(--t3)}
#equipo .eq-mod.no span:first-child{text-decoration:line-through}
#equipo .eq-bar{height:4px;border-radius:2px;background:var(--g3);position:relative;overflow:hidden}
#equipo .eq-bar i{position:absolute;inset:0 auto 0 0;border-radius:2px;background:var(--t2)}
#equipo .eq-mod.no .eq-bar i{background:var(--err)}
#equipo .eq-num{text-align:right}

#eq-salva{position:absolute;inset:0;display:none;background:#000;cursor:none;z-index:6}
#equipo.reposo #eq-salva{display:block}
#eq-salva canvas{width:100%;height:100%;display:block}
#eq-salva div{position:absolute;left:0;right:0;bottom:9%;text-align:center;font:500 12px var(--sfm);letter-spacing:.14em;text-transform:uppercase;color:var(--t2)}
@keyframes eqRespira{0%,100%{opacity:.5;box-shadow:0 0 0 0 transparent}50%{opacity:1;box-shadow:0 0 14px 2px color-mix(in srgb,var(--t1) 28%,transparent)}}
@media (prefers-reduced-motion:reduce){#equipo *{animation:none!important;transition:none!important}}
@media (max-width:1180px){#equipo .eq-cuerpo{grid-template-columns:210px minmax(0,1fr) 300px;gap:24px;padding:18px 24px 24px}#equipo .eq-top{padding:16px 24px}#equipo .eq-ag .eq-nm{display:none}}
@media (max-width:860px){#equipo .eq-cuerpo{display:flex;flex-direction:column;overflow:auto}#equipo .eq-col{overflow:visible}
  #equipo .eq-lista{order:3}#equipo .eq-chat{order:2;min-height:340px}#equipo .eq-top{flex-wrap:wrap;gap:14px}
  #equipo .eq-tira{order:5;flex-basis:100%;justify-content:flex-start}#equipo .eq-h{font-size:27px}
  #equipo .eq-pasos li{grid-template-columns:24px 1fr;}#equipo .eq-pasos .c,#equipo .eq-pasos .a{grid-column:2}}
`;
document.head.insertAdjacentHTML('beforeend', `<style>${css}</style>`);
document.body.insertAdjacentHTML('beforeend', `
<div id="equipo" role="dialog" aria-label="Equipo de agentes">
  <div class="eq-top">
    <div class="eq-tit"><h2>Equipo</h2><div class="eq-est" id="eq-est">…</div></div>
    <div class="eq-tira" id="eq-tira" aria-label="Agentes"></div>
    <button class="eq-bt" id="eq-cuotas-b" aria-expanded="false" aria-controls="eq-cuotas">Cuotas</button>
    <button class="eq-x" id="eq-x" title="Cerrar (Esc)" aria-label="Cerrar">×</button>
  </div>
  <div class="eq-cuerpo">
    <aside class="eq-col eq-lista"><div class="eq-lbl">Tareas</div><div id="eq-tareas"></div></aside>
    <main class="eq-col eq-centro"><section class="eq-esc" id="eq-esc" aria-live="polite"></section><section id="eq-hilo"></section></main>
    <aside class="eq-col eq-chat"><div class="eq-lbl">Habla con el equipo</div><div class="eq-msgs" id="eq-msgs"></div>
      <form id="eq-f"><textarea id="eq-in" placeholder="Qué quieres que haga el equipo…"></textarea><button>Pedir</button></form></aside>
  </div>
  <div class="eq-cuotas" id="eq-cuotas" aria-label="Cuotas por modelo"><div class="eq-lbl">Cuotas · últimas 24 h</div><div id="eq-ags"></div></div>
  <div id="eq-salva"><canvas id="eq-cv"></canvas><div id="eq-sv-t"></div></div>
</div>`);

// ---------- datos ----------
const tareaViva = () => D && D.ocupado ? (D.tareas || []).find(t => t.estado === 'en_marcha') : null;
const trabajando = () => {
  const t = tareaViva();
  if (!t || !t.ahora) return null;
  return t.ahora_agente || (D.agentes || []).find(a => a.capacidades.includes(t.ahora))?.nombre || null;
};
// última entrada terminada (ok true/false) de cada agente en el historial de las tareas recientes
const ultimos = () => {
  const u = {};
  for (const t of D.tareas || []) for (const a of t.actividad || [])
    if (a.ok !== null && a.ok !== undefined && (!u[a.quien] || u[a.quien].t < a.t)) u[a.quien] = a;
  return u;
};
const tareaSel = () => {
  const ts = (D && D.tareas) || [];
  return ts.find(t => t.id === abierta) || tareaViva() || ts.find(t => t.estado === 'espera_por_ti') || ts[0] || null;
};
// Junta cada «empieza» del historial con su «terminado»/«falló» en un solo nodo del hilo.
const capDe = a => a.cap || (/^([a-z_]+)(?::| terminado| falló)/.exec(a.que || '') || [])[1] || null;
function nodos(t) {
  const ns = [], porCap = {}, porQuien = {};
  for (const a of t.actividad || []) {
    const cap = capDe(a);
    if (a.ok === null || a.ok === undefined) {
      const n = {ini: a, cap, quien: a.quien}; ns.push(n);
      if (cap) porCap[cap] = n; porQuien[a.quien] = n; continue;
    }
    const n = (cap && porCap[cap]) || (!a.fin && porQuien[a.quien]);
    if (n && !n.fin) {
      n.fin = a; if (a.quien && a.quien !== n.quien) n.quien = a.quien;
      for (const m of [porCap, porQuien]) for (const k in m) if (m[k] === n) delete m[k];
    } else ns.push({fin: a, cap, quien: a.quien});
  }
  return ns;
}

// ---------- pintar ----------
const pon = (id, html) => { if (ultHtml[id] !== html) { ultHtml[id] = html; $(id).innerHTML = html; } };

function pintaEstado() {
  const oc = D && D.ocupado, n = (D && D.pendientes) || 0;
  pon('eq-est', (!D ? '…' : oc ? `Trabajando · ${esc(dur(ahoraS() - oc.desde))}` : 'Libre')
    + (n ? ` · <span class="tuyo">${n === 1 ? '1 espera' : n + ' esperan'} tu decisión</span>` : ''));
}

function pintaAgentes() {
  const quien = trabajando(), tv = tareaViva(), ult = ultimos();
  const ags = [...(D.agentes || [])].sort((a, b) => ORDEN.indexOf(a.nombre) - ORDEN.indexOf(b.nombre));
  const mods = a => a.modelos.map(m => {
    const tope = m.tope_dia, usos = m.usos_24h || 0;
    const pct = tope ? Math.min(100, usos / tope * 100) : (m.disponible ? 100 : 0);
    const num = tope ? `${usos}/${tope}` : (m.disponible ? `${usos} usos` : 'agotado');
    return `<div class="eq-mod${m.disponible ? '' : ' no'}" title="${esc(m.proveedor)}"><span>${esc(corto(modCorto(m.modelo), 30))}</span>`
      + `<span class="eq-bar"><i style="width:${pct}%"></i></span><span class="eq-num">${esc(num)}</span></div>`;
  }).join('');
  pon('eq-tira', ags.map(a => {
    const [nom, rol, c] = AG[a.nombre] || [a.nombre, '', '#8A8A8A'];
    const vivo = quien === a.nombre, u = ult[a.nombre], sin = !a.modelos.some(m => m.disponible);
    const ahora = vivo ? `Ahora: ${CAP[tv.ahora] || tv.ahora}${tv.ahora_paso ? ' · paso ' + tv.ahora_paso : ''}. ${corto(tv.ahora_que || '', 110)}`
      : a.nombre === 'gemini' && (D.planes || 0) ? 'Plan propuesto: espera tu «Adelante».' : sin ? 'Sin cuota.' : 'Libre.';
    const ultimo = u ? ` Último: ${u.ok ? 'bien' : 'falló'}, ${hace(u.t)}.` : '';
    return `<div class="eq-ag${vivo ? ' trab' : ''}${sin ? ' sin' : ''}" style="--c:${c}" tabindex="0" aria-label="${esc(nom)}"><span class="eq-pt"></span><span class="eq-nm">${esc(nom)}</span>`
      + `<div class="eq-tip"><h4>${esc(nom)}</h4><p>${esc(rol)} · ${esc(a.capacidades.join(', '))}<br>${esc(ahora + ultimo)}</p><div class="eq-mods">${mods(a)}</div></div></div>`;
  }).join(''));
  pon('eq-ags', ags.map(a => {
    const [nom, rol] = AG[a.nombre] || [a.nombre, ''];
    return `<h4>${esc(nom)} <small>${esc(rol)}</small></h4><div class="eq-mods">${mods(a)}</div>`;
  }).join(''));
}

function pintaTareas() {
  const ts = D.tareas || [], sel = tareaSel();
  pon('eq-tareas', ts.length ? ts.map(t => {
    const tono = TONO[t.estado] || '';
    return `<div class="eq-t${sel && sel.id === t.id ? ' sel' : ''}" data-id="${esc(t.id)}" tabindex="0"><span class="eq-pt ${tono}"></span>`
      + `<span class="eq-t-p">${esc(corto(t.peticion, 140))}</span>`
      + `<span class="eq-t-m"><span class="${tono === 'tuyo' || tono === 'mal' ? tono : ''}">${esc(ESTADOS[t.estado] || t.estado)}</span> · ${esc(hace(t.creada || 0))}</span></div>`;
  }).join('') : '<div class="eq-vacio">Aún no hay tareas.</div>');
}

const botonesDecidir = t => BOTONES[t.pregunta] ? `<div class="eq-acc">${BOTONES[t.pregunta].map(([n, o], i) =>
  `<button class="eq-ok${i ? ' dos' : ''}" data-reanudar="${esc(t.id)}" data-par='${esc(JSON.stringify(o))}'>${esc(n)}</button>`).join('')}</div>` : '';

const filaPaso = (s, i, clase, ag) => `<li class="${clase}"><span class="n">${String(i + 1).padStart(2, '0')}</span><span class="c">${esc(s.capacidad)}</span>`
  + `<span>${esc(corto(s.que, 220))}</span>${ag}</li>`;

function pintaEscena() {
  const tv = tareaViva(), ts = D.tareas || [], decide = ts.find(t => t.estado === 'espera_por_ti') || ts.find(t => t.estado === 'al_usuario');
  let h;
  if (planVivo) {
    const p = planVivo.plan || {};
    h = `<div class="eq-kick">Plan propuesto · espera tu «Adelante»</div><h1 class="eq-h">${esc(corto(planVivo.peticion || p.respuesta || 'Plan del coordinador', 140))}</h1>`
      + (p.respuesta && planVivo.peticion ? `<p class="eq-sub">${esc(p.respuesta)}</p>` : '')
      + `<ol class="eq-pasos">${(p.pasos || []).map((s, i) => filaPaso(s, i, '', s.asignado
          ? `<span class="a">${esc(nombre(s.asignado.agente))} · ${esc(modCorto(s.asignado.modelo))}</span>` : '<span class="a mal">sin cuota</span>')).join('')}</ol>`
      + `<div class="eq-acc"><button class="eq-ok" data-plan="${esc(planVivo.id)}">Adelante</button>`
      + `<span class="eq-pista">Intro · repo ${esc(p.repo || '—')} · lo repartió ${esc(modCorto(p.coordinador) || 'el coordinador')}</span></div>`;
  } else if (decide && !tv) {
    h = `<div class="eq-kick tuyo"><span class="eq-pt tuyo"></span>Te toca decidir</div><h1 class="eq-h">${esc(corto(decide.peticion, 140))}</h1>`
      + `<p class="eq-sub">${esc(decide.resumen || '')}</p>` + (BOTONES[decide.pregunta] ? botonesDecidir(decide)
        : `<p class="eq-pista" style="margin-top:18px">Mira el hilo de abajo y pide al equipo lo siguiente desde el chat.</p>`);
  } else if (tv) {
    const ns = nodos(tv), vivo = [...ns].reverse().find(n => n.ini && !n.fin), ag = tv.ahora_agente || (vivo && vivo.quien);
    const pasos = tv.pasos || [], i = tv.i || 0;
    h = `<div class="eq-kick"><span class="eq-pt vivo"></span>En marcha${tv.ahora_paso ? ' · paso ' + esc(tv.ahora_paso) : ''}${tv.modo && tv.modo !== 'normal' ? ' · ' + esc(tv.modo) : ''}`
      + ` · ${esc(dur(ahoraS() - (D.ocupado.desde || tv.creada)))}</div><h1 class="eq-h">${esc(corto(tv.peticion, 140))}</h1>`
      + (tv.ahora ? `<div class="eq-ahora" style="--c:${(AG[ag] || [])[2] || 'var(--t1)'}"><span class="eq-pt"></span><div><b>${esc(nombre(ag))} ${esc(CAP[tv.ahora] || tv.ahora)}</b>`
        + `<span>${esc(tv.ahora_que || '')}</span><i>${vivo ? 'lleva ' + esc(dur(ahoraS() - vivo.ini.t)) : ''}${vivo && vivo.ini.modelo ? ' · ' + esc(modCorto(vivo.ini.modelo)) : ''}</i></div></div>`
        : `<p class="eq-sub">${esc(tv.dirigido ? 'Preparando el siguiente paso…' : 'El explorador y el director están preparando el plan…')}</p>`)
      + (pasos.length ? `<ol class="eq-pasos">${pasos.map((s, k) => filaPaso(s, k, k < i ? 'hecho' : k === i && tv.ahora ? 'ahora' : 'luego', '')).join('')}</ol>` : '');
  } else {
    h = `<div class="eq-kick">Libre</div><h1 class="eq-h gris">Pide algo al equipo.</h1>`
      + `<p class="eq-sub">El coordinador propone un plan y aquí verás quién hace cada paso. No se ejecuta nada hasta que pulses «Adelante».</p>`;
  }
  pon('eq-esc', h);
}

function htmlNodo(t, n, k, viva) {
  const a = n.fin || n.ini, cap = n.cap, motivo = (n.fin && n.fin.motivo) || (n.ini && n.ini.motivo) || '';
  const cierre = n.fin && n.fin.fin;
  const clase = n.fin ? (n.fin.ok ? 'ok' : 'mal') : viva ? 'vivo' : '';
  let q = n.ini ? n.ini.que : n.fin.que;
  if (cap && q.startsWith(cap + ': ')) q = q.slice(cap.length + 2);
  if (cap && q === cap + ' terminado') q = '';
  const errFin = n.ini && n.fin && n.fin.ok === false && n.fin.que !== `${cap} terminado` ? n.fin.que : '';
  const seg = n.fin ? (n.fin.segundos || (n.ini ? n.fin.t - n.ini.t : 0)) : n.ini ? ahoraS() - n.ini.t : 0;
  const modelo = (n.fin && n.fin.modelo) || (n.ini && n.ini.modelo);
  const tokens = (n.fin && n.fin.tokens) || 0, intento = (n.ini && n.ini.intento) || (n.fin && n.fin.intento);
  const meta = [seg >= 1 ? (n.fin ? dur(seg) : 'lleva ' + dur(seg)) : '', modelo ? modCorto(modelo) : '', tokens ? tok(tokens) : '',
                intento ? `intento ${intento}` : ''].filter(Boolean).map(x => `<span>${esc(x)}</span>`).join('');
  const rol = cierre ? ESTADOS[n.fin.fin] || n.fin.fin : CAP[cap] || (n.quien === 'coordinador' ? 'reparte' : cap || '');
  // ¿por qué?: el motivo guardado al elegir, el orden de candidatos del reparto y, para el director, su razonamiento
  const lista = (D.reparto || {})[LISTA[cap] || LISTA[n.quien] || cap];
  const plan = cap === 'dirigir' && t.plan_director;
  const clave = `${t.id}:${k}`;
  const pq = cierre || !(motivo || lista || plan) ? '' : `<details class="eq-pq" data-k="${esc(clave)}"${pqAbiertos.has(clave) ? ' open' : ''}><summary>¿Por qué ${esc(nombre(n.quien))}?</summary><div class="eq-pq-c">`
    + (motivo ? `<p>${esc(motivo)}</p>` : '')
    + (lista ? `<div class="eq-lbl" style="margin-bottom:6px">Orden de preferencia para «${esc(LISTA[cap] || LISTA[n.quien] || cap)}» · cuota ahora</div><ol class="eq-esc-l">${lista.map(c => {
        const el = modelo && modCorto(c.modelo) === modCorto(modelo);
        return `<li class="${el ? 'el' : ''}${c.disponible ? '' : ' sin'}"><span>${esc(nombre(c.agente))} · ${esc(modCorto(c.modelo))}</span><em>${el ? 'elegido' : c.disponible ? '' : 'sin cuota'}</em></li>`;
      }).join('')}</ol>` : '')
    + (plan ? `<div class="eq-lbl" style="margin:14px 0 0">Razonamiento del director</div><pre>${esc(t.plan_director)}</pre>` : '') + '</div></details>';
  return `<li class="eq-n ${clase}${cierre ? ' cierre' : ''}"><span class="eq-pt"></span><div><div class="eq-n-cab"><b>${esc(nombre(n.quien))}</b>`
    + (rol ? `<span class="rol">${esc(rol)}</span>` : '') + `<span class="h">${esc(hora((n.ini || a).t))}</span></div>`
    + (q ? `<div class="eq-n-q${n.fin && n.fin.ok === false && !n.ini ? ' mal' : ''}">${esc(corto(q, 400))}</div>` : '')
    + (errFin ? `<div class="eq-n-q mal">${esc(corto(errFin, 300))}</div>` : '')
    + (meta ? `<div class="eq-meta">${meta}</div>` : '') + pq + '</div></li>';
}

function pintaHilo() {
  const t = tareaSel();
  if (!t) return pon('eq-hilo', '');
  const ns = nodos(t), viva = t.estado === 'en_marcha' && D.ocupado;
  const ultAbierto = viva ? ns.map(n => !!(n.ini && !n.fin)).lastIndexOf(true) : -1;
  const fin = t.terminada || (ns.length ? (ns[ns.length - 1].fin || ns[ns.length - 1].ini).t : 0);
  const meta = [t.repo ? 'repo ' + t.repo : 'sin repo', t.modo && t.modo !== 'normal' ? 'modo ' + t.modo : '', `${t.turnos || 0} turnos`,
                t.tokens ? tok(t.tokens) : '', t.rondas ? `${t.rondas} rondas` : '', t.creada && fin ? dur((viva ? ahoraS() : fin) - t.creada) : ''].filter(Boolean).join(' · ');
  const tono = TONO[t.estado] || '';
  const doc = (titulo, txt) => txt ? `<details class="eq-doc eq-pq"><summary>${titulo}</summary><pre>${esc(txt)}</pre></details>` : '';
  pon('eq-hilo', `<div class="eq-lbl" style="margin-bottom:14px">Hilo de la tarea</div><div class="eq-hilo-cab"><h3>${esc(corto(t.peticion, 200))}</h3>`
    + `<span class="eq-chip ${tono}">${esc(ESTADOS[t.estado] || t.estado)}</span><span class="eq-meta">${esc(meta)}</span></div>`
    + ((t.informe || t.resumen) && t.estado !== 'en_marcha' ? `<p class="eq-sub" style="margin:-6px 0 22px;font-size:14px;white-space:pre-wrap">${esc(t.informe || t.resumen)}</p>` : '')
    + (t.estado === 'espera_por_ti' && (planVivo || tareaViva() || (D.tareas || []).find(x => x.estado === 'espera_por_ti') !== t) ? botonesDecidir(t) : '')
    + (ns.length ? `<ol class="eq-tl">${ns.map((n, k) => htmlNodo(t, n, k, k === ultAbierto)).join('')}</ol>` : '<div class="eq-vacio">Sin actividad todavía.</div>')
    + `<div class="eq-docs">${doc('Pizarra', t.pizarra)}${doc('Resultado', t.resultado)}</div>`);
}

function pintaChat() {
  const el = $('eq-msgs');
  el.innerHTML = chat.length ? chat.map(m => `<div class="eq-m ${m.de}">${m.html}</div>`).join('')
    : '<div class="eq-m info">El coordinador propone un plan; no se ejecuta nada hasta que pulses «Adelante».</div>';
  el.scrollTop = el.scrollHeight;
}

function pinta() { if (!D) return; pintaEstado(); pintaAgentes(); pintaTareas(); pintaEscena(); pintaHilo(); }

// En el chat el plan va resumido: el plan completo y su «Adelante» están en el centro.
const htmlPlan = r => {
  const p = r.plan || {};
  let h = esc(p.respuesta || '');
  if (p.tipo === 'tarea' && (p.pasos || []).length)
    h += `<div class="eq-meta">${p.pasos.length} pasos: ${esc(p.pasos.map(s => s.capacidad).join(' → '))} · en el centro</div>`;
  else if (p.tipo === 'error') h += `<div class="eq-meta">${esc((p.errores || []).join(' · '))}</div>`;
  return h || 'Plan propuesto.';
};

// ---------- WebSocket ----------
const pide = () => window.enviarWS && window.enviarWS({equipo: 1});
let ultPeticion = '', lanzando = null;
addEventListener('equipo_res', e => { D = e.detail; if (abierto) pinta(); });
addEventListener('equipo_plan', e => {
  const r = e.detail || {};
  const i = chat.findIndex(m => m.pensando); if (i >= 0) chat.splice(i, 1);
  chat.push(r.error ? {de: 'info', html: esc(r.error)} : {de: 'coord', html: htmlPlan(r)});
  if (!r.error && r.plan && r.plan.tipo === 'tarea' && (r.plan.pasos || []).length) planVivo = {...r, peticion: r.peticion || ultPeticion};
  pintaChat(); if (D) pintaEscena();
});
addEventListener('equipo_lanzado', e => {
  const r = e.detail || {};
  chat.push({de: 'info', html: r.ok ? `En marcha: «${esc(corto(r.peticion, 80))}». Delta avisará al terminar.` : esc(r.error || 'No se pudo lanzar.')});
  if (r.ok && planVivo && planVivo.id === lanzando) { planVivo = null; abierta = null; }
  pintaChat(); if (D) pinta(); pide();
});

$('eq-f').addEventListener('submit', e => {
  e.preventDefault();
  const t = $('eq-in').value.trim(); if (!t) return;
  if (!(window.enviarWS && window.enviarWS({equipo_pedir: t}))) { chat.push({de: 'info', html: 'Sin conexión con el panel.'}); pintaChat(); return; }
  ultPeticion = t;
  chat.push({de: 'tu', html: esc(t)}, {de: 'info', pensando: 1, html: 'El coordinador lo está pensando…'});
  $('eq-in').value = ''; pintaChat();
});
$('eq-in').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('eq-f').requestSubmit(); } });
$('equipo').addEventListener('click', e => {
  const r = e.target.closest('[data-reanudar]');
  if (r) {
    r.parentNode.querySelectorAll('button').forEach(x => x.disabled = true);
    window.enviarWS && window.enviarWS({equipo_reanudar: {id: r.dataset.reanudar, ...JSON.parse(r.dataset.par || '{}')}});
    return;
  }
  const p = e.target.closest('[data-plan]');
  if (p) { lanzando = p.dataset.plan; p.disabled = true; p.textContent = 'Lanzado'; window.enviarWS && window.enviarWS({equipo_lanzar: p.dataset.plan}); return; }
  const t = e.target.closest('.eq-t');
  if (t) { abierta = t.dataset.id; pintaTareas(); pintaHilo(); }
});
$('eq-tareas').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.closest('.eq-t')) { e.stopPropagation(); e.target.click(); } });
$('eq-hilo').addEventListener('toggle', e => {
  const k = e.target.dataset && e.target.dataset.k; if (!k) return;
  e.target.open ? pqAbiertos.add(k) : pqAbiertos.delete(k);
  ultHtml['eq-hilo'] = null;  // el estado de <details> ya no coincide con el último HTML
}, true);
const cuotas = v => { $('equipo').classList.toggle('cuotas', v); $('eq-cuotas-b').setAttribute('aria-expanded', v); };
$('eq-cuotas-b').onclick = () => cuotas(!$('equipo').classList.contains('cuotas'));
$('eq-x').onclick = () => cerrar();

// ---------- salvapantallas: un punto por agente orbitando; el que trabaja respira y deja estela ----------
function salva(t) {
  const cv = $('eq-cv'), r = devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
  if (cv.width !== w * r) { cv.width = w * r; cv.height = h * r; }
  const g = cv.getContext('2d'); g.setTransform(r, 0, 0, r, 0, 0);
  g.fillStyle = '#000'; g.globalAlpha = .18; g.fillRect(0, 0, w, h); g.globalAlpha = 1;
  const quien = trabajando(), R = Math.min(w, h) * .28, cx = w / 2, cy = h * .45;
  ORDEN.forEach((n, i) => {
    const a = t / 9000 * (1 + i * .13) + i * Math.PI * 2 / 5, rr = R * (.55 + i * .11);
    const x = cx + Math.cos(a) * rr, y = cy + Math.sin(a) * rr * .62, vivo = quien === n;
    g.fillStyle = vivo ? AG[n][2] : '#3a3a3c'; g.beginPath(); g.arc(x, y, vivo ? 7 + 3 * Math.sin(t / 180) : 4, 0, 7); g.fill();
    if (vivo) { g.strokeStyle = AG[n][2]; g.globalAlpha = .35; g.beginPath(); g.moveTo(cx, cy); g.lineTo(x, y); g.stroke(); g.globalAlpha = 1; }
  });
  g.fillStyle = '#f5f5f7'; g.beginPath(); g.arc(cx, cy, 3, 0, 7); g.fill();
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
  document.body.classList.add('equipo');
  pintaChat(); pinta(); pide();
  timer = setInterval(() => {
    pide();
    if (!$('equipo').classList.contains('reposo') && Date.now() - ultToque > REPOSO) { $('equipo').classList.add('reposo'); raf = requestAnimationFrame(salva); }
  }, 3000);
}
function cerrar() {
  if (!abierto) return;
  abierto = false; clearInterval(timer); cancelAnimationFrame(raf); cuotas(false);
  $('equipo').classList.remove('reposo'); document.body.classList.remove('equipo');
}
addEventListener('keydown', e => {
  if (!abierto) return;
  if (e.key === 'Escape') $('equipo').classList.contains('cuotas') ? cuotas(false) : cerrar();
  else if (e.key === 'Enter' && !e.target.closest('textarea, input, button, .eq-t, summary')) {
    const ok = $('eq-esc').querySelector('.eq-ok[data-plan]:not(:disabled)');
    if (ok) { e.preventDefault(); ok.click(); }
  }
});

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
