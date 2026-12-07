const SITE = {
  key: 'doctor', title: 'Doctor portal',
  users: [{ email: 'dr.martin@hospital.com', pw: 'doctor123', name: 'Dr. Martin' }]
};

let sel = 1;

// Alertes pilotées uniquement par les flags calculés en Layer 3 (Cloud)
const l3ClinicalFlags = p => (p.critical_flags || []).filter(f => f !== 'LOW_BATTERY');
const hasL3Alert = p => l3ClinicalFlags(p).length > 0;

function applyServerState(data) {
  if (data.patients && data.patients.length > 0) {
    const ward4c = data.patients.filter(p => p.ward === '4C');
    if (ward4c.length > 0) P = ward4c;
  }
  if (data.log) LOG = data.log;
  if (user && !(document.activeElement && document.activeElement.tagName === 'INPUT')) {
    render();
  }
}

async function syncFromCloud() {
  try {
    const res = await fetch('/api/dashboard-data', { cache: 'no-store' });
    if (!res.ok) return;
    const data = await res.json();
    applyServerState(data);
  } catch (err) {
    console.warn('Sync Layer 4 en attente...', err);
  }
}

async function sendDecisionAMQP(patientId, actionText, extra = {}) {
  try {
    const res = await fetch('/api/decision', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        patient_id_num: patientId,
        source_app: "Doctor's Central Dashboard",
        action: actionText,
        doctor: user ? user.name : 'Dr. Martin',
        ...extra
      })
    });
    if (res.ok) {
      const data = await res.json();
      applyServerState(data);
    }
  } catch (err) {
    console.error('Erreur commande Layer 4:', err);
  }
}

function vitals(p) {
  const s = st(p);
  return `
    <div class="v ${s.t[0]}"><small>Temperature (MAX30205)</small><b>${p.t.toFixed(1)}<span>°C</span></b><em>${s.t[1]}</em></div>
    <div class="v ${s.g[0]}"><small>Glucose (LMP91000)</small><b>${Math.round(p.g)}<span> mg/dL</span></b><em>${s.g[1]}</em></div>
    <div class="v ${s.m[0]}"><small>Motion (MPU6050)</small><b>${p.fall ? 'FALL' : 'OK'}</b><em>${s.m[1]}</em></div>`;
}

function docView() {
  const p = pa(sel);
  const flags = l3ClinicalFlags(p);
  const patientList = P.map(q => `
    <div class="pt ${q.id == sel ? 'sel' : ''}" onclick="sel=${q.id};render()">
      <span>${q.short}<small>(Bed ${q.bed})</small></span>
      ${hasL3Alert(q) ? '<i>⚠</i>' : ''}
    </div>`).join('');

  const alertBar = hasL3Alert(p)
    ? `<div class="alertbar">⚠ LAYER 3 ALERT (${p.ml_risk_level}) – ${p.name} : ${flags.join(' · ')}</div>`
    : '';

  return `
  <div class="doc">
    <div class="side"><h4>PATIENTS · WARD 4C</h4>${patientList}</div>
    <div class="main">
      ${alertBar}
      <div class="hd"><h2>${p.name.toUpperCase()} (Bed ${p.bed})</h2><span class="tag">Medical staff</span></div>
      <div style="display:grid;gap:14px">
        <div class="card"><h3>Main Vitals <small>Real-time (L1 Wi-Fi -> L2 MQTT TLS -> L3 Cloud HTTP)</small></h3><div class="vit">${vitals(p)}</div></div>
        <div class="card"><h3>24-Hour Trends</h3><div class="charts"><div><h5>Temperature (°C)</h5>${chart(p.hist.t, 35.5, 40, '#e0a020')}</div><div><h5>Glucose (mg/dL)</h5>${chart(p.hist.g, 40, 200, '#1f3a5f')}</div></div></div>
      </div>
      <div style="display:grid;gap:14px;align-content:start">
        <div class="card">
          <h3>Insulin pump</h3>
          <div class="bd">
            <label>Dose (units)</label>
            <input type="number" id="units" min="0" max="100" value="${p.pump.units}" onchange="updateUnits(${p.id}, this.value)">
            <p style="font-size:13px;color:var(--mut)">Status: <b>${p.pump.display || p.pump.mode}</b></p>
            <button class="btn" onclick="dose(${p.id})">Administer dose</button>
          </div>
        </div>
        <div class="card">
          <h3>Control Panel</h3>
          <div class="bd">
            <div class="row">
              <div><b>Manual override – pump</b><br><small>Allows dosing & updates patient pump status</small></div>
              <button class="sw ${p.pump.override ? 'on' : ''}" onclick="toggleOverride(${p.id})"></button>
            </div>
            <div class="seg" style="margin-bottom:14px">
              <button class="${p.pump.rate == 'Low' ? 'on' : ''}" onclick="setRate(${p.id},'Low')">Low</button>
              <button class="${p.pump.rate == 'High' ? 'on' : ''}" onclick="setRate(${p.id},'High')">High</button>
            </div>
            <div class="row">
              <div><b>SOS</b><br><b style="color:${p.sos ? 'var(--red)' : 'var(--mut)'}">${p.sos ? 'Triggered' : 'Inactive'}</b></div>
              <button class="sw ${p.sos ? 'on' : ''}" onclick="toggleSOS(${p.id})"></button>
            </div>
          </div>
        </div>
        <div class="card"><h3>Event log</h3><div class="bd log">${LOG.map(l => `<div>${l}</div>`).join('')}</div></div>
      </div>
    </div>
  </div>`;
}

function render() {
  $('tb').style.display = user ? 'flex' : 'none';
  if (!user) { $('app').innerHTML = loginView(); return; }
  $('app').innerHTML = docView();
  $('who').textContent = user.name;
}

function updateUnits(id, val) {
  sendDecisionAMQP(id, `SET_UNITS_${+val}`);
}

function toggleOverride(id) {
  toast('Override envoyé : L4 -> L3 -> MQTT TLS -> L2 -> L1');
  sendDecisionAMQP(id, 'TOGGLE_OVERRIDE');
}

function setRate(id, r) {
  toast(`Débit pompe (${r}) envoyé via L3 -> MQTT TLS -> L2 -> L1`);
  sendDecisionAMQP(id, `SET_RATE_${r.toUpperCase()}`);
}

function dose(id) {
  const p = pa(id);
  const uInput = $('units');
  const units = uInput ? +uInput.value : p.pump.units;

  // Sécurité pilotée uniquement par le flag HYPOGLYCEMIA de la Layer 3
  if ((p.critical_flags || []).includes('HYPOGLYCEMIA') && !p.pump.override) {
    toast('⛔ Dose bloquée (Layer 3 HYPOGLYCEMIA). Activez Manual override.');
    sendDecisionAMQP(id, `DOSE_REFUSED_HYPO_SAFETY_${p.g}mg_dL`);
    return;
  }
  toast(`💉 Commande ${units}U (${p.pump.rate}) : L4 -> L3 -> MQTT TLS -> L2 -> L1`);
  sendDecisionAMQP(id, 'ADMINISTER_DOSE', { units });
  setTimeout(() => { sendDecisionAMQP(id, 'PUMP_INACTIVE'); }, 6000);
}

function toggleSOS(id) {
  sendDecisionAMQP(id, 'TOGGLE_SOS');
}

function simFall() {
  toast('⚠ Commande chute envoyée : L4 -> L3 -> MQTT TLS -> L2 -> L1');
  sendDecisionAMQP(sel, 'SIMULATE_FALL');
}

function simFever() {
  toast('🌡️ Commande fièvre envoyée : L4 -> L3 -> MQTT TLS -> L2 -> L1');
  sendDecisionAMQP(sel, 'SIMULATE_FEVER');
}

function resetAll() {
  toast('↺ Reset global envoyé : L4 -> L3 -> MQTT TLS -> L2 -> L1');
  sendDecisionAMQP(sel, 'RESET_ALL');
}

init();
render();
setInterval(syncFromCloud, 1500);
syncFromCloud();
