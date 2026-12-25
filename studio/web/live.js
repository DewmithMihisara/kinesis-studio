// Live readings, warnings and the progress panel. Updates once a second on every page.
import { $, h, icon, btn, api, act, ask, clock, gb, toast } from './kit.js';

export let last = null;
export let hist = [];
const listeners = new Set();
export const onStatus = fn => { listeners.add(fn); if (last) fn(last); return () => listeners.delete(fn); };
let missed = 0, first = true, beeped = 0, audio, doneSeen = null;

const pct = (a, b) => 100 * a / b;
const meter = (label, value, percent, level) => h('div', { class: 'meter ' + (level || '') },
  h('div', {}, h('span', {}, label), h('b', {}, value)), percent == null ? null : h('progress', { max: 100, value: Math.min(100, percent), 'aria-label': label }));

export function meters(s, full) {
  const n = s.now, g = n.gpu, L = n.levels || {}, old = L.gpu_lost !== 'ok' || !g;
  const m = old ? [meter('Graphics card', 'No reading', null, 'danger')] : [
    meter('VRAM', `${g.vram_used.toFixed(1)} / ${g.vram_total.toFixed(0)} GB`, pct(g.vram_used, g.vram_total), L.vram),
    meter('GPU temperature', g.temp + ' °C', g.temp, L.gpu_temp)];
  m.push(meter('RAM', `${n.ram_used.toFixed(1)} / ${n.ram_total.toFixed(0)} GB`, pct(n.ram_used, n.ram_total)),
    meter('RAM + page file', pct(n.commit_used, n.commit_total).toFixed(0) + '%', pct(n.commit_used, n.commit_total), L.commit));
  if (full) {
    if (!old) m.push(meter('GPU load', (g.load ?? 0) + '%', g.load), meter('GPU power', g.power == null ? 'Not reported' : g.power.toFixed(0) + ' W'), meter('GPU fan', g.fan == null ? 'Not reported' : g.fan + '%', g.fan));
    m.push(meter('Processor load', n.cpu.toFixed(0) + '%', n.cpu), meter('Processor temperature', 'Not available'));
    for (const [d, free] of Object.entries(n.disks)) m.push(meter('Free on ' + d.slice(0, 2), free.toFixed(0) + ' GB', null, L['disk ' + d]));
  }
  return m;
}

export function chart() {
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 600 150'); svg.setAttribute('preserveAspectRatio', 'none'); svg.setAttribute('class', 'chart');
  svg.setAttribute('role', 'img'); svg.setAttribute('aria-label', 'GPU temperature, VRAM and RAM over the last 10 minutes');
  const t = Date.now() / 1000;
  const path = (d, c) => { const p = document.createElementNS(NS, 'path'); p.setAttribute('d', d); p.setAttribute('fill', 'none'); p.setAttribute('stroke', c); p.setAttribute('stroke-width', '2'); p.setAttribute('vector-effect', 'non-scaling-stroke'); svg.append(p); };
  for (const v of [0, 50, 100]) path(`M0 ${147 - v * 1.44}H600`, '#0000000f');
  for (const [k, c] of [['temp', '#c2410c'], ['vram', '#266df0'], ['ram', '#0f766e']]) {
    let d = '', pen = false;
    for (const p of hist) { const x = 600 - (t - p.at); if (p[k] == null || x < 0) { pen = false; continue; } d += (pen ? 'L' : 'M') + x.toFixed(1) + ' ' + (147 - p[k] * 1.44).toFixed(1); pen = true; }
    path(d || 'M0 0', c);
  }
  return h('div', {}, svg, h('div', { class: 'key small muted' }, ...[['#c2410c', 'GPU temperature (°C)'], ['#266df0', 'VRAM (%)'], ['#0f766e', 'RAM (%)']].map(([c, l]) => { const i = h('i'); i.style.background = c; return h('span', {}, i, l); }), h('span', {}, 'Last 10 minutes, 0 to 100')));
}

const STAGE = { starting: 'Getting ready', KSampler: 'Drawing', KSamplerAdvanced: 'Drawing', SamplerCustomAdvanced: 'Drawing', VAEDecode: 'Finishing the picture', MMAudioSampler: 'Making the sound', ImageUpscaleWithModel: 'Enlarging', FrameInterpolate: 'Smoothing', practice: 'Practising' };
export function stepText(j) {
  const p = j.step || {}, parts = [];
  if (p.label) parts.push(p.label);
  if (p.shots > 1) parts.push(`${p.shot} of ${p.shots}`);
  if (p.stage) parts.push(STAGE[p.stage] || (/Load/.test(p.stage) ? 'Loading the AI model' : /^[A-Z]/.test(p.stage) ? 'Working' : p.stage[0].toUpperCase() + p.stage.slice(1)));
  if (p.steps) parts.push(`step ${p.step} of ${p.steps}`);
  return parts.join(' · ');
}

const big = (label, value) => h('div', {}, h('small', { class: 'muted' }, label), h('b', { class: 'num' }, value));

// The full progress panel. match(job) picks which jobs belong to the page showing it.
export function progressPanel(match = () => true) {
  const box = h('div', { class: 'sec', hidden: true });
  const draw = s => {
    if (!box.isConnected && box.dataset.on) { off(); return; }
    box.dataset.on = '1';
    const mine = s.queue.jobs.filter(j => ['running', 'waiting', 'stopped', 'paused'].includes(j.state) && match(j));
    const failed = s.queue.jobs.filter(j => j.state === 'failed' && match(j) && Date.now() / 1000 - j.finished < 3600);
    box.hidden = !mine.length && !failed.length;
    box.replaceChildren(...mine.map(j => j.state === 'running' ? running(j, s) : waiting(j, s)), ...failed.map(j => h('div', { class: 'work' },
      h('div', { class: 'row' }, h('b', { class: 'grow' }, j.title), h('span', { class: 'badge bad' }, 'Failed'), btn('Dismiss', act(() => api('jobs/' + j.id, 'DELETE')))), h('p', { class: 'muted' }, j.error))));
  };
  const off = onStatus(draw);
  return box;
}

function running(j, s) {
  const total = j.left == null ? null : j.elapsed + j.left, pk = j.peak || {};
  return h('div', { class: 'work' },
    h('div', { class: 'row' }, h('b', { class: 'grow' }, j.title), j.late && h('span', { class: 'badge warn' }, 'Slower than estimated'), h('span', { class: 'badge ok dot' }, 'Generating')),
    h('div', { class: 'times' }, big('Time taken', clock(j.elapsed)), big('Time left, about', clock(j.left)), big('First estimate', clock(j.estimate)),
      big('Finishes around', j.left == null ? '–' : new Date(Date.now() + j.left * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }))),
    h('progress', { max: 1, value: total ? Math.min(.99, j.elapsed / total) : 0, 'aria-label': 'Progress' }),
    h('small', { class: 'muted num' }, stepText(j)),
    h('div', { class: 'stats' }, meters(s, true)), chart(),
    h('div', { class: 'row' }, h('small', { class: 'muted num grow' }, pk.temp ? `Peak so far: ${gb(pk.vram)} VRAM, ${gb(pk.ram)} RAM, ${pk.temp} °C` : ''),
      btn(s.stop_after_shot ? 'Will stop after this item (undo)' : 'Stop after this item', act(() => api('stop-after-shot?on=' + !s.stop_after_shot, 'POST'))),
      btn('EMERGENCY STOP', stopNow, { kind: 'danger-fill', ic: 'octagon-x' })));
}

function waiting(j, s) {
  const held = j.state !== 'waiting';
  return h('div', { class: 'work' }, h('div', { class: 'row' },
    h('div', { class: 'grow' }, h('b', {}, j.title), h('p', { class: 'muted small num' }, held ? 'Finished parts are kept.' : s.queue.note || `Waiting. Takes about ${clock(j.estimate)}`)),
    h('span', { class: 'badge' + (held ? ' warn' : '') }, held ? (j.state === 'paused' ? 'Paused' : 'Stopped') : 'Waiting'),
    held && btn('Resume', act(() => api('resume', 'POST')), { kind: 'primary', ic: 'play' }),
    btn('Remove', act(async () => { if (await ask({ title: 'Remove this job?', body: 'Finished parts are kept. You can start it again later.', ok: 'Remove' })) await api('jobs/' + j.id, 'DELETE'); }))));
}

export async function stopNow() {
  $('stop').lastChild.textContent = 'STOPPING…';
  try { await api('stop', 'POST'); } catch { toast('The studio did not answer, so the stop was not received. Close its window to stop everything.'); }
}

function warnings(s) {
  const b = $('banner'), n = s.now.notes || [], c = s.cutoff, top = n[0], busy = s.running.length > 0;
  const level = busy && top ? top.level : top?.level === 'danger' ? 'warn' : top?.level;
  document.body.dataset.level = busy && top?.level === 'danger' ? 'danger' : '';
  const show = (cls, title, text, extra) => { b.hidden = false; b.className = cls; b.replaceChildren(icon(cls === 'ok' ? 'check' : 'triangle-alert'), h('div', {}, h('b', {}, title), ' ', text), extra || ''); };
  const resume = btn('Resume', act(() => api('resume', 'POST')), { ic: 'play' });
  if (c.phase === 'stopping') show('warn', 'Stopping everything.', c.reason);
  else if (c.phase === 'failed') show('danger', 'Some of it is still running:', c.still_running.join(', ') + '. Press EMERGENCY STOP again, or end it in Task Manager.');
  else if (document.body.dataset.level === 'danger') {
    show('danger', top.text + '.', top.stops_in == null ? top.advice : `Automatic stop in ${Math.ceil(top.stops_in)} seconds.`);
    alarm(top.text);
  } else if (s.blocked) show(top ? 'warn' : 'ok', 'Stopped safely.', `${s.blocked.reason}. Finished parts are kept.` + (c.seconds ? ` It took ${c.seconds} seconds.` : '') + (top ? ` ${top.text}. ${top.advice}` : ''), resume);
  else if (top) show('warn', top.text + '.', top.advice);
  else b.hidden = true;
}

function alarm(text) {
  if (Date.now() - beeped < 2000) return;
  if (Date.now() - beeped > 30000 && window.Notification?.permission === 'granted') new Notification('Kinesis Studio: danger', { body: text });
  beeped = Date.now();
  try {
    audio ||= new AudioContext(); const o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = 880; g.gain.value = .15; o.connect(g).connect(audio.destination); o.start(); o.stop(audio.currentTime + .35);
  } catch { /* the browser blocks sound until the first click */ }
}

function sidebar(s) {
  $('meters').replaceChildren(...meters(s));
  const j = s.queue.jobs.find(j => j.state === 'running') || s.queue.jobs.find(j => ['stopped', 'paused', 'waiting'].includes(j.state));
  $('sidejob').replaceChildren(...(j ? [h('a', { class: 'sidejob small', href: '#system' }, h('div', {}, h('b', { class: 'cut' }, j.title),
    h('span', { class: 'muted num' }, j.state === 'running' ? clock(j.left) + ' left' : j.state)), j.state === 'running' && h('progress', { max: 1, value: j.left == null ? 0 : Math.min(.99, j.elapsed / (j.elapsed + j.left)) }),
    j.state === 'running' && h('div', { class: 'muted num' }, h('span', {}, `${clock(j.elapsed)} of about ${clock(j.elapsed + (j.left ?? 0))}`)))] : []));
  if (s.cutoff.phase !== 'stopping') $('stop').lastChild.textContent = 'EMERGENCY STOP';
}

async function tick() {
  try {
    const r = await fetch('/api/status?history=' + first, { signal: AbortSignal.timeout(4000) });
    const s = await r.json(), n = s.now;
    if (n.at) {
      if (Date.now() / 1000 - n.at > 6) throw new Error('stalled');
      if (first) hist = s.history; first = false; missed = 0;
      const g = n.levels.gpu_lost === 'ok' && n.gpu;
      if (!hist.length || hist.at(-1).at < n.at) hist.push({ at: n.at, temp: g ? g.temp : null, vram: g ? pct(g.vram_used, g.vram_total) : null, ram: pct(n.ram_used, n.ram_total) });
      hist = hist.slice(-600); last = s;
      sidebar(s); warnings(s);
      for (const fn of [...listeners]) fn(s);
      const done = s.queue.jobs.filter(j => ['done', 'failed'].includes(j.state)).map(j => j.id).join();
      if (doneSeen !== null && done !== doneSeen) dispatchEvent(new CustomEvent('jobdone'));
      doneSeen = done;
    }
  } catch {
    if (++missed > 2) {
      const b = $('banner'); b.hidden = false; b.className = 'danger';
      b.replaceChildren(icon('triangle-alert'), h('div', {}, h('b', {}, 'The studio is not answering.'), ' These readings are old, and EMERGENCY STOP may not work from this page. Close the studio window to stop everything, then start it again.'));
    }
  }
  setTimeout(tick, 1000);
}

export function begin() {
  $('stop').onclick = stopNow;
  addEventListener('click', () => { audio ||= new AudioContext(); }, { once: true });
  tick();
}
