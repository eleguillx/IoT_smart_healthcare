const SITE = {
  key: 'patient', title: 'Patient portal',
  users: [{ email: 'ewen@patient.com', pw: 'patient123', name: 'Ewen', patientId: 1 }]
};

let more = false;

// Bannière pilotée uniquement par les flags calculés en Layer 3 (Cloud)
const l3ClinicalFlags = p => (p.critical_flags || []).filter(f => f !== 'LOW_BATTERY');

function applyPatientState(data) {
  if (data.patients && data.patients.length > 0) {
    const ward4c = data.patients.filter(p => p.ward === '4C');
    if (ward4c.length > 0) P = ward4c;
  }
  if (user) render();
}

async function syncPatientFromCloud() {
  try {
    const res = await fetch('/api/dashboard-data', { cache: 'no-store' });
    if (!res.ok) return;
    const data = await res.json();
    applyPatientState(data);
  } catch (err) {
    console.warn('Sync patient en attente...', err);
  }
}

async function triggerPatientSOS() {
  const pid = user ? user.patientId : 1;
  try {
    const res = await fetch('/api/decision', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        patient_id_num: pid,
        source_app: 'Patient Mobile App',
        action: 'TOGGLE_SOS',
        doctor: user ? `Patient ${user.name}` : 'Patient Ewen'
      })
    });
    if (res.ok) {
      const data = await res.json();
      applyPatientState(data);
      const p = pa(pid);
      toast(p.sos ? '🚨 SOS propagé : L4 -> L3 -> MQTT TLS -> L2 -> L1 !' : 'SOS annulé');
    }
  } catch (err) {
    console.error('Erreur SOS Patient:', err);
  }
}

function patView() {
  const p = pa(user ? user.patientId : 1);
  const flags = l3ClinicalFlags(p);
  const a = flags.length > 0;
  const charts = more
    ? `<div class="card" style="margin-top:10px;color:var(--ink)"><div class="charts" style="grid-template-columns:1fr"><div><h5>Temperature 24 h</h5>${chart(p.hist.t, 35.5, 40, '#e0a020')}</div><div><h5>Glucose 24 h</h5>${chart(p.hist.g, 40, 200, '#1f3a5f')}</div></div></div>`
    : '';

  return `
  <div class="phonewrap">
    <div class="phone">
      <h1>Hello, ${user.name} <span>🔔</span></h1>
      <div class="banner ${a ? '' : 'ok'}">${a ? `⚠ ALERT (Layer 3): ${flags.join(' · ')}` : '✔ All normal'}</div>
      <h2>Main Vitals <a onclick="more=!more;render()">${more ? 'Collapse' : 'View All'}</a></h2>
      <div class="pv">
        <div class="v ${st(p).t[0]}"><div class="ic">🌡️</div>Temp:<b>${p.t.toFixed(1)}°C</b>(${st(p).t[1]})</div>
        <div class="v ${st(p).g[0]}"><div class="ic">🧪</div>Glucose:<b>${Math.round(p.g)} <span style="font-size:12px">mg/dL</span></b>(${st(p).g[1].split(' ')[0]})</div>
        <div class="v ${st(p).m[0]}"><div class="ic">🏃</div>Motion:<b>${p.fall ? 'FALL' : 'OK'}</b>(${p.fall ? 'Fall' : 'Steady'})</div>
      </div>
      ${charts}
      <h2>Actuators</h2>
      <div class="act">
        <div class="${p.pump.override || p.pump.mode === 'Dosing' ? 'on' : ''}">
          <div class="ic">💉</div>Pump Status:
          <b style="font-size:16px">${p.pump.display || p.pump.mode}</b>
          <small style="display:block;margin-top:4px;color:#475569">Override: <b>${p.pump.override ? 'ON' : 'OFF'}</b> · Dose: ${p.pump.units}U</small>
        </div>
        <div class="${p.sos ? 'on' : ''}">
          <div class="ic">🔔</div>SOS Alarms:
          <b>${p.sos ? 'ACTIVE' : 'Inactive'}</b>
        </div>
      </div>
      <button class="btn red" style="margin-top:16px" onclick="triggerPatientSOS()">
        ${p.sos ? 'CANCEL SOS / BUZZER' : 'TRIGGER SOS / BUZZER'}
      </button>
    </div>
  </div>`;
}

function render() {
  $('tb').style.display = user ? 'flex' : 'none';
  if (!user) { $('app').innerHTML = loginView(); return; }
  $('app').innerHTML = patView();
  $('who').textContent = user.name;
}

init();
render();
setInterval(syncPatientFromCloud, 1500);
syncPatientFromCloud();
