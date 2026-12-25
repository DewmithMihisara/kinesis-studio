import { h, icon, btn, api, act, ask, head, section, field, play, run, estimate, clock, bytes, toast, whileOpen, many } from '../kit.js';
import { progressPanel, onStatus } from '../live.js';

const STEPS = [
  { id: 'voice', name: 'Voices', job: 'lines', what: 'Two takes of every line. The take you approve sets the length of the shot.', edit: 'Line / Voiceover', field: 'text' },
  { id: 'place', name: 'Backgrounds', job: 'places', what: 'Four empty backgrounds for each scene. The one you approve is used by every shot of that scene.', edit: 'Where are we?', field: 'place' },
  { id: 'view', name: 'Angles', job: 'views', what: 'The approved background from the other cameras your shots use. The camera moves and every object stays in its place.' },
  { id: 'picture', name: 'Pictures', job: 'pictures', what: 'Four opening pictures for each shot. Characters are added to the approved background. The clip starts from the picture you approve.', edit: 'What we see', field: 'see' },
  { id: 'clip', name: 'Samples', job: 'clips', what: 'A small moving version of each shot. The final video uses these exact clips, enlarged.', edit: 'What moves', field: 'move' },
  { id: 'sound', name: 'Sounds', job: 'effects', what: 'Library sounds are placed for you. Shots with a described sound get 3 options.', edit: 'Sound to make', field: 'make_sound' },
  { id: 'final', name: 'Final', job: 'final', what: 'Enlarges every clip to 1920 × 1080, mixes the sound and saves the video.' },
];
const src = o => `/media/work/${o.file}?v=${o.at}`;

export default async function generator(view, id, step) { return id ? studio(view, id, step) : pick(view); }

async function pick(view) {
  const all = await api('stories');
  view.append(head('clapperboard', 'Generator'), h('div', { class: 'page' }, progressPanel(), section('Choose a story', 'You approve every step before the final video is made.', null, all.length
    ? h('div', { class: 'list' }, all.map(s => h('div', {}, h('div', { class: 'grow' }, h('b', {}, s.title), h('p', { class: 'small muted num' }, `${many(s.shots, 'shot')}, about ${clock(s.seconds)}`)), s.problems ? [h('span', { class: 'badge warn' }, `${s.problems} to finish`), h('a', { class: 'btn', href: '#stories/' + s.id }, 'Finish writing')] : h('a', { class: 'btn primary', href: '#generator/' + s.id }, 'Open'))))
    : h('div', { class: 'empty' }, h('b', {}, 'No stories yet'), h('a', { class: 'btn', href: '#stories' }, 'Write a story')))));
}

async function studio(view, id, first) {
  let film = await api('film/' + id), step = STEPS.find(s => s.id === first) || STEPS.find(s => s.id === 'final' || !film.approved[s.id]), shotId = null, shown = '';
  const tabs = h('div', { class: 'steps' }), left = h('div', { class: 'pane-left' }), stage = h('div', { style: 'display:grid;gap:20px' }), mid = h('div', { class: 'pane-mid' }, progressPanel(j => j.params?.id === id), stage), right = h('div', { class: 'pane-right' });
  // A row is a scene, a camera view or a shot, depending on the step.
  const rows = () => ({ place: film.places, view: film.views })[step.id] ?? film.shots, label = s => s.name ?? 'Shot ' + s.number;
  const need = () => rows().filter(s => s.stages[step.id]?.needed), shot = () => rows().find(s => s.id === shotId);
  const settle = () => { if (step.id === 'final') { shotId = null; return; } const n = need(); if (!n.some(s => s.id === shotId)) shotId = (n.find(s => !s.stages[step.id].approved) || n[0])?.id ?? null; };
  const before = () => { const i = STEPS.indexOf(step); return STEPS.slice(0, i).find(s => !film.approved[s.id]); };

  const refresh = async quiet => {
    film = await api('film/' + id);
    const now = JSON.stringify([film, step.id, shotId]);
    if (quiet && now === shown) return;
    drawTop(); if (!quiet || !right.contains(document.activeElement)) drawRight();
    if (!quiet || ![...stage.querySelectorAll('video')].some(v => !v.paused)) drawStage();
    shown = JSON.stringify([film, step.id, shotId]);
  };
  const go = (s, sid) => { step = s; if (sid) shotId = sid; settle(); draw(); mid.scrollTop = 0; };
  const draw = () => { drawTop(); drawStage(); drawRight(); };

  function drawTop() {
    settle();
    tabs.replaceChildren(...STEPS.map((s, i) => h('button', { type: 'button', 'aria-current': s === step ? 'step' : null, onclick: () => go(s) }, s.id === 'final' ? film.final?.current && tick() : film.approved[s.id] && tick(), `${i + 1} ${s.name}`)));
    left.replaceChildren(...(step.id === 'final' ? film.shots : need()).map(s => { const st = s.stages[step.id];
      return h('button', { type: 'button', class: 'item', 'aria-current': String(s.id === shotId), disabled: step.id === 'final', onclick: () => go(step, s.id) }, !s.name && h('span', { class: 'num muted' }, s.number), h('span', { class: 'cut' }, s.name ?? (step.id === 'voice' ? s.text : s.see)), st ? st.approved ? tick() : h('small', { class: 'muted num' }, st.options.length ? 'Choose' : 'To make') : h('small', { class: 'muted num' }, s.seconds.toFixed(1) + ' s')); }));
  }
  // Is anything already approved that was made from this background?
  const usesPlace = p => film.views.some(v => v.scene === p.scene && v.stages.view.approved) || film.shots.some(s => s.scene === p.scene && s.stages.picture.approved);
  const tick = () => { const i = icon('check'); i.classList.add('good'); i.append(document.createElementNS('http://www.w3.org/2000/svg', 'title')); i.lastChild.textContent = 'Approved'; return i; };

  const approve = o => act(async () => {
    const same = shot().stages[step.id].pick === o.n;
    if (step.id === 'place' && usesPlace(shot()) && !await ask({ title: 'Change this background?', body: 'Every camera angle, picture and clip of this scene was made with the approved background, so they must be made and approved again. Other scenes stay as they are.', ok: 'Change it' })) return;
    await api(`film/${id}/pick`, 'POST', { shot: shotId, stage: step.id, n: same ? null : o.n });
    film = await api('film/' + id);
    if (!same) { const next = need().find(s => !s.stages[step.id].approved && s.stages[step.id].options.length); if (next) shotId = next.id; }
    draw();
  });

  function drawStage() {
    if (step.id === 'final') return drawFinal();
    const s = shot(), st = s?.stages[step.id];
    if (!s) { stage.replaceChildren(h('div', { class: 'empty' }, h('b', {}, step.id === 'sound' ? 'No new sounds to make' : 'Nothing needed in this step'), h('p', { class: 'muted' }, { sound: 'Library sounds are already placed. Set their volume on the right.', view: 'Every shot uses the front camera, which is the background itself. You can choose other cameras in the story.' }[step.id] ?? 'No shot has a spoken line.'))); return; }
    const pickBtn = o => btn(st.pick === o.n ? 'Approved' : 'Approve', approve(o), { kind: st.pick === o.n ? '' : 'primary', ic: 'check', disabled: !!o.too_long, 'aria-pressed': String(st.pick === o.n) });
    const card = o => {
      let body;
      if (step.id === 'voice') body = [h('div', { class: 'row' }, play('/media/work/' + o.file + '?v=' + o.at), h('span', { class: 'muted num' }, o.seconds.toFixed(1) + ' s')),
        o.too_long ? h('small', { style: 'color:var(--warn)' }, 'Too long for this shot. Shorten the line or split the shot.') : o.match < 0.85 && h('small', { style: 'color:var(--warn)' }, `Some words may be wrong. It sounds like: “${o.heard}”`)];
      if (['place', 'view', 'picture'].includes(step.id)) body = h('button', { type: 'button', class: 'frame', style: 'border:0;cursor:zoom-in', 'aria-label': `See option ${o.n} large`, onclick: () => large(o) }, h('img', { src: src(o), alt: `Option ${o.n}` }));
      if (step.id === 'clip') body = clip(s, o);
      if (step.id === 'sound') body = together(s, o);
      return h('div', { class: 'opt' + (st.pick === o.n ? ' picked' : '') }, body, h('div', { class: 'row' }, h('b', { class: 'grow' }, step.id === 'voice' ? 'Take ' + o.n : 'Option ' + o.n), pickBtn(o)));
    };
    // Next to a camera view, the background it was made from, to compare the objects.
    const from = step.id === 'view' && film.places.find(p => p.id === s.scene)?.stages.place, front = from && from.options.find(o => o.n === from.pick);
    const original = front && h('div', { class: 'opt' }, h('button', { type: 'button', class: 'frame', style: 'border:0;cursor:zoom-in', 'aria-label': 'See the approved background large', onclick: () => large(front) }, h('img', { src: src(front), alt: 'Approved background' })), h('div', { class: 'row' }, h('b', { class: 'grow' }, 'Approved background'), h('span', { class: 'muted' }, 'Front')));
    stage.replaceChildren(h('div', {}, h('h2', {}, label(s)), h('p', { class: 'muted' }, step.id === 'voice' ? `${s.speaker ?? 'No speaker'}: “${s.text}”` : s[step.field] || s.see || s.place), step.id === 'picture' && h('p', { class: 'small muted' }, `Camera: ${s.camera.toLowerCase()}`)),
      st.options.length ? h('div', { class: 'opts' + (step.id === 'clip' ? ' one' : '') }, original, st.options.map(card)) : h('div', { class: 'empty' }, h('b', {}, 'Nothing made yet'), h('p', { class: 'muted' }, film.problems.length ? 'Finish the story first.' : waiting(s) || 'Press Generate on the right.')));
  }
  // What this row still needs from an earlier step.
  const waiting = s => { const w = s.stages[step.id].waits; return w && `Approve ${{ place: 'the background of this scene', view: 'this camera angle' }[w] ?? 'this shot'} in ${STEPS.find(x => x.id === w).name} first.`; };
  const voiceOf = s => { const v = s.stages.voice; return v.needed && v.options.find(o => o.n === v.pick); };

  // Plays a silent clip together with its voice or sound.
  function duo(clipOption, tracks) {
    const video = h('video', { src: src(clipOption), controls: true, muted: true, playsInline: true, preload: 'metadata' }), all = tracks.filter(t => t.url).map(t => ({ a: new Audio(t.url), at: t.at }));
    let timers = [];
    const quiet = () => { timers.forEach(clearTimeout); timers = []; all.forEach(x => x.a.pause()); };
    video.addEventListener('play', () => { quiet(); for (const { a, at } of all) { const t = video.currentTime - at; if (t >= 0) { if (t < (a.duration || 99)) { a.currentTime = t; a.play().catch(() => {}); } } else timers.push(setTimeout(() => { a.currentTime = 0; a.play().catch(() => {}); }, -t * 1000)); } });
    for (const e of ['pause', 'seeking', 'ended', 'emptied']) video.addEventListener(e, quiet);
    return h('div', { class: 'frame' }, video);
  }
  const clip = (s, o) => { const v = voiceOf(s); return duo(o, [{ url: v && src(v), at: film.lead }]); };
  const together = (s, o) => { const c = s.stages.clip.options.find(x => x.n === s.stages.clip.pick); return c ? duo(c, [{ url: src(o), at: 0 }]) : play(src(o)); };
  const large = o => { const d = h('dialog', { class: 'wide', onclose: () => d.remove() }, h('form', { method: 'dialog' }, h('img', { src: src(o), alt: '', style: 'width:100%;border-radius:8px' }), h('div', { class: 'row' }, h('button', { class: 'btn large' }, 'Close')))); document.body.append(d); d.showModal(); };

  const generate = (label = 'Generate', params = { id }) => h('div', { class: 'sub' }, btn(label, act(async () => { await run(step.job, params); }), { kind: 'primary large', ic: 'sparkles' }), estimate(step.job, params));
  const volume = (label, gain, target) => { const out = h('small', { class: 'muted num' }, gain + ' dB');
    return field(label, h('div', { class: 'row nowrap' }, h('input', { type: 'range', min: -24, max: 12, step: 1, value: gain, oninput: e => { out.textContent = e.target.value + ' dB'; }, onchange: act(async e => { await api(`film/${id}/volume`, 'POST', { ...target, gain: +e.target.value }); film = await api('film/' + id); }) }), out)); };

  function drawRight() {
    const s = shot(), st = s?.stages[step.id], parts = [h('div', { class: 'sub' }, h('h3', {}, step.name), h('p', { class: 'muted' }, step.what))];
    if (film.problems.length) parts.push(h('div', { class: 'sub' }, h('p', { style: 'color:var(--warn)' }, `The story has ${many(film.problems.length, 'thing')} to finish first: ${film.problems[0].text}`), h('a', { class: 'btn', href: '#stories/' + id }, icon('pencil'), 'Open story')));
    else if (step.id === 'final') { const b = before(); parts.push(b ? h('div', { class: 'sub' }, h('p', { style: 'color:var(--warn)' }, `Approve everything in ${b.name} first.`), btn('Go to ' + b.name, () => go(b))) : film.final?.current ? null : generate(film.final ? 'Render again' : 'Render final video')); }
    else {
      const open = need().some(x => !x.stages[step.id].approved && x.stages[step.id].options.length < x.stages[step.id].wanted && !waiting(x)), held = need().filter(waiting);
      if (open) parts.push(generate('Generate all missing'));
      if (held.length) parts.push(h('small', { class: 'muted' }, `${held.length} ${held.length === 1 ? 'waits' : 'wait'} for an earlier step.`));
      if (s && st.options.length) {
        const box = step.field && h('textarea', { maxLength: step.id === 'place' ? 400 : 600, rows: 4 }, s[step.field]);
        parts.push(h('div', { class: 'sub' }, h('h3', {}, 'Redo ' + label(s).replace(/^S/, 's')), box ? field(step.edit, box, 'Change the text to start this step again, or leave it to get more options.') : h('p', { class: 'small muted' }, 'Makes another version. The camera and the objects stay the same.'),
          h('div', {}, btn('Redo', act(async () => {
            const later = step.id === 'place' ? usesPlace(s) : STEPS.slice(STEPS.indexOf(step) + 1).some(x => s.stages[x.id]?.approved && s.stages[x.id].needed);
            if ((step.id === 'place' || box && box.value.trim() !== s[step.field]) && later && !await ask({ title: `Redo ${label(s).replace(/^S/, 's')}?`, body: `Later steps of this ${step.id === 'place' ? 'scene' : 'shot'} depend on this one, so they must be made and approved again. Other ${step.id === 'place' ? 'scenes' : 'shots'} stay as they are.`, ok: 'Redo' })) return;
            await api(`film/${id}/redo`, 'POST', { shot: s.id, stage: step.id, text: box?.value }); await run(step.job, { id, shot: s.id }); await refresh();
          }), { ic: 'refresh-cw' }))));
      }
    }
    if (step.id === 'clip' || step.id === 'sound') parts.push(h('div', { class: 'sub' }, h('h3', {}, 'Rough cut'), h('p', { class: 'small muted' }, 'All approved clips in order, with voices and the sounds approved so far.'), btn('Watch rough cut', act(watch), { ic: 'play', disabled: !film.approved.voice || !film.approved.clip })));
    if (step.id === 'sound') parts.push(h('div', { class: 'sub' }, h('h3', {}, 'Volumes'), film.scenes.filter(x => x.background).map(x => volume(`Scene ${x.number}: ${x.background}`, x.gain, { scene: x.id })),
      film.shots.flatMap(x => [...x.sounds.map((e, index) => volume(`Shot ${x.number}: ${e.name}`, e.gain, { shot: x.id, index })), x.stages.sound.needed && volume(`Shot ${x.number}: made sound`, x.gain, { shot: x.id })])));
    if (film.work) parts.push(h('div', { class: 'sub' }, h('small', { class: 'muted num' }, `Temporary parts of this story use ${bytes(film.work)}.`), h('div', {}, btn('Delete all generated parts', act(async () => {
      if (!await ask({ title: 'Delete all generated parts?', body: `Every take, picture, clip and sound made for this story is deleted (${bytes(film.work)}). The written story, your libraries and finished videos stay. It cannot be undone.`, ok: 'Delete parts', danger: true })) return;
      toast(`Freed ${bytes((await api(`film/${id}/discard`, 'POST')).freed)}.`); step = STEPS[0]; await refresh();
    }), { kind: 'ghost danger', ic: 'trash-2' }))));
    right.replaceChildren(...parts.flat(9).filter(Boolean));
  }
  async function watch() { toast('Joining the clips…'); const r = await api(`film/${id}/rough`, 'POST'); const d = h('dialog', { class: 'wide', onclose: () => d.remove() }, h('form', { method: 'dialog' }, h('h2', {}, 'Rough cut'), h('div', { class: 'frame' }, h('video', { src: src(r), controls: true, autoplay: true })), h('div', { class: 'row' }, h('button', { class: 'btn large' }, 'Close')))); document.body.append(d); d.showModal(); }

  function drawFinal() {
    const f = film.final;
    if (!f) return stage.replaceChildren(h('div', { class: 'empty' }, h('b', {}, 'No final video yet'), h('p', { class: 'muted' }, 'It can be rendered once every step is approved.')));
    stage.replaceChildren(h('div', { class: 'frame' }, h('video', { src: src(f), controls: true })), h('div', { class: 'row' }, h('span', { class: 'grow muted num' }, `${clock(f.seconds)} long, ${bytes(f.bytes)}`),
      f.current ? btn('Accept and clean up', act(accept), { kind: 'primary large', ic: 'check' }) : h('span', { class: 'badge warn' }, 'The story changed after this was rendered')));
  }
  async function accept() {
    const c = await api(`film/${id}/cleanup`);
    if (!await ask({ title: 'Accept this video?', ok: `Accept and delete ${bytes(c.bytes)}`, danger: true, body: h('div', { style: 'display:grid;gap:12px' }, h('p', { class: 'muted' }, `The finished video (${bytes(c.final)}), the written story and your libraries stay. These are deleted for good:`),
      h('div', { class: 'list' }, c.rows.map(r => h('div', {}, h('span', { class: 'grow' }, r.name), h('span', { class: 'muted num' }, `${r.files ? many(r.files, 'file') + ', ' : ''}${bytes(r.bytes)}`)))), h('p', { class: 'muted' }, 'To change this video later, its shots must be generated again.')) })) return;
    const r = await api(`film/${id}/accept`, 'POST'); toast(`Saved to Videos. Freed ${bytes(r.freed)}.`); location.hash = 'videos';
  }

  view.append(h('div', { class: 'studio3' }, h('div', { class: 'topbar' }, h('a', { class: 'btn ghost square', href: '#generator', 'aria-label': 'All stories' }, icon('chevron-left')), h('b', { class: 'cut' }, film.story.title), tabs, h('a', { class: 'btn', href: '#stories/' + id }, icon('pencil'), 'Edit story')), h('div', { class: 'panes' }, left, mid, right)));
  draw(); shown = JSON.stringify([film, step.id, shotId]);
  whileOpen(stage, () => refresh());
  let seen = ''; // new options appear while a job is still running
  const off = onStatus(s => { if (seen && !stage.isConnected) return off?.(); const j = s.queue.jobs.find(x => x.state === 'running' && x.params?.id === id), now = j ? j.id + j.done : '-'; if (seen && now !== seen && j) refresh(true).catch(() => {}); seen = now; });
}
