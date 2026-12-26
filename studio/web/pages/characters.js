import { h, icon, btn, api, act, head, section, field, seg, sheet, play, remove, run, whileOpen, estimate, toast } from '../kit.js';
import { progressPanel } from '../live.js';

const img = (c, f) => h('img', { src: `/media/characters/${c.id}/${f}.png?v=${Math.round(c.updated)}`, alt: f.replace(/^sheet\d_/, '').replace('_', ' '), loading: 'lazy' });
const VIEWS = ['front', 'side', 'back', 'three_quarter', 'face', 'smirk', 'happy', 'worried', 'determined'];
const HINT = 'Age, skin, hair, clothes and colours, in one or two sentences.';

export default async function characters(view) {
  const voices = await api('items/voices'), voiceOf = id => voices.find(v => v.id === id);
  const grid = h('div', { class: 'grid' }), drafts = h('div', { class: 'sec' });
  const load = act(async () => {
    const all = await api('items/characters'), done = all.filter(c => c.picked), open = all.filter(c => !c.picked);
    grid.replaceChildren(...(done.length ? done.map(card) : [h('div', { class: 'empty', style: 'grid-column:1/-1' }, h('b', {}, 'No characters yet'), h('p', { class: 'muted' }, 'Upload a picture and the studio will draw sheets to choose from.'))]));
    drafts.hidden = !open.length;
    drafts.replaceChildren(h('h2', {}, 'Waiting for your choice'), ...open.map(draft));
  });

  const card = c => h('div', { class: 'card' }, h('button', { class: 'thumb face', type: 'button', onclick: () => look(c), 'aria-label': `See ${c.name}` }, img(c, 'face')),
    h('div', { class: 'row nowrap' }, h('div', { class: 'grow' }, h('b', { class: 'cut' }, c.name), h('p', { class: 'small muted cut' }, c.voice ? 'Voice: ' + (voiceOf(c.voice)?.name ?? 'missing') : 'No voice yet')), !c.ready && h('span', { class: 'badge warn' }, 'Views missing')),
    h('div', { class: 'row' }, c.ready ? btn('See sheet', () => look(c)) : btn('Draw missing views', act(() => run('sheet', { id: c.id }))), btn('Edit', () => edit(c), { kind: 'ghost' }), c.ready && btn('New look', () => restyle(c), { kind: 'ghost' }), btn('Delete', remove('characters', c, c.name, load), { kind: 'ghost danger' })));

  const look = c => {
    const v = voiceOf(c.voice);
    const d = h('dialog', { class: 'wide', onclose: () => d.remove() }, h('form', { method: 'dialog' }, h('h2', {}, c.name), h('p', { class: 'muted' }, c.description),
      h('div', { class: 'views' }, VIEWS.filter(f => c.ready || ['front', 'side', 'back', 'face'].includes(f)).map(f => { const fig = h('figure', {}, img(c, f), h('figcaption', { class: 'small muted' }, f.replace('_', ' '))); fig.querySelector('img').onerror = () => fig.remove(); return fig; })),
      h('div', { class: 'row' }, v?.ready && play(`/media/voices/${v.id}/preview.wav?v=${v.preview_at}`, 'Hear voice'), h('button', { class: 'btn large' }, 'Close'))));
    document.body.append(d); d.showModal();
  };

  const draft = c => {
    const box = h('div', { class: 'panel' }, h('div', { class: 'row' }, h('div', { class: 'grow' }, h('b', {}, 'New character'), h('p', { class: 'small muted' }, c.description || 'No description yet')),
      btn('Delete', remove('characters', c, 'this draft', load), { kind: 'ghost danger' })));
    const sheets = Object.entries(c.options), full = sheets.every(([, v]) => v.length === 4);
    for (const [n, views] of sheets) if (views.length) box.append(h('div', { class: 'sheetrow' }, h('div', { class: 'views four' }, views.map(f => h('figure', {}, img(c, `sheet${n}_${f}`)))),
      h('div', { class: 'row' }, h('b', { class: 'grow' }, 'Sheet ' + n), views.length === 4 ? btn('Use this sheet', () => choose(c, +n), { ic: 'check' }) : h('small', { class: 'muted' }, 'Still drawing'))));
    box.append(h('div', { class: 'row' }, full ? btn('Draw 3 new sheets', () => again(c), { ic: 'refresh-cw' }) : [btn('Draw sheets', act(() => run('sheet', { id: c.id })), { ic: 'sparkles' }), estimate('sheet', { id: c.id })]));
    return box;
  };

  const fields = c => [field('Name', h('input', { class: 'input', name: 'name', value: c.name, required: true, maxLength: 60 })),
    field('What they look like', h('textarea', { name: 'description', required: true, maxLength: 600 }, c.description), HINT + ' This keeps the character the same in every shot.'),
    field('Voice', h('select', { name: 'voice' }, h('option', { value: '' }, 'No voice yet'), voices.map(v => h('option', { value: v.id, selected: v.id === c.voice }, v.name))))];
  const values = f => ({ name: f.elements.name.value, description: f.elements.description.value, voice: f.elements.voice.value || null });
  const edit = c => sheet({ title: 'Edit character', body: fields(c), save: async f => { await api('characters/' + c.id, 'PATCH', values(f)); load(); } });
  const choose = (c, n) => sheet({ title: `Use sheet ${n}`, ok: 'Save character', body: [...fields(c), h('p', { class: 'small muted' }, 'The other sheets and the uploaded pictures are deleted. The studio then draws 5 more views, which takes a few minutes.')],
    save: async f => { await api(`characters/${c.id}/choose`, 'POST', { ...values(f), sheet: n }); load(); await run('sheet', { id: c.id }); } });
  const again = c => sheet({ title: 'Draw 3 new sheets', ok: 'Draw', body: [h('p', { class: 'muted' }, 'The current sheets will be deleted.'), field('What they look like', h('textarea', { name: 'description' }, c.description), HINT)],
    save: async f => { await api(`characters/${c.id}/again`, 'POST', { description: f.elements.description.value }); load(); await run('sheet', { id: c.id }); } });

  const restyle = c => { let style = 'comic'; return sheet({ title: `Draw ${c.name} in another look`, ok: 'Draw 3 sheets', body: [h('p', { class: 'muted' }, `This makes a separate copy. ${c.name} stays as it is, in the library and in your stories.`),
    h('div', { class: 'field' }, h('span', {}, 'Look'), seg([['comic', 'Comic film'], ['soft', 'Soft cinematic'], ['studio', 'Bold outlines']], style, v => { style = v; })), field('What they look like', h('textarea', { name: 'description', required: true, maxLength: 600 }, c.description), HINT + ' Name the trousers and shoes too, so they can be shown.')],
    save: async f => { const n = await api(`characters/${c.id}/restyle`, 'POST', { look: style, description: f.elements.description.value }); load(); await run('sheet', { id: n.id }); } }); };

  function add() {
    let files = [], style = 'comic';
    const previews = h('div', { class: 'row' }), pick = h('input', { type: 'file', accept: 'image/*', multiple: true, hidden: true, onchange: () => take(pick.files) });
    const take = list => { files = [...files, ...[...list].filter(f => f.type.startsWith('image/'))].slice(0, 3); previews.replaceChildren(...files.map((f, i) => { const src = URL.createObjectURL(f); return h('button', { type: 'button', class: 'mini', title: 'Remove', 'aria-label': 'Remove ' + f.name, onclick: () => { files.splice(i, 1); take([]); } }, h('img', { src, alt: '', onload: () => URL.revokeObjectURL(src) })); })); pick.value = ''; };
    const drop = h('div', { class: 'drop', ondragover: e => e.preventDefault(), ondrop: e => { e.preventDefault(); take(e.dataTransfer.files); } }, btn('Choose pictures', () => pick.click(), { ic: 'upload' }), pick, previews, h('small', { class: 'muted' }, 'Up to 3 pictures of the same character. A clear, full-body picture works best.'));
    sheet({ title: 'New character', ok: 'Draw 3 sheets', body: [drop, h('div', { class: 'field' }, h('span', {}, 'Look'), seg([['comic', 'Comic film'], ['soft', 'Soft cinematic'], ['studio', 'Bold outlines'], ['keep', "Keep the picture's look"]], style, v => { style = v; })),
      field('What they look like', h('textarea', { name: 'description', maxLength: 600 }), HINT + ' Optional now, but it helps.'),
      h('label', { class: 'check' }, h('input', { type: 'checkbox', name: 'ok' }), 'I made these pictures, or have permission to use them, including from any real person shown.')],
    save: async f => {
      if (!files.length) throw new Error('Choose at least one picture first.');
      const c = await api('characters', 'POST', { look: style, description: f.elements.description.value, permission: f.elements.ok.checked });
      try { for (const x of files) await api(`characters/${c.id}/picture`, 'POST', x); } catch (e) { await api('items/characters/' + c.id, 'DELETE'); throw e; }
      load(); await run('sheet', { id: c.id });
    } });
  }
  view.append(head('users', 'Characters'), h('div', { class: 'page' }, progressPanel(j => j.type === 'sheet'), drafts,
    section('Character library', 'Characters you can put in a story.', btn('New character', add, { kind: 'primary', ic: 'plus' }), grid)));
  whileOpen(grid, load);
  await load();
}
