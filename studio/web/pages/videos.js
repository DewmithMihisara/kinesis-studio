import { h, icon, btn, api, act, ask, head, section, field, sheet, clock, bytes } from '../kit.js';

export default async function videos(view) {
  const grid = h('div', { class: 'grid' });
  const load = act(async () => {
    const all = await api('videos');
    grid.replaceChildren(...(all.length ? all.map(card) : [h('div', { class: 'empty', style: 'grid-column:1/-1' }, h('b', {}, 'No finished videos yet'), h('p', { class: 'muted' }, 'Accept a final video in the generator and it appears here.'), h('a', { class: 'btn', href: '#generator' }, 'Open generator'))]));
  });
  const watch = v => { const d = h('dialog', { class: 'wide', onclose: () => d.remove() }, h('form', { method: 'dialog' }, h('h2', {}, v.title), h('div', { class: 'frame' }, h('video', { src: `/media/videos/${v.id}.mp4`, controls: true, autoplay: true })), h('div', { class: 'row' }, h('button', { class: 'btn large' }, 'Close')))); document.body.append(d); d.showModal(); };
  const card = v => h('div', { class: 'card' }, h('button', { type: 'button', class: 'thumb', onclick: () => watch(v), 'aria-label': 'Play ' + v.title }, h('img', { src: `/media/videos/${v.id}.jpg`, alt: '', loading: 'lazy' })),
    h('div', {}, h('b', {}, v.title), h('p', { class: 'small muted num' }, `${clock(v.seconds)}, ${bytes(v.bytes)}, ${new Date(v.created * 1000).toLocaleDateString()}`)),
    h('div', { class: 'row' }, btn('Play', () => watch(v), { ic: 'play' }), btn('Show in folder', act(() => api(`videos/${v.id}/show`, 'POST')), { ic: 'folder-open' }), btn('Rename', () => rename(v), { kind: 'ghost' }),
      btn('Delete', act(async () => {
        if (!await ask({ title: `Delete ${v.title}?`, body: `This frees ${bytes(v.bytes)} and cannot be undone. The written story stays.`, ok: 'Delete video', danger: true })) return;
        await api('videos/' + v.id, 'DELETE'); load();
      }), { kind: 'ghost danger' })));
  const rename = v => sheet({ title: 'Rename video', body: field('Title', h('input', { class: 'input', name: 'title', value: v.title, required: true, maxLength: 100 })), save: async f => { await api('videos/' + v.id, 'PATCH', { title: f.elements.title.value }); load(); } });
  view.append(head('film', 'Videos'), h('div', { class: 'page' }, section('Finished videos', 'Only the video file is kept here, not the parts it was made from.', null, grid)));
  await load();
}
