/* PubEvent — Mobile-First Tournament Management Frontend (Bahasa Indonesia) */

const FORMAT_LABELS = {
  league: 'Liga (Round-Robin)',
  group_knockout: 'Fase Grup + Gugur',
  knockout: 'Sistem Gugur (Bracket)',
};

const EVENT_LABELS = {
  goal: { icon: '⚽', label: 'Gol' },
  own_goal: { icon: '🥅', label: 'Gol Bunuh Diri' },
  assist: { icon: '🎯', label: 'Assist' },
  yellow_card: { icon: '🟨', label: 'Kartu Kuning' },
  red_card: { icon: '🟥', label: 'Kartu Merah' },
  mvp: { icon: '⭐', label: 'MVP' },
};

const STATUS_LABELS = {
  scheduled: 'Terjadwal',
  live: 'LIVE',
  finished: 'Selesai',
  bye: 'BYE',
};

const state = {
  view: 'home', // 'home' | 'tournaments' | 'events' | 'tournament'
  tournaments: [],
  events: [],
  sports: {},
  bundle: null, // current tournament bundle
  activeTab: 'matches', // 'matches' | 'standings' | 'bracket' | 'stats' | 'teams'
  matchFilter: 'all', // 'all' | 'live' | 'scheduled' | 'finished'
  groupFilter: 'all',
  statTab: 'goals', // 'goals' | 'assists' | 'cards' | 'mvp'
  publicMode: false,
  publicCodeLock: null,
  networkInfo: null,
};

let hasHomeHistoryEntry = false;
let hasUserInteracted = false;
let exitSentinelArmed = false;

function getAppBaseUrl() {
  return window.location.pathname + window.location.search;
}

function armBrowserExitGuard() {
  if (window.PubEventNative || exitSentinelArmed || state.publicCodeLock) return;
  if (!hasUserInteracted || !window.history || !window.history.pushState) return;
  const cur = window.history.state;
  if (cur && cur.view && cur.view !== 'home') return;
  exitSentinelArmed = true;
  const baseUrl = getAppBaseUrl();
  window.history.replaceState({ view: 'exit-sentinel' }, '', baseUrl);
  window.history.pushState({ view: 'home' }, '', baseUrl);
  hasHomeHistoryEntry = true;
}

function rearmExitGuardIfAtSentinel() {
  if (!window.PubEventNative && !state.publicCodeLock && window.history?.state?.view === 'exit-sentinel') {
    window.history.pushState({ view: 'home' }, '', getAppBaseUrl());
  }
}

function openExitConfirmModal() {
  if (document.getElementById('exitConfirmCard')) return;
  closeDrawer();
  showModal(
    `
    <div class="modal-card modal-card-compact" id="exitConfirmCard">
      <div style="font-size:1.35rem; line-height:1; margin-bottom:6px;">🚪</div>
      <h3 style="margin:0 0 6px; font-size:0.96rem; font-weight:800;">Keluar dari PubEvent?</h3>
      <p style="margin:0 0 14px; color:var(--text-muted); font-size:0.82rem; line-height:1.45;">
        Yakin ingin keluar dari aplikasi?
      </p>
      <div style="display:flex; gap:8px;">
        <button class="btn btn-sm" id="btnCancelExitApp" type="button" style="flex:1; padding:8px 10px;">Batal</button>
        <button class="btn btn-sm btn-danger" id="btnConfirmExitApp" type="button" style="flex:1; padding:8px 10px; color:#000000;">Keluar</button>
      </div>
    </div>
  `,
    { onClose: rearmExitGuardIfAtSentinel, backdropClass: 'modal-backdrop-center' }
  );

  document.getElementById('btnCancelExitApp')?.addEventListener('click', closeModal);
  document.getElementById('btnConfirmExitApp')?.addEventListener('click', () => {
    modalOnCloseHandler = null;
    document.getElementById('modalRoot').innerHTML = '';
    if (window.PubEventNative && typeof window.PubEventNative.exitApp === 'function') {
      window.PubEventNative.exitApp();
      return;
    }
    if (window.history?.state?.view === 'exit-sentinel') {
      window.history.back();
    } else {
      window.close();
    }
  });
}

function updateViewHistory(view, extra = {}, opts = {}) {
  if (opts.skipHistory || state.publicCodeLock || !window.history || !window.history.pushState) return;
  const baseUrl = getAppBaseUrl();
  if (view === 'home') {
    hasHomeHistoryEntry = true;
    if (!window.history.state || window.history.state.view !== 'home' || window.location.hash) {
      window.history.replaceState({ view: 'home' }, '', baseUrl);
    }
    armBrowserExitGuard();
    return;
  }
  const hash = view === 'tournament' && extra.id ? `#tournament-${Number(extra.id)}` : `#${view}`;
  const nextState = { view, ...extra };
  const nextUrl = `${baseUrl}${hash}`;
  const cur = window.history.state;
  if (cur && cur.view && cur.view !== 'home' && cur.view !== 'exit-sentinel') {
    window.history.replaceState(nextState, '', nextUrl);
  } else {
    if (!hasHomeHistoryEntry) {
      window.history.replaceState({ view: 'home' }, '', baseUrl);
      hasHomeHistoryEntry = true;
    }
    window.history.pushState(nextState, '', nextUrl);
  }
}

async function navigateToHome() {
  closeDrawer();
  closeModal();
  if (hasHomeHistoryEntry && window.history?.state?.view && window.history.state.view !== 'home') {
    window.history.back();
    return;
  }
  await loadHome();
}

window.handleNativeBackPress = function () {
  const d = document.getElementById('appDrawer');
  if (d && d.classList.contains('open')) {
    closeDrawer();
    return '1';
  }
  if (document.getElementById('exitConfirmCard')) {
    modalOnCloseHandler = null;
    document.getElementById('modalRoot').innerHTML = '';
    return '0';
  }
  if (document.querySelector('#modalRoot .modal-backdrop')) {
    closeModal();
    return '1';
  }
  if (!state.publicCodeLock && state.view && state.view !== 'home') {
    navigateToHome();
    return '1';
  }
  if (!state.publicCodeLock) {
    openExitConfirmModal();
    return '1';
  }
  return '0';
};

function getShareOrigin() {
  if (state.networkInfo && state.networkInfo.public_url) {
    return state.networkInfo.public_url;
  }
  const host = window.location.hostname;
  if ((host === 'localhost' || host === '127.0.0.1') && state.networkInfo && state.networkInfo.lan_url) {
    return state.networkInfo.lan_url;
  }
  return window.location.origin;
}

function getVoterToken() {
  let tok = localStorage.getItem('copakita_voter_token');
  if (!tok) {
    tok = 'v_' + Math.random().toString(36).slice(2, 12) + Date.now().toString(36);
    localStorage.setItem('copakita_voter_token', tok);
  }
  return tok;
}

function getPresenceClientId() {
  let cid = '';
  try {
    cid = sessionStorage.getItem('pubevent_presence_id') || '';
    if (!cid) {
      cid = 'u_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
      sessionStorage.setItem('pubevent_presence_id', cid);
    }
  } catch {
    cid = getVoterToken();
  }
  return cid;
}

function detectClientPlatform() {
  const ua = navigator.userAgent || '';
  if (ua.includes('PubEventiOS') || (/iPhone|iPad|iPod/i.test(ua) && !window.MSStream)) {
    return 'iOS';
  }
  if (window.PubEventNative || /Android/i.test(ua)) {
    return 'Android';
  }
  return 'Web';
}

function loadExternalScript(src) {
  return new Promise((resolve, reject) => {
    const existing = document.querySelector(`script[src="${src}"]`);
    if (existing) {
      resolve();
      return;
    }
    const s = document.createElement('script');
    s.src = src;
    s.async = true;
    s.onload = () => resolve();
    s.onerror = () => reject(new Error(`Gagal memuat ${src}`));
    document.head.appendChild(s);
  });
}

let _msgInitialLoaded = false;
const _seenMsgKeys = new Set();
let _msgAudioCtx = null;
let _ringTimer = null;
let _pendingRingOnUnlock = false;
let _matchAlarmTimer = null;
let _pendingMatchAlarmOnUnlock = false;
const _observedRunningTimers = new Set();
const _firedMatchAlarmKeys = new Set();

function hasFiredMatchAlarm(key) {
  if (_firedMatchAlarmKeys.has(key)) return true;
  try {
    const raw = sessionStorage.getItem('pubevent_fired_alarms');
    const arr = raw ? JSON.parse(raw) : [];
    if (Array.isArray(arr) && arr.includes(key)) {
      _firedMatchAlarmKeys.add(key);
      return true;
    }
  } catch (_) {}
  return false;
}

function markFiredMatchAlarm(key) {
  _firedMatchAlarmKeys.add(key);
  try {
    const raw = sessionStorage.getItem('pubevent_fired_alarms');
    const arr = raw ? JSON.parse(raw) : [];
    const next = Array.isArray(arr) ? arr.slice(-40) : [];
    if (!next.includes(key)) next.push(key);
    sessionStorage.setItem('pubevent_fired_alarms', JSON.stringify(next));
  } catch (_) {}
}

function getMessageAudioCtx() {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return null;
  if (!_msgAudioCtx) {
    _msgAudioCtx = new Ctx();
  }
  return _msgAudioCtx;
}

function stopMessageRingtone() {
  if (_ringTimer) {
    clearInterval(_ringTimer);
    _ringTimer = null;
  }
  _pendingRingOnUnlock = false;
}

function stopMatchEndAlarm() {
  if (_matchAlarmTimer) {
    clearInterval(_matchAlarmTimer);
    _matchAlarmTimer = null;
  }
  _pendingMatchAlarmOnUnlock = false;
  if (navigator.vibrate) {
    try {
      navigator.vibrate(0);
    } catch (_) {}
  }
}

function playSingleMatchAlarmBurst(ctx) {
  const now = ctx.currentTime;
  const tones = [
    { freq: 880, start: 0.0, dur: 0.16, type: 'triangle' },
    { freq: 1174.66, start: 0.0, dur: 0.16, type: 'sine' },
    { freq: 880, start: 0.2, dur: 0.16, type: 'triangle' },
    { freq: 1174.66, start: 0.2, dur: 0.16, type: 'sine' },
    { freq: 1046.5, start: 0.4, dur: 0.36, type: 'triangle' },
    { freq: 1567.98, start: 0.4, dur: 0.36, type: 'sine' },
  ];
  tones.forEach((t) => {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = t.type;
    osc.frequency.setValueAtTime(t.freq, now + t.start);
    gain.gain.setValueAtTime(0.0001, now + t.start);
    gain.gain.exponentialRampToValueAtTime(0.32, now + t.start + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + t.start + t.dur);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now + t.start);
    osc.stop(now + t.start + t.dur + 0.03);
  });
}

function playMatchEndAlarm() {
  stopMatchEndAlarm();
  if (navigator.vibrate) {
    try {
      navigator.vibrate([350, 120, 350, 120, 700]);
    } catch (_) {}
  }
  const ctx = getMessageAudioCtx();
  if (!ctx) return;

  const startBursts = () => {
    let count = 0;
    const triggerBurst = () => {
      try {
        playSingleMatchAlarmBurst(ctx);
      } catch (_) {}
      count += 1;
      if (count >= 6) {
        if (_matchAlarmTimer) {
          clearInterval(_matchAlarmTimer);
          _matchAlarmTimer = null;
        }
      }
    };
    triggerBurst();
    _matchAlarmTimer = setInterval(triggerBurst, 950);
  };

  if (ctx.state === 'suspended') {
    _pendingMatchAlarmOnUnlock = true;
    ctx.resume()
      .then(() => {
        if (_pendingMatchAlarmOnUnlock) {
          _pendingMatchAlarmOnUnlock = false;
          startBursts();
        }
      })
      .catch(() => {});
  } else {
    startBursts();
  }
}

function playSingleRingBurst(ctx) {
  const now = ctx.currentTime;
  const notes = [
    { freq: 987.77, start: 0.0, dur: 0.14 },
    { freq: 1318.51, start: 0.11, dur: 0.16 },
    { freq: 1567.98, start: 0.22, dur: 0.24 },
  ];
  notes.forEach((n) => {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(n.freq, now + n.start);
    gain.gain.setValueAtTime(0.0001, now + n.start);
    gain.gain.exponentialRampToValueAtTime(0.28, now + n.start + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + n.start + n.dur);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now + n.start);
    osc.stop(now + n.start + n.dur + 0.02);
  });
}

function playMessageRingtone() {
  stopMessageRingtone();
  if (navigator.vibrate) {
    try {
      navigator.vibrate([220, 100, 220, 100, 220]);
    } catch (_) {}
  }
  const ctx = getMessageAudioCtx();
  if (!ctx) return;

  const startBursts = () => {
    let count = 0;
    const triggerBurst = () => {
      try {
        playSingleRingBurst(ctx);
      } catch (_) {}
      count += 1;
      if (count >= 3) {
        stopMessageRingtone();
      }
    };
    triggerBurst();
    _ringTimer = setInterval(triggerBurst, 750);
  };

  if (ctx.state === 'suspended') {
    _pendingRingOnUnlock = true;
    ctx.resume()
      .then(() => {
        if (_pendingRingOnUnlock) {
          _pendingRingOnUnlock = false;
          startBursts();
        }
      })
      .catch(() => {});
  } else {
    startBursts();
  }
}

function setupAudioUnlockListeners() {
  const unlock = () => {
    const ctx = getMessageAudioCtx();
    if (!ctx) return;
    if (ctx.state === 'suspended') {
      ctx.resume()
        .then(() => {
          if (_pendingRingOnUnlock) {
            playMessageRingtone();
          }
          if (_pendingMatchAlarmOnUnlock) {
            playMatchEndAlarm();
          }
        })
        .catch(() => {});
    } else {
      if (_pendingRingOnUnlock) {
        playMessageRingtone();
      }
      if (_pendingMatchAlarmOnUnlock) {
        playMatchEndAlarm();
      }
    }
  };
  ['pointerdown', 'touchstart', 'click', 'keydown'].forEach((evt) => {
    window.addEventListener(evt, unlock, { passive: true });
  });
}

setupAudioUnlockListeners();

function showFirebaseMessageBanner(msg) {
  document.querySelectorAll('.live-msg-banner').forEach((el) => el.remove());
  playMessageRingtone();

  const banner = document.createElement('div');
  banner.className = 'live-msg-banner';
  banner.innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
      <strong style="color:var(--primary); font-size:0.92rem;">🔔 ${esc(msg.title || 'Pengumuman')}</strong>
      <button class="btn btn-sm" type="button" id="btnCloseLiveBanner" style="padding:2px 8px;">✕</button>
    </div>
    <div style="font-size:0.86rem; line-height:1.45; white-space:pre-wrap;">${esc(msg.body || '')}</div>
  `;
  document.body.appendChild(banner);
  banner.querySelector('#btnCloseLiveBanner')?.addEventListener('click', () => {
    stopMessageRingtone();
    banner.remove();
  });
  setTimeout(() => {
    if (banner.parentNode) banner.remove();
  }, 15000);

  if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
    try {
      new Notification(msg.title || 'Pengumuman PubEvent', {
        body: msg.body || '',
        icon: '/apple-touch-icon.png',
      });
    } catch (_) {}
  }
}

async function initFirebasePresenceAndMessages() {
  const clientId = getPresenceClientId();
  const platform = detectClientPlatform();
  try {
    const fb = await api('/api/firebase-config');
    if (!fb || !fb.enabled || !fb.config || !fb.config.databaseURL) return;

    await loadExternalScript('https://www.gstatic.com/firebasejs/10.14.1/firebase-app-compat.js');
    await loadExternalScript('https://www.gstatic.com/firebasejs/10.14.1/firebase-database-compat.js');
    if (!window.firebase) return;

    if (!window.firebase.apps.length) {
      window.firebase.initializeApp(fb.config);
    }
    const rtdb = window.firebase.database();
    const myRef = rtdb.ref('pubevent_online').child(clientId);
    const connectedRef = rtdb.ref('.info/connected');

    connectedRef.on('value', (snap) => {
      if (snap.val() === true) {
        myRef.onDisconnect().remove();
        myRef.set({
          platform,
          page: state.view,
          updatedAt: window.firebase.database.ServerValue.TIMESTAMP,
        }).catch(() => {});
      }
    });

    rtdb.ref('pubevent_messages').limitToLast(20).on('value', (snap) => {
      const val = snap.val() || {};
      const list = Object.entries(val)
        .map(([id, entry]) => ({
          id,
          ...(entry && typeof entry === 'object' ? entry : { body: String(entry || '') }),
        }))
        .filter((m) => m.body && (!m.target || m.target === 'all' || m.target === platform));

      const msgKey = (m) => `${m.id}::${m.title || ''}::${m.body || ''}`;
      if (!_msgInitialLoaded) {
        _msgInitialLoaded = true;
        list.forEach((m) => _seenMsgKeys.add(msgKey(m)));
      } else {
        const brandNew = list.filter((m) => !_seenMsgKeys.has(msgKey(m)));
        brandNew.forEach((m) => _seenMsgKeys.add(msgKey(m)));
        if (brandNew.length > 0) {
          showFirebaseMessageBanner(brandNew[brandNew.length - 1]);
        }
      }
    }, () => {});
  } catch (_) {}
}

function getVotedPollsMap() {
  try {
    return JSON.parse(localStorage.getItem('copakita_voted_polls') || '{}');
  } catch {
    return {};
  }
}

function getAdminTokensMap() {
  try {
    return JSON.parse(localStorage.getItem('pubevent_admin_tokens') || '{}');
  } catch {
    return {};
  }
}

function getAdminToken(tid) {
  if (!tid) return '';
  return getAdminTokensMap()[String(tid)] || '';
}

function setAdminToken(tid, token) {
  if (!tid || !token) return;
  const m = getAdminTokensMap();
  m[String(tid)] = token;
  localStorage.setItem('pubevent_admin_tokens', JSON.stringify(m));
}

function clearAdminToken(tid) {
  const m = getAdminTokensMap();
  delete m[String(tid)];
  localStorage.setItem('pubevent_admin_tokens', JSON.stringify(m));
}

function getEventTokensMap() {
  try {
    return JSON.parse(localStorage.getItem('pubevent_event_tokens') || '{}');
  } catch {
    return {};
  }
}

function getEventToken(eid) {
  if (!eid) return '';
  return getEventTokensMap()[String(eid)] || '';
}

function setEventToken(eid, token) {
  if (!eid || !token) return;
  const m = getEventTokensMap();
  m[String(eid)] = token;
  localStorage.setItem('pubevent_event_tokens', JSON.stringify(m));
}

function formatIndoDate(dateStr) {
  if (!dateStr) return '';
  const months = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'];
  const parts = String(dateStr).split('-');
  if (parts.length !== 3) return dateStr;
  const mIdx = Number(parts[1]) - 1;
  return `${Number(parts[2])} ${months[mIdx] || parts[1]} ${parts[0]}`;
}

function isEditable() {
  return Boolean(state.bundle && state.bundle.is_admin && !state.publicMode);
}

function markPollVoted(pollId, optionId) {
  const m = getVotedPollsMap();
  m[pollId] = optionId;
  localStorage.setItem('copakita_voted_polls', JSON.stringify(m));
}

function esc(val) {
  if (val === null || val === undefined) return '';
  return String(val)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function copyTextSafe(text) {
  if (window.PubEventNative && window.PubEventNative.copyText) {
    window.PubEventNative.copyText(text);
    return;
  }
  if (navigator.clipboard) {
    navigator.clipboard.writeText(text).catch(() => {});
  }
}

function triggerPrintSafe() {
  if (window.PubEventNative && window.PubEventNative.printPage) {
    window.PubEventNative.printPage();
    return;
  }
  window.print();
}

function savePngSafe(filename, dataUrl) {
  if (window.PubEventNative && window.PubEventNative.savePng) {
    window.PubEventNative.savePng(filename, dataUrl);
    return;
  }
  const a = document.createElement('a');
  a.download = filename;
  a.href = dataUrl;
  a.click();
}

function showToast(msg) {
  const el = document.getElementById('toastRoot');
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add('hidden'), 3200);
}

async function api(url, options = {}) {
  const opts = { ...options };
  const headers = { 'ngrok-skip-browser-warning': 'true', ...(opts.headers || {}) };
  let tid = opts.tournamentId || (state.bundle && state.bundle.tournament && state.bundle.tournament.id);
  if (!tid) {
    const m = String(url).match(/\/api\/tournaments\/(\d+)/);
    if (m) tid = Number(m[1]);
  }
  const tok = opts.eventId ? getEventToken(opts.eventId) : getAdminToken(tid);
  if (tok && !headers['X-Admin-Token']) {
    headers['X-Admin-Token'] = tok;
  }
  if (opts.body && typeof opts.body !== 'string') {
    headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(opts.body);
  }
  opts.headers = headers;
  const resp = await fetch(url, opts);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  if (data && Array.isArray(data.matches)) {
    data._syncedAtMs = Date.now();
  }
  return data;
}

function getMatchDurationSeconds(m) {
  if (!m || m.duration_seconds === null || m.duration_seconds === undefined) return null;
  const dur = Number(m.duration_seconds);
  if (!Number.isFinite(dur) || dur <= 0) return null;
  return Math.min(24 * 3600, Math.round(dur));
}

function getMatchElapsedSeconds(m) {
  if (!m || m.live_elapsed_seconds === null || m.live_elapsed_seconds === undefined) return null;
  const base = Number(m.live_elapsed_seconds);
  if (!Number.isFinite(base)) return null;
  const dur = getMatchDurationSeconds(m);
  const clamp = (val) => (dur !== null ? Math.min(dur, Math.max(0, val)) : Math.min(24 * 3600, Math.max(0, val)));
  if (!m.timer_running || m.status !== 'live') return clamp(Math.round(base));
  const syncedAt = state.bundle?._syncedAtMs || Date.now();
  const delta = Math.max(0, Math.floor((Date.now() - syncedAt) / 1000));
  return clamp(Math.round(base) + delta);
}

function isMatchTargetReached(m) {
  const sec = getMatchElapsedSeconds(m);
  const dur = getMatchDurationSeconds(m);
  return sec !== null && dur !== null && sec >= dur;
}

function isMatchClockRunning(m) {
  return Boolean(m && m.timer_running && m.status === 'live' && getMatchElapsedSeconds(m) !== null && !isMatchTargetReached(m));
}

function formatMatchClock(sec) {
  const s = Math.max(0, Math.floor(sec));
  const hours = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const remSec = s % 60;
  if (hours > 0) {
    return `${hours}:${String(mins).padStart(2, '0')}:${String(remSec).padStart(2, '0')}`;
  }
  return `${String(mins).padStart(2, '0')}:${String(remSec).padStart(2, '0')}`;
}

function formatMatchElapsedLabel(m) {
  const sec = getMatchElapsedSeconds(m);
  if (sec === null) return '';
  const dur = getMatchDurationSeconds(m);
  const running = isMatchClockRunning(m);
  const reached = isMatchTargetReached(m);
  if (dur !== null) {
    if (reached) return `${formatMatchClock(sec)} / ${formatMatchClock(dur)} · Selesai`;
    if (m.status === 'finished') return `Akhir ${formatMatchClock(sec)} / ${formatMatchClock(dur)}`;
    if (running) return `${formatMatchClock(sec)} / ${formatMatchClock(dur)}`;
    return `Dijeda ${formatMatchClock(sec)} / ${formatMatchClock(dur)}`;
  }
  const mins = Math.floor(sec / 60);
  if (m.status === 'finished') {
    return `Akhir ${formatMatchClock(sec)} (${mins} mnt)`;
  }
  if (running) {
    return `${formatMatchClock(sec)} · Menit ${mins}`;
  }
  return `Dijeda ${formatMatchClock(sec)} (${mins} mnt)`;
}

function refreshMatchClockElements() {
  const matches = state.bundle?.matches || [];
  if (matches.length === 0) return;
  const byId = new Map(matches.map((m) => [String(m.id), m]));

  document.querySelectorAll('[data-match-timer]').forEach((el) => {
    const m = byId.get(el.dataset.matchTimer);
    if (!m) return;
    const sec = getMatchElapsedSeconds(m);
    if (sec === null) return;
    el.textContent = `⏱️ ${formatMatchElapsedLabel(m)}`;
    el.classList.toggle('running', isMatchClockRunning(m));
    el.classList.toggle('expired', isMatchTargetReached(m));
  });

  document.querySelectorAll('[data-match-clock-big]').forEach((el) => {
    const m = byId.get(el.dataset.matchClockBig);
    if (!m) return;
    const sec = getMatchElapsedSeconds(m);
    el.textContent = sec === null ? '--:--' : formatMatchClock(sec);
    el.classList.toggle('running', isMatchClockRunning(m));
    el.classList.toggle('expired', isMatchTargetReached(m));
  });

  document.querySelectorAll('[data-match-clock-sub]').forEach((el) => {
    const m = byId.get(el.dataset.matchClockSub);
    if (!m) return;
    const sec = getMatchElapsedSeconds(m);
    const dur = getMatchDurationSeconds(m);
    if (sec === null) {
      el.textContent = 'Pilih durasi lalu mulai dari 00:00';
    } else if (isMatchTargetReached(m)) {
      el.textContent = `Waktu selesai · ${formatMatchClock(sec)} / ${formatMatchClock(dur)} (${Math.floor(dur / 60)} menit)`;
    } else {
      const mins = Math.floor(sec / 60);
      const running = isMatchClockRunning(m);
      if (dur !== null) {
        const statusTxt = m.status === 'finished' ? 'Waktu selesai' : running ? 'Sedang berjalan' : 'Dijeda';
        el.textContent = `${statusTxt} · ${formatMatchClock(sec)} / ${formatMatchClock(dur)} (Target ${Math.floor(dur / 60)} mnt)`;
      } else {
        const statusTxt = m.status === 'finished' ? 'Waktu selesai' : running ? 'Sedang berjalan' : 'Dijeda';
        el.textContent = `${statusTxt} · ${mins} menit (${formatMatchClock(sec)})`;
      }
    }
  });

  const modalCard = document.querySelector('[data-match-modal-id]');
  if (modalCard) {
    const mm = byId.get(modalCard.dataset.matchModalId);
    const toggleBtn = document.getElementById('btnToggleMatchTimer');
    if (mm && toggleBtn) {
      const running = isMatchClockRunning(mm);
      const reached = isMatchTargetReached(mm);
      const sec = getMatchElapsedSeconds(mm);
      toggleBtn.textContent = running
        ? '⏸️ Jeda Waktu'
        : reached
          ? '🔄 Mulai Ulang (00:00)'
          : sec !== null && sec > 0
            ? '▶ Lanjut Waktu'
            : '▶ Mulai Waktu';
    }
  }

  checkMatchEndAlarms(matches);
}

function triggerMatchEndAlarm(m, dur) {
  playMatchEndAlarm();
  document.querySelectorAll('.match-alarm-banner').forEach((el) => el.remove());

  const homeName = m.home_team?.name || 'Tim Tuan Rumah';
  const awayName = m.away_team?.name || 'Tim Tamu';
  const durLabel = formatMatchClock(dur);
  const editable = isEditable() && m.home_team_id && m.away_team_id;

  const banner = document.createElement('div');
  banner.className = 'match-alarm-banner';
  banner.dataset.alarmMatchId = String(m.id);
  banner.innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
      <strong style="color:var(--danger); font-size:0.95rem;">⏰ WAKTU SELESAI (${esc(durLabel)})</strong>
      <button class="btn btn-sm" type="button" data-close-alarm style="padding:2px 8px;">✕</button>
    </div>
    <div style="font-size:0.86rem; line-height:1.45;">
      <strong>${esc(homeName)} vs ${esc(awayName)}</strong> telah mencapai menit ke-${Math.floor(dur / 60)}.
    </div>
    <div style="display:flex; flex-wrap:wrap; gap:8px; margin-top:2px;">
      ${editable ? `<button class="btn btn-primary btn-sm" type="button" data-finish-match-alarm style="flex:1;">✅ Selesaikan Pertandingan</button>` : ''}
      <button class="btn btn-sm" type="button" data-close-alarm>🔇 Matikan Alarm</button>
    </div>
  `;
  document.body.appendChild(banner);

  banner.querySelectorAll('[data-close-alarm]').forEach((btn) => {
    btn.addEventListener('click', () => {
      stopMatchEndAlarm();
      banner.remove();
      if (isEditable()) {
        api(`/api/matches/${m.id}`, {
          method: 'PATCH',
          body: { alarm_muted: true },
        })
          .then((fresh) => {
            if (fresh && fresh.tournament?.id === state.bundle?.tournament?.id) {
              state.bundle = fresh;
            }
          })
          .catch(() => {});
      }
    });
  });

  banner.querySelector('[data-finish-match-alarm]')?.addEventListener('click', async () => {
    stopMatchEndAlarm();
    try {
      state.bundle = await api(`/api/matches/${m.id}`, {
        method: 'PATCH',
        body: { status: 'finished', alarm_muted: true },
      });
      banner.remove();
      showToast('Pertandingan ditandai selesai!');
      render();
      if (document.querySelector(`[data-match-modal-id="${m.id}"]`)) {
        openMatchModal(m.id, 'score');
      }
    } catch (err) {
      banner.remove();
      showToast(err.message);
      openMatchModal(m.id, 'score');
    }
  });

  if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
    try {
      new Notification(`⏰ Waktu Selesai (${durLabel})`, {
        body: `${homeName} vs ${awayName} telah mencapai akhir waktu pertandingan.`,
        icon: '/apple-touch-icon.png',
      });
    } catch (_) {}
  }
}

function dismissMatchAlarmUi(matchId, runKey) {
  if (runKey) markFiredMatchAlarm(runKey);
  let removed = false;
  document.querySelectorAll(`.match-alarm-banner[data-alarm-match-id="${matchId}"]`).forEach((el) => {
    el.remove();
    removed = true;
  });
  if (removed && document.querySelectorAll('.match-alarm-banner').length === 0) {
    stopMatchEndAlarm();
  }
}

function checkMatchEndAlarms(matches) {
  if (!Array.isArray(matches)) return;
  const nowEpochSec = Date.now() / 1000;
  for (const m of matches) {
    const dur = getMatchDurationSeconds(m);
    const sec = getMatchElapsedSeconds(m);
    const runKey = dur !== null ? `${m.id}:${m.timer_started_at || 'manual'}:${dur}` : '';

    if (m.status !== 'live' || m.alarm_muted || dur === null || sec === null || sec < dur) {
      if (m.status !== 'live' || m.alarm_muted) {
        dismissMatchAlarmUi(m.id, runKey);
      } else if (dur === null || sec === null || sec < dur) {
        dismissMatchAlarmUi(m.id, '');
      }
    }

    if (dur === null || sec === null) continue;
    if (m.status === 'live' && m.timer_running && sec < dur) {
      _observedRunningTimers.add(runKey);
      continue;
    }
    if (m.status !== 'live' || m.alarm_muted || sec < dur) continue;
    if (hasFiredMatchAlarm(runKey)) continue;
    const endEpochSec = m.timer_started_at ? Number(m.timer_started_at) + dur : null;
    const justFinishedRecently =
      endEpochSec !== null &&
      Number.isFinite(endEpochSec) &&
      nowEpochSec >= endEpochSec &&
      nowEpochSec - endEpochSec <= 20;
    if (_observedRunningTimers.has(runKey) || justFinishedRecently) {
      markFiredMatchAlarm(runKey);
      triggerMatchEndAlarm(m, dur);
    }
  }
}

let _matchClockInterval = null;
let _spectatorSyncInterval = null;
let _homeSyncInterval = null;
let _sseSource = null;
let _sseStreamKey = '';
let _sseConnected = false;
let _tournamentSyncInFlight = false;
let _pendingTournamentResync = false;

function matchSyncSignature(m) {
  if (!m) return '';
  return JSON.stringify([
    m.id,
    m.status,
    m.home_score,
    m.away_score,
    m.home_penalty,
    m.away_penalty,
    m.venue,
    m.match_date,
    m.match_time,
    (m.events || []).map((e) => e.id).join(','),
    m.timer_running,
    m.elapsed_seconds,
    m.duration_seconds,
    m.timer_started_at,
    m.alarm_muted,
  ]);
}

function bundleSyncSignature(b) {
  if (!b) return '';
  return JSON.stringify([
    b.tournament?.status,
    (b.teams || []).length,
    (b.matches || []).map(matchSyncSignature),
    (b.polls || []).map((p) => [p.id, p.is_open, p.total_votes]),
  ]);
}

function disconnectTournamentRealtime() {
  if (_sseSource) {
    try {
      _sseSource.close();
    } catch (_) {}
    _sseSource = null;
  }
  _sseStreamKey = '';
  _sseConnected = false;
}

function connectTournamentRealtime() {
  if (state.view !== 'tournament' || !state.bundle?.tournament || typeof EventSource === 'undefined') {
    disconnectTournamentRealtime();
    return;
  }
  const tid = state.bundle.tournament.id;
  const streamUrl = state.publicCodeLock
    ? `/api/public/${encodeURIComponent(state.publicCodeLock)}/stream`
    : `/api/tournaments/${tid}/stream`;
  if (_sseSource && _sseStreamKey === streamUrl && _sseSource.readyState !== EventSource.CLOSED) {
    return;
  }
  disconnectTournamentRealtime();
  _sseStreamKey = streamUrl;
  try {
    const es = new EventSource(streamUrl);
    _sseSource = es;
    es.onopen = () => {
      _sseConnected = true;
    };
    es.addEventListener('update', () => {
      syncCurrentTournamentBundle();
    });
    es.onerror = () => {
      _sseConnected = false;
      if (es.readyState === EventSource.CLOSED) {
        _sseSource = null;
        _sseStreamKey = '';
      }
    };
  } catch (_) {
    _sseConnected = false;
  }
}

async function syncCurrentTournamentBundle() {
  if (state.view !== 'tournament' || !state.bundle?.tournament) return;
  if (_tournamentSyncInFlight) {
    _pendingTournamentResync = true;
    return;
  }
  _tournamentSyncInFlight = true;
  const tid = state.bundle.tournament.id;
  const endpoint = state.publicCodeLock
    ? `/api/public/${encodeURIComponent(state.publicCodeLock)}`
    : `/api/tournaments/${tid}`;
  try {
    const fresh = await api(endpoint, { tournamentId: tid });
    if (state.view !== 'tournament' || state.bundle?.tournament?.id !== tid) return;

    const oldBundle = state.bundle;
    const oldSig = bundleSyncSignature(oldBundle);
    const newSig = bundleSyncSignature(fresh);
    const hasOpenBackdrop = Boolean(document.querySelector('#modalRoot .modal-backdrop'));
    const openModalEl = document.querySelector('[data-match-modal-id]');
    const activeEl = document.activeElement;
    const isEditingModalField = Boolean(
      activeEl &&
        activeEl.closest('#modalRoot') &&
        !activeEl.disabled &&
        ['INPUT', 'TEXTAREA', 'SELECT'].includes(activeEl.tagName)
    );

    state.bundle = fresh;

    if (!hasOpenBackdrop) {
      if (oldSig !== newSig) {
        const prevX = window.scrollX;
        const prevY = window.scrollY;
        render();
        window.scrollTo(prevX, prevY);
      } else {
        refreshMatchClockElements();
      }
    } else if (openModalEl && !isEditingModalField) {
      const openModalId = Number(openModalEl.dataset.matchModalId);
      const activeModalTab = document.querySelector('.modal-tab-btn.active')?.dataset?.matchTab || 'score';
      const oldMatch = (oldBundle.matches || []).find((x) => x.id === openModalId);
      const newMatch = (fresh.matches || []).find((x) => x.id === openModalId);
      if (oldSig !== newSig) {
        const prevX = window.scrollX;
        const prevY = window.scrollY;
        render();
        window.scrollTo(prevX, prevY);
      }
      if (matchSyncSignature(oldMatch) !== matchSyncSignature(newMatch)) {
        const modalScroll = openModalEl.scrollTop || 0;
        openMatchModal(openModalId, activeModalTab);
        const refreshedModalEl = document.querySelector('[data-match-modal-id]');
        if (refreshedModalEl) refreshedModalEl.scrollTop = modalScroll;
      } else {
        refreshMatchClockElements();
      }
    }
    checkMatchEndAlarms(state.bundle?.matches);
  } catch (_) {
  } finally {
    _tournamentSyncInFlight = false;
    if (_pendingTournamentResync) {
      _pendingTournamentResync = false;
      syncCurrentTournamentBundle();
    }
  }
}

let _pollTickCounter = 0;

function ensureMatchClockTicker() {
  connectTournamentRealtime();
  if (!_matchClockInterval) {
    _matchClockInterval = setInterval(() => {
      if (state.view === 'tournament' && state.bundle) {
        refreshMatchClockElements();
      }
    }, 1000);
  }
  if (!_spectatorSyncInterval) {
    _spectatorSyncInterval = setInterval(() => {
      if (document.visibilityState !== 'visible') return;
      _pollTickCounter += 1;
      if (state.view === 'tournament' && state.bundle?.tournament) {
        if (!_sseConnected) {
          connectTournamentRealtime();
          syncCurrentTournamentBundle();
        } else if (_pollTickCounter % 7 === 0) {
          syncCurrentTournamentBundle();
        }
      } else if ((state.view === 'home' || state.view === 'tournaments') && _pollTickCounter % 3 === 0) {
        if (document.querySelector('#modalRoot .modal-backdrop')) return;
        api('/api/tournaments')
          .then((tRes) => {
            if (state.view !== 'home' && state.view !== 'tournaments') return;
            const nextList = tRes.tournaments || [];
            if (JSON.stringify(state.tournaments) !== JSON.stringify(nextList)) {
              const prevX = window.scrollX;
              const prevY = window.scrollY;
              state.tournaments = nextList;
              render();
              window.scrollTo(prevX, prevY);
            }
          })
          .catch(() => {});
      }
    }, 3000);
  }
  if (!_homeSyncInterval) {
    _homeSyncInterval = true;
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible' && state.view === 'tournament' && state.bundle?.tournament) {
        connectTournamentRealtime();
        syncCurrentTournamentBundle();
      }
    });
  }
}

function teamBadgeHtml(team, fallback = 'TBD') {
  if (!team) {
    return `<span class="team-dot" style="background:#94a3b8">?</span>`;
  }
  const short = esc((team.short_name || team.name || fallback).slice(0, 3).toUpperCase());
  const logoUrl = (team.logo_url || '').trim();
  if (logoUrl && (logoUrl.startsWith('data:image/') || logoUrl.startsWith('https://') || logoUrl.startsWith('http://'))) {
    return `<img class="team-dot team-logo-img" src="${esc(logoUrl)}" alt="${short}" />`;
  }
  const color = esc(team.color || '#10b981');
  return `<span class="team-dot" style="background:${color}">${short}</span>`;
}

function readImageAsLogoDataUrl(file) {
  return new Promise((resolve, reject) => {
    if (!file || !file.type || !file.type.startsWith('image/')) {
      reject(new Error('Pilih file gambar (PNG, JPG, WebP)'));
      return;
    }
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('Gagal membaca gambar logo'));
    reader.onload = () => {
      const img = new Image();
      img.onerror = () => reject(new Error('Format gambar tidak didukung'));
      img.onload = () => {
        const maxSide = 128;
        const canvas = document.createElement('canvas');
        canvas.width = maxSide;
        canvas.height = maxSide;
        const ctx = canvas.getContext('2d');
        ctx.clearRect(0, 0, maxSide, maxSide);
        const scale = Math.min(maxSide / img.width, maxSide / img.height);
        const w = Math.max(1, Math.round(img.width * scale));
        const h = Math.max(1, Math.round(img.height * scale));
        const dx = Math.floor((maxSide - w) / 2);
        const dy = Math.floor((maxSide - h) / 2);
        ctx.drawImage(img, dx, dy, w, h);
        resolve(canvas.toDataURL('image/png'));
      };
      img.src = String(reader.result || '');
    };
    reader.readAsDataURL(file);
  });
}

function bindTeamRowBuilder(wrapEl, addBtnEl, initialCount = 4, opts = {}) {
  const placeholders = ['Garuda FC', 'Elang United', 'Rajawali SC', 'Bintang Timur', 'Nusantara FC', 'Harimau Muda'];
  let groupNames = Array.isArray(opts.groupNames) ? opts.groupNames : [];

  const renderGroupSelectHtml = (selectedVal = '') => {
    const hiddenCls = groupNames.length > 0 ? '' : 'hidden';
    const options = [
      `<option value="">Grup Otomatis</option>`,
      ...groupNames.map((g) => `<option value="${esc(g)}" ${selectedVal === g ? 'selected' : ''}>${esc(g)}</option>`),
    ].join('');
    return `<select class="input ${hiddenCls}" data-team-group-select title="Pilih Grup Tim" style="width:auto; min-width:110px; padding:6px 8px; font-size:0.8rem;">${options}</select>`;
  };

  const syncRowGroupVisibility = (row) => {
    const sel = row.querySelector('[data-team-group-select]');
    if (!sel) return;
    const prevVal = sel.value;
    sel.classList.toggle('hidden', groupNames.length === 0);
    sel.innerHTML =
      `<option value="">Grup Otomatis</option>` +
      groupNames.map((g) => `<option value="${esc(g)}" ${prevVal === g ? 'selected' : ''}>${esc(g)}</option>`).join('');
  };

  const appendRow = (nameVal = '', logoVal = '', groupVal = '') => {
    const idx = wrapEl.querySelectorAll('.team-input-row').length;
    const row = document.createElement('div');
    row.className = 'team-input-row';
    row.dataset.logoUrl = logoVal || '';
    const ph = placeholders[idx] || `Nama Tim ${idx + 1}`;
    row.innerHTML = `
      <input type="file" accept="image/*" class="hidden" data-logo-file />
      <button type="button" class="team-logo-pick" data-pick-logo title="Pasang Logo Tim">
        ${logoVal ? `<img src="${esc(logoVal)}" alt="Logo" />` : '🛡️'}
      </button>
      <input class="input" type="text" data-team-name value="${esc(nameVal)}" placeholder="${esc(ph)}" style="flex:1; min-width:0;" />
      ${renderGroupSelectHtml(groupVal)}
      <button type="button" class="btn btn-sm" data-pick-logo-btn title="Pilih Gambar Logo">🖼️ Logo</button>
      <button type="button" class="btn btn-sm ${logoVal ? '' : 'hidden'}" data-clear-logo title="Hapus Logo">✕</button>
      <button type="button" class="btn btn-ghost btn-sm" data-remove-row title="Hapus Baris">🗑️</button>
    `;
    syncRowGroupVisibility(row);

    const fileInput = row.querySelector('[data-logo-file]');
    const pickBtn = row.querySelector('[data-pick-logo]');
    const pickTextBtn = row.querySelector('[data-pick-logo-btn]');
    const clearLogoBtn = row.querySelector('[data-clear-logo]');
    const removeRowBtn = row.querySelector('[data-remove-row]');

    const openPicker = () => fileInput.click();
    pickBtn.addEventListener('click', openPicker);
    pickTextBtn.addEventListener('click', openPicker);

    fileInput.addEventListener('change', async () => {
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;
      try {
        const dataUrl = await readImageAsLogoDataUrl(file);
        row.dataset.logoUrl = dataUrl;
        pickBtn.innerHTML = `<img src="${esc(dataUrl)}" alt="Logo" />`;
        clearLogoBtn.classList.remove('hidden');
      } catch (err) {
        showToast(err.message, true);
      } finally {
        fileInput.value = '';
      }
    });

    clearLogoBtn.addEventListener('click', () => {
      row.dataset.logoUrl = '';
      pickBtn.innerHTML = '🛡️';
      clearLogoBtn.classList.add('hidden');
    });

    removeRowBtn.addEventListener('click', () => {
      if (wrapEl.querySelectorAll('.team-input-row').length > 1) {
        row.remove();
      } else {
        row.querySelector('[data-team-name]').value = '';
        row.dataset.logoUrl = '';
        pickBtn.innerHTML = '🛡️';
        clearLogoBtn.classList.add('hidden');
      }
    });

    wrapEl.appendChild(row);
    return row;
  };

  for (let i = 0; i < initialCount; i += 1) {
    appendRow('', '');
  }
  addBtnEl?.addEventListener('click', () => {
    const newRow = appendRow('', '');
    newRow.querySelector('[data-team-name]')?.focus();
  });

  return {
    appendRow,
    setGroupNames(nextGroups) {
      groupNames = Array.isArray(nextGroups) ? nextGroups : [];
      wrapEl.querySelectorAll('.team-input-row').forEach(syncRowGroupVisibility);
    },
    collectTeams() {
      const result = [];
      wrapEl.querySelectorAll('.team-input-row').forEach((r) => {
        const name = (r.querySelector('[data-team-name]')?.value || '').trim();
        if (name) {
          const item = { name, logo_url: r.dataset.logoUrl || '' };
          const grp = r.querySelector('[data-team-group-select]')?.value || '';
          if (grp) item.group_name = grp;
          result.push(item);
        }
      });
      return result;
    },
  };
}

function renderTopbarControls() {
  const btnBack = document.getElementById('btnBackHome');
  const btnPub = document.getElementById('btnTogglePublicMode');
  const bottomNav = document.getElementById('mobileBottomNav');

  document.querySelectorAll('[data-drawer-action]').forEach((item) => {
    const act = item.dataset.drawerAction;
    const isActive =
      (act === 'home' && state.view === 'home') ||
      (act === 'list' && state.view === 'tournaments') ||
      (act === 'events' && state.view === 'events');
    item.classList.toggle('active', isActive);
  });

  const showTourActions = Boolean(state.view === 'tournament' && state.bundle && !state.publicCodeLock);
  document.querySelector('.topbar')?.classList.toggle('in-tournament', showTourActions);

  if (state.view === 'tournament' && state.bundle) {
    btnBack.classList.toggle('hidden', Boolean(state.publicCodeLock));
    btnPub.classList.toggle('hidden', Boolean(state.publicCodeLock));
    if (state.bundle.is_admin) {
      btnPub.textContent = state.publicMode ? '✏️ Kembali ke Pembuat' : '👁️ Mode Penonton';
      btnPub.title = state.publicMode ? 'Kembali mengedit sebagai pembuat turnamen' : 'Lihat tampilan seperti penonton';
    } else {
      btnPub.textContent = state.bundle.tournament.has_pin ? '🔑 Masuk Pembuat' : '🔐 Atur PIN Pembuat';
      btnPub.title = 'Masuk dengan PIN Pembuat Turnamen';
    }
    bottomNav.classList.remove('hidden');
    bottomNav.querySelectorAll('.bottom-nav-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.tab === state.activeTab);
    });
  } else {
    btnBack.classList.add('hidden');
    btnPub.classList.add('hidden');
    bottomNav.classList.add('hidden');
  }
}

function render() {
  renderTopbarControls();
  const root = document.getElementById('appRoot');
  if (state.view === 'home') {
    root.innerHTML = renderHomeView();
    bindHomeEvents();
  } else if (state.view === 'tournaments') {
    root.innerHTML = renderTournamentsListView();
    bindTournamentsListView();
  } else if (state.view === 'events') {
    root.innerHTML = renderEventsView();
    bindEventsView();
  } else if (state.bundle) {
    root.innerHTML = renderTournamentView();
    bindTournamentEvents();
  }
}

function openDrawer() {
  const drawer = document.getElementById('appDrawer');
  const backdrop = document.getElementById('drawerBackdrop');
  const toggle = document.getElementById('btnDrawerToggle');
  if (!drawer || !backdrop) return;
  drawer.classList.add('open');
  drawer.setAttribute('aria-hidden', 'false');
  backdrop.classList.remove('hidden');
  backdrop.setAttribute('aria-hidden', 'false');
  if (toggle) toggle.setAttribute('aria-expanded', 'true');
}

function closeDrawer() {
  const drawer = document.getElementById('appDrawer');
  const backdrop = document.getElementById('drawerBackdrop');
  const toggle = document.getElementById('btnDrawerToggle');
  if (!drawer || !backdrop) return;
  drawer.classList.remove('open');
  drawer.setAttribute('aria-hidden', 'true');
  backdrop.classList.add('hidden');
  backdrop.setAttribute('aria-hidden', 'true');
  if (toggle) toggle.setAttribute('aria-expanded', 'false');
}

function formatRegistrationFee(raw) {
  const txt = String(raw || '').trim();
  if (!txt) return '';
  if (/^gratis$/i.test(txt) || txt === '0') return 'Gratis';
  if (/^\d+$/.test(txt)) {
    return 'Rp ' + Number(txt).toLocaleString('id-ID');
  }
  return txt;
}

function formatTeamCountLabel(raw, zeroText = '0 Tim') {
  if (raw === null || raw === undefined || raw === '') return '';
  const n = Number(raw);
  if (!Number.isFinite(n) || n < 0) return '';
  return n === 0 ? zeroText : `${n} Tim`;
}

function formatTeamSlotsLabel(raw) {
  return formatTeamCountLabel(raw, 'Slot Penuh (0 Tim)');
}

function formatEventTimeWib(raw) {
  const txt = String(raw || '').trim();
  if (!txt) return '';
  const cleaned = txt.replace(/\s*\b(WIB|WITA|WIT)\b/gi, '').trim();
  return cleaned ? `${cleaned} WIB` : '';
}

function renderCommunityEventCard(ev) {
  const dateLabel = formatIndoDate(ev.event_date);
  const timeLabel = formatEventTimeWib(ev.event_time);
  const feeLabel = formatRegistrationFee(ev.registration_fee);
  const totalTeamsLabel = formatTeamCountLabel(ev.total_teams);
  const slotsLabel = formatTeamSlotsLabel(ev.team_slots);
  return `
    <div class="card tour-card" data-open-event="${ev.id}">
      <div class="tour-card-head">
        <div>
          <h3 class="tour-card-title">${esc(ev.name)}</h3>
          <div style="margin-top:4px; display:flex; flex-wrap:wrap; gap:6px;">
            <span class="badge badge-green">${esc(ev.sport)}</span>
            ${dateLabel ? `<span class="badge">🗓️ ${esc(dateLabel)}</span>` : ''}
            ${timeLabel ? `<span class="badge">⏰ ${esc(timeLabel)}</span>` : ''}
            ${feeLabel ? `<span class="badge badge-green">💵 ${esc(feeLabel)}</span>` : ''}
          </div>
        </div>
      </div>
      <div class="tour-meta">
        ${ev.location ? `<span>📍 ${esc(ev.location)}</span>` : ''}
        ${ev.organizer ? `<span>🏅 ${esc(ev.organizer)}</span>` : ''}
        ${ev.organizer_contact ? `<span>📞 ${esc(ev.organizer_contact)}</span>` : ''}
      </div>
      ${
        totalTeamsLabel || slotsLabel
          ? `<div style="margin-top:6px; display:flex; flex-wrap:wrap; gap:6px 12px; font-size:0.82rem; font-weight:700;">
              ${totalTeamsLabel ? `<span style="color:var(--text);">🏟️ Jumlah Tim: ${esc(totalTeamsLabel)}</span>` : ''}
              ${slotsLabel ? `<span style="color:${Number(ev.team_slots) === 0 ? 'var(--danger)' : 'var(--primary)'};">👥 Sisa Slot Tim: ${esc(slotsLabel)}</span>` : ''}
            </div>`
          : ''
      }
    </div>
  `;
}

function renderTournamentCards(items) {
  return (items || [])
    .map((t) => {
      const pct = t.match_count > 0 ? Math.round((t.finished_count / t.match_count) * 100) : 0;
      return `
        <div class="card tour-card" data-open-tournament="${t.id}">
          <div class="tour-card-head">
            <div>
              <h3 class="tour-card-title">${esc(t.name)}</h3>
              <div style="margin-top:4px; display:flex; flex-wrap:wrap; gap:6px;">
                <span class="badge badge-green">${esc(t.sport)}</span>
                <span class="badge">${esc(FORMAT_LABELS[t.format] || t.format)}</span>
                ${t.live_count > 0 ? `<span class="badge badge-live"><span class="live-dot"></span>${t.live_count} LIVE</span>` : ''}
              </div>
            </div>
          </div>
          <div class="tour-meta">
            <span>👥 ${t.team_count} Tim</span>
            <span>⚽ ${t.finished_count}/${t.match_count} Laga</span>
            ${t.location ? `<span>📍 ${esc(t.location)}</span>` : ''}
          </div>
          <div>
            <div style="display:flex; justify-content:space-between; font-size:0.75rem; color:var(--text-muted); margin-bottom:4px;">
              <span>Progres Turnamen</span>
              <strong>${pct}%</strong>
            </div>
            <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
          </div>
        </div>
      `;
    })
    .join('');
}

function renderTournamentsListView() {
  const cards = renderTournamentCards(state.tournaments);
  return `
    <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:10px; margin-bottom:14px;">
      <div>
        <h2 style="margin:0; font-size:1.2rem; font-weight:800;">📋 Turnamen (${state.tournaments.length})</h2>
        <div style="font-size:0.82rem; color:var(--text-muted);">Pilih turnamen untuk membuka jadwal, klasemen, bagan, dan skor.</div>
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:8px;">
        <button class="btn btn-sm" id="btnToursBackHome" type="button">← Beranda</button>
        <button class="btn btn-primary btn-sm" id="btnToursCreateNew" type="button">+ Buat Turnamen Baru</button>
      </div>
    </div>
    ${
      state.tournaments.length === 0
        ? `<div class="card empty-state">
            <p style="font-size:1rem; font-weight:700; margin-bottom:8px;">Belum ada turnamen</p>
            <button class="btn btn-primary" id="btnEmptyToursCreate" type="button">+ Buat Turnamen Baru</button>
          </div>`
        : `<div class="grid grid-2">${cards}</div>`
    }
  `;
}

function bindTournamentsListView() {
  document.getElementById('btnToursBackHome')?.addEventListener('click', navigateToHome);
  document.getElementById('btnToursCreateNew')?.addEventListener('click', openCreateTournamentModal);
  document.getElementById('btnEmptyToursCreate')?.addEventListener('click', openCreateTournamentModal);
  document.querySelectorAll('[data-open-tournament]').forEach((card) => {
    card.addEventListener('click', () => loadTournament(Number(card.dataset.openTournament)));
  });
}

async function loadTournamentsListView(opts = {}) {
  const safeOpts = opts && !(opts instanceof Event) ? opts : {};
  disconnectTournamentRealtime();
  const tRes = await api('/api/tournaments');
  state.tournaments = tRes.tournaments || [];
  state.bundle = null;
  state.publicMode = false;
  state.view = 'tournaments';
  updateViewHistory('tournaments', {}, safeOpts);
  render();
}

function renderEventsView() {
  const communityCards = (state.events || []).map((ev) => renderCommunityEventCard(ev)).join('');
  return `
    <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:10px; margin-bottom:14px;">
      <div>
        <h2 style="margin:0; font-size:1.2rem; font-weight:800;">🔥 Event (${(state.events || []).length})</h2>
        <div style="font-size:0.82rem; color:var(--text-muted);">Kelola jadwal, nominal pendaftaran, lokasi, dan kontak penyelenggara event.</div>
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:8px;">
        <button class="btn btn-sm" id="btnEventsBackHome" type="button">← Beranda</button>
        <button class="btn btn-primary btn-sm" id="btnEventsCreateNew" type="button">+ Buat Event Baru</button>
      </div>
    </div>

    ${
      (state.events || []).length === 0
        ? `<div class="card empty-state">
            <p style="font-weight:700; margin-bottom:8px;">Belum ada event dibuat.</p>
            <button class="btn btn-primary" id="btnEmptyCommunityEventCreate" type="button">+ Buat Event Baru</button>
          </div>`
        : `<div class="grid grid-2">${communityCards}</div>`
    }
  `;
}

function bindEventsView() {
  document.getElementById('btnEventsBackHome')?.addEventListener('click', navigateToHome);
  document.getElementById('btnEventsCreateNew')?.addEventListener('click', () => openCreateEventModal());
  document.getElementById('btnEmptyCommunityEventCreate')?.addEventListener('click', () => openCreateEventModal());
  document.querySelectorAll('[data-open-event]').forEach((card) => {
    card.addEventListener('click', () => openEventDetailModal(Number(card.dataset.openEvent)));
  });
}

async function loadEventsView(opts = {}) {
  const safeOpts = opts && !(opts instanceof Event) ? opts : {};
  disconnectTournamentRealtime();
  const eRes = await api('/api/community-events').catch(() => ({ events: [] }));
  state.events = eRes.events || [];
  state.bundle = null;
  state.publicMode = false;
  state.view = 'events';
  updateViewHistory('events', {}, safeOpts);
  render();
}

function openShareAppModal() {
  const appUrl = getShareOrigin();
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">📲 Bagikan App PubEvent</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <p style="margin-top:0; font-size:0.86rem; color:var(--text-muted);">
        Bagikan link aplikasi PubEvent ke panitia, pelatih, atau penonton agar bisa dibuka lewat browser, Android, maupun iPhone:
      </p>
      <div class="field">
        <label>Link Aplikasi PubEvent</label>
        <div style="display:flex; gap:6px;">
          <input class="input" id="shareAppUrlInput" value="${esc(appUrl)}" readonly />
          <button class="btn btn-primary btn-sm" id="btnCopyAppShareUrl" type="button">Salin</button>
        </div>
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:8px; margin-top:12px;">
        <button class="btn btn-primary" id="btnNativeShareApp" type="button" style="flex:1;">📤 Bagikan Link</button>
        <a class="btn" href="/PubEvent.apk" style="flex:1;">🤖 Unduh APK</a>
        <a class="btn" href="/PubEvent.mobileconfig" style="flex:1;">🍏 Unduh iOS</a>
      </div>
    </div>
  `);
  document.getElementById('btnCopyAppShareUrl')?.addEventListener('click', () => {
    copyTextSafe(appUrl);
    showToast(`Link aplikasi disalin: ${appUrl}`);
  });
  document.getElementById('btnNativeShareApp')?.addEventListener('click', async () => {
    if (navigator.share) {
      try {
        await navigator.share({
          title: 'PubEvent — Manajemen Turnamen & Liga',
          text: 'Kelola jadwal, klasemen, skor langsung, dan bagan turnamen olahraga di PubEvent:',
          url: appUrl,
        });
        return;
      } catch (_) {}
    }
    copyTextSafe(appUrl);
    showToast(`Link aplikasi disalin: ${appUrl}`);
  });
}

function openAboutModal() {
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">ℹ️ Tentang Kami</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <div style="display:flex; align-items:center; gap:12px; margin-bottom:14px;">
        <img src="/icon.svg" alt="PubEvent" style="width:52px; height:52px; border-radius:14px; flex-shrink:0;" />
        <div>
          <div style="font-size:1.1rem; font-weight:800;">PubEvent v1.0.0</div>
          <div style="font-size:0.82rem; color:var(--text-muted);">Manajemen Turnamen &amp; Liga Olahraga</div>
        </div>
      </div>
      <p style="font-size:0.88rem; line-height:1.55; margin:0 0 12px;">
        <strong>PubEvent</strong> adalah aplikasi manajemen turnamen olahraga serbaguna untuk mengelola Liga, Fase Grup + Gugur, dan Sistem Gugur secara real-time lintas browser, Android, dan iPhone.
      </p>
      <div class="card" style="background:var(--surface-2); padding:12px; font-size:0.84rem; margin-bottom:14px;">
        <div><strong>Fitur Utama:</strong> Jadwal otomatis, klasemen &amp; head-to-head, bagan gugur, skor LIVE, statistik top skor &amp; kartu, voting penonton, serta ekspor kartu PNG/CSV.</div>
        <div style="margin-top:8px; color:var(--primary); font-weight:700; line-height:1.5;">Thanks to Allah Ta'ala telah memudahkan dalam pembuatan aplikasi ini yang kerjakan oleh H Rudi owner Publisher Photosport di markas besar Andrety Studio.</div>
      </div>
      <button class="btn btn-primary" data-close-modal type="button" style="width:100%;">Tutup</button>
    </div>
  `);
}

function openBookingFgModal() {
  const waNumber = '+6289654291381';
  const waText = encodeURIComponent('Halo Publisher Photosport, saya ingin booking FG untuk dokumentasi event/turnamen.');
  const waLink = `https://wa.me/6289654291381?text=${waText}`;
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">📸 Booking FG Publisher</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <p style="margin-top:0; font-size:0.88rem; color:var(--text-muted);">
        Ingin booking jasa Fotografer <strong>Publisher Photosport</strong> untuk liputan turnamen atau event olahraga Anda? Hubungi langsung lewat WhatsApp:
      </p>
      <div class="card" style="background:var(--surface-2); padding:12px; margin-bottom:14px;">
        <div style="font-size:0.78rem; color:var(--text-muted); font-weight:700;">Publisher Photosport · WhatsApp</div>
        <div style="font-size:1.12rem; font-weight:800; margin-top:2px;">${waNumber}</div>
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:8px;">
        <a class="btn btn-primary" href="${waLink}" target="_blank" rel="noopener noreferrer" style="flex:1;">💬 Chat WhatsApp</a>
        <button class="btn" id="btnCopyBookingFgWa" type="button" style="flex:1;">📋 Salin Nomor</button>
      </div>
    </div>
  `);
  document.getElementById('btnCopyBookingFgWa')?.addEventListener('click', () => {
    copyTextSafe(waNumber);
    showToast(`Nomor WhatsApp disalin: ${waNumber}`);
  });
}

function openContactModal() {
  const waNumber = '+6289654291381';
  const waLink = 'https://wa.me/6289654291381';
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">📞 Hubungi Kami</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <p style="margin-top:0; font-size:0.88rem; color:var(--text-muted);">
        Butuh bantuan, saran, atau dukungan penggunaan aplikasi PubEvent? Hubungi kami melalui WhatsApp:
      </p>
      <div class="card" style="background:var(--surface-2); padding:12px; margin-bottom:14px;">
        <div style="font-size:0.78rem; color:var(--text-muted); font-weight:700;">No. HP / WhatsApp</div>
        <div style="font-size:1.12rem; font-weight:800; margin-top:2px;">${waNumber}</div>
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:8px;">
        <a class="btn btn-primary" href="${waLink}" target="_blank" rel="noopener noreferrer" style="flex:1;">💬 Chat WhatsApp</a>
        <button class="btn" id="btnCopyContactWa" type="button" style="flex:1;">📋 Salin Nomor</button>
      </div>
    </div>
  `);
  document.getElementById('btnCopyContactWa')?.addEventListener('click', () => {
    copyTextSafe(waNumber);
    showToast(`Nomor WhatsApp disalin: ${waNumber}`);
  });
}

function openSupportModal() {
  const briAccount = '765601005973501';
  const briName = 'RUDI HARYANTO';
  const danaNumber = '089654291381';
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">💝 Support Kami</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <p style="margin-top:0; font-size:0.88rem; color:var(--text-muted);">
        Dukung pengembangan &amp; operasional server PubEvent 24 jam melalui pilihan transfer berikut:
      </p>
      <div class="card" style="background:var(--surface-2); padding:14px; margin-bottom:10px; border:1px solid var(--border);">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:6px;">
          <span style="font-size:0.82rem; font-weight:800; color:var(--primary);">🏦 Transfer Bank BRI</span>
          <button class="btn btn-primary btn-sm" id="btnCopyBriAccount" type="button">📋 Salin</button>
        </div>
        <div style="font-size:1.18rem; font-weight:800; letter-spacing:0.03em;">${briAccount}</div>
        <div style="font-size:0.84rem; font-weight:700; color:var(--text-muted); margin-top:2px;">a.n. ${briName}</div>
      </div>
      <div class="card" style="background:var(--surface-2); padding:14px; margin-bottom:14px; border:1px solid var(--border);">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:6px;">
          <span style="font-size:0.82rem; font-weight:800; color:var(--primary);">💳 Transfer DANA</span>
          <button class="btn btn-primary btn-sm" id="btnCopyDanaNumber" type="button">📋 Salin</button>
        </div>
        <div style="font-size:1.18rem; font-weight:800; letter-spacing:0.03em;">${danaNumber}</div>
      </div>
      <button class="btn" data-close-modal type="button" style="width:100%;">Tutup</button>
    </div>
  `);
  document.getElementById('btnCopyBriAccount')?.addEventListener('click', () => {
    copyTextSafe(briAccount);
    showToast(`No. Rekening BRI disalin: ${briAccount}`);
  });
  document.getElementById('btnCopyDanaNumber')?.addEventListener('click', () => {
    copyTextSafe(danaNumber);
    showToast(`No. DANA disalin: ${danaNumber}`);
  });
}

function renderHomeView() {
  const cards = renderTournamentCards(state.tournaments);

  const isStandaloneMode = () =>
    (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
    window.navigator.standalone === true;

  const installBtnHtml =
    window.PubEventNative || isStandaloneMode()
      ? ''
      : `<div class="hero-install-row">
           <a class="btn btn-outline-white" id="heroDownloadApkBtn" href="/PubEvent.apk">📲 Unduh &amp; Instal APK</a>
           <a class="btn btn-outline-white" id="heroDownloadIosBtn" href="/PubEvent.mobileconfig">📲 Unduh &amp; Instal iOS</a>
         </div>`;

  return `
    <section class="hero">
      <div>
        <h1>Kelola Turnamen Olahraga dalam Genggaman Anda</h1>
        <p>Buat jadwal otomatis Liga, Fase Grup + Gugur, atau Sistem Gugur. Klasemen, head-to-head, top skor, kartu kuning/merah, hingga klasemen siap dibagikan.</p>
      </div>
      <div class="hero-actions">
        <button class="btn btn-white hero-create-btn" id="heroCreateBtn" type="button">+ Buat Turnamen Baru</button>
        <button class="btn btn-white hero-event-btn" id="heroCreateEventBtn" type="button">+ Buat Event Baru</button>
        ${installBtnHtml}
      </div>
    </section>

    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
      <h2 style="margin:0; font-size:1.1rem; font-weight:800;">Turnamen (${state.tournaments.length})</h2>
    </div>

    ${
      state.tournaments.length === 0
        ? `<div class="card empty-state">
            <p style="font-size:1rem; font-weight:700; margin-bottom:8px;">Belum ada turnamen</p>
            <p>Klik tombol <strong>+ Buat Turnamen Baru</strong> untuk memulai liga atau kejuaraan pertama Anda.</p>
          </div>`
        : `<div class="grid grid-2">${cards}</div>`
    }

    <div style="display:flex; justify-content:space-between; align-items:center; margin:20px 0 12px;">
      <h2 style="margin:0; font-size:1.1rem; font-weight:800;">Event (${(state.events || []).length})</h2>
    </div>

    ${
      (state.events || []).length === 0
        ? `<div class="card empty-state">
            <p style="font-size:1rem; font-weight:700; margin-bottom:8px;">Belum ada event</p>
            <p>Klik tombol <strong>+ Buat Event Baru</strong> di atas untuk mempublikasikan event olahraga Anda.</p>
          </div>`
        : `<div class="grid grid-2">${(state.events || []).map((ev) => renderCommunityEventCard(ev)).join('')}</div>`
    }
  `;
}

function bindHomeEvents() {
  document.getElementById('heroCreateBtn')?.addEventListener('click', openCreateTournamentModal);
  document.getElementById('heroCreateEventBtn')?.addEventListener('click', () => openCreateEventModal());
  document.getElementById('heroDownloadApkBtn')?.addEventListener('click', () => {
    showToast('Mengunduh PubEvent.apk...');
  });
  document.getElementById('heroDownloadIosBtn')?.addEventListener('click', () => {
    showToast('Mengunduh PubEvent.mobileconfig...');
  });
  document.querySelectorAll('[data-open-event]').forEach((card) => {
    card.addEventListener('click', () => openEventDetailModal(Number(card.dataset.openEvent)));
  });
  document.querySelectorAll('[data-open-tournament]').forEach((card) => {
    card.addEventListener('click', () => loadTournament(Number(card.dataset.openTournament)));
  });
}

function renderTournamentView() {
  const { tournament, teams, matches } = state.bundle;
  const playableMatches = matches.filter((m) => m.status !== 'bye');
  const finishedCount = playableMatches.filter((m) => m.status === 'finished').length;
  const liveCount = playableMatches.filter((m) => m.status === 'live').length;

  const canShowBracket = tournament.format === 'knockout' || tournament.format === 'group_knockout';
  const canShowStandings = tournament.format === 'league' || tournament.format === 'group_knockout';
  const pendingRegs = (state.bundle.registrations || []).filter((r) => r.status === 'pending').length;

  const editable = isEditable();
  const isViewer = !editable;

  let tabBody = '';
  if (state.activeTab === 'matches') tabBody = renderMatchesTab();
  else if (state.activeTab === 'standings') tabBody = renderStandingsTab();
  else if (state.activeTab === 'bracket') tabBody = renderBracketTab();
  else if (state.activeTab === 'stats') tabBody = renderStatsTab();
  else if (state.activeTab === 'polls') tabBody = renderPollsTab();
  else tabBody = renderTeamsSettingsTab();

  return `
    ${
      !state.bundle.is_admin && !state.bundle.tournament.has_pin && !state.publicCodeLock
        ? `<div class="card" style="margin-bottom:14px; border-color:var(--primary); background:var(--primary-soft); display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:10px;">
            <span style="font-size:0.86rem; font-weight:600;">Turnamen ini belum memiliki PIN Pembuat. Tetapkan PIN agar hanya Anda yang bisa mengedit skor &amp; jadwal.</span>
            <button class="btn btn-primary btn-sm" id="btnClaimPinBanner" type="button">🔐 Atur PIN Pembuat</button>
          </div>`
        : ''
    }
    <div class="tour-header">
      <div>
        <div style="display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin-bottom:6px;">
          <span class="badge badge-green">${esc(tournament.sport)}</span>
          <span class="badge">${esc(FORMAT_LABELS[tournament.format] || tournament.format)}</span>
          ${liveCount > 0 ? `<span class="badge badge-live"><span class="live-dot"></span>${liveCount} Sedang Berlangsung</span>` : ''}
          ${isViewer ? `<span class="badge">👁️ Mode Penonton (Hanya Baca)</span>` : `<span class="badge badge-green">🔓 Mode Pembuat</span>`}
        </div>
        <h1 style="margin:0; font-size:1.45rem; font-weight:800;">${esc(tournament.name)}</h1>
        <div class="tour-meta" style="margin-top:6px;">
          <span>👥 ${teams.length} Tim</span>
          <span>📅 ${finishedCount}/${playableMatches.length} Laga Selesai</span>
          ${tournament.location ? `<span>📍 ${esc(tournament.location)}</span>` : ''}
          ${tournament.organizer ? `<span>🏅 ${esc(tournament.organizer)}</span>` : ''}
        </div>
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:8px;">
        ${tournament.registration_open ? `<button class="btn btn-sm" id="btnOpenSelfRegister" type="button">📝 Daftar Tim</button>` : ''}
        ${editable ? `<button class="btn btn-primary btn-sm" id="btnRegenerateFixtures" type="button">🔄 Generate Jadwal</button>` : ''}
      </div>
    </div>

    <div class="tabs-bar">
      <button class="tab-btn ${state.activeTab === 'matches' ? 'active' : ''}" data-tab="matches" type="button">📅 Jadwal & Skor</button>
      ${canShowStandings ? `<button class="tab-btn ${state.activeTab === 'standings' ? 'active' : ''}" data-tab="standings" type="button">📊 Klasemen</button>` : ''}
      ${canShowBracket ? `<button class="tab-btn ${state.activeTab === 'bracket' ? 'active' : ''}" data-tab="bracket" type="button">🏆 Bagan Gugur</button>` : ''}
      <button class="tab-btn ${state.activeTab === 'stats' ? 'active' : ''}" data-tab="stats" type="button">⚽ Statistik Pemain</button>
      <button class="tab-btn ${state.activeTab === 'polls' ? 'active' : ''}" data-tab="polls" type="button">🗳️ Voting${(state.bundle.polls || []).length ? ` (${state.bundle.polls.length})` : ''}</button>
      <button class="tab-btn ${state.activeTab === 'teams' ? 'active' : ''}" data-tab="teams" type="button">⚙️ Tim & Pengaturan${editable && pendingRegs > 0 ? ` <span class="badge badge-live">${pendingRegs}</span>` : ''}</button>
    </div>

    ${tabBody}
  `;
}

function renderMatchesTab() {
  const { matches, tournament } = state.bundle;
  const nonBye = matches.filter((m) => m.status !== 'bye');
  if (nonBye.length === 0) {
    return `
      <div class="card empty-state">
        <p style="font-weight:700; margin-bottom:8px;">Belum ada jadwal pertandingan.</p>
        <p>Tambahkan minimal 2 tim di tab <strong>Tim & Pengaturan</strong>, lalu klik <strong>Generate Jadwal</strong>.</p>
        ${isEditable() ? `<button class="btn btn-primary" id="emptyGenBtn" type="button">🔄 Generate Jadwal Sekarang</button>` : ''}
      </div>
    `;
  }

  const groups = Array.from(new Set(nonBye.map((m) => m.group_name).filter(Boolean))).sort();
  const filtered = nonBye.filter((m) => {
    if (state.matchFilter !== 'all' && m.status !== state.matchFilter) return false;
    if (state.groupFilter !== 'all' && m.group_name !== state.groupFilter) return false;
    return true;
  });

  // Group matches by round_label or stage
  const groupedSections = new Map();
  for (const m of filtered) {
    const key = m.round_label || `Pekan ${m.round_number}`;
    if (!groupedSections.has(key)) groupedSections.set(key, []);
    groupedSections.get(key).push(m);
  }

  let sectionsHtml = '';
  for (const [label, list] of groupedSections.entries()) {
    const cards = list.map((m) => renderMatchCard(m)).join('');
    sectionsHtml += `
      <div style="margin-bottom:18px;">
        <div style="font-size:0.84rem; font-weight:800; color:var(--text-muted); text-transform:uppercase; letter-spacing:0.04em; margin-bottom:8px;">
          ${esc(label)}
        </div>
        <div class="grid grid-2">${cards}</div>
      </div>
    `;
  }

  return `
    <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:10px; margin-bottom:12px;">
      <div class="pills" style="margin-bottom:0;">
        ${['all', 'live', 'scheduled', 'finished']
          .map((f) => {
            const labels = { all: 'Semua', live: '🔴 Live', scheduled: 'Terjadwal', finished: 'Selesai' };
            return `<button class="pill ${state.matchFilter === f ? 'active' : ''}" data-match-filter="${f}" type="button">${labels[f]}</button>`;
          })
          .join('')}
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:6px;">
        ${isEditable() ? `<button class="btn btn-sm" id="btnAutoSchedule" type="button">🗓️ Atur Jam & Lapangan</button>` : ''}
        <a class="btn btn-sm" href="/api/tournaments/${tournament.id}/export?type=matches" download>📥 CSV</a>
        <button class="btn btn-sm" data-print-page type="button">🖨️ Cetak / PDF</button>
      </div>
    </div>
    ${
      groups.length > 0 && tournament.format === 'group_knockout'
        ? `<div class="pills">
            <button class="pill ${state.groupFilter === 'all' ? 'active' : ''}" data-group-filter="all" type="button">Semua Grup</button>
            ${groups.map((g) => `<button class="pill ${state.groupFilter === g ? 'active' : ''}" data-group-filter="${esc(g)}" type="button">${esc(g)}</button>`).join('')}
          </div>`
        : ''
    }
    ${sectionsHtml || `<div class="card empty-state">Tidak ada pertandingan pada filter ini.</div>`}
  `;
}

function renderMatchCard(m) {
  const isLive = m.status === 'live';
  const isFinished = m.status === 'finished';
  const scoreDisplay =
    isLive || isFinished
      ? `${m.home_score ?? 0} - ${m.away_score ?? 0}`
      : 'VS';
  const penDisplay =
    m.home_penalty !== null && m.away_penalty !== null
      ? `<div style="font-size:0.68rem; color:var(--text-muted); margin-top:2px;">Pen (${m.home_penalty}-${m.away_penalty})</div>`
      : '';

  const allEvents = m.events || [];
  const homeTeamLabel = m.home_team?.name || m.home_team?.short_name || 'Tuan Rumah';
  const awayTeamLabel = m.away_team?.name || m.away_team?.short_name || 'Tamu';
  const homeEvents = allEvents.filter((ev) => ev.team_id === m.home_team_id);
  const awayEvents = allEvents.filter((ev) => ev.team_id !== m.home_team_id);
  const formatMiniEv = (ev) => {
    const meta = EVENT_LABELS[ev.event_type] || { icon: '•' };
    return `<span class="match-event-item">${meta.icon} ${esc(ev.display_player_name || ev.player_name)}${ev.minute ? ` (${ev.minute}')` : ''}</span>`;
  };
  const eventsSummaryHtml =
    allEvents.length > 0
      ? `<div class="match-events-split">
          <div class="match-events-side home">
            ${homeEvents.length > 0 ? `<div class="match-events-team">${esc(homeTeamLabel)}</div>${homeEvents.map(formatMiniEv).join('')}` : ''}
          </div>
          <div class="match-events-side away">
            ${awayEvents.length > 0 ? `<div class="match-events-team">${esc(awayTeamLabel)}</div>${awayEvents.map(formatMiniEv).join('')}` : ''}
          </div>
        </div>`
      : '';

  const secElapsed = getMatchElapsedSeconds(m);
  const timerHtml =
    secElapsed !== null
      ? `<div class="match-timer-row">
          <span class="match-timer-pill ${isMatchClockRunning(m) ? 'running' : isMatchTargetReached(m) ? 'expired' : ''}" data-match-timer="${m.id}">
            ⏱️ ${esc(formatMatchElapsedLabel(m))}
          </span>
        </div>`
      : '';

  return `
    <div class="match-card" data-match-id="${m.id}">
      <div class="match-card-top">
        <span>
          ${m.group_name ? `<strong>${esc(m.group_name)}</strong> · ` : ''}
          ${m.match_date ? esc(m.match_date) : 'Jadwal belum diatur'}
          ${m.match_time ? ` · ${esc(m.match_time)}` : ''}
          ${m.venue ? ` · ${esc(m.venue)}` : ''}
        </span>
        <span class="badge ${isLive ? 'badge-live' : isFinished ? 'badge-green' : ''}">
          ${isLive ? '<span class="live-dot"></span>' : ''}${esc(STATUS_LABELS[m.status] || m.status)}
        </span>
      </div>
      <div class="match-row">
        <div class="match-team home">
          <span class="match-team-name">${esc(m.home_team ? m.home_team.name : 'Menunggu')}</span>
          ${teamBadgeHtml(m.home_team)}
        </div>
        <div class="match-score-box ${isLive ? 'live' : ''}">
          ${scoreDisplay}
          ${penDisplay}
        </div>
        <div class="match-team">
          ${teamBadgeHtml(m.away_team)}
          <span class="match-team-name">${esc(m.away_team ? m.away_team.name : 'Menunggu')}</span>
        </div>
      </div>
      ${timerHtml}
      ${eventsSummaryHtml}
    </div>
  `;
}

function renderStandingsTab() {
  const { standings, tournament } = state.bundle;
  const entries = Object.entries(standings || {});
  if (entries.length === 0) {
    return `<div class="card empty-state">Klasemen hanya tersedia untuk format Liga atau Fase Grup + Gugur.</div>`;
  }

  const advanceN = tournament.format === 'group_knockout' ? Number(tournament.advance_per_group || 2) : 0;

  const tablesHtml = entries
    .map(([groupName, rows]) => {
      const trs = rows
        .map((r) => {
          const qualify = advanceN > 0 && r.position <= advanceN ? 'qualify' : '';
          const formHtml = (r.form || [])
            .map((f) => `<span class="form-pill form-${f}">${f === 'W' ? 'M' : f === 'D' ? 'S' : 'K'}</span>`)
            .join('');
          return `
            <tr class="${qualify}">
              <td><strong>${r.position}</strong></td>
              <td class="col-team">
                <div style="display:flex; align-items:center; gap:8px;">
                  ${teamBadgeHtml({ short_name: r.short_name, color: r.color, name: r.team_name, logo_url: r.logo_url })}
                  <strong>${esc(r.team_name)}</strong>
                </div>
              </td>
              <td>${r.played}</td>
              <td>${r.won}</td>
              <td>${r.drawn}</td>
              <td>${r.lost}</td>
              <td>${r.gf}</td>
              <td>${r.ga}</td>
              <td>${r.gd > 0 ? `+${r.gd}` : r.gd}</td>
              <td><strong style="color:var(--primary); font-size:0.95rem;">${r.points}</strong></td>
              <td><div class="form-dots">${formHtml || '-'}</div></td>
            </tr>
          `;
        })
        .join('');

      return `
        <div style="margin-bottom:20px;">
          <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px; margin-bottom:8px;">
            <h3 style="margin:0; font-size:1rem; font-weight:800;">${esc(groupName)}</h3>
            <button class="btn btn-sm" data-export-standings="${esc(groupName)}" type="button">🖼️ Unduh Kartu PNG</button>
          </div>
          <div class="table-wrap">
            <table class="standings">
              <thead>
                <tr>
                  <th>#</th>
                  <th class="col-team">Tim</th>
                  <th title="Main">M</th>
                  <th title="Menang">W</th>
                  <th title="Seri">S</th>
                  <th title="Kalah">K</th>
                  <th title="Gol Masuk">GM</th>
                  <th title="Gol Kebobolan">GK</th>
                  <th title="Selisih Gol">SG</th>
                  <th title="Poin">Poin</th>
                  <th>5 Laga</th>
                </tr>
              </thead>
              <tbody>${trs}</tbody>
            </table>
          </div>
        </div>
      `;
    })
    .join('');

  return `
    <div style="display:flex; flex-wrap:wrap; justify-content:flex-end; gap:6px; margin-bottom:12px;">
      <a class="btn btn-sm" href="/api/tournaments/${tournament.id}/export?type=standings" download>📥 Ekspor Klasemen CSV</a>
      <button class="btn btn-sm" data-print-page type="button">🖨️ Cetak / PDF</button>
    </div>
    ${tablesHtml}
    <div class="card" style="font-size:0.8rem; color:var(--text-muted);">
      <strong>Aturan Penentuan Peringkat (Tie-Breaker):</strong>
      Poin (Menang ${tournament.points_win}, Seri ${tournament.points_draw}, Kalah ${tournament.points_loss}) → Head-to-Head → Selisih Gol → Gol Masuk → Jumlah Menang.
      ${advanceN > 0 ? `<br><span style="color:var(--primary); font-weight:700;">Garis hijau:</span> Zona lolos ke Babak Gugur (${advanceN} tim teratas per grup).` : ''}
    </div>
  `;
}

function renderBracketTab() {
  const { matches, tournament } = state.bundle;
  const koMatches = matches.filter((m) => m.stage === 'knockout' || m.stage === 'third_place');
  if (koMatches.length === 0) {
    return `<div class="card empty-state">Bagan sistem gugur belum dibuat. Klik <strong>Generate Jadwal</strong> terlebih dahulu.</div>`;
  }

  const roundsMap = new Map();
  for (const m of koMatches) {
    const rKey = m.stage === 'third_place' ? 'third_place' : m.round_number;
    if (!roundsMap.has(rKey)) {
      roundsMap.set(rKey, { label: m.round_label, items: [] });
    }
    roundsMap.get(rKey).items.push(m);
  }

  const colsHtml = Array.from(roundsMap.values())
    .map((round) => {
      const boxes = round.items
        .map((m) => {
          const hw = m.winner_team_id && m.winner_team_id === m.home_team_id ? 'winner' : '';
          const aw = m.winner_team_id && m.winner_team_id === m.away_team_id ? 'winner' : '';
          const hs = m.status === 'bye' ? (m.home_team ? 'BYE' : '-') : m.home_score ?? '-';
          const as = m.status === 'bye' ? (m.away_team ? 'BYE' : '-') : m.away_score ?? '-';
          const hPen = m.home_penalty !== null ? ` (${m.home_penalty})` : '';
          const aPen = m.away_penalty !== null ? ` (${m.away_penalty})` : '';
          return `
            <div class="bracket-match" data-match-id="${m.id}">
              <div class="bracket-slot ${hw}">
                <div class="bracket-slot-team">
                  ${teamBadgeHtml(m.home_team)}
                  <span class="bracket-slot-name">${esc(m.home_team ? m.home_team.name : m.status === 'bye' ? '—' : 'Menunggu')}</span>
                </div>
                <span class="bracket-slot-score">${hs}${hPen}</span>
              </div>
              <div class="bracket-slot ${aw}">
                <div class="bracket-slot-team">
                  ${teamBadgeHtml(m.away_team)}
                  <span class="bracket-slot-name">${esc(m.away_team ? m.away_team.name : m.status === 'bye' ? '—' : 'Menunggu')}</span>
                </div>
                <span class="bracket-slot-score">${as}${aPen}</span>
              </div>
            </div>
          `;
        })
        .join('');
      return `
        <div class="bracket-round">
          <div class="bracket-round-title">${esc(round.label)}</div>
          ${boxes}
        </div>
      `;
    })
    .join('');

  return `
    ${
      tournament.format === 'group_knockout' && isEditable()
        ? `<div class="card" style="margin-bottom:14px; display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:10px;">
            <span style="font-size:0.86rem;">Tim lolos fase grup otomatis terisi saat semua laga grup selesai, atau klik perbarui manual:</span>
            <button class="btn btn-primary btn-sm" id="btnAdvanceKnockout" type="button">⚡ Perbarui Bagan dari Klasemen Grup</button>
          </div>`
        : ''
    }
    <div class="bracket-scroll">
      <div class="bracket-grid">${colsHtml}</div>
    </div>
  `;
}

function renderStatsTab() {
  const stats = state.bundle.player_stats || [];
  let list = [...stats];
  if (state.statTab === 'goals') list = list.filter((p) => p.goals > 0).sort((a, b) => b.goals - a.goals);
  else if (state.statTab === 'assists') list = list.filter((p) => p.assists > 0).sort((a, b) => b.assists - a.assists);
  else if (state.statTab === 'cards')
    list = list
      .filter((p) => p.yellow_cards > 0 || p.red_cards > 0)
      .sort((a, b) => b.red_cards * 3 + b.yellow_cards - (a.red_cards * 3 + a.yellow_cards));
  else if (state.statTab === 'mvp') list = list.filter((p) => p.mvp > 0).sort((a, b) => b.mvp - a.mvp);

  const rowsHtml = list
    .map((p, idx) => {
      let metric = '';
      if (state.statTab === 'goals') metric = `<strong>${p.goals}</strong> Gol`;
      else if (state.statTab === 'assists') metric = `<strong>${p.assists}</strong> Assist`;
      else if (state.statTab === 'cards') metric = `🟨 ${p.yellow_cards} · 🟥 ${p.red_cards}`;
      else metric = `⭐ ${p.mvp}`;

      return `
        <tr>
          <td><strong>${idx + 1}</strong></td>
          <td class="col-team">
            <strong>${esc(p.player_name)}</strong>
            ${p.number !== null && p.number !== undefined ? `<span class="badge" style="margin-left:6px;">#${p.number}</span>` : ''}
          </td>
          <td class="col-team">
            <div style="display:flex; align-items:center; gap:6px;">
              ${teamBadgeHtml({ short_name: p.team_short, color: p.team_color, name: p.team_name, logo_url: p.team_logo })}
              <span>${esc(p.team_name)}</span>
            </div>
          </td>
          <td>${metric}</td>
        </tr>
      `;
    })
    .join('');

  return `
    <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px; margin-bottom:12px;">
      <div class="pills" style="margin-bottom:0;">
        <button class="pill ${state.statTab === 'goals' ? 'active' : ''}" data-stat-tab="goals" type="button">⚽ Top Skor</button>
        <button class="pill ${state.statTab === 'assists' ? 'active' : ''}" data-stat-tab="assists" type="button">🎯 Top Assist</button>
        <button class="pill ${state.statTab === 'cards' ? 'active' : ''}" data-stat-tab="cards" type="button">🟨 Disiplin (Kartu)</button>
        <button class="pill ${state.statTab === 'mvp' ? 'active' : ''}" data-stat-tab="mvp" type="button">⭐ MVP</button>
      </div>
      <div style="display:flex; gap:6px;">
        <a class="btn btn-sm" href="/api/tournaments/${state.bundle.tournament.id}/export?type=stats" download>📥 Ekspor CSV</a>
        <button class="btn btn-sm" data-print-page type="button">🖨️ Cetak / PDF</button>
      </div>
    </div>
    ${
      list.length === 0
        ? `<div class="card empty-state">Belum ada catatan statistik pemain pada kategori ini. Ketuk pertandingan di tab Jadwal untuk mencatat gol, assist, atau kartu.</div>`
        : `<div class="table-wrap">
            <table class="standings">
              <thead>
                <tr>
                  <th>#</th>
                  <th class="col-team">Pemain</th>
                  <th class="col-team">Tim</th>
                  <th>Statistik</th>
                </tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>`
    }
  `;
}

function renderPollsTab() {
  const polls = state.bundle.polls || [];
  const votedMap = getVotedPollsMap();

  const pollsHtml = polls
    .map((poll) => {
      const userChoice = votedMap[poll.id];
      const total = poll.total_votes || 0;
      const optionsHtml = (poll.options || [])
        .map((opt) => {
          const pct = total > 0 ? Math.round((opt.votes / total) * 100) : 0;
          const isChosen = userChoice === opt.id;
          return `
            <div class="poll-option" data-vote-poll="${poll.id}" data-vote-opt="${opt.id}" style="${isChosen ? 'border-color:var(--primary); border-width:2px;' : ''}">
              <div class="poll-option-bar" style="width:${pct}%; background:${esc(opt.color || '#10b981')};"></div>
              <div class="poll-option-content">
                <span>${isChosen ? '✅ ' : ''}${esc(opt.label)}</span>
              </div>
              <div class="poll-option-pct">${pct}% (${opt.votes})</div>
            </div>
          `;
        })
        .join('');

      return `
        <div class="card">
          <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:flex-start; gap:8px; margin-bottom:10px;">
            <div>
              <h3 style="margin:0; font-size:1.02rem; font-weight:800;">${esc(poll.title)}</h3>
              <div style="font-size:0.78rem; color:var(--text-muted); margin-top:3px;">
                Total suara: <strong>${total}</strong> · ${poll.is_open ? '<span style="color:var(--primary); font-weight:700;">Voting Dibuka</span>' : 'Voting Ditutup'}
                ${userChoice ? ' · Anda sudah memilih' : ''}
              </div>
            </div>
            ${
              isEditable()
                ? `<div style="display:flex; gap:6px;">
                    <button class="btn btn-sm" data-toggle-poll="${poll.id}" data-poll-open="${poll.is_open ? 0 : 1}" type="button">${poll.is_open ? 'Tutup' : 'Buka'}</button>
                    <button class="btn btn-sm" data-del-poll="${poll.id}" type="button">🗑️</button>
                  </div>`
                : ''
            }
          </div>
          <div>${optionsHtml}</div>
        </div>
      `;
    })
    .join('');

  return `
    ${
      isEditable()
        ? `<div class="card" style="margin-bottom:14px; display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:10px;">
            <span style="font-size:0.86rem; font-weight:700;">Buat Polling Penonton Cepat:</span>
            <div style="display:flex; flex-wrap:wrap; gap:6px;">
              <button class="btn btn-sm btn-primary" id="btnQuickPollTeam" type="button">⭐ Tim Favorit</button>
              <button class="btn btn-sm btn-primary" id="btnQuickPollMvp" type="button">🏆 Pemain Terbaik (MVP)</button>
              <button class="btn btn-sm" id="btnCreateCustomPoll" type="button">➕ Polling Kustom</button>
            </div>
          </div>`
        : ''
    }
    ${
      polls.length === 0
        ? `<div class="card empty-state">Belum ada polling penonton. ${isEditable() ? 'Klik tombol di atas untuk membuat polling Tim Favorit atau MVP!' : ''}</div>`
        : `<div class="grid grid-2">${pollsHtml}</div>`
    }
  `;
}

function renderTeamsSettingsTab() {
  const { tournament, teams } = state.bundle;
  const groupNames = tournament.format === 'group_knockout'
    ? Array.from({ length: Math.max(2, Math.min(8, Number(tournament.num_groups || 2))) }, (_, i) => `Grup ${String.fromCharCode(65 + i)}`)
    : [];
  const teamCards = teams
    .map((t) => {
      const playersHtml = (t.players || [])
        .map(
          (p) => `
          <div style="display:flex; justify-content:space-between; align-items:center; padding:5px 0; border-bottom:1px dashed var(--border); font-size:0.84rem;">
            <span>${p.number ? `<strong>#${p.number}</strong> ` : ''}${esc(p.name)} ${p.position ? `<span style="color:var(--text-muted)">(${esc(p.position)})</span>` : ''}</span>
            ${isEditable() ? `<button class="btn btn-ghost btn-sm" data-del-player="${p.id}" type="button">✕</button>` : ''}
          </div>
        `
        )
        .join('');

      return `
        <div class="card">
          <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px; margin-bottom:10px;">
            <div style="display:flex; align-items:center; gap:8px; min-width:0;">
              ${teamBadgeHtml(t)}
              <div>
                <div style="font-weight:800;">${esc(t.name)}</div>
                <div style="font-size:0.75rem; color:var(--text-muted);">
                  ${t.group_name ? `${esc(t.group_name)} · ` : ''}${(t.players || []).length} Pemain
                  ${t.coach ? ` · Pelatih: ${esc(t.coach)}` : ''}
                </div>
              </div>
            </div>
            ${
              isEditable()
                ? `<div style="display:flex; flex-wrap:wrap; align-items:center; gap:4px;">
                    ${
                      groupNames.length > 0
                        ? `<select class="input" data-team-group="${t.id}" title="Pindah Grup Tim" style="width:auto; min-width:92px; padding:5px 8px; font-size:0.76rem; font-weight:700;">
                            ${groupNames.map((g) => `<option value="${esc(g)}" ${t.group_name === g ? 'selected' : ''}>${esc(g)}</option>`).join('')}
                          </select>`
                        : ''
                    }
                    <button class="btn btn-sm" data-logo-team="${t.id}" type="button" title="Pasang / Ganti Logo Tim">🖼️ Logo</button>
                    <button class="btn btn-sm" data-add-player-team="${t.id}" type="button">+ Pemain</button>
                    <button class="btn btn-sm" data-del-team="${t.id}" type="button" title="Hapus Tim">🗑️</button>
                  </div>`
                : ''
            }
          </div>
          <div>${playersHtml || `<div style="font-size:0.8rem; color:var(--text-muted);">Belum ada daftar pemain</div>`}</div>
        </div>
      `;
    })
    .join('');

  const regs = state.bundle.registrations || [];
  const pendingRegs = regs.filter((r) => r.status === 'pending');

  const regCards = pendingRegs
    .map((r) => {
      const pNames = (r.players || []).map((p) => `${p.number ? `#${p.number} ` : ''}${p.name}`).join(', ');
      return `
        <div class="card" style="background:var(--surface-2);">
          <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px;">
            <div style="display:flex; align-items:center; gap:8px;">
              ${teamBadgeHtml({ short_name: r.short_name, color: r.color, name: r.team_name })}
              <div>
                <strong>${esc(r.team_name)}</strong>
                <div style="font-size:0.76rem; color:var(--text-muted);">
                  ${r.coach ? `Pelatih: ${esc(r.coach)} · ` : ''}${r.contact ? `Kontak: ${esc(r.contact)} · ` : ''}${(r.players || []).length} Pemain
                </div>
              </div>
            </div>
            <div style="display:flex; gap:6px;">
              <button class="btn btn-primary btn-sm" data-approve-reg="${r.id}" type="button">✅ Setujui</button>
              <button class="btn btn-sm" data-reject-reg="${r.id}" type="button">✕ Tolak</button>
            </div>
          </div>
          ${pNames ? `<div style="font-size:0.78rem; color:var(--text-muted); margin-top:8px;">Skuad: ${esc(pNames)}</div>` : ''}
        </div>
      `;
    })
    .join('');

  return `
    <div class="teams-settings-stack">
      ${
        isEditable()
          ? `<div class="card">
              <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:10px; margin-bottom:10px;">
                <div>
                  <h3 style="margin:0; font-size:1rem; font-weight:800;">Pendaftaran Tim Mandiri (${pendingRegs.length} Menunggu)</h3>
                  <div style="font-size:0.78rem; color:var(--text-muted);">Bagikan link pendaftaran agar tim dan pemain mendaftar sendiri.</div>
                </div>
                <div style="display:flex; flex-wrap:wrap; gap:6px;">
                  <button class="btn btn-sm" id="btnCopyRegisterLink" type="button">🔗 Salin Link Pendaftaran</button>
                  <button class="btn btn-sm" id="btnToggleRegOpen" type="button">${tournament.registration_open ? '🔓 Pendaftaran Dibuka' : '🔒 Pendaftaran Ditutup'}</button>
                </div>
              </div>
              ${pendingRegs.length > 0 ? `<div class="grid">${regCards}</div>` : `<div style="font-size:0.84rem; color:var(--text-muted);">Belum ada pendaftaran baru yang menunggu persetujuan.</div>`}
            </div>`
          : ''
      }

      <div class="card">
        <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:10px; margin-bottom:10px;">
          <h3 style="margin:0; font-size:1rem; font-weight:800;">Daftar Tim (${teams.length})</h3>
          ${
            isEditable()
              ? `<div style="display:flex; flex-wrap:wrap; gap:6px;">
                  ${tournament.format === 'group_knockout' ? `<button class="btn btn-sm" id="btnOpenGroupDraw" type="button">🎲 Undian Grup</button>` : ''}
                  <button class="btn btn-primary btn-sm" id="btnAddTeam" type="button">+ Tambah Tim</button>
                </div>`
              : ''
          }
        </div>
        <div class="grid grid-2">${teamCards || '<div class="empty-state">Belum ada tim terdaftar.</div>'}</div>
      </div>

      <div class="card">
        <h3 style="margin:0 0 8px; font-size:1rem; font-weight:800;">Informasi & Regulasi Turnamen</h3>
        ${tournament.description ? `<p style="margin:0 0 8px; font-size:0.9rem;">${esc(tournament.description)}</p>` : ''}
        <pre style="white-space:pre-wrap; font-family:inherit; margin:0; font-size:0.85rem; color:var(--text-muted);">${esc(tournament.rules_text || 'Belum ada catatan regulasi khusus.')}</pre>
        ${
          isEditable()
            ? `<div style="margin-top:14px; display:flex; flex-wrap:wrap; gap:8px;">
                <button class="btn btn-sm" id="btnEditTournamentInfo" type="button">✏️ Edit Info & Regulasi</button>
                <button class="btn btn-sm" id="btnLogoutAdmin" type="button">🔒 Kunci Akses Pembuat</button>
                <button class="btn btn-danger btn-sm" id="btnDeleteTournament" type="button">🗑️ Hapus Turnamen</button>
              </div>`
            : ''
        }
      </div>
    </div>
  `;
}

function bindTournamentEvents() {
  document.querySelectorAll('[data-tab]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.activeTab = btn.dataset.tab;
      render();
    });
  });

  document.getElementById('btnOpenSelfRegister')?.addEventListener('click', openSelfRegisterModal);
  document.getElementById('btnCopyRegisterLink')?.addEventListener('click', () => {
    const code = state.bundle.tournament.share_code;
    const url = `${getShareOrigin()}/?register=${code}`;
    copyTextSafe(url);
    showToast(`Link pendaftaran disalin: ${url}`);
  });
  document.getElementById('btnToggleRegOpen')?.addEventListener('click', async () => {
    const t = state.bundle.tournament;
    try {
      state.bundle = await api(`/api/tournaments/${t.id}`, {
        method: 'PATCH',
        body: { registration_open: t.registration_open ? 0 : 1 },
      });
      showToast(state.bundle.tournament.registration_open ? 'Pendaftaran dibuka' : 'Pendaftaran ditutup');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });

  document.querySelectorAll('[data-approve-reg]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      try {
        state.bundle = await api(`/api/registrations/${btn.dataset.approveReg}/approve`, { method: 'POST', body: {} });
        showToast('Tim disetujui dan ditambahkan ke turnamen!');
        render();
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.querySelectorAll('[data-reject-reg]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      try {
        state.bundle = await api(`/api/registrations/${btn.dataset.rejectReg}/reject`, { method: 'POST', body: {} });
        showToast('Pendaftaran ditolak');
        render();
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.getElementById('btnAutoSchedule')?.addEventListener('click', openAutoScheduleModal);
  document.getElementById('btnOpenGroupDraw')?.addEventListener('click', openGroupDrawModal);
  document.querySelectorAll('[data-print-page]').forEach((btn) => {
    btn.addEventListener('click', triggerPrintSafe);
  });

  // Polls / Voting handlers
  document.getElementById('btnQuickPollTeam')?.addEventListener('click', async () => {
    try {
      state.bundle = await api(`/api/tournaments/${state.bundle.tournament.id}/polls`, {
        method: 'POST',
        body: { poll_type: 'team', title: 'Pilih Tim Favorit Turnamen' },
      });
      showToast('Polling Tim Favorit dibuat!');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
  document.getElementById('btnQuickPollMvp')?.addEventListener('click', async () => {
    try {
      state.bundle = await api(`/api/tournaments/${state.bundle.tournament.id}/polls`, {
        method: 'POST',
        body: { poll_type: 'player', title: 'Voting Pemain Terbaik (MVP)' },
      });
      showToast('Polling MVP dibuat!');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
  document.getElementById('btnCreateCustomPoll')?.addEventListener('click', openCreatePollModal);

  document.querySelectorAll('[data-vote-poll]').forEach((el) => {
    el.addEventListener('click', async () => {
      const pollId = Number(el.dataset.votePoll);
      const optId = Number(el.dataset.voteOpt);
      try {
        state.bundle = await api(`/api/polls/${pollId}/vote`, {
          method: 'POST',
          body: { option_id: optId, voter_token: getVoterToken() },
        });
        markPollVoted(pollId, optId);
        showToast('Terima kasih! Suara Anda tercatat.');
        render();
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.querySelectorAll('[data-toggle-poll]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      try {
        state.bundle = await api(`/api/polls/${btn.dataset.togglePoll}`, {
          method: 'PATCH',
          body: { is_open: Number(btn.dataset.pollOpen) === 1 },
        });
        render();
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.querySelectorAll('[data-del-poll]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!confirm('Hapus polling ini?')) return;
      try {
        state.bundle = await api(`/api/polls/${btn.dataset.delPoll}`, { method: 'DELETE' });
        showToast('Polling dihapus');
        render();
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.getElementById('btnRegenerateFixtures')?.addEventListener('click', handleGenerateFixtures);
  document.getElementById('emptyGenBtn')?.addEventListener('click', handleGenerateFixtures);

  document.querySelectorAll('[data-match-filter]').forEach((el) => {
    el.addEventListener('click', () => {
      state.matchFilter = el.dataset.matchFilter;
      render();
    });
  });

  document.querySelectorAll('[data-group-filter]').forEach((el) => {
    el.addEventListener('click', () => {
      state.groupFilter = el.dataset.groupFilter;
      render();
    });
  });

  document.querySelectorAll('[data-match-id]').forEach((el) => {
    el.addEventListener('click', () => openMatchModal(Number(el.dataset.matchId)));
  });

  document.querySelectorAll('[data-export-standings]').forEach((el) => {
    el.addEventListener('click', () => exportStandingsPng(el.dataset.exportStandings));
  });

  document.getElementById('btnAdvanceKnockout')?.addEventListener('click', async () => {
    try {
      state.bundle = await api(`/api/tournaments/${state.bundle.tournament.id}/advance-knockout`, { method: 'POST', body: {} });
      showToast('Bagan gugur diperbarui dari klasemen grup!');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });

  document.querySelectorAll('[data-stat-tab]').forEach((el) => {
    el.addEventListener('click', () => {
      state.statTab = el.dataset.statTab;
      render();
    });
  });

  document.getElementById('btnAddTeam')?.addEventListener('click', openAddTeamModal);
  document.querySelectorAll('[data-team-group]').forEach((sel) => {
    sel.addEventListener('change', async () => {
      const teamId = Number(sel.dataset.teamGroup);
      try {
        state.bundle = await api(`/api/teams/${teamId}`, {
          method: 'PATCH',
          body: { group_name: sel.value },
        });
        showToast(`Tim dipindahkan ke ${sel.value}. Klik Generate Jadwal bila jadwal perlu diperbarui.`);
        render();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });
  document.querySelectorAll('[data-logo-team]').forEach((el) => {
    el.addEventListener('click', () => {
      const teamId = Number(el.dataset.logoTeam);
      const picker = document.createElement('input');
      picker.type = 'file';
      picker.accept = 'image/*';
      picker.onchange = async () => {
        const file = picker.files && picker.files[0];
        if (!file) return;
        try {
          const logoUrl = await readImageAsLogoDataUrl(file);
          state.bundle = await api(`/api/teams/${teamId}`, {
            method: 'PATCH',
            body: { logo_url: logoUrl },
          });
          showToast('Logo tim berhasil diperbarui!');
          render();
        } catch (err) {
          showToast(err.message, true);
        }
      };
      picker.click();
    });
  });
  document.querySelectorAll('[data-add-player-team]').forEach((el) => {
    el.addEventListener('click', () => openAddPlayerModal(Number(el.dataset.addPlayerTeam)));
  });
  document.querySelectorAll('[data-del-player]').forEach((el) => {
    el.addEventListener('click', async () => {
      try {
        state.bundle = await api(`/api/players/${el.dataset.delPlayer}`, { method: 'DELETE' });
        showToast('Pemain dihapus');
        render();
      } catch (err) {
        showToast(err.message);
      }
    });
  });
  document.querySelectorAll('[data-del-team]').forEach((el) => {
    el.addEventListener('click', async () => {
      if (!confirm('Hapus tim ini dari turnamen?')) return;
      try {
        state.bundle = await api(`/api/teams/${el.dataset.delTeam}`, { method: 'DELETE' });
        showToast('Tim dihapus');
        render();
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.getElementById('btnClaimPinBanner')?.addEventListener('click', openClaimPinModal);
  document.getElementById('btnLogoutAdmin')?.addEventListener('click', () => {
    clearAdminToken(state.bundle.tournament.id);
    state.bundle.is_admin = false;
    state.publicMode = true;
    showToast('Akses pembuat dikunci (Mode Penonton aktif)');
    render();
  });

  document.getElementById('btnEditTournamentInfo')?.addEventListener('click', openEditInfoModal);
  document.getElementById('btnDeleteTournament')?.addEventListener('click', async () => {
    if (!confirm(`Yakin ingin menghapus turnamen "${state.bundle.tournament.name}"?`)) return;
    try {
      await api(`/api/tournaments/${state.bundle.tournament.id}`, { method: 'DELETE' });
      showToast('Turnamen dihapus');
      await navigateToHome();
    } catch (err) {
      showToast(err.message);
    }
  });
}

async function handleGenerateFixtures() {
  const { tournament, matches } = state.bundle;
  if (matches.length > 0 && !confirm('Membuat ulang jadwal akan mereset skor yang sudah ada. Lanjutkan?')) {
    return;
  }
  try {
    state.bundle = await api(`/api/tournaments/${tournament.id}/generate`, {
      method: 'POST',
      body: { shuffle_teams: true },
    });
    showToast('Jadwal pertandingan berhasil dibuat!');
    state.activeTab = 'matches';
    render();
  } catch (err) {
    showToast(err.message);
  }
}

let modalOnCloseHandler = null;

function closeModal() {
  document.getElementById('modalRoot').innerHTML = '';
  const cb = modalOnCloseHandler;
  modalOnCloseHandler = null;
  if (typeof cb === 'function') cb();
}

function showModal(html, opts = {}) {
  modalOnCloseHandler = typeof opts.onClose === 'function' ? opts.onClose : null;
  const root = document.getElementById('modalRoot');
  const backdropClass = opts.backdropClass ? `modal-backdrop ${opts.backdropClass}` : 'modal-backdrop';
  root.innerHTML = `<div class="${backdropClass}" id="modalBackdrop">${html}</div>`;
  document.getElementById('modalBackdrop').addEventListener('click', (e) => {
    if (e.target.id === 'modalBackdrop') closeModal();
  });
  root.querySelectorAll('[data-close-modal]').forEach((b) => b.addEventListener('click', closeModal));
}

function openCreateEventModal(existingEvent = null) {
  const sportOptions = Object.keys(state.sports).length
    ? Object.keys(state.sports)
    : ['Futsal', 'Sepak Bola', 'Mini Soccer', 'Bola Basket', 'Bola Voli', 'Bulu Tangkis', 'E-Sports'];
  const isEdit = Boolean(existingEvent);
  const rawTime = String(existingEvent ? existingEvent.event_time || '' : '').trim();
  const timeMatch = rawTime.match(/^(\d{1,2}):(\d{2})/);
  const initHour = timeMatch ? timeMatch[1].padStart(2, '0') : '19';
  const initMin = timeMatch ? timeMatch[2].padStart(2, '0') : '00';
  const hourOptions = Array.from({ length: 24 }, (_, i) => {
    const v = String(i).padStart(2, '0');
    return `<option value="${v}" ${v === initHour ? 'selected' : ''}>${v}</option>`;
  }).join('');
  const minOptions = Array.from({ length: 60 }, (_, i) => {
    const v = String(i).padStart(2, '0');
    return `<option value="${v}" ${v === initMin ? 'selected' : ''}>${v}</option>`;
  }).join('');
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">${isEdit ? 'Edit Event' : '+ Buat Event Baru'}</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <form id="createCommunityEventForm">
        <div class="field">
          <label>Nama Event</label>
          <input class="input" name="name" value="${esc(existingEvent ? existingEvent.name : '')}" placeholder="Contoh: Fun Match &amp; Liga Ramadhan 2026" required />
        </div>
        <div class="form-row">
          <div class="field">
            <label>Tanggal, Bulan, Tahun</label>
            <input class="input" type="date" name="event_date" value="${esc(existingEvent ? existingEvent.event_date : '')}" required />
          </div>
          <div class="field">
            <label>Waktu (WIB)</label>
            <div style="display:flex; align-items:center; gap:6px;">
              <select class="input" name="event_hour" aria-label="Jam WIB" style="flex:1; min-width:0;" required>
                ${hourOptions}
              </select>
              <span style="font-weight:800;">:</span>
              <select class="input" name="event_minute" aria-label="Menit WIB" style="flex:1; min-width:0;" required>
                ${minOptions}
              </select>
              <span class="badge badge-green" style="flex-shrink:0;">WIB</span>
            </div>
          </div>
        </div>
        <div class="field">
          <label>Nominal Pendaftaran</label>
          <input class="input" name="registration_fee" value="${esc(existingEvent ? existingEvent.registration_fee : '')}" placeholder="Contoh: Rp 150.000 atau Gratis" />
        </div>
        <div class="form-row">
          <div class="field">
            <label>Cabang Olahraga</label>
            <select class="input" name="sport">
              ${sportOptions.map((s) => `<option value="${esc(s)}" ${existingEvent && existingEvent.sport === s ? 'selected' : ''}>${esc(s)}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label>Lokasi</label>
            <input class="input" name="location" value="${esc(existingEvent ? existingEvent.location : '')}" placeholder="GOR / Lapangan..." required />
          </div>
        </div>
        <div class="form-row">
          <div class="field">
            <label>Penyelenggara</label>
            <input class="input" name="organizer" value="${esc(existingEvent ? existingEvent.organizer : '')}" placeholder="Nama Panitia / Komunitas" required />
          </div>
          <div class="field">
            <label>No. Kontak Penyelenggara</label>
            <input class="input" type="tel" name="organizer_contact" value="${esc(existingEvent ? existingEvent.organizer_contact : '')}" placeholder="08... / +628..." required />
          </div>
        </div>
        <div class="form-row">
          <div class="field">
            <label>Jumlah Tim (opsional)</label>
            <input class="input" type="number" min="0" name="total_teams" value="${existingEvent && existingEvent.total_teams !== null && existingEvent.total_teams !== undefined ? esc(existingEvent.total_teams) : ''}" placeholder="Contoh: 16" />
          </div>
          <div class="field">
            <label>Sisa Slot Tim (opsional)</label>
            <input class="input" type="number" min="0" name="team_slots" value="${existingEvent && existingEvent.team_slots !== null && existingEvent.team_slots !== undefined ? esc(existingEvent.team_slots) : ''}" placeholder="Contoh: 8" />
          </div>
        </div>
        ${
          isEdit
            ? ''
            : `<div class="field">
                <label>PIN Rahasia (untuk edit atau hapus event)</label>
                <input class="input" type="password" name="admin_pin" minlength="4" placeholder="Minimal 4 karakter, mis. 1234" required />
              </div>`
        }
        <button class="btn btn-primary" style="width:100%" type="submit">${isEdit ? 'Simpan Perubahan Event' : 'Simpan &amp; Buat Event'}</button>
      </form>
    </div>
  `);

  document.getElementById('createCommunityEventForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    const payload = {
      name: f.name.value.trim(),
      event_date: f.event_date.value,
      event_time: `${f.event_hour.value}:${f.event_minute.value}`,
      registration_fee: f.registration_fee.value.trim(),
      sport: f.sport.value,
      location: f.location.value.trim(),
      organizer: f.organizer.value.trim(),
      organizer_contact: f.organizer_contact.value.trim(),
      total_teams: f.total_teams.value.trim() === '' ? null : Number(f.total_teams.value),
      team_slots: f.team_slots.value.trim() === '' ? null : Number(f.team_slots.value),
    };
    try {
      if (isEdit) {
        await api(`/api/community-events/${existingEvent.id}`, {
          method: 'PATCH',
          eventId: existingEvent.id,
          body: payload,
        });
        showToast('Event diperbarui!');
      } else {
        payload.admin_pin = f.admin_pin.value.trim();
        const res = await api('/api/community-events', {
          method: 'POST',
          body: payload,
        });
        if (res.admin_token && res.event) {
          setEventToken(res.event.id, res.admin_token);
        }
        showToast('Event baru berhasil dibuat!');
      }
      closeModal();
      if (state.view === 'events') {
        await loadEventsView();
      } else {
        await loadHome();
      }
    } catch (err) {
      showToast(err.message);
    }
  });
}

async function openEventDetailModal(eventId) {
  let detail;
  try {
    detail = await api(`/api/community-events/${eventId}`, { eventId });
  } catch (err) {
    showToast(err.message);
    return;
  }
  const ev = detail.event;
  const isAdmin = Boolean(detail.is_admin);
  const dateLabel = formatIndoDate(ev.event_date) || '-';
  const feeLabel = formatRegistrationFee(ev.registration_fee) || '-';
  const rawDigits = String(ev.organizer_contact || '').replace(/[^0-9]/g, '');
  const waDigits = rawDigits.startsWith('0') ? '62' + rawDigits.slice(1) : rawDigits;
  const waHref = waDigits ? `https://wa.me/${waDigits}` : '';

  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">${esc(ev.name)}</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:6px; margin-bottom:12px;">
        <span class="badge badge-green">${esc(ev.sport)}</span>
        <span class="badge">${isAdmin ? '🔓 Mode Penyelenggara' : '👁️ Info Event'}</span>
      </div>
      <div class="card" style="background:var(--surface-2); padding:12px; font-size:0.88rem; display:grid; gap:8px; margin-bottom:14px;">
        <div><strong>🗓️ Tanggal:</strong> ${esc(dateLabel)}</div>
        <div><strong>⏰ Waktu:</strong> ${esc(formatEventTimeWib(ev.event_time) || '-')}</div>
        <div><strong>💵 Nominal Pendaftaran:</strong> ${esc(feeLabel)}</div>
        <div><strong>📍 Lokasi:</strong> ${esc(ev.location || '-')}</div>
        <div><strong>🏅 Penyelenggara:</strong> ${esc(ev.organizer || '-')}</div>
        <div><strong>📞 Kontak Penyelenggara:</strong> ${esc(ev.organizer_contact || '-')}</div>
        <div><strong>🏟️ Jumlah Tim:</strong> ${esc(formatTeamCountLabel(ev.total_teams) || '-')}</div>
        <div><strong>👥 Sisa Slot Tim:</strong> ${esc(formatTeamSlotsLabel(ev.team_slots) || '-')}</div>
      </div>
      ${
        waHref
          ? `<div style="display:flex; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
              <a class="btn btn-primary" href="${waHref}" target="_blank" rel="noopener noreferrer" style="flex:1;">💬 Hubungi Penyelenggara</a>
              <button class="btn" id="btnCopyEventContact" type="button" style="flex:1;">📋 Salin Kontak</button>
            </div>`
          : ''
      }
      ${
        isAdmin
          ? `<div style="display:flex; flex-wrap:wrap; gap:8px;">
              <button class="btn" id="btnEditCommunityEvent" type="button" style="flex:1;">✏️ Edit Event</button>
              <button class="btn btn-danger" id="btnDeleteCommunityEvent" type="button" style="flex:1;">🗑️ Hapus Event</button>
            </div>`
          : `<form id="unlockEventForm" style="display:flex; gap:6px; margin-top:6px;">
              <input class="input" type="password" name="pin" placeholder="PIN Rahasia penyelenggara untuk edit/hapus" required />
              <button class="btn btn-sm btn-primary" type="submit">🔓 Buka</button>
            </form>
            <div style="margin-top:8px; font-size:0.76rem; color:var(--text-muted); text-align:center;">
              Lupa PIN rahasia? <button class="btn btn-ghost btn-sm" id="btnOpenEventOwnerRecovery" type="button" style="padding:2px 6px; font-size:0.76rem; text-decoration:underline;">Pembuat Aplikasi (Cek PIN)</button>
            </div>`
      }
    </div>
  `);

  document.getElementById('btnCopyEventContact')?.addEventListener('click', () => {
    copyTextSafe(ev.organizer_contact);
    showToast(`Kontak disalin: ${ev.organizer_contact}`);
  });
  document.getElementById('btnEditCommunityEvent')?.addEventListener('click', () => openCreateEventModal(ev));
  document.getElementById('btnDeleteCommunityEvent')?.addEventListener('click', async () => {
    if (!confirm(`Hapus event "${ev.name}"?`)) return;
    try {
      await api(`/api/community-events/${ev.id}`, { method: 'DELETE', eventId: ev.id });
      closeModal();
      showToast('Event dihapus');
      if (state.view === 'events') await loadEventsView();
      else await loadHome();
    } catch (err) {
      showToast(err.message);
    }
  });
  document.getElementById('unlockEventForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const res = await api(`/api/community-events/${ev.id}/unlock`, {
        method: 'POST',
        body: { pin: e.target.pin.value.trim() },
      });
      if (res.admin_token) setEventToken(ev.id, res.admin_token);
      showToast('Akses penyelenggara dibuka!');
      openEventDetailModal(ev.id);
    } catch (err) {
      showToast(err.message);
    }
  });
  document.getElementById('btnOpenEventOwnerRecovery')?.addEventListener('click', () => {
    openOwnerRecoveryModal('event', ev.id);
  });
}

function openCreateTournamentModal() {
  const sportOptions = Object.keys(state.sports).length
    ? Object.keys(state.sports)
    : ['Futsal', 'Sepak Bola', 'Mini Soccer', 'Bola Basket', 'Bola Voli', 'Bulu Tangkis', 'E-Sports'];

  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">Buat Turnamen Baru</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <form id="createTourForm">
        <div class="field">
          <label>Nama Turnamen</label>
          <input class="input" name="name" placeholder="Contoh: Liga Futsal Merdeka 2026" required />
        </div>
        <div class="form-row">
          <div class="field">
            <label>Cabang Olahraga</label>
            <select class="input" name="sport">
              ${sportOptions.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label>Format Turnamen</label>
            <select class="input" name="format" id="createFmtSelect">
              <option value="league">Liga (Round-Robin)</option>
              <option value="group_knockout">Fase Grup + Gugur</option>
              <option value="knockout">Sistem Gugur (Bracket)</option>
            </select>
          </div>
        </div>
        <div class="form-row" id="groupOptionsRow" style="display:none;">
          <div class="field">
            <label>Jumlah Grup</label>
            <input class="input" type="number" name="num_groups" min="2" max="8" value="2" />
          </div>
          <div class="field">
            <label>Lolos Per Grup</label>
            <input class="input" type="number" name="advance_per_group" min="1" max="4" value="2" />
          </div>
        </div>
        <div class="form-row">
          <div class="field">
            <label>Lokasi / Venue</label>
            <input class="input" name="location" placeholder="GOR / Stadion..." />
          </div>
          <div class="field">
            <label>Penyelenggara</label>
            <input class="input" name="organizer" placeholder="Panitia / Komunitas" />
          </div>
        </div>
        <div class="field">
          <label>PIN Rahasia Pembuat Turnamen (untuk mengedit skor &amp; jadwal)</label>
          <input class="input" type="password" name="admin_pin" minlength="4" placeholder="Minimal 4 karakter, mis. 1234" required />
        </div>
        <div class="field">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:6px;">
            <label style="margin:0;">Daftar Tim Peserta &amp; Logo Tim (opsional, bisa ditambah nanti)</label>
            <button class="btn btn-ghost btn-sm" id="btnToggleBulkTeams" type="button">📋 Tempel Daftar</button>
          </div>
          <div id="bulkTeamsWrap" class="hidden" style="margin-bottom:8px;">
            <textarea class="input" id="bulkTeamsTextarea" rows="3" placeholder="Tempel banyak nama tim (1 tim per baris)"></textarea>
            <button class="btn btn-sm" id="btnApplyBulkTeams" type="button" style="margin-top:6px;">Masukkan ke Baris Tim</button>
          </div>
          <div id="createTeamRowsWrap" class="team-rows-wrap"></div>
          <button class="btn btn-sm" id="btnAddCreateTeamRow" type="button" style="margin-top:8px;">+ Tambah Baris Tim</button>
        </div>
        <label style="display:flex; align-items:center; gap:8px; font-size:0.86rem; margin-bottom:14px;">
          <input type="checkbox" name="auto_generate" checked />
          Otomatis buat jadwal pertandingan setelah disimpan
        </label>
        <button class="btn btn-primary" style="width:100%" type="submit">Simpan & Buat Turnamen</button>
      </form>
    </div>
  `);

  const fmtSelect = document.getElementById('createFmtSelect');
  const groupRow = document.getElementById('groupOptionsRow');
  const numGroupsInput = document.querySelector('#createTourForm input[name="num_groups"]');

  const teamBuilder = bindTeamRowBuilder(
    document.getElementById('createTeamRowsWrap'),
    document.getElementById('btnAddCreateTeamRow'),
    4
  );

  const refreshCreateGroupOptions = () => {
    const isGroup = fmtSelect.value === 'group_knockout';
    groupRow.style.display = isGroup ? 'grid' : 'none';
    if (!isGroup) {
      teamBuilder.setGroupNames([]);
      return;
    }
    const cnt = Math.max(2, Math.min(8, Number(numGroupsInput?.value || 2)));
    teamBuilder.setGroupNames(Array.from({ length: cnt }, (_, i) => `Grup ${String.fromCharCode(65 + i)}`));
  };
  fmtSelect.addEventListener('change', refreshCreateGroupOptions);
  numGroupsInput?.addEventListener('input', refreshCreateGroupOptions);
  refreshCreateGroupOptions();

  document.getElementById('btnToggleBulkTeams')?.addEventListener('click', () => {
    document.getElementById('bulkTeamsWrap')?.classList.toggle('hidden');
  });
  document.getElementById('btnApplyBulkTeams')?.addEventListener('click', () => {
    const bulkEl = document.getElementById('bulkTeamsTextarea');
    const lines = (bulkEl?.value || '').split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (!lines.length) return;
    const rowsWrap = document.getElementById('createTeamRowsWrap');
    const emptyInputs = Array.from(rowsWrap.querySelectorAll('.team-input-row [data-team-name]')).filter(
      (inp) => !inp.value.trim()
    );
    lines.forEach((name, i) => {
      if (emptyInputs[i]) {
        emptyInputs[i].value = name;
      } else {
        teamBuilder.appendRow(name, '');
      }
    });
    bulkEl.value = '';
    document.getElementById('bulkTeamsWrap')?.classList.add('hidden');
  });

  document.getElementById('createTourForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    const teams = teamBuilder.collectTeams();
    try {
      const bundle = await api('/api/tournaments', {
        method: 'POST',
        body: {
          name: f.name.value.trim(),
          sport: f.sport.value,
          format: f.format.value,
          num_groups: Number(f.num_groups.value || 2),
          advance_per_group: Number(f.advance_per_group.value || 2),
          location: f.location.value.trim(),
          organizer: f.organizer.value.trim(),
          admin_pin: f.admin_pin.value.trim(),
          teams,
          auto_generate: f.auto_generate.checked && teams.length >= 2,
          shuffle_teams: true,
        },
      });
      if (bundle.admin_token && bundle.tournament) {
        setAdminToken(bundle.tournament.id, bundle.admin_token);
      }
      closeModal();
      state.bundle = bundle;
      state.view = 'tournament';
      state.publicMode = false;
      state.activeTab = teams.length >= 2 ? 'matches' : 'teams';
      showToast('Turnamen berhasil dibuat!');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
}

function openAddTeamModal() {
  const { tournament } = state.bundle;
  const groups = tournament.format === 'group_knockout'
    ? Array.from({ length: tournament.num_groups || 2 }, (_, i) => `Grup ${String.fromCharCode(65 + i)}`)
    : [];

  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">Tambah Tim Peserta</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <form id="addTeamForm">
        <div class="field">
          <label>Nama Tim &amp; Logo Tim</label>
          <div id="addTeamRowsWrap" class="team-rows-wrap"></div>
          <button class="btn btn-sm" id="btnAddExtraTeamRow" type="button" style="margin-top:8px;">+ Tambah Baris Tim</button>
        </div>
        ${
          groups.length > 0
            ? `<div class="field">
                <label>Grup</label>
                <select class="input" name="group_name">
                  <option value="">Otomatis Seimbang</option>
                  ${groups.map((g) => `<option value="${esc(g)}">${esc(g)}</option>`).join('')}
                </select>
              </div>`
            : ''
        }
        <div class="field">
          <label>Nama Pelatih / Manajer (opsional)</label>
          <input class="input" name="coach" placeholder="Coach..." />
        </div>
        <button class="btn btn-primary" style="width:100%" type="submit">Tambahkan Tim</button>
      </form>
    </div>
  `);

  const addBuilder = bindTeamRowBuilder(
    document.getElementById('addTeamRowsWrap'),
    document.getElementById('btnAddExtraTeamRow'),
    2
  );

  document.getElementById('addTeamForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    const teams = addBuilder.collectTeams();
    if (!teams.length) {
      showToast('Minimal isi 1 nama tim', true);
      return;
    }
    const groupVal = f.group_name ? f.group_name.value : '';
    try {
      const res = await api(`/api/tournaments/${tournament.id}/teams`, {
        method: 'POST',
        body: {
          teams: teams.map((tm) => ({
            name: tm.name,
            logo_url: tm.logo_url,
            group_name: groupVal,
            coach: f.coach.value.trim(),
          })),
        },
      });
      state.bundle = res.bundle;
      closeModal();
      showToast(`${teams.length} tim ditambahkan`);
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
}

function openAddPlayerModal(teamId) {
  const team = state.bundle.teams.find((t) => t.id === teamId);
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">Tambah Pemain — ${esc(team ? team.name : '')}</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <form id="addPlayerForm">
        <div class="field">
          <label>Nama Pemain</label>
          <input class="input" name="name" required />
        </div>
        <div class="form-row">
          <div class="field">
            <label>Nomor Punggung</label>
            <input class="input" type="number" name="number" min="0" max="99" />
          </div>
          <div class="field">
            <label>Posisi</label>
            <input class="input" name="position" placeholder="Pivot / Kiper / Bek" />
          </div>
        </div>
        <button class="btn btn-primary" style="width:100%" type="submit">Simpan Pemain</button>
      </form>
    </div>
  `);

  document.getElementById('addPlayerForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      state.bundle = await api(`/api/teams/${teamId}/players`, {
        method: 'POST',
        body: { name: f.name.value.trim(), number: f.number.value, position: f.position.value.trim() },
      });
      closeModal();
      showToast('Pemain ditambahkan');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
}

function openMatchModal(matchId, activeModalTab = 'score') {
  const m = state.bundle.matches.find((item) => item.id === matchId);
  if (!m) return;
  if (m.status === 'bye') {
    showToast('Pertandingan BYE — tim otomatis lolos');
    return;
  }

  const homeTeam = state.bundle.teams.find((t) => t.id === m.home_team_id);
  const awayTeam = state.bundle.teams.find((t) => t.id === m.away_team_id);
  const editable = isEditable();
  const canEdit = editable && m.home_team_id && m.away_team_id;
  const secElapsed = getMatchElapsedSeconds(m);
  const durSec = getMatchDurationSeconds(m);
  const targetReached = isMatchTargetReached(m);
  const isTimerRunning = isMatchClockRunning(m);
  const inputDurMin = durSec !== null ? Math.floor(durSec / 60) : secElapsed !== null ? 0 : 15;
  const inputMins = secElapsed !== null ? Math.floor(secElapsed / 60) : 0;
  const inputSecs = secElapsed !== null ? secElapsed % 60 : 0;
  const elapsedMins = secElapsed !== null ? Math.floor(secElapsed / 60) : null;

  const homeFullName = homeTeam?.name || homeTeam?.short_name || 'Tuan Rumah';
  const awayFullName = awayTeam?.name || awayTeam?.short_name || 'Tamu';
  const homeEvList = (m.events || []).filter((ev) => ev.team_id === m.home_team_id);
  const awayEvList = (m.events || []).filter((ev) => ev.team_id !== m.home_team_id);
  const renderModalSideEvents = (evList, teamLabel, sideClass) => {
    const rows =
      evList.length > 0
        ? evList
            .map((ev) => {
              const meta = EVENT_LABELS[ev.event_type] || { icon: '•', label: ev.event_type };
              return `
                <div class="match-event-row ${sideClass}">
                  <span>${meta.icon} <strong>${esc(ev.display_player_name || ev.player_name)}</strong> (${esc(teamLabel)}) — ${meta.label}${ev.minute ? ` ${ev.minute}'` : ''}</span>
                  ${editable ? `<button class="btn btn-ghost btn-sm" data-del-event="${ev.id}" type="button" style="padding:2px 6px;">✕</button>` : ''}
                </div>
              `;
            })
            .join('')
        : `<div style="font-size:0.78rem; color:var(--text-muted); padding:4px 0;">Belum ada kejadian</div>`;
    return `
      <div class="match-events-side ${sideClass}">
        <div class="match-events-team">${esc(teamLabel)}</div>
        ${rows}
      </div>
    `;
  };
  const eventsHtml =
    (m.events || []).length > 0
      ? `<div class="match-events-split" style="margin-top:0; padding-top:6px; border-top:none;">
          ${renderModalSideEvents(homeEvList, homeFullName, 'home')}
          ${renderModalSideEvents(awayEvList, awayFullName, 'away')}
        </div>`
      : '';

  const playerOptionsForTeam = (team) => {
    if (!team || !team.players || team.players.length === 0) return '';
    return team.players
      .map((p) => `<option value="${p.id}">${p.number ? `#${p.number} ` : ''}${esc(p.name)}</option>`)
      .join('');
  };

  const timeTabBadge =
    secElapsed !== null
      ? ` (${formatMatchClock(secElapsed)}${durSec !== null ? ` / ${formatMatchClock(durSec)}` : ''})`
      : '';
  const timeStatusSub =
    secElapsed === null
      ? 'Pilih durasi lalu mulai dari 00:00'
      : targetReached
        ? `Waktu selesai · ${formatMatchClock(secElapsed)} / ${formatMatchClock(durSec)} (${Math.floor(durSec / 60)} menit)`
        : durSec !== null
          ? `${m.status === 'finished' ? 'Waktu selesai' : isTimerRunning ? 'Sedang berjalan' : 'Dijeda'} · ${formatMatchClock(secElapsed)} / ${formatMatchClock(durSec)} (Target ${Math.floor(durSec / 60)} mnt)`
          : `${m.status === 'finished' ? 'Waktu selesai' : isTimerRunning ? 'Sedang berjalan' : 'Dijeda'} · ${elapsedMins} menit (${formatMatchClock(secElapsed)})`;

  showModal(`
    <div class="modal-card" data-match-modal-id="${m.id}">
      <div class="modal-header">
        <h3 class="modal-title">${esc(m.round_label || 'Detail Pertandingan')}</h3>
        <div style="display:flex; gap:6px;">
          <button class="btn btn-sm" id="btnExportMatchCard" type="button">🖼️ Kartu Hasil</button>
          <button class="btn btn-sm" data-close-modal type="button">✕</button>
        </div>
      </div>

      <div class="modal-tabs" role="tablist">
        <button class="modal-tab-btn ${activeModalTab === 'score' ? 'active' : ''}" data-match-tab="score" type="button">⚽ Skor &amp; Kejadian</button>
        <button class="modal-tab-btn ${activeModalTab === 'time' ? 'active' : ''}" data-match-tab="time" type="button">⏱️ Waktu${esc(timeTabBadge)}</button>
      </div>

      ${
        activeModalTab === 'time'
          ? `
            <div class="score-editor-grid" style="margin-bottom:12px;">
              <div style="text-align:center;">
                ${teamBadgeHtml(m.home_team)}
                <div style="font-weight:800; margin-top:6px; font-size:0.86rem;">${esc(m.home_team ? m.home_team.name : 'TBD')}</div>
              </div>
              <div style="font-weight:900; font-size:1.35rem; text-align:center;" data-match-modal-score="${m.id}">
                ${m.status === 'scheduled' ? 'VS' : `${m.home_score ?? 0} : ${m.away_score ?? 0}`}
              </div>
              <div style="text-align:center;">
                ${teamBadgeHtml(m.away_team)}
                <div style="font-weight:800; margin-top:6px; font-size:0.86rem;">${esc(m.away_team ? m.away_team.name : 'TBD')}</div>
              </div>
            </div>

            <div class="match-time-panel">
              <div class="match-clock-big ${isTimerRunning ? 'running' : targetReached ? 'expired' : ''}" data-match-clock-big="${m.id}">
                ${secElapsed === null ? '--:--' : formatMatchClock(secElapsed)}
              </div>
              <div class="match-clock-sub" data-match-clock-sub="${m.id}">
                ${esc(timeStatusSub)}
              </div>

              ${
                canEdit
                  ? `
                    <div class="preset-mins-row">
                      ${[
                        { min: 10, label: '10 mnt' },
                        { min: 15, label: '15 mnt' },
                        { min: 20, label: '20 mnt' },
                        { min: 30, label: '30 mnt' },
                        { min: 45, label: '45 mnt' },
                        { min: 0, label: 'Bebas' },
                      ]
                        .map(
                          (p) =>
                            `<button class="pill ${inputDurMin === p.min ? 'active' : ''}" data-preset-min="${p.min}" type="button">${esc(p.label)}</button>`
                        )
                        .join('')}
                    </div>
                    <form id="matchTimerForm">
                      <div class="field" style="text-align:left; margin-bottom:10px;">
                        <label>Durasi Pertandingan (Menit) — isi 0 jika tanpa batas</label>
                        <input class="input" type="number" name="duration_minutes" id="timerDurationMin" min="0" max="300" value="${inputDurMin}" />
                      </div>
                      <div class="form-row" style="text-align:left;">
                        <div class="field">
                          <label>Posisi Menit (mulai dari 0)</label>
                          <input class="input" type="number" name="minutes" id="timerInputMin" min="0" max="300" value="${inputMins}" />
                        </div>
                        <div class="field">
                          <label>Detik</label>
                          <input class="input" type="number" name="seconds" id="timerInputSec" min="0" max="59" value="${inputSecs}" />
                        </div>
                      </div>
                      <div style="display:flex; flex-wrap:wrap; gap:8px;">
                        <button class="btn btn-primary" id="btnToggleMatchTimer" type="button" style="flex:1; min-width:160px;">
                          ${
                            isTimerRunning
                              ? '⏸️ Jeda Waktu'
                              : targetReached
                                ? '🔄 Mulai Ulang (00:00)'
                                : secElapsed !== null && secElapsed > 0
                                  ? '▶ Lanjut Waktu'
                                  : '▶ Mulai Waktu'
                          }
                        </button>
                        <button class="btn" id="btnSaveMatchTimer" type="submit">💾 Simpan</button>
                        ${secElapsed !== null ? `<button class="btn btn-sm" id="btnResetMatchTimer" type="button">🔄 Reset 00:00</button>` : ''}
                        ${secElapsed !== null ? `<button class="btn btn-danger btn-sm" id="btnClearMatchTimer" type="button" style="color:#000000;">Hapus</button>` : ''}
                      </div>
                    </form>
                  `
                  : ''
              }
            </div>
          `
          : `
            <form id="matchUpdateForm">
              <div class="score-editor-grid">
                <div style="text-align:center;">
                  ${teamBadgeHtml(m.home_team)}
                  <div style="font-weight:800; margin-top:6px; font-size:0.9rem;">${esc(m.home_team ? m.home_team.name : 'TBD')}</div>
                </div>
                <div style="display:flex; align-items:center; gap:8px;">
                  <input class="score-input" type="number" name="home_score" min="0" value="${m.home_score ?? 0}" ${canEdit ? '' : 'disabled'} />
                  <span style="font-weight:800;">:</span>
                  <input class="score-input" type="number" name="away_score" min="0" value="${m.away_score ?? 0}" ${canEdit ? '' : 'disabled'} />
                </div>
                <div style="text-align:center;">
                  ${teamBadgeHtml(m.away_team)}
                  <div style="font-weight:800; margin-top:6px; font-size:0.9rem;">${esc(m.away_team ? m.away_team.name : 'TBD')}</div>
                </div>
              </div>

              ${
                secElapsed !== null
                  ? `<div style="display:flex; justify-content:center; margin:-4px 0 12px;">
                      <button class="match-timer-pill ${isTimerRunning ? 'running' : targetReached ? 'expired' : ''}" data-match-timer="${m.id}" data-jump-time-tab type="button" style="cursor:pointer;">
                        ⏱️ ${esc(formatMatchElapsedLabel(m))}
                      </button>
                    </div>`
                  : ''
              }

              ${
                m.stage === 'knockout'
                  ? `<div class="form-row">
                      <div class="field">
                        <label>Penalti Tuan Rumah (jika seri)</label>
                        <input class="input" type="number" name="home_penalty" min="0" value="${m.home_penalty ?? ''}" ${canEdit ? '' : 'disabled'} />
                      </div>
                      <div class="field">
                        <label>Penalti Tamu (jika seri)</label>
                        <input class="input" type="number" name="away_penalty" min="0" value="${m.away_penalty ?? ''}" ${canEdit ? '' : 'disabled'} />
                      </div>
                    </div>`
                  : ''
              }

              <div class="form-row">
                <div class="field">
                  <label>Status</label>
                  <select class="input" name="status" ${canEdit ? '' : 'disabled'}>
                    <option value="scheduled" ${m.status === 'scheduled' ? 'selected' : ''}>Terjadwal</option>
                    <option value="live" ${m.status === 'live' ? 'selected' : ''}>LIVE (Berlangsung)</option>
                    <option value="finished" ${m.status === 'finished' ? 'selected' : ''}>Selesai</option>
                  </select>
                </div>
                <div class="field">
                  <label>Lapangan / Venue</label>
                  <input class="input" name="venue" value="${esc(m.venue || '')}" ${editable ? '' : 'disabled'} />
                </div>
              </div>
              <div class="form-row">
                <div class="field">
                  <label>Tanggal</label>
                  <input class="input" type="date" name="match_date" value="${esc(m.match_date || '')}" ${editable ? '' : 'disabled'} />
                </div>
                <div class="field">
                  <label>Jam</label>
                  <input class="input" type="time" name="match_time" value="${esc(m.match_time || '')}" ${editable ? '' : 'disabled'} />
                </div>
              </div>

              ${canEdit ? `<button class="btn btn-primary" style="width:100%; margin-bottom:16px;" type="submit">Simpan Skor & Status</button>` : ''}
            </form>

            <div style="border-top:1px solid var(--border); padding-top:14px;">
              <h4 style="margin:0 0 8px; font-size:0.92rem;">Catatan Kejadian (Gol, Assist, Kartu)</h4>
              ${eventsHtml || `<div style="font-size:0.82rem; color:var(--text-muted); margin-bottom:10px;">Belum ada kejadian tercatat.</div>`}

              ${
                canEdit
                  ? `<form id="addEventForm" style="margin-top:12px; background:var(--surface-2); padding:12px; border-radius:10px; border:1px solid var(--border);">
                      <div class="form-row">
                        <div class="field">
                          <label>Tim</label>
                          <select class="input" name="team_id" id="evTeamSelect">
                            <option value="${m.home_team_id}">${esc(m.home_team.name)}</option>
                            <option value="${m.away_team_id}">${esc(m.away_team.name)}</option>
                          </select>
                        </div>
                        <div class="field">
                          <label>Jenis Kejadian</label>
                          <select class="input" name="event_type">
                            <option value="goal">⚽ Gol</option>
                            <option value="assist">🎯 Assist</option>
                            <option value="yellow_card">🟨 Kartu Kuning</option>
                            <option value="red_card">🟥 Kartu Merah</option>
                            <option value="own_goal">🥅 Gol Bunuh Diri</option>
                            <option value="mvp">⭐ MVP</option>
                          </select>
                        </div>
                      </div>
                      <div class="form-row">
                        <div class="field">
                          <label>Pilih Pemain</label>
                          <select class="input" name="player_id" id="evPlayerSelect">
                            <option value="">-- Ketik nama manual --</option>
                            ${playerOptionsForTeam(homeTeam)}
                          </select>
                        </div>
                        <div class="field">
                          <label>Atau Nama Pemain & Menit</label>
                          <div style="display:flex; gap:6px;">
                            <input class="input" name="player_name" placeholder="Nama pemain" />
                            <input class="input" type="number" name="minute" placeholder="Min" style="width:74px;" min="0" />
                          </div>
                        </div>
                      </div>
                      <label style="display:flex; align-items:center; gap:7px; font-size:0.82rem; margin-bottom:10px;">
                        <input type="checkbox" name="update_score" checked />
                        Otomatis tambah skor papan pertandingan jika mencatat Gol
                      </label>
                      <button class="btn btn-sm btn-primary" style="width:100%" type="submit">+ Catat Kejadian</button>
                    </form>`
                  : ''
              }
            </div>
          `
      }
    </div>
  `);

  document.getElementById('btnExportMatchCard')?.addEventListener('click', () => exportMatchPng(m));
  document.querySelectorAll('[data-match-tab]').forEach((tabBtn) => {
    tabBtn.addEventListener('click', () => openMatchModal(m.id, tabBtn.dataset.matchTab));
  });
  document.querySelector('[data-jump-time-tab]')?.addEventListener('click', () => openMatchModal(m.id, 'time'));

  const readTimerInputSeconds = () => {
    const mins = Math.max(0, Number(document.getElementById('timerInputMin')?.value || 0));
    const secs = Math.max(0, Math.min(59, Number(document.getElementById('timerInputSec')?.value || 0)));
    return Math.round(mins * 60 + secs);
  };

  const readDurationSeconds = () => {
    const mins = Math.max(0, Math.round(Number(document.getElementById('timerDurationMin')?.value || 0)));
    return mins > 0 ? Math.min(24 * 3600, mins * 60) : null;
  };

  document.querySelectorAll('[data-preset-min]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const dIn = document.getElementById('timerDurationMin');
      if (dIn) dIn.value = btn.dataset.presetMin;
      document.querySelectorAll('[data-preset-min]').forEach((el) => el.classList.toggle('active', el === btn));
      if (secElapsed === null || targetReached) {
        const mIn = document.getElementById('timerInputMin');
        const sIn = document.getElementById('timerInputSec');
        if (mIn) mIn.value = '0';
        if (sIn) sIn.value = '0';
      }
    });
  });

  document.getElementById('btnToggleMatchTimer')?.addEventListener('click', async () => {
    try {
      const targetDur = readDurationSeconds();
      let targetSec = isTimerRunning ? getMatchElapsedSeconds(m) ?? readTimerInputSeconds() : readTimerInputSeconds();
      if (!isTimerRunning && targetDur !== null && (targetReached || targetSec >= targetDur)) {
        targetSec = 0;
      }
      const nextStatus = !isTimerRunning && m.status === 'scheduled' ? 'live' : m.status;
      state.bundle = await api(`/api/matches/${m.id}`, {
        method: 'PATCH',
        body: {
          status: nextStatus,
          elapsed_seconds: targetSec,
          duration_seconds: targetDur,
          timer_running: !isTimerRunning,
        },
      });
      showToast(!isTimerRunning ? 'Waktu pertandingan dimulai!' : 'Waktu pertandingan dijeda');
      render();
      openMatchModal(m.id, 'time');
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById('matchTimerForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const targetDur = readDurationSeconds();
      const targetSec = readTimerInputSeconds();
      const clampedSec = targetDur !== null ? Math.min(targetSec, targetDur) : targetSec;
      const keepRunning = isTimerRunning && m.status === 'live' && (targetDur === null || clampedSec < targetDur);
      state.bundle = await api(`/api/matches/${m.id}`, {
        method: 'PATCH',
        body: {
          elapsed_seconds: clampedSec,
          duration_seconds: targetDur,
          timer_running: keepRunning,
        },
      });
      showToast('Waktu pertandingan disimpan!');
      render();
      openMatchModal(m.id, 'time');
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById('btnResetMatchTimer')?.addEventListener('click', async () => {
    try {
      const targetDur = readDurationSeconds();
      state.bundle = await api(`/api/matches/${m.id}`, {
        method: 'PATCH',
        body: {
          elapsed_seconds: 0,
          duration_seconds: targetDur,
          timer_running: false,
        },
      });
      showToast('Waktu direset ke 00:00');
      render();
      openMatchModal(m.id, 'time');
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById('btnClearMatchTimer')?.addEventListener('click', async () => {
    try {
      state.bundle = await api(`/api/matches/${m.id}`, {
        method: 'PATCH',
        body: { elapsed_seconds: null, duration_seconds: null, timer_running: false },
      });
      showToast('Waktu pertandingan dihapus');
      render();
      openMatchModal(m.id, 'time');
    } catch (err) {
      showToast(err.message);
    }
  });

  const evTeamSelect = document.getElementById('evTeamSelect');
  const evPlayerSelect = document.getElementById('evPlayerSelect');
  evTeamSelect?.addEventListener('change', () => {
    const selectedTeam = Number(evTeamSelect.value) === m.home_team_id ? homeTeam : awayTeam;
    evPlayerSelect.innerHTML = `<option value="">-- Ketik nama manual --</option>${playerOptionsForTeam(selectedTeam)}`;
  });

  document.getElementById('matchUpdateForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      const payload = {
        home_score: Number(f.home_score.value || 0),
        away_score: Number(f.away_score.value || 0),
        status: f.status.value,
        venue: f.venue.value.trim(),
        match_date: f.match_date.value,
        match_time: f.match_time.value,
      };
      if (f.home_penalty && f.home_penalty.value !== '') payload.home_penalty = Number(f.home_penalty.value);
      if (f.away_penalty && f.away_penalty.value !== '') payload.away_penalty = Number(f.away_penalty.value);
      state.bundle = await api(`/api/matches/${m.id}`, { method: 'PATCH', body: payload });
      const prevX = window.scrollX;
      const prevY = window.scrollY;
      render();
      window.scrollTo(prevX, prevY);
      openMatchModal(m.id, 'score');
      showToast('Skor pertandingan diperbarui!');
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById('addEventForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      state.bundle = await api(`/api/matches/${m.id}/events`, {
        method: 'POST',
        body: {
          team_id: Number(f.team_id.value),
          event_type: f.event_type.value,
          player_id: f.player_id.value || null,
          player_name: f.player_name.value.trim(),
          minute: Number(f.minute.value || 0),
          update_score: f.update_score.checked,
        },
      });
      showToast('Kejadian dicatat!');
      openMatchModal(m.id);
      render();
    } catch (err) {
      showToast(err.message);
    }
  });

  document.querySelectorAll('[data-del-event]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      try {
        state.bundle = await api(`/api/events/${btn.dataset.delEvent}`, { method: 'DELETE' });
        showToast('Kejadian dihapus');
        openMatchModal(m.id);
        render();
      } catch (err) {
        showToast(err.message);
      }
    });
  });
}

function openEditInfoModal() {
  const t = state.bundle.tournament;
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">Edit Info & Regulasi</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <form id="editTourForm">
        <div class="field">
          <label>Nama Turnamen</label>
          <input class="input" name="name" value="${esc(t.name)}" required />
        </div>
        <div class="form-row">
          <div class="field">
            <label>Lokasi</label>
            <input class="input" name="location" value="${esc(t.location)}" />
          </div>
          <div class="field">
            <label>Penyelenggara</label>
            <input class="input" name="organizer" value="${esc(t.organizer)}" />
          </div>
        </div>
        <div class="field">
          <label>Deskripsi</label>
          <textarea class="input" name="description" rows="2">${esc(t.description)}</textarea>
        </div>
        <div class="field">
          <label>Regulasi / Peraturan</label>
          <textarea class="input" name="rules_text" rows="4">${esc(t.rules_text)}</textarea>
        </div>
        <button class="btn btn-primary" style="width:100%" type="submit">Simpan Perubahan</button>
      </form>
    </div>
  `);

  document.getElementById('editTourForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      state.bundle = await api(`/api/tournaments/${t.id}`, {
        method: 'PATCH',
        body: {
          name: f.name.value.trim(),
          location: f.location.value.trim(),
          organizer: f.organizer.value.trim(),
          description: f.description.value.trim(),
          rules_text: f.rules_text.value.trim(),
        },
      });
      closeModal();
      showToast('Informasi turnamen disimpan');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
}

function exportStandingsPng(groupName) {
  const rows = (state.bundle.standings || {})[groupName] || [];
  const t = state.bundle.tournament;
  const canvas = document.createElement('canvas');
  const width = 900;
  const height = 210 + rows.length * 52;
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');

  const grad = ctx.createLinearGradient(0, 0, width, height);
  grad.addColorStop(0, '#0f172a');
  grad.addColorStop(1, '#064e3b');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, width, height);

  ctx.fillStyle = '#10b981';
  ctx.font = 'bold 20px sans-serif';
  ctx.fillText(`PUBEVENT · ${t.sport.toUpperCase()}`, 40, 48);

  ctx.fillStyle = '#ffffff';
  ctx.font = 'bold 34px sans-serif';
  ctx.fillText(`${t.name} — ${groupName}`, 40, 92);

  // Header row
  ctx.fillStyle = 'rgba(255,255,255,0.12)';
  ctx.fillRect(40, 120, width - 80, 42);
  ctx.fillStyle = '#94a3b8';
  ctx.font = 'bold 16px sans-serif';
  ctx.fillText('#', 58, 146);
  ctx.fillText('TIM', 105, 146);
  ctx.fillText('M', 500, 146);
  ctx.fillText('W', 560, 146);
  ctx.fillText('S', 620, 146);
  ctx.fillText('K', 680, 146);
  ctx.fillText('SG', 740, 146);
  ctx.fillText('POIN', 805, 146);

  rows.forEach((r, idx) => {
    const y = 175 + idx * 52;
    ctx.fillStyle = idx % 2 === 0 ? 'rgba(255,255,255,0.05)' : 'rgba(255,255,255,0.02)';
    ctx.fillRect(40, y, width - 80, 46);
    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 18px sans-serif';
    ctx.fillText(String(r.position), 58, y + 30);
    ctx.fillText(r.team_name.slice(0, 26), 105, y + 30);
    ctx.font = '18px sans-serif';
    ctx.fillText(String(r.played), 500, y + 30);
    ctx.fillText(String(r.won), 560, y + 30);
    ctx.fillText(String(r.drawn), 620, y + 30);
    ctx.fillText(String(r.lost), 680, y + 30);
    ctx.fillText(r.gd > 0 ? `+${r.gd}` : String(r.gd), 740, y + 30);
    ctx.fillStyle = '#34d399';
    ctx.font = 'bold 20px sans-serif';
    ctx.fillText(String(r.points), 810, y + 30);
  });

  savePngSafe(`klasemen-${groupName.replace(/\s+/g, '-')}.png`, canvas.toDataURL('image/png'));
  showToast('Kartu klasemen PNG diunduh!');
}

function exportMatchPng(m) {
  const match = (state.bundle?.matches || []).find((item) => item.id === m.id) || m;
  const t = state.bundle.tournament;
  const allEvents = match.events || [];
  const homeEvents = allEvents.filter((ev) => ev.team_id === match.home_team_id);
  const awayEvents = allEvents.filter((ev) => ev.team_id !== match.home_team_id);
  const maxEventRows = Math.max(homeEvents.length, awayEvents.length);
  const eventsSectionHeight = maxEventRows > 0 ? 105 + maxEventRows * 28 : 0;

  const canvas = document.createElement('canvas');
  canvas.width = 900;
  canvas.height = Math.max(460, 345 + eventsSectionHeight + 60);
  const ctx = canvas.getContext('2d');

  const grad = ctx.createLinearGradient(0, 0, 900, canvas.height);
  grad.addColorStop(0, '#0f172a');
  grad.addColorStop(1, '#065f46');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 900, canvas.height);

  ctx.textAlign = 'center';
  ctx.fillStyle = '#34d399';
  ctx.font = 'bold 22px sans-serif';
  ctx.fillText(`${t.name.toUpperCase()} · ${match.round_label || ''}`, 450, 62, 820);

  ctx.fillStyle = '#cbd5e1';
  ctx.font = '18px sans-serif';
  ctx.fillText(
    `${match.match_date || 'Segera'} ${match.match_time || ''} ${match.venue ? `· ${match.venue}` : ''}`,
    450,
    98,
    820
  );

  const secElapsed = getMatchElapsedSeconds(match);
  const durSec = getMatchDurationSeconds(match);
  const statusTxt = String(STATUS_LABELS[match.status] || match.status || '').toUpperCase();
  const timeTxt =
    secElapsed !== null
      ? ` · ⏱️ ${formatMatchClock(secElapsed)}${durSec !== null ? ` / ${formatMatchClock(durSec)}` : ''}`
      : '';
  ctx.fillStyle = '#a7f3d0';
  ctx.font = 'bold 15px sans-serif';
  ctx.fillText(`${statusTxt}${timeTxt}`, 450, 132, 820);

  const homeName = match.home_team ? match.home_team.name : 'TBD';
  const awayName = match.away_team ? match.away_team.name : 'TBD';

  ctx.fillStyle = '#ffffff';
  ctx.font = 'bold 32px sans-serif';
  ctx.fillText(homeName, 205, 222, 290);
  ctx.fillText(awayName, 695, 222, 290);

  ctx.fillStyle = '#10b981';
  ctx.font = 'bold 72px sans-serif';
  const score = match.status === 'scheduled' ? 'VS' : `${match.home_score ?? 0} : ${match.away_score ?? 0}`;
  ctx.fillText(score, 450, 236);

  if (match.home_penalty !== null && match.home_penalty !== undefined && match.away_penalty !== null && match.away_penalty !== undefined) {
    ctx.fillStyle = '#cbd5e1';
    ctx.font = 'bold 17px sans-serif';
    ctx.fillText(`Adu Penalti (${match.home_penalty} - ${match.away_penalty})`, 450, 270);
  }

  if (maxEventRows > 0) {
    ctx.save();
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.35)';
    ctx.lineWidth = 1.5;
    ctx.setLineDash([6, 6]);
    ctx.beginPath();
    ctx.moveTo(60, 298);
    ctx.lineTo(840, 298);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(450, 344);
    ctx.lineTo(450, 386 + maxEventRows * 28);
    ctx.stroke();
    ctx.restore();

    ctx.textAlign = 'center';
    ctx.fillStyle = '#94a3b8';
    ctx.font = 'bold 14px sans-serif';
    ctx.fillText('CATATAN KEJADIAN (GOL, ASSIST, KARTU)', 450, 326);

    ctx.fillStyle = '#34d399';
    ctx.font = 'bold 17px sans-serif';
    ctx.textAlign = 'right';
    ctx.fillText(homeName, 428, 356, 368);
    ctx.textAlign = 'left';
    ctx.fillText(awayName, 472, 356, 368);

    const formatPngEvent = (ev) => {
      const meta = EVENT_LABELS[ev.event_type] || { icon: '•', label: ev.event_type };
      const pName = ev.display_player_name || ev.player_name || 'Pemain';
      return `${meta.icon} ${pName} — ${meta.label}${ev.minute ? ` (${ev.minute}')` : ''}`;
    };

    ctx.fillStyle = '#f8fafc';
    ctx.font = '16px sans-serif';
    const yStart = 386;
    ctx.textAlign = 'right';
    homeEvents.forEach((ev, idx) => {
      ctx.fillText(formatPngEvent(ev), 428, yStart + idx * 28, 368);
    });
    ctx.textAlign = 'left';
    awayEvents.forEach((ev, idx) => {
      ctx.fillText(formatPngEvent(ev), 472, yStart + idx * 28, 368);
    });
  }

  ctx.textAlign = 'center';
  ctx.fillStyle = '#94a3b8';
  ctx.font = 'bold 17px sans-serif';
  ctx.fillText('Dibuat dengan PubEvent', 450, canvas.height - 26);

  savePngSafe(`hasil-${match.id}.png`, canvas.toDataURL('image/png'));
  showToast('Kartu hasil pertandingan PNG diunduh!');
}

async function loadHome(opts = {}) {
  const safeOpts = opts && !(opts instanceof Event) ? opts : {};
  disconnectTournamentRealtime();
  state.view = 'home';
  state.bundle = null;
  state.publicMode = false;
  updateViewHistory('home', {}, safeOpts);
  const [tRes, sRes, eRes] = await Promise.all([
    api('/api/tournaments'),
    api('/api/sports'),
    api('/api/community-events').catch(() => ({ events: [] })),
  ]);
  state.tournaments = tRes.tournaments || [];
  state.sports = sRes.sports || {};
  state.events = eRes.events || [];
  render();
}

async function loadTournament(id, opts = {}) {
  const safeOpts = opts && !(opts instanceof Event) ? opts : {};
  state.publicMode = false;
  state.bundle = await api(`/api/tournaments/${id}`, { tournamentId: id });
  state.view = 'tournament';
  state.activeTab = state.bundle.tournament.format === 'knockout' ? 'bracket' : 'matches';
  state.matchFilter = 'all';
  state.groupFilter = 'all';
  updateViewHistory('tournament', { id: Number(id) }, safeOpts);
  ensureMatchClockTicker();
  render();
}

window.addEventListener('popstate', (event) => {
  closeDrawer();
  closeModal();
  if (state.publicCodeLock) return;
  const st = event.state || {};
  if (st.view === 'exit-sentinel') {
    if (state.view !== 'home') {
      loadHome({ skipHistory: true }).then(() => openExitConfirmModal());
    } else {
      openExitConfirmModal();
    }
    return;
  }
  if (st.view === 'tournament' && st.id) {
    loadTournament(st.id, { skipHistory: true }).catch(() => loadHome({ skipHistory: true }));
  } else if (st.view === 'tournaments') {
    loadTournamentsListView({ skipHistory: true }).catch(() => loadHome({ skipHistory: true }));
  } else if (st.view === 'events') {
    loadEventsView({ skipHistory: true }).catch(() => loadHome({ skipHistory: true }));
  } else {
    loadHome({ skipHistory: true }).then(() => armBrowserExitGuard());
  }
});

async function init() {
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  }
  api('/api/network-info').then((info) => { state.networkInfo = info; }).catch(() => {});
  initFirebasePresenceAndMessages();

  document.getElementById('btnDrawerToggle')?.addEventListener('click', openDrawer);
  document.getElementById('btnDrawerClose')?.addEventListener('click', closeDrawer);
  document.getElementById('drawerBackdrop')?.addEventListener('click', closeDrawer);
  const markUserInteraction = () => {
    hasUserInteracted = true;
    armBrowserExitGuard();
  };
  document.addEventListener('pointerdown', markUserInteraction, { passive: true });
  document.addEventListener('keydown', markUserInteraction, { passive: true });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeDrawer();
  });
  document.querySelectorAll('[data-drawer-action]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const action = btn.dataset.drawerAction;
      closeDrawer();
      if (action === 'home') {
        state.publicCodeLock = null;
        navigateToHome();
      } else if (action === 'list') {
        state.publicCodeLock = null;
        loadTournamentsListView();
      } else if (action === 'events') {
        state.publicCodeLock = null;
        loadEventsView();
      } else if (action === 'booking-fg') {
        openBookingFgModal();
      } else if (action === 'owner-pin') {
        openOwnerRecoveryModal();
      } else if (action === 'share') {
        openShareAppModal();
      } else if (action === 'support') {
        openSupportModal();
      } else if (action === 'about') {
        openAboutModal();
      } else if (action === 'contact') {
        openContactModal();
      }
    });
  });

  document.getElementById('brandHomeBtn').addEventListener('click', (e) => {
    if (!state.publicCodeLock) {
      e.preventDefault();
      navigateToHome();
    }
  });
  document.getElementById('btnBackHome').addEventListener('click', navigateToHome);
  document.getElementById('btnTogglePublicMode').addEventListener('click', () => {
    if (!state.bundle) return;
    if (state.bundle.is_admin) {
      state.publicMode = !state.publicMode;
      render();
    } else if (state.bundle.tournament.has_pin) {
      openUnlockPinModal();
    } else {
      openClaimPinModal();
    }
  });

  document.querySelectorAll('#mobileBottomNav .bottom-nav-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.activeTab = btn.dataset.tab;
      render();
    });
  });

  const params = new URLSearchParams(window.location.search);
  const pubCode = params.get('public');
  const regCode = params.get('register');
  const targetCode = pubCode || regCode;
  if (targetCode) {
    try {
      state.publicCodeLock = targetCode;
      state.publicMode = true;
      state.bundle = await api(`/api/public/${encodeURIComponent(targetCode)}`);
      state.view = 'tournament';
      state.activeTab = 'matches';
      ensureMatchClockTicker();
      render();
      if (regCode && state.bundle.tournament.registration_open) {
        openSelfRegisterModal();
      }
      return;
    } catch (err) {
      state.publicCodeLock = null;
      state.publicMode = false;
      showToast(err.message);
    }
  }

  const currentHash = (window.location.hash || '').trim();
  const tourHashMatch = currentHash.match(/^#tournament-(\d+)$/);
  const initialLoader = tourHashMatch
    ? () => loadTournament(Number(tourHashMatch[1]))
    : currentHash === '#tournaments'
      ? () => loadTournamentsListView()
      : currentHash === '#events'
        ? () => loadEventsView()
        : null;

  if (initialLoader) {
    try {
      updateViewHistory('home');
      api('/api/sports').then((sRes) => { state.sports = sRes.sports || {}; }).catch(() => {});
      await initialLoader();
      return;
    } catch (err) {
      showToast(err.message);
    }
  }

  await loadHome();
}

function openSelfRegisterModal() {
  const t = state.bundle.tournament;
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">Pendaftaran Tim — ${esc(t.name)}</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <form id="selfRegForm">
        <div class="field">
          <label>Nama Tim</label>
          <input class="input" name="team_name" placeholder="Contoh: Garuda Muda FC" required />
        </div>
        <div class="form-row">
          <div class="field">
            <label>Singkatan (3 huruf)</label>
            <input class="input" name="short_name" maxlength="4" placeholder="GMF" />
          </div>
          <div class="field">
            <label>Warna Tim</label>
            <input class="input" type="color" name="color" value="#10b981" style="height:40px; padding:4px;" />
          </div>
        </div>
        <div class="form-row">
          <div class="field">
            <label>Pelatih / Kapten</label>
            <input class="input" name="coach" placeholder="Nama penanggung jawab" />
          </div>
          <div class="field">
            <label>No. WhatsApp / Kontak</label>
            <input class="input" name="contact" placeholder="08..." />
          </div>
        </div>
        <div class="field">
          <label>Daftar Pemain (1 pemain per baris, format: Nama | No | Posisi)</label>
          <textarea class="input" name="players_text" rows="4" placeholder="Rizky Pratama | 10 | Pivot&#10;Bagas Saputra | 7 | Flank&#10;Dimas Putra | 1 | Kiper"></textarea>
        </div>
        <button class="btn btn-primary" style="width:100%" type="submit">Kirim Pendaftaran</button>
      </form>
    </div>
  `);

  document.getElementById('selfRegForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    const players = f.players_text.value
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const parts = line.split('|').map((s) => s.trim());
        return { name: parts[0], number: parts[1] || null, position: parts[2] || '' };
      });
    try {
      await api(`/api/public/${encodeURIComponent(t.share_code)}/register`, {
        method: 'POST',
        body: {
          team_name: f.team_name.value.trim(),
          short_name: f.short_name.value.trim(),
          color: f.color.value,
          coach: f.coach.value.trim(),
          contact: f.contact.value.trim(),
          players,
        },
      });
      closeModal();
      showToast('Pendaftaran terkirim! Menunggu persetujuan panitia.');
      if (isEditable()) {
        state.bundle = await api(`/api/tournaments/${t.id}`);
        render();
      }
    } catch (err) {
      showToast(err.message);
    }
  });
}

function openAutoScheduleModal() {
  const t = state.bundle.tournament;
  const today = new Date().toISOString().slice(0, 10);
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">Penjadwalan Otomatis Jam & Lapangan</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <form id="autoSchedForm">
        <div class="form-row">
          <div class="field">
            <label>Tanggal Mulai</label>
            <input class="input" type="date" name="start_date" value="${esc(t.start_date || today)}" required />
          </div>
          <div class="field">
            <label>Jam Mulai</label>
            <input class="input" type="time" name="start_time" value="08:00" required />
          </div>
        </div>
        <div class="form-row">
          <div class="field">
            <label>Durasi Slot (menit/laga)</label>
            <input class="input" type="number" name="slot_minutes" min="15" max="240" value="60" required />
          </div>
          <div class="field">
            <label>Maks. Laga per Hari (0 = 1 hari)</label>
            <input class="input" type="number" name="matches_per_day" min="0" max="100" value="8" />
          </div>
        </div>
        <div class="field">
          <label>Daftar Lapangan / Arena (pisahkan dengan koma)</label>
          <input class="input" name="venues" value="${esc(t.location || 'Lapangan A, Lapangan B')}" placeholder="Lapangan A, Lapangan B" />
        </div>
        <label style="display:flex; align-items:center; gap:8px; font-size:0.85rem; margin-bottom:14px;">
          <input type="checkbox" name="only_unscheduled" />
          Hanya atur pertandingan yang belum memiliki jam/lapangan
        </label>
        <button class="btn btn-primary" style="width:100%" type="submit">Terapkan Jadwal Massal</button>
      </form>
    </div>
  `);

  document.getElementById('autoSchedForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      state.bundle = await api(`/api/tournaments/${t.id}/auto-schedule`, {
        method: 'POST',
        body: {
          start_date: f.start_date.value,
          start_time: f.start_time.value,
          slot_minutes: Number(f.slot_minutes.value || 60),
          matches_per_day: Number(f.matches_per_day.value || 0),
          venues: f.venues.value,
          only_unscheduled: f.only_unscheduled.checked,
        },
      });
      closeModal();
      showToast('Jam & lapangan berhasil dijadwalkan!');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
}

function openGroupDrawModal() {
  const { tournament, teams } = state.bundle;
  const numGroups = Math.max(2, Math.min(8, Number(tournament.num_groups || 2)));
  const groupNames = Array.from({ length: numGroups }, (_, i) => `Grup ${String.fromCharCode(65 + i)}`);
  let drawn = {};

  function buildAssignments(shuffle) {
    const pool = [...teams];
    if (shuffle) {
      for (let i = pool.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [pool[i], pool[j]] = [pool[j], pool[i]];
      }
    }
    const res = {};
    groupNames.forEach((g) => (res[g] = []));
    pool.forEach((tm, idx) => {
      const g = shuffle ? groupNames[idx % numGroups] : (groupNames.includes(tm.group_name) ? tm.group_name : groupNames[idx % numGroups]);
      res[g].push(tm);
    });
    return res;
  }

  drawn = buildAssignments(false);

  function renderDrawBody() {
    const container = document.getElementById('drawGroupsGrid');
    if (!container) return;
    container.innerHTML = groupNames
      .map(
        (g) => `
        <div class="draw-group-card">
          <strong style="color:var(--primary); font-size:0.9rem;">${esc(g)}</strong>
          ${(drawn[g] || [])
            .map((tm) => `<div class="draw-team-pill">${teamBadgeHtml(tm)} <span>${esc(tm.name)}</span></div>`)
            .join('')}
        </div>
      `
      )
      .join('');
  }

  showModal(`
    <div class="modal-card" style="max-width:680px;">
      <div class="modal-header">
        <h3 class="modal-title">🎲 Undian Grup — ${esc(tournament.name)}</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <p style="font-size:0.84rem; color:var(--text-muted); margin-top:0;">
        Klik <strong>Acak Undian</strong> untuk mengundi ulang pembagian grup, lalu simpan untuk memperbarui grup & jadwal pertandingan.
      </p>
      <div id="drawGroupsGrid" class="grid grid-2" style="margin-bottom:16px;"></div>
      <div style="display:flex; flex-wrap:wrap; gap:8px;">
        <button class="btn" id="btnShuffleDraw" type="button" style="flex:1;">🎲 Acak Undian</button>
        <button class="btn btn-primary" id="btnApplyDraw" type="button" style="flex:1;">✅ Terapkan & Buat Jadwal</button>
      </div>
    </div>
  `);

  renderDrawBody();
  document.getElementById('btnShuffleDraw').addEventListener('click', () => {
    drawn = buildAssignments(true);
    renderDrawBody();
  });
  document.getElementById('btnApplyDraw').addEventListener('click', async () => {
    const assignments = {};
    for (const [gName, list] of Object.entries(drawn)) {
      list.forEach((tm) => {
        assignments[tm.id] = gName;
      });
    }
    try {
      state.bundle = await api(`/api/tournaments/${tournament.id}/draw-groups`, {
        method: 'POST',
        body: { assignments, regenerate: true },
      });
      closeModal();
      showToast('Hasil undian grup diterapkan & jadwal dibuat!');
      state.activeTab = 'matches';
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
}

function openUnlockPinModal() {
  const t = state.bundle.tournament;
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">🔑 Masuk sebagai Pembuat Turnamen</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <p style="font-size:0.86rem; color:var(--text-muted); margin-top:0;">
        Hanya pembuat turnamen yang dapat mengedit skor, jadwal, tim, dan pengaturan <strong>${esc(t.name)}</strong>.
      </p>
      <form id="unlockPinForm">
        <div class="field">
          <label>Masukkan PIN Pembuat</label>
          <input class="input" type="password" name="pin" placeholder="Masukkan PIN..." required autofocus />
        </div>
        <button class="btn btn-primary" style="width:100%" type="submit">Buka Akses Pembuat</button>
      </form>
      <div style="margin-top:12px; padding-top:10px; border-top:1px dashed var(--border); font-size:0.8rem; color:var(--text-muted); text-align:center;">
        Lupa PIN Rahasia Admin? Pembuat aplikasi dapat melihat atau mereset PIN.
        <div style="margin-top:6px;">
          <button class="btn btn-sm" id="btnOpenTourOwnerRecovery" type="button">🛠️ Pembuat Aplikasi (Cek / Reset PIN)</button>
        </div>
      </div>
    </div>
  `);
  document.getElementById('btnOpenTourOwnerRecovery')?.addEventListener('click', () => {
    openOwnerRecoveryModal('tournament', t.id);
  });
  document.getElementById('unlockPinForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const pin = e.target.pin.value.trim();
    try {
      const res = await api(`/api/tournaments/${t.id}/unlock`, {
        method: 'POST',
        body: { pin },
      });
      if (res.admin_token) setAdminToken(t.id, res.admin_token);
      state.bundle = res;
      state.publicMode = false;
      closeModal();
      showToast('Akses Pembuat aktif!');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
}

function openClaimPinModal() {
  const t = state.bundle.tournament;
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">🔐 Atur PIN Pembuat Turnamen</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <p style="font-size:0.86rem; color:var(--text-muted); margin-top:0;">
        Buat PIN rahasia untuk <strong>${esc(t.name)}</strong> agar penonton tidak dapat mengubah skor atau data turnamen.
      </p>
      <form id="claimPinForm">
        <div class="field">
          <label>PIN Baru (minimal 4 karakter)</label>
          <input class="input" type="password" name="pin" minlength="4" placeholder="Mis. 1234" required autofocus />
        </div>
        <button class="btn btn-primary" style="width:100%" type="submit">Simpan PIN &amp; Aktifkan Kunci</button>
      </form>
    </div>
  `);
  document.getElementById('claimPinForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const pin = e.target.pin.value.trim();
    try {
      const res = await api(`/api/tournaments/${t.id}/claim-pin`, {
        method: 'POST',
        body: { pin },
      });
      if (res.admin_token) setAdminToken(t.id, res.admin_token);
      state.bundle = res;
      state.publicMode = false;
      closeModal();
      showToast('PIN Pembuat disimpan! Hanya pemilik PIN yang bisa mengedit.');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
}

function getStoredOwnerKey() {
  try {
    return sessionStorage.getItem('pubevent_owner_key') || '';
  } catch (_) {
    return '';
  }
}

function setStoredOwnerKey(val) {
  try {
    if (val) sessionStorage.setItem('pubevent_owner_key', val);
    else sessionStorage.removeItem('pubevent_owner_key');
  } catch (_) {}
}

async function openOwnerRecoveryModal(focusKind = '', focusId = 0) {
  const savedKey = getStoredOwnerKey();
  if (!savedKey) {
    showModal(`
      <div class="modal-card">
        <div class="modal-header">
          <h3 class="modal-title">🛠️ Pembuat Aplikasi — Cek PIN Admin</h3>
          <button class="btn btn-sm" data-close-modal type="button">✕</button>
        </div>
        <p style="font-size:0.86rem; color:var(--text-muted); margin-top:0;">
          Khusus Pembuat Aplikasi untuk melihat atau mereset PIN rahasia turnamen/event saat pembuat turnamen lupa PIN-nya.
        </p>
        <form id="ownerKeyForm">
          <div class="field">
            <label>Masukkan Kunci / PIN Pembuat Aplikasi</label>
            <input class="input" type="password" name="master_key" placeholder="Kunci Pembuat Aplikasi..." required autofocus />
          </div>
          <button class="btn btn-primary" style="width:100%" type="submit">🔓 Buka Daftar PIN Admin</button>
        </form>
      </div>
    `);
    document.getElementById('ownerKeyForm')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const key = e.target.master_key.value.trim();
      try {
        await api('/api/owner/recovery', { method: 'POST', body: { master_key: key } });
        setStoredOwnerKey(key);
        openOwnerRecoveryModal(focusKind, focusId);
      } catch (err) {
        showToast(err.message);
      }
    });
    return;
  }

  let data;
  try {
    data = await api('/api/owner/recovery', { method: 'POST', body: { master_key: savedKey } });
  } catch (err) {
    setStoredOwnerKey('');
    showToast(err.message);
    openOwnerRecoveryModal(focusKind, focusId);
    return;
  }

  const tournaments = data.tournaments || [];
  const events = data.events || [];

  const renderItemCard = (item, kind) => {
    const isFocused = focusKind === kind && Number(focusId) === Number(item.id);
    const hasRec = Boolean(item.recovered_pin);
    const pinBadge = hasRec
      ? `<span class="badge badge-green" style="font-size:0.84rem; padding:4px 10px;">🔑 PIN: <strong>${esc(item.recovered_pin)}</strong></span>`
      : item.has_pin
        ? `<span class="badge" style="font-size:0.76rem;">PIN lama (belum tersimpan)</span>`
        : `<span class="badge" style="font-size:0.76rem;">Belum ada PIN</span>`;
    const metaLine =
      kind === 'tournament'
        ? `Kode: ${item.share_code || '-'} · ${item.sport || ''}${item.organizer ? ` · ${item.organizer}` : ''}`
        : `${item.sport || ''}${item.event_date ? ` · ${item.event_date}` : ''}${item.organizer ? ` · ${item.organizer}` : ''}`;

    return `
      <div class="card" data-owner-item-text="${esc((item.name + ' ' + metaLine).toLowerCase())}" style="padding:10px 12px; margin-bottom:8px; ${isFocused ? 'border:2px solid var(--primary);' : ''}">
        <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px; flex-wrap:wrap;">
          <div style="min-width:0; flex:1;">
            <div style="font-weight:800; font-size:0.9rem;">${kind === 'tournament' ? '🏆' : '🔥'} ${esc(item.name)}</div>
            <div style="font-size:0.76rem; color:var(--text-muted); margin-top:2px;">${esc(metaLine)}</div>
          </div>
          ${pinBadge}
        </div>
        <div style="display:flex; flex-wrap:wrap; gap:6px; margin-top:8px;">
          ${hasRec ? `<button class="btn btn-sm" type="button" data-copy-recovered-pin="${esc(item.recovered_pin)}">📋 Salin PIN</button>` : ''}
          <button class="btn btn-primary btn-sm" type="button" data-reset-owner-pin data-kind="${kind}" data-id="${item.id}" data-name="${esc(item.name)}">🔑 Reset PIN Baru</button>
        </div>
      </div>
    `;
  };

  const orderedTours = [...tournaments].sort((a, b) =>
    focusKind === 'tournament' && a.id === focusId ? -1 : focusKind === 'tournament' && b.id === focusId ? 1 : 0
  );
  const orderedEvents = [...events].sort((a, b) =>
    focusKind === 'event' && a.id === focusId ? -1 : focusKind === 'event' && b.id === focusId ? 1 : 0
  );

  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">🛠️ Panel PIN Pembuat Aplikasi</h3>
        <div style="display:flex; gap:6px;">
          <button class="btn btn-sm" id="btnLogoutOwnerMode" type="button">🔒 Kunci</button>
          <button class="btn btn-sm" data-close-modal type="button">✕</button>
        </div>
      </div>
      <div class="field" style="margin-bottom:10px;">
        <input class="input" id="ownerPinSearch" placeholder="Cari nama turnamen, kode, penyelenggara, atau event..." />
      </div>
      <div style="max-height:58dvh; overflow-y:auto; padding-right:2px;" id="ownerRecoveryList">
        <div style="font-size:0.78rem; font-weight:800; color:var(--text-muted); margin-bottom:6px;">TURNAMEN (${orderedTours.length})</div>
        ${orderedTours.length ? orderedTours.map((item) => renderItemCard(item, 'tournament')).join('') : '<div style="font-size:0.82rem; color:var(--text-muted); margin-bottom:10px;">Belum ada turnamen.</div>'}
        <div style="font-size:0.78rem; font-weight:800; color:var(--text-muted); margin:10px 0 6px;">EVENT (${orderedEvents.length})</div>
        ${orderedEvents.length ? orderedEvents.map((item) => renderItemCard(item, 'event')).join('') : '<div style="font-size:0.82rem; color:var(--text-muted);">Belum ada event.</div>'}
      </div>
    </div>
  `);

  document.getElementById('btnLogoutOwnerMode')?.addEventListener('click', () => {
    setStoredOwnerKey('');
    closeModal();
    showToast('Mode Pembuat Aplikasi dikunci');
  });

  document.getElementById('ownerPinSearch')?.addEventListener('input', (e) => {
    const q = e.target.value.trim().toLowerCase();
    document.querySelectorAll('#ownerRecoveryList [data-owner-item-text]').forEach((card) => {
      const match = !q || card.dataset.ownerItemText.includes(q);
      card.style.display = match ? '' : 'none';
    });
  });

  document.querySelectorAll('[data-copy-recovered-pin]').forEach((btn) => {
    btn.addEventListener('click', () => {
      copyTextSafe(btn.dataset.copyRecoveredPin);
      showToast(`PIN disalin: ${btn.dataset.copyRecoveredPin}`);
    });
  });

  document.querySelectorAll('[data-reset-owner-pin]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const newPin = prompt(`Masukkan PIN baru untuk "${btn.dataset.name}" (minimal 4 karakter):`);
      if (!newPin) return;
      const cleanPin = newPin.trim();
      if (cleanPin.length < 4) {
        showToast('PIN baru minimal 4 karakter');
        return;
      }
      try {
        await api('/api/owner/reset-pin', {
          method: 'POST',
          body: {
            master_key: savedKey,
            kind: btn.dataset.kind,
            id: Number(btn.dataset.id),
            new_pin: cleanPin,
          },
        });
        showToast(`PIN baru disimpan: ${cleanPin}`);
        openOwnerRecoveryModal(btn.dataset.kind, Number(btn.dataset.id));
      } catch (err) {
        showToast(err.message);
      }
    });
  });
}

function openCreatePollModal() {
  const t = state.bundle.tournament;
  showModal(`
    <div class="modal-card">
      <div class="modal-header">
        <h3 class="modal-title">Buat Polling Penonton</h3>
        <button class="btn btn-sm" data-close-modal type="button">✕</button>
      </div>
      <form id="createPollForm">
        <div class="field">
          <label>Pertanyaan / Judul Polling</label>
          <input class="input" name="title" placeholder="Contoh: Siapa juara Piala Nusantara?" required />
        </div>
        <div class="field">
          <label>Pilihan Jawaban (1 per baris, minimal 2)</label>
          <textarea class="input" name="options_text" rows="4" placeholder="Pilihan 1&#10;Pilihan 2&#10;Pilihan 3" required></textarea>
        </div>
        <button class="btn btn-primary" style="width:100%" type="submit">Publikasikan Polling</button>
      </form>
    </div>
  `);

  document.getElementById('createPollForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    const options = f.options_text.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    try {
      state.bundle = await api(`/api/tournaments/${t.id}/polls`, {
        method: 'POST',
        body: { poll_type: 'custom', title: f.title.value.trim(), options },
      });
      closeModal();
      showToast('Polling dipublikasikan!');
      render();
    } catch (err) {
      showToast(err.message);
    }
  });
}

function setupSplashScreen() {
  const splash = document.getElementById('splashScreen');
  if (!splash) return;
  try {
    if (sessionStorage.getItem('pubevent_splash_seen') === '1') {
      splash.remove();
      return;
    }
    sessionStorage.setItem('pubevent_splash_seen', '1');
  } catch (_) {}

  const dismiss = () => {
    if (splash.dataset.closing) return;
    splash.dataset.closing = '1';
    splash.classList.add('fade-out');
    setTimeout(() => splash.remove(), 480);
  };
  setTimeout(dismiss, 5000);
}

setupSplashScreen();

init().catch((err) => {
  document.getElementById('appRoot').innerHTML = `<div class="card empty-state">Gagal memuat aplikasi: ${esc(err.message)}</div>`;
});
