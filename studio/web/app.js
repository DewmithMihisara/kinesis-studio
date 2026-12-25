import { $, h, icon, head, toast, hush } from './kit.js';
import { begin } from './live.js';

const PAGES = [
  ['Library'], ['voices', 'Voices', 'mic'], ['characters', 'Characters', 'users'], ['sounds', 'Sounds', 'volume-2'],
  ['Make'], ['stories', 'Stories', 'book-open'], ['generator', 'Generator', 'clapperboard'], ['videos', 'Videos', 'film'],
  ['Studio'], ['system', 'System', 'activity'],
];
$('nav').append(...PAGES.map(([id, label, ic]) => label ? h('a', { href: '#' + id, id: 'nav-' + id }, icon(ic), label) : h('h3', {}, id)));

let turn = 0;
async function show() {
  const [id, ...rest] = location.hash.slice(1).split('/'), page = PAGES.find(p => p[1] && p[0] === id);
  if (!page) { location.replace('#voices'); return; }
  const mine = ++turn; hush();
  for (const d of document.querySelectorAll('dialog[open]')) d.close();
  for (const a of $('nav').querySelectorAll('a')) a.id === 'nav-' + id ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  document.title = page[1] + ' · Kinesis Studio';
  const view = h('div', { style: 'display:contents' });
  try { const m = await import(`./pages/${id}.js`); await m.default(view, ...rest); }
  catch (e) { console.error(e); view.replaceChildren(head(page[2], page[1]), h('div', { class: 'page' }, h('div', { class: 'empty' }, h('b', {}, 'This page could not be opened'), h('p', { class: 'muted' }, e.message)))); }
  if (mine === turn) $('view').replaceChildren(view);
}
addEventListener('hashchange', show);
addEventListener('unhandledrejection', e => toast(e.reason?.message || 'Something went wrong.'));
begin(); show();
