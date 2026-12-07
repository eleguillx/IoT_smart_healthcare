const $ = id => document.getElementById(id);

const mk = (id, name, short, bed) => ({
  id, name, short, bed,
  ward: '4C',
  fall: false, sos: false,
  t: 37.0, g: 105,
  hist: { t: Array(25).fill(37.0), g: Array(25).fill(105) },
  pump: { units: 40, mode: 'Inactive', override: false, rate: 'Low', display: 'Inactive (Low)' }
});

let P = [];
let LOG = [];

function init() {
  P = [
    mk(1, 'Ewen Le Guilloux', 'EWEN', 402),
    mk(2, 'Le Guilloux Anne', 'LE GUILLOUX', 402),
    mk(3, 'Demiane Roy', 'DEMIANE', 403),
    mk(4, 'Carnée Martin', 'CARNÉE', 404)
  ];
}

const pa = id => P.find(p => p.id == id) || P[0];

function toast(m) {
  const t = $('toast');
  if (!t) return;
  t.textContent = m;
  t.classList.add('show');
  clearTimeout(toast.h);
  toast.h = setTimeout(() => t.classList.remove('show'), 2800);
}

function st(p) {
  return {
    t: p.t >= 39 ? ['bad', 'HIGH FEVER'] : p.t >= 38 ? ['warn', 'FEVER'] : p.t < 36 ? ['warn', 'HYPOTHERMIA'] : ['ok', 'NORMAL'],
    g: p.g <= 70 ? ['bad', 'HYPO – CRITICAL'] : p.g > 180 ? ['warn', 'HYPER'] : ['ok', 'NORMAL'],
    m: p.fall ? ['bad', 'FALL DETECTED'] : ['ok', 'No fall']
  };
}

const alerting = p => {
  const s = st(p);
  return p.sos || s.t[0] != 'ok' || s.g[0] != 'ok' || s.m[0] != 'ok';
};

function chart(a, min, max, col) {
  const w = 300, h = 150, l = 30, b = 20, pw = w - l - 4, ph = h - b - 6;
  const arr = (a && a.length > 1) ? a : Array(25).fill((min + max) / 2);
  const X = i => l + pw * i / (arr.length - 1);
  const Y = v => 6 + ph * (1 - (Math.min(max, Math.max(min, v)) - min) / (max - min));
  let s = `<svg viewBox="0 0 ${w} ${h}" width="100%">`;
  for (let k = 0; k <= 4; k++) {
    const v = min + (max - min) * k / 4, y = Y(v);
    s += `<line x1="${l}" x2="${w - 4}" y1="${y}" y2="${y}" stroke="#8884" />`;
    s += `<text x="2" y="${y + 3}">${Math.round(v * 10) / 10}</text>`;
  }
  [0, 6, 12, 18, 24].forEach(x => { s += `<text x="${X(Math.min(x, arr.length - 1)) - 6}" y="${h - 5}">${x}h</text>`; });
  const pts = arr.map((v, i) => X(i) + ',' + Y(v)).join(' ');
  s += `<polygon points="${l},${Y(min)} ${pts} ${w - 4},${Y(min)}" fill="${col}22"/>`;
  s += `<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="2"/>`;
  s += `<circle cx="${X(arr.length - 1)}" cy="${Y(arr[arr.length - 1])}" r="4" fill="${col}"/></svg>`;
  return s;
}

let user = null, fails = 0, lockUntil = 0;

function loginView() {
  let saved = '';
  try { saved = localStorage.getItem('shi_email_' + SITE.key) || ''; } catch (e) {}
  return `
  <div class="lg">
    <form class="lgc" onsubmit="doLogin(event)" novalidate>
      <div class="logo">＋</div>
      <h1>${SITE.title}</h1>
      <p class="sub">Sign in to your account</p>
      <label for="em">Email</label>
      <input id="em" type="email" autocomplete="username" value="${saved}" placeholder="name@example.com">
      <label for="pw">Password</label>
      <div class="pwr">
        <input id="pw" type="password" autocomplete="current-password" placeholder="Your password">
        <button type="button" class="eye" onclick="togglePw()">Show</button>
      </div>
      <div class="row2">
        <label class="ck"><input type="checkbox" id="rem" ${saved ? 'checked' : ''}> Remember me</label>
        <a onclick="toast('Password reset link sent (demo)')">Forgot password?</a>
      </div>
      <div id="err" class="err" role="alert"></div>
      <button class="btn" id="sb" style="width:100%;margin-top:6px">Sign in</button>
      <div class="demo"><b>Demo account</b><br>${SITE.users[0].email} / ${SITE.users[0].pw} · <a onclick="fillDemo()">Fill in</a></div>
    </form>
  </div>`;
}

function fillDemo() { $('em').value = SITE.users[0].email; $('pw').value = SITE.users[0].pw; $('err').textContent = ''; }
function togglePw() { const i = $('pw'), show = i.type == 'password'; i.type = show ? 'text' : 'password'; document.querySelector('.eye').textContent = show ? 'Hide' : 'Show'; }

function doLogin(e) {
  e.preventDefault();
  const em = $('em').value.trim().toLowerCase(), pw = $('pw').value, err = $('err'), now = Date.now();
  if (now < lockUntil) { err.textContent = `Locked. Try again in ${Math.ceil((lockUntil - now) / 1000)} s.`; return; }
  const u = SITE.users.find(x => x.email == em && x.pw == pw);
  if (!u) { fails++; if (fails >= 3) { lockUntil = now + 15000; fails = 0; err.textContent = 'Locked for 15 s.'; } else err.textContent = 'Invalid credentials.'; return; }
  fails = 0;
  try { const k = 'shi_email_' + SITE.key; $('rem').checked ? localStorage.setItem(k, em) : localStorage.removeItem(k); } catch (x) {}
  const b = $('sb'); b.disabled = true; b.textContent = 'Signing in…';
  setTimeout(() => { user = u; toast(`Welcome, ${u.name}`); render(); }, 400);
}
function logout() { user = null; render(); }
