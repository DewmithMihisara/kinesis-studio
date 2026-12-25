// Small helpers shared by every page. Text always goes in as text, never as HTML.
export const $ = id => document.getElementById(id);

export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (k in el && !['list', 'form', 'style', 'href'].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(9).filter(k => k != null && k !== false));
  return el;
}

export function icon(name) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const u = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  u.setAttribute('href', '/web/icons.svg#' + name);
  s.setAttribute('class', 'icon'); s.setAttribute('aria-hidden', 'true');
  s.append(u);
  return s;
}

export const btn = (label, onclick, { kind = '', ic, ...rest } = {}) =>
  h('button', { type: 'button', class: 'btn ' + kind, onclick, ...rest }, ic && icon(ic), label);

export const field = (label, input, hint) => h('label', { class: 'field' }, h('span', {}, label), input, hint && h('small', { class: 'muted' }, hint));

export function seg(options, value, onpick, fit) {
  const box = h('div', { class: 'seg' + (fit ? ' fit' : ''), role: 'group' });
  box.append(...options.map(([v, label]) => h('button', {
    type: 'button', 'aria-pressed': String(v === value),
    onclick: e => { for (const b of box.children) b.setAttribute('aria-pressed', String(b === e.currentTarget)); onpick(v); },
  }, label)));
  return box;
}

export async function api(path, method = 'GET', body) {
  const file = body instanceof Blob;
  let r;
  try {
    r = await fetch('/api/' + path, {
      method, body: body == null ? undefined : file ? body : JSON.stringify(body),
      headers: { ...(method !== 'GET' && { 'X-Studio': '1' }), ...(body != null && !file && { 'Content-Type': 'application/json' }) },
    });
  } catch { throw new Error('The studio did not answer. Check that its window is still open.'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Something went wrong. Please try again.');
  return data;
}

let hide;
export function toast(text) {
  $('toast').textContent = text; $('toast').hidden = false;
  clearTimeout(hide); hide = setTimeout(() => { $('toast').hidden = true; }, 6000);
}

// Wraps a click handler: shows problems as a message instead of losing them.
export const act = fn => async e => {
  const b = e?.currentTarget; if (b?.tagName === 'BUTTON') b.disabled = true;
  try { await fn(e); } catch (err) { toast(err.message); } finally { if (b?.tagName === 'BUTTON') b.disabled = false; }
};

export function ask({ title, body, ok = 'Continue', danger }) {
  return new Promise(done => {
    const d = h('dialog', { onclose: () => { done(d.returnValue === 'ok'); d.remove(); } },
      h('form', { method: 'dialog' }, h('h2', {}, title), typeof body === 'string' ? h('p', { class: 'muted' }, body) : body,
        h('div', { class: 'row' }, h('button', { class: 'btn large', value: '' }, 'Cancel'),
          h('button', { class: 'btn large ' + (danger ? 'danger-fill' : 'primary'), value: 'ok' }, ok))));
    document.body.append(d); d.showModal();
  });
}

export function clock(s) {
  if (s == null) return '–';
  s = Math.round(s);
  const hrs = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, sec = String(s % 60).padStart(2, '0');
  return hrs ? `${hrs}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
}
export const bytes = b => b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? Math.round(b / 1e6) + ' MB' : b ? Math.ceil(b / 1e3) + ' KB' : '0 MB';
export const gb = v => v == null ? 'n/a' : v.toFixed(1) + ' GB';

export const head = (ic, title, ...right) => h('div', { class: 'head' }, icon(ic), title, h('span', { class: 'grow' }), right);
export const section = (title, note, action, ...kids) => h('section', { class: 'sec' },
  h('header', {}, h('div', {}, h('h2', {}, title), note && h('p', { class: 'muted' }, note)), action), kids);

export async function run(type, params) {
  let r = await api('jobs', 'POST', { type, params });
  if (r.confirm) {
    if (!await ask({ title: 'This will be close to the memory limit', body: r.confirm, ok: 'Start anyway' })) return null;
    r = await api('jobs', 'POST', { type, params, confirmed: true });
  }
  return r.job;
}

// "Takes about 4:30", or the reason it cannot start, shown beside a Generate button.
export function estimate(type, params) {
  const el = h('small', { class: 'muted num' }, 'Checking the time needed…');
  api('estimate', 'POST', { type, params }).then(e => {
    el.textContent = !e.items ? 'Everything here is already made' : e.seconds == null ? 'No time estimate yet: this has never run on this PC' : `Takes about ${clock(e.seconds)}`;
    if (e.level !== 'ok') { el.textContent += '. ' + e.message; el.style.color = e.level === 'no' ? 'var(--bad)' : 'var(--warn)'; }
  }).catch(e => { el.textContent = e.message; });
  return el;
}

// One shared player, so starting a sound stops the one before.
const player = new Audio();
let playing = null;
const settle = () => { if (playing) { playing.replaceChildren(icon('play'), playing.dataset.label); playing = null; } };
player.onended = settle;
export function play(url, label = 'Play', opts = {}) {
  const b = btn(label, () => {
    if (playing === b) { player.pause(); settle(); return; }
    settle(); player.src = url; player.loop = !!opts.loop;
    player.play().catch(() => { settle(); toast('That sound could not be played.'); });
    playing = b; b.replaceChildren(icon('pause'), 'Stop');
  }, { ic: 'play', kind: opts.kind || '' });
  b.dataset.label = label;
  return b;
}
export const hush = () => { player.pause(); settle(); };

// A dialog with a form. save(form) does the work; its problems are shown inside the dialog.
export function sheet({ title, body, ok = 'Save', save }) {
  const err = h('p', { class: 'small', style: 'color:var(--bad)', role: 'alert', hidden: true });
  const go = h('button', { class: 'btn large primary' }, ok);
  const d = h('dialog', { onclose: () => { hush(); d.remove(); } }, h('form', {
    onsubmit: async e => {
      e.preventDefault(); go.disabled = true; go.textContent = 'Working…'; err.hidden = true;
      try { await save(e.target); d.close(); } catch (x) { err.textContent = x.message; err.hidden = false; }
      go.disabled = false; go.textContent = ok;
    },
  }, h('h2', {}, title), body, err, h('div', { class: 'row' }, btn('Cancel', () => d.close(), { kind: 'large' }), go)));
  document.body.append(d); d.showModal();
  return d;
}

export const remove = (kind, item, name, after) => act(async () => {
  if (item.used_by?.length) { toast(`Still used by ${item.used_by.join(', ')}. Replace it there first.`); return; }
  if (!await ask({ title: `Delete ${name}?`, body: `This frees ${bytes(item.bytes)} and cannot be undone.`, ok: 'Delete', danger: true })) return;
  await api(`items/${kind}/${item.id}`, 'DELETE'); after();
});

// Keeps a page's list fresh when a job ends, for as long as the page is open.
export function whileOpen(el, fn) {
  const go = () => { if (!el.isConnected) return removeEventListener('jobdone', go); fn(); };
  addEventListener('jobdone', go);
}

// Replaces what is inside an element, skipping empty parts.
export const fill = (el, ...kids) => el.replaceChildren(...kids.flat(9).filter(k => k != null && k !== false));
export const many = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
