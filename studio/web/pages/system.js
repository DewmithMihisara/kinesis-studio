import { h, btn, api, act, ask, bytes, clock, head, section, run, toast } from '../kit.js';
import { last, onStatus, progressPanel, meters, chart } from '../live.js';

export default function system(view) {
  const live = h('div', { class: 'panel' }), history = h('div', { class: 'list num' }), store = h('div', { class: 'list num' }), rules = h('p', { class: 'muted' }), log = h('details', {}, h('summary', { class: 'muted small' }, 'Technical log'), h('pre', { class: 'small', style: 'white-space:pre-wrap' }));
  const off = onStatus(s => {
    if (live.dataset.on && !live.isConnected) return off?.();
    live.dataset.on = '1';
    const l = s.limits;
    live.replaceChildren(h('div', { class: 'stats', style: 'border:0;padding:0' }, meters(s, true)), s.queue.jobs.some(j => j.state === "running") ? "" : chart());
    rules.textContent = `Everything stops by itself at ${l.gpu_temp_c.cutoff} °C on the graphics card, ${l.commit_percent.cutoff}% of RAM + page file, or less than ${l.disk_free_gb.cutoff} GB of free disk space. This is always on. Between jobs, the card cools to below ${l.cool_before_next_c} °C.`;
    const done = s.queue.jobs.filter(j => j.took != null).reverse();
    history.replaceChildren(...(done.length ? done.map(j => h('div', {}, h('span', { class: 'grow cut' }, j.title), j.state === 'failed' && h('span', { class: 'badge bad' }, 'Failed'),
      h('span', { class: 'muted' }, `estimated ${clock(j.estimate)}, took ${clock(j.took)}`), h('span', { class: 'muted' }, j.peak?.temp ? `peak ${j.peak.temp} °C` : ''))) : [h('p', { class: 'muted' }, 'Finished jobs will be listed here.')]));
    log.lastChild.textContent = s.log.join('\n');
  });
  const sizes = async () => {
    const d = await api('storage');
    store.replaceChildren(...d.rows.map(r => h('div', {}, h('span', { class: 'grow' }, r.name), r.name === 'Download cache' && r.bytes > 1e8 && btn('Clear', act(async () => {
      if (await ask({ title: 'Clear the download cache?', body: 'These are leftover installer files. The studio does not need them to work.', ok: 'Clear', danger: true })) { toast(`Freed ${bytes((await api('clear-cache', 'POST')).freed)}`); sizes(); }
    })), h('b', {}, bytes(r.bytes)))), h('div', {}, h('span', { class: 'grow muted' }, 'Free on this disk'), h('b', {}, bytes(d.free))));
  };
  sizes().catch(e => toast(e.message));
  const note = window.Notification && Notification.permission === 'default' ? btn('Allow Windows warnings', async e => { const b = e.currentTarget; await Notification.requestPermission(); b.remove(); }) : null;
  view.append(head('activity', 'System'), h('div', { class: 'page' },
    progressPanel(),
    section('This PC', 'Updated every second.', h('div', { class: 'row' }, note, btn('Run practice job', act(() => run('practice', {})))), live, rules),
    section('Storage', 'What the studio keeps on this PC.', null, store),
    section('Finished jobs', 'Estimates improve as the studio learns from these times.', null, history, log)));
}
