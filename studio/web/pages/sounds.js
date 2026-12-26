import { h, btn, api, act, head, section, field, seg, sheet, play, remove, run, whileOpen, clock, estimate, toast } from '../kit.js';
import { progressPanel } from '../live.js';

const url = (s, f) => `/media/sounds/${s.id}/${f}.flac?v=${Math.round(s.updated)}`;
const KIND = { background: 'Background', effect: 'Effect', music: 'Music' };

export default function sounds(view) {
  let all = [], show = 'all', find = '';
  const grid = h('div', { class: 'grid' }), drafts = h('div', { class: 'sec' });
  const load = act(async () => { all = await api('items/sounds'); draw(); });
  const draw = () => {
    const words = find.toLowerCase(), ready = all.filter(s => s.ready);
    const list = ready.filter(s => (show === 'all' || s.group === show) && [s.name, ...s.tags].join(' ').toLowerCase().includes(words));
    grid.replaceChildren(...(list.length ? list.map(card) : [h('div', { class: 'empty', style: 'grid-column:1/-1' }, h('b', {}, ready.length ? 'Nothing matches' : 'No sounds yet'), h('p', { class: 'muted' }, ready.length ? 'Try another word or group.' : 'Upload a sound you have, or describe one and let the studio make it.'))]));
    const open = all.filter(s => !s.ready); drafts.hidden = !open.length;
    drafts.replaceChildren(h('h2', {}, 'Waiting for your choice'), ...open.map(draft));
  };
  const card = s => h('div', { class: 'tile' }, h('div', { class: 'top' }, h('div', {}, h('b', { class: 'cut', title: s.name }, s.name), h('small', { class: 'muted num' }, [KIND[s.group], clock(s.seconds), s.loops && 'loops'].filter(Boolean).join(' · ')))),
    s.tags.length ? h('div', { class: 'row' }, s.tags.map(t => h('span', { class: 'badge' }, t))) : h('small', { class: 'muted' }, s.used_by.length ? 'Used by ' + s.used_by.join(', ') : 'Not used yet'),
    h('div', { class: 'row' }, play(url(s, 'sound'), 'Play', { loop: s.loops }), btn('Edit', () => edit(s), { kind: 'ghost' }), btn('Delete', remove('sounds', s, s.name, load), { kind: 'ghost danger' })));
  const draft = s => {
    const box = h('div', { class: 'tile' }, h('div', { class: 'top' }, h('div', {}, h('b', {}, s.name), h('small', { class: 'muted' }, `${KIND[s.group]}: ${s.prompt}`))));
    const made = s.options || [];
    for (const n of made) box.append(h('div', { class: 'option' }, h('span', { class: 'grow' }, 'Option ' + n), play(url(s, 'option_' + n), 'Play', { loop: s.group === 'background' }),
      btn('Use this', act(async () => { await api(`sounds/${s.id}/choose`, 'POST', { option: n }); toast('Saved. The other options were deleted.'); load(); }), { ic: 'check' })));
    box.append(h('div', { class: 'row' }, made.length < 3 ? [btn(made.length ? 'Make the rest' : 'Generate', act(() => run('sound', { id: s.id })), { ic: 'sparkles' }), estimate('sound', { id: s.id })]
      : btn('Make 3 new options', () => again(s), { ic: 'refresh-cw' }), btn('Delete', remove('sounds', s, s.name, load), { kind: 'ghost danger' })));
    return box;
  };
  const kinds = (v, set, music) => seg([['effect', 'Effect'], ['background', 'Background'], ...(music ? [['music', 'Music']] : [])], v, set);
  function edit(s) {
    let g = s.group;
    sheet({ title: 'Edit sound', body: [field('Name', h('input', { class: 'input', name: 'name', value: s.name, required: true })), kinds(g, v => { g = v; }, true),
      field('Tags', h('input', { class: 'input', name: 'tags', value: s.tags.join(', ') }), 'Separate tags with commas.')],
    save: async f => { await api('sounds/' + s.id, 'PATCH', { name: f.name.value, tags: f.tags.value, group: g }); load(); } });
  }
  function again(s) {
    sheet({ title: 'Make 3 new options', ok: 'Generate', body: [h('p', { class: 'muted' }, 'The current options will be deleted.'), field('Description', h('textarea', { name: 'prompt', required: true }, s.prompt))],
      save: async f => { await api(`sounds/${s.id}/again`, 'POST', { prompt: f.prompt.value }); load(); await run('sound', { id: s.id }); } });
  }
  function upload() {
    let g = 'effect', file;
    const rights = h('small', { class: 'muted', hidden: true }, 'Only use music you made or are allowed to use, also where you will share the video.');
    const label = h('small', { class: 'muted' }, 'Any common sound or video file.'), loop = h('label', { class: 'check', hidden: true }, h('input', { type: 'checkbox', name: 'loop', checked: true }), 'Blend the end into the start so it can repeat');
    const pick = h('input', { type: 'file', accept: 'audio/*,video/*', hidden: true, onchange: () => { file = pick.files[0]; if (file) { label.textContent = file.name; const n = d.querySelector('[name=name]'); n.value ||= file.name.replace(/\.\w+$/, ''); } } });
    const d = sheet({ title: 'Upload a sound', ok: 'Upload', body: [h('div', { class: 'drop' }, btn('Choose a file', () => pick.click(), { ic: 'upload' }), pick, label), field('Name', h('input', { class: 'input', name: 'name', required: true })),
      kinds(g, v => { g = v; loop.hidden = v !== 'background'; rights.hidden = v !== 'music'; }, true), rights, loop, field('Tags', h('input', { class: 'input', name: 'tags', placeholder: 'rain, night' }))],
    save: async f => { if (!file) throw new Error('Choose a file first.'); await api(`sounds/upload?${new URLSearchParams({ name: f.name.value, kind: g, tag: f.tags.value, loop: f.loop.checked })}`, 'POST', file); load(); } });
  }
  function make() {
    let g = 'effect';
    const length = field('Length in seconds', h('input', { class: 'input', type: 'number', name: 'seconds', min: 1, max: 8, step: .5, value: 4 }));
    sheet({ title: 'Generate a sound', ok: 'Generate 3 options', body: [kinds(g, v => { g = v; length.hidden = v === 'background'; }),
      field('What should it sound like?', h('textarea', { name: 'prompt', required: true, maxLength: 300, placeholder: 'Heavy rain on a tin roof, distant thunder' }), 'Name the things that make the noise. Music and speech do not work here.'),
      field('Name', h('input', { class: 'input', name: 'name', placeholder: 'Optional' })), length, field('Tags', h('input', { class: 'input', name: 'tags', placeholder: 'rain, night' }))],
    save: async f => { const s = await api('sounds/describe', 'POST', { prompt: f.prompt.value, name: f.name.value, group: g, seconds: f.seconds.value, tags: f.tags.value }); load(); await run('sound', { id: s.id }); } });
  }
  view.append(head('volume-2', 'Sounds'), h('div', { class: 'page' }, progressPanel(j => j.type === 'sound'), drafts,
    section('Sound library', 'Background sounds, effects and music for your stories.', h('div', { class: 'row' }, btn('Upload', upload, { ic: 'upload' }), btn('Generate sound', make, { kind: 'primary', ic: 'sparkles' })),
      h('div', { class: 'row' }, seg([['all', 'All'], ['background', 'Backgrounds'], ['effect', 'Effects'], ['music', 'Music']], show, v => { show = v; draw(); }, true), h('span', { class: 'grow' }),
        h('input', { class: 'input', style: 'max-width:260px', type: 'search', placeholder: 'Search sounds', 'aria-label': 'Search sounds', oninput: e => { find = e.target.value; draw(); } })), grid)));
  whileOpen(grid, load);
  return load();
}
