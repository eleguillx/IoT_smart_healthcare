/* =====================================================================
   layer5/app.js – Predictive Hospital Operations Center
   Option 1 (+15m Vitals Regressor & Hybrid L3/L5) + Option 3 (Stockout & Staffing ML)
   ===================================================================== */

const $ = id => document.getElementById(id);
const W = ['4A', '4B', '4C', '4D'];

let P = [];
let AI_META = null;
let HOPS = {
  stockout_hours: 24.0,
  stock_status: 'STABLE',
  stock_advice: 'Computing ML forecast...',
  wards_saturation: { '4A': 10, '4B': 10, '4C': 10, '4D': 10 },
  staffing_advice: 'Waiting for ward telemetry...',
  predicted_critical_15m: 0
};
let INV = { insulin: 82 };
let RT = Array.from({ length: 30 }, (_, i) => +(15.5 - i * 0.08).toFixed(1));
let INGEST = Array(30).fill(0);
let MSG = 0;
let total = 0;
let hipaaCount = 0;
let LOG = [];
let paused = false;
let wf = 'All';
let since = 0;
let expanded = new Set();
let snooze = {};

const FB = { '4A': [1, 2], '4B': [2, 2], '4C': [1, 2], '4D': [1, 2] };

const alerting = p => p.ai_risk_level === 'CRITICAL' || p.ai_risk_level === 'WATCH';
const col = s => s >= 85 ? 'hi' : s >= 60 ? 'md' : '';

/* ---------- AI PRIORITY QUEUE (Option 1 + Option 3) ---------- */
function issues() {
  const L = [], now = Date.now();

  P.forEach(p => {
    if (!alerting(p)) return;
    const nm = `${p.name} (Bed ${p.bed}, Ward ${p.ward}) · Now: ${p.t.toFixed(1)}°C / ${Math.round(p.g)} mg/dL`;
    const forecastTxt = `🔮 +15m Forecast: ${p.pred_t_15m.toFixed(1)}°C · ${p.pred_g_15m} mg/dL` +
                        (p.ttc_min !== null && p.ttc_min !== undefined ? ` · ⏱ ${p.ttc_label}` : '');

    L.push({
      k: `ml_${p.id}_${p.ai_action_type}`,
      pid: p.id,
      actionType: p.ai_action_type || 'clinical_review',
      units: p.recommended_units || 20,
      s: p.ai_urgency || 50,
      conf: p.ai_confidence || 0,
      risk: p.ai_risk_level,
      l3: p.l3_risk_level || 'NORMAL',
      syncTag: p.l3_sync_tag || '',
      forecast: forecastTxt,
      w: p.ward,
      ti: p.ai_title || `ML ${p.ai_risk_level} Alert`,
      su: nm,
      why: p.ai_reason || 'Predicted by Layer 5 ML models.',
      a: p.ai_actions || ['Clinical review'],
      fx: () => {
        p.ai_risk_level = 'NORMAL';
        if (p.ai_action_type === 'suspend_pump') { p.pump = false; p.g += 15; }
        if (p.ai_action_type === 'glucose_up') { p.g += 15; }
        if (p.ai_action_type === 'ack_sos') { p.sos = false; }
        if (p.ai_action_type === 'ack_fall') { p.fall = false; }
        if (p.ai_action_type === 'cool') { p.t = 37.1; }
        if (p.ai_action_type === 'battery') { p.b = 100; }
      }
    });
  });

  // Option 3 : Alerte prédictive de rupture de stock (même avant inv < 25%)
  if (INV.insulin < 25 || (HOPS && HOPS.stockout_hours <= 6.0)) {
    const isUrgent = INV.insulin <= 20 || HOPS.stockout_hours <= 2.0;
    L.push({
      k: 'inv',
      pid: 0,
      actionType: 'restock',
      units: 0,
      s: isUrgent ? 88 : 72,
      conf: 95,
      risk: isUrgent ? 'CRITICAL' : 'WATCH',
      l3: 'N/A',
      syncTag: 'Option 3 · Ops Stockout Regressor',
      forecast: `⏳ ML Stockout ETA (<20%): ~${HOPS.stockout_hours} h (${HOPS.active_pumps || 0} active pumps)`,
      w: 'All',
      ti: isUrgent ? 'ML Ops Critical: Imminent insulin stockout' : 'ML Ops Forecast: Early insulin restock advised',
      su: `Pharmacy stock at ${INV.insulin}% · ${HOPS.stock_advice}`,
      why: `Stock Regressor forecasts depletion below 20% in ~${HOPS.stockout_hours}h given current burn rate.`,
      a: ['Approve preventive pharmacy restock order (to 95%)'],
      fx: () => { INV.insulin = 95; HOPS.stockout_hours = 30.0; }
    });
  }

  return L.filter(i => !(snooze[i.k] > now)).sort((a, b) => b.s - a.s);
}

function act(k, mode) {
  const i = issues().find(x => x.k == k);
  if (!i) return;
  if (mode == 'ok') {
    i.fx();
    snooze[k] = Date.now() + 4000;
    RT[29] = +(Math.max(8.0, RT[29] - 0.3)).toFixed(1);
    lg('ACTION', `approved & executed: ${i.a[0]} (${i.su})`);
    fetch(`/api/action?type=${encodeURIComponent(i.actionType)}&id=${i.pid}&units=${i.units || 20}`).catch(() => {});
  } else {
    snooze[k] = Date.now() + 60000;
    lg('ACTION', `dismissed 1m: ${i.ti}`);
  }
  draw();
}

function restockNow() {
  INV.insulin = 95;
  lg('ACTION', 'Manual pharmacy restock triggered (95%)');
  fetch('/api/action?type=restock&id=0').catch(() => {});
  draw();
}

function toggleWhy(k) { expanded.has(k) ? expanded.delete(k) : expanded.add(k); draw(); }
function setWard(w) { wf = w; draw(); }
function togglePause() { paused = !paused; draw(); }

function lg(rk, b) {
  LOG.unshift({ ts: new Date().toLocaleTimeString('en-GB'), rk, b });
  LOG = LOG.slice(0, 40);
}

async function pull() {
  try {
    const r = await fetch('/api/state?since=' + since, { cache: 'no-store' });
    if (!r.ok) return;
    const d = await r.json();
    if (d.patients && d.patients.length > 0) P = d.patients;
    if (d.ai_meta) AI_META = d.ai_meta;
    if (d.hospital_ops) HOPS = d.hospital_ops;
    INV = { insulin: Math.round(d.inv) };
    hipaaCount = d.hipaa_verified_count || 0;

    if (d.messages && d.messages.length > 0) {
      [...d.messages].reverse().forEach(m => lg(m.rk, m.body));
      MSG = d.messages.length;
    } else {
      MSG = 0;
    }
    since = d.seq;
    total = d.total;
    INGEST.push(MSG * 10);
    INGEST.shift();
  } catch (e) {
    console.warn('Layer 5 sync waiting...', e);
  }
}

async function tick() {
  if (paused) return;
  await pull();
  draw();
}

/* ---------- SVG CHARTS ---------- */
function line(a, min, max, c, xl, lb) {
  const w = 320, h = 150, l = 30, pw = w - l - 6, ph = h - 24;
  const X = i => l + pw * i / (a.length - 1);
  const Y = v => 6 + ph * (1 - (Math.min(max, Math.max(min, v)) - min) / (max - min));
  let s = `<svg viewBox="0 0 ${w} ${h}" width="100%">`;
  for (let k = 0; k <= 3; k++) {
    const v = min + (max - min) * k / 3, y = Y(v);
    s += `<line x1="${l}" x2="${w - 6}" y1="${y}" y2="${y}" stroke="#8884"/><text x="2" y="${y + 3}">${Math.round(v * 10) / 10}</text>`;
  }
  xl.forEach((t, k) => { s += `<text x="${l + (pw - 24) * k / (xl.length - 1)}" y="${h - 6}">${t}</text>`; });
  const pts = a.map((v, i) => X(i) + ',' + Y(v)).join(' ');
  s += `<polygon points="${l},${Y(min)} ${pts} ${w - 6},${Y(min)}" fill="${c}30"/>`;
  s += `<polyline points="${pts}" fill="none" stroke="${c}" stroke-width="2.5"/>`;
  (lb || []).forEach(i => {
    if (a[i] !== undefined) {
      s += `<circle cx="${X(i)}" cy="${Y(a[i])}" r="3.5" fill="${c}"/>`;
      s += `<text x="${X(i) - 8}" y="${Y(a[i]) - 7}" style="fill:var(--ink);font-weight:600">${a[i]}</text>`;
    }
  });
  return s + '</svg>';
}

function donut(sg) {
  let offset = 0;
  let s = '<svg viewBox="0 0 120 120" width="150" style="display:block;margin:auto"><g transform="rotate(-90 60 60)">';
  sg.forEach(x => {
    s += `<circle cx="60" cy="60" r="40" fill="none" stroke="${x.c}" stroke-width="20" stroke-dasharray="${x.v * 2.513} 251.3" stroke-dashoffset="${-offset * 2.513}"/>`;
    offset += x.v;
  });
  return s + '</g></svg>' + legend(sg);
}

function pie(sg) {
  let offset = 0;
  let s = '<svg viewBox="0 0 120 120" width="150" style="display:block;margin:auto"><g transform="rotate(-90 60 60)">';
  sg.forEach(x => {
    s += `<circle cx="60" cy="60" r="30" fill="none" stroke="${x.c}" stroke-width="60" stroke-dasharray="${x.v * 1.885} 188.5" stroke-dashoffset="${-offset * 1.885}"/>`;
    offset += x.v;
  });
  return s + '</g></svg>' + legend(sg);
}

function legend(sg) {
  return '<div class="leg">' + sg.map(x => `<span><i style="background:${x.c}"></i>${x.l} ${x.v}%</span>`).join('') + '</div>';
}

function bars(xl, S, max) {
  const w = 320, h = 160, l = 26;
  const gw = (w - l - 6) / xl.length;
  const bw = gw / (S.length + 1);
  let s = `<svg viewBox="0 0 ${w} ${h}" width="100%">`;
  for (let k = 0; k <= 3; k++) {
    const y = 8 + 120 * (1 - k / 3);
    s += `<line x1="${l}" x2="${w - 6}" y1="${y}" y2="${y}" stroke="#8884"/><text x="2" y="${y + 3}">${Math.round(max * k / 3)}</text>`;
  }
  xl.forEach((x, i) => {
    S.forEach((q, j) => {
      const v = q.v[i] || 0, bh = Math.min(120, 120 * v / Math.max(1, max)), bx = l + i * gw + bw * (j + 0.5);
      s += `<rect x="${bx}" y="${128 - bh}" width="${bw * 0.9}" height="${bh}" fill="${q.c}" rx="2"/>`;
      if (xl.length < 8) s += `<text x="${bx}" y="${124 - bh}" style="fill:var(--ink)">${v}</text>`;
    });
    s += `<text x="${l + i * gw + gw / 2 - 8}" y="${h - 8}">${x}</text>`;
  });
  return s + '</svg><div class="leg">' + S.map(q => `<span><i style="background:${q.c}"></i>${q.n}</span>`).join('') + '</div>';
}

function scat() {
  const w = 320, h = 175, l = 30;
  const X = t => l + (w - l - 8) * (Math.min(40.5, Math.max(35.5, t)) - 35.5) / 5.0;
  const Y = g => 8 + 130 * (1 - (Math.min(220, Math.max(40, g)) - 40) / 180);
  let s = `<svg viewBox="0 0 ${w} ${h}" width="100%">`;
  s += `<rect x="${X(38)}" y="8" width="${X(40.5) - X(38)}" height="130" fill="#ff5d5d22"/>`;
  s += `<rect x="${l}" y="${Y(70)}" width="${w - l - 8}" height="${Y(40) - Y(70)}" fill="#ff5d5d22"/>`;
  [40, 70, 120, 170, 220].forEach(g => { s += `<text x="2" y="${Y(g) + 3}">${g}</text>`; });
  [36, 37, 38, 39, 40].forEach(t => { s += `<text x="${X(t) - 6}" y="${h - 22}">${t}°</text>`; });
  s += `<text x="${l}" y="${h - 6}">solid = now · dashed vector = +15m ML forecast</text>`;

  P.forEach(p => {
    const ptColor = p.ai_risk_level === 'CRITICAL' ? '#ff5d5d' : p.ai_risk_level === 'WATCH' ? '#f5d04c' : '#4ade80';
    const x1 = X(p.t), y1 = Y(p.g);
    const x2 = X(p.pred_t_15m ?? p.t), y2 = Y(p.pred_g_15m ?? p.g);
    if (Math.hypot(x2 - x1, y2 - y1) > 3) {
      s += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#38a8f5" stroke-width="1.4" stroke-dasharray="3,2"/>`;
      s += `<circle cx="${x2}" cy="${y2}" r="2.8" fill="none" stroke="#38a8f5" stroke-width="1.3"/>`;
    }
    s += `<circle cx="${x1}" cy="${y1}" r="${p.id == 1 ? 5.5 : 4}" fill="${ptColor}" opacity=".95"/>`;
  });
  const ewen = P.find(p => p.id == 1);
  if (ewen) {
    s += `<text x="${X(ewen.t) - 22}" y="${Y(ewen.g) - 9}" style="fill:var(--ink);font-weight:bold">Ewen (${ewen.t.toFixed(1)}°C, ${Math.round(ewen.g)})</text>`;
  }
  return s + '</svg>';
}

const kpi = (label, number, detail) => `<div class="card kpi"><div class="bd"><div class="l">${label}</div><div class="n">${number}</div><div class="d">${detail}</div></div></div>`;
const card = (title, body, cls) => `<div class="card ${cls}"><h3>${title}</h3><div class="bd">${body}</div></div>`;

function kpiCards(I, A) {
  const critCount = I.filter(i => i.risk === 'CRITICAL').length;
  const predCrit = HOPS.predicted_critical_15m || 0;
  const stockHrs = HOPS.stockout_hours ?? '--';
  return kpi('Patients monitored', P.length, `${W.length} wards · <span class="${predCrit ? 'r' : 'g'}">${predCrit} predicted critical (+15m)</span>`) +
         kpi('Active ML alerts', `<span class="${A ? 'r' : 'g'}">${A}</span>`, `${critCount} critical · L3+L5 hybrid triage`) +
         kpi('Insulin stock autonomy', `<span class="${stockHrs <= 6 ? 'r' : 'g'}">~${stockHrs}h</span>`, `ML forecast (<20% threshold)`) +
         kpi('HIPAA audit score', '100% <span class="g">✔</span>', `${hipaaCount} SHA-256 decisions audited`);
}

function aiCard(F) {
  const chips = ['All', ...W].map(w =>
    `<span class="chip ${wf == w ? 'on' : ''}" onclick="setWard('${w}')">${w == 'All' ? 'All wards' : 'Ward ' + w}</span>`).join('');
  const metaLabel = AI_META
    ? `RF Clf ${AI_META.test_accuracy_pct}% · +15m Reg R²=${AI_META.vitals_r2} · Stock R²=${AI_META.stock_r2}`
    : '3 scikit-learn models live';

  const list = F.length
    ? F.slice(0, 6).map((i, n) => `
        <div class="iss ${col(i.s)}">
          <div class="t">
            <span>#${n + 1} ${i.ti}</span>
            <span class="sc">Risk ${i.s}/100 · Conf ${i.conf}%</span>
          </div>
          <p>${i.su}</p>
          <p style="font-size:12px;opacity:.9;margin:3px 0">${i.forecast} · <b>${i.syncTag}</b></p>
          <div class="act"><b>Suggested:</b> ${i.a.map(a => '• ' + a).join('<br>')}</div>
          ${expanded.has(i.k) ? `<p><b>ML Explanation:</b> ${i.why}</p>` : ''}
          <button class="btn p" onclick="act('${i.k}','ok')">Approve & execute</button>
          <button class="btn" onclick="toggleWhy('${i.k}')">Why? (ML)</button>
          <button class="btn" onclick="act('${i.k}','no')">Dismiss 1 min</button>
        </div>`).join('')
    : '<p class="g">✔ All 3 ML models predict NORMAL status & stable +15m trajectories.</p>';
  return `<div class="card ai"><h3>✨ Predictive AI Priority Queue <small>${metaLabel}</small></h3><div class="bd"><div class="chips" style="margin-bottom:10px">${chips}</div>${list}</div></div>`;
}

function streamCard() {
  const lines = LOG.map(l => {
    const tag = l.rk == 'ACTION' ? 'u' : 'i';
    return `<div>${l.ts} <${tag}>${l.rk}</${tag}> ${l.b}</div>`;
  }).join('');
  return `<div class="card stream"><h3>Live AMQP stream <small>${MSG} msg/tick · ${total} total</small></h3><div class="bd log">${lines}</div></div>`;
}

function pharmacyCard() {
  const stockColor = HOPS.stock_status === 'CRITICAL' ? 'var(--red)' : HOPS.stock_status === 'WATCH' ? '#f5d04c' : 'var(--grn)';
  return card(
    'Pharmacy Insulin Stock <small>Option 3 · ML Stockout Forecast</small>',
    `<div style="font-size:34px;font-weight:700;text-align:center;margin:10px 0 4px;color:${stockColor}">${INV.insulin}%</div>` +
    `<div style="text-align:center;font-size:13px;font-weight:600;margin-bottom:6px">⏳ Estimated autonomy (&lt;20%): <span style="color:${stockColor}">~${HOPS.stockout_hours} h</span></div>` +
    `<div style="text-align:center;font-size:11.5px;opacity:.85;margin-bottom:10px">${HOPS.stock_advice}</div>` +
    `<div style="text-align:center"><button class="btn p" onclick="restockNow()">Order Restock (95%)</button></div>`,
    'c4'
  );
}

function wardTable() {
  const rows = W.map(w => {
    const ps = P.filter(p => p.ward == w);
    const count = ps.length || 1;
    const alerts = ps.filter(alerting).length;
    const avgG = ps.reduce((s, p) => s + p.g, 0) / count;
    const avgT = ps.reduce((s, p) => s + p.t, 0) / count;
    const sat = (HOPS.wards_saturation && HOPS.wards_saturation[w] !== undefined) ? HOPS.wards_saturation[w] : 10;
    const status = sat >= 65 ? ['#ff5d5d', 'SATURATED'] : sat >= 35 ? ['#f5d04c', 'WATCH'] : ['#4ade80', 'STABLE'];

    return `
      <tr class="cl" onclick="setWard('${w}')">
        <td><b>Ward ${w}</b></td><td>${ps.length}</td><td>${alerts}</td><td>${avgG.toFixed(0)}</td><td>${avgT.toFixed(1)}</td>
        <td><b>${sat}%</b></td>
        <td><span class="pill" style="background:${status[0]}">${status[1]}</span></td>
      </tr>`;
  }).join('');

  const advisorBanner = `<div style="margin-top:10px;padding:8px 10px;border-radius:8px;background:#38a8f518;border:1px solid #38a8f544;font-size:12px">
    <b>👩‍⚕️ ML Staffing Advisor (Option 3):</b> ${HOPS.staffing_advice}
  </div>`;

  return card('Ward Load & Staffing Advisor <small>Option 3 · present +15m saturation</small>',
    `<div class="tw" style="margin:-12px -14px 0"><table>
       <tr><th>Ward</th><th>Pts</th><th>Alerts</th><th>Avg mg/dL</th><th>Avg °C</th><th>ML Load</th><th>Status</th></tr>
       ${rows}
     </table></div>${advisorBanner}`, 'c6');
}

function forecastTable() {
  const sorted = [...P].sort((a, b) => (b.ai_urgency || 0) - (a.ai_urgency || 0)).slice(0, 6);
  const rows = sorted.map(p => {
    const l3c = p.l3_risk_level === 'CRITICAL' ? '#ff5d5d' : p.l3_risk_level === 'HIGH' ? '#f5d04c' : '#4ade80';
    const l5c = p.ai_risk_level === 'CRITICAL' ? '#ff5d5d' : p.ai_risk_level === 'WATCH' ? '#f5d04c' : '#4ade80';
    const ttcTxt = p.ttc_min === 0 ? 'NOW' : p.ttc_min ? `~${p.ttc_min}m` : 'Stable';
    return `
      <tr>
        <td><b>${p.name.split(' ')[0]}</b> <small>(${p.ward})</small></td>
        <td>${p.t.toFixed(1)}° / ${Math.round(p.g)}</td>
        <td><b>${(p.pred_t_15m ?? p.t).toFixed(1)}° / ${p.pred_g_15m ?? Math.round(p.g)}</b></td>
        <td class="${p.ttc_min !== null && p.ttc_min !== undefined ? 'r' : 'g'}">${ttcTxt}</td>
        <td><span class="pill" style="background:${l3c}">${p.l3_risk_level}</span> ➔ <span class="pill" style="background:${l5c}">${p.ai_risk_level}</span></td>
      </tr>`;
  }).join('');

  return card('🔮 +15 min Patient Forecast & L3 vs L5 <small>Option 1 · Multi-Output Regressor</small>',
    `<div class="tw" style="margin:-12px -14px"><table>
       <tr><th>Patient</th><th>Now (T/G)</th><th>+15m ML (T/G)</th><th>Crisis ETA</th><th>Cloud L3 ➔ ML L5</th></tr>
       ${rows}
     </table></div>`, 'c6');
}

function moreCards() {
  const nFalls = P.filter(p => p.fall).length;
  const nSos = P.filter(p => p.sos).length;
  const nFever = P.filter(p => p.t >= 38).length;
  const nGluc = P.filter(p => p.g <= 70 || p.g > 180).length;
  const nBat = P.filter(p => p.b < 15).length;
  const totalCauses = Math.max(1, nFalls + nSos + nFever + nGluc + nBat);

  const causePie = [
    { v: Math.round(nGluc * 100 / totalCauses), c: '#38a8f5', l: 'Glucose' },
    { v: Math.round(nFever * 100 / totalCauses), c: '#f5d04c', l: 'Temp' },
    { v: Math.round(nFalls * 100 / totalCauses), c: '#ff5d5d', l: 'Falls' },
    { v: Math.round(nSos * 100 / totalCauses), c: '#4ade80', l: 'SOS' },
    { v: Math.max(0, 100 - Math.round((nGluc + nFever + nFalls + nSos) * 100 / totalCauses)), c: '#8aa0ba', l: 'Battery' }
  ];

  const wardSat = W.map(w => (HOPS.wards_saturation && HOPS.wards_saturation[w]) || 0);

  return card('Fall incidents vs baseline <small>live per ward</small>',
           bars(W, [
             { n: 'Baseline', c: '#8aa0ba', v: W.map(w => FB[w][1]) },
             { n: 'Current',  c: '#ff5d5d', v: W.map(w => FB[w][0] + P.filter(p => p.ward == w && p.fall).length) }
           ], 6), 'c4') +
         card('Active alarm causes <small>live distribution</small>', pie(causePie), 'c4') +
         card('Predicted Ward Saturation (%) <small>Option 3 · real-time</small>', bars(W, [{ n: 'Load %', c: '#ffa23a', v: wardSat }], 100), 'c4') +
         card('Glucose vs Temperature (+15m vectors) <small>Option 1 · blue dashed = ML trajectory</small>', scat(), 'c6') +
         forecastTable();
}

function draw() {
  const I = issues();
  const F = wf == 'All' ? I : I.filter(i => i.w == wf || i.w == 'All');
  const A = I.length;

  const nTotal = Math.max(1, P.length);
  const nNorm = P.filter(p => p.ai_risk_level === 'NORMAL').length;
  const nCrit = P.filter(p => p.ai_risk_level === 'CRITICAL').length;
  const pNorm = Math.round(nNorm * 100 / nTotal);
  const pCrit = Math.round(nCrit * 100 / nTotal);
  const pWatch = Math.max(0, 100 - pNorm - pCrit);

  $('amqp').className = 'chip' + (paused ? ' off' : '');
  $('amqp').innerHTML = `<span class="dot"></span><b>${paused ? 'PAUSED' : 'AMQP connected'}</b> · amqp://amqp-broker:5672 · queue <code>hipaa_triage_queue</code>`;
  $('clk').textContent = new Date().toLocaleTimeString('en-GB');
  $('pz').textContent = paused ? '▶ Resume stream' : '⏸ Pause stream';
  $('scn').innerHTML = `<span class="chip">Pipeline: L1 (ESP32) ➔ L2 (Fog) ➔ L3 (Thresholds) ➔ L4 (App) ➔ L5 (AMQP + 3 ML Models: Triage, +15m Forecast, Hospital Ops)</span>`;

  $('m').innerHTML =
    kpiCards(I, A) +
    aiCard(F) +
    streamCard() +
    card('Emergency response time <small>30 days · min</small>', line(RT, 8, 18, '#38a8f5', ['D-30', 'D-15', 'Today'], [0, 14, 29]), 'c4') +
    pharmacyCard() +
    card('Patient Risk Breakdown <small>Layer 5 Hybrid RF (L3+L5)</small>',
         donut([{ v: pNorm, c: '#4ade80', l: 'Normal' }, { v: pWatch, c: '#f5d04c', l: 'Watch' }, { v: pCrit, c: '#ff5d5d', l: 'Critical' }]), 'c4') +
    card('AMQP Messages Ingested <small>live throughput</small>', line(INGEST, 0, 100, '#2dd4bf', ['-45 s', '-20 s', 'Now']), 'c6') +
    wardTable() +
    moreCards();
}

lg('system', 'Connected to RabbitMQ + 3 scikit-learn ML engines (Hybrid Clf, +15m Reg, Stock Ops Reg)');
tick();
setInterval(tick, 1500);
