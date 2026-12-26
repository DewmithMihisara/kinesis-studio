import { h, icon, btn, api, act, ask, head, section, field, seg, sheet, play, clock, bytes, toast, fill, many, run } from '../kit.js';

const FRAMING = [['wide', 'Wide, whole place'], ['medium', 'Medium, waist up'], ['close', 'Close-up, face'], ['side', 'From the side'], ['detail', 'Detail, hands or object'], ['action', 'Action, wide lens'], ['behind', 'From behind']];
const CAMERA = [['front', 'Front'], ['left', 'From the left'], ['right', 'From the right'], ['high', 'From above'], ['low', 'From below']];
const SPEECH = [['none', 'No one, silent shot'], ['narrator', 'Narrator (voiceover)'], ['off', 'Character, off screen'], ['on', 'Character, lip-sync'], ['same', 'The line before keeps going']];
const PUSH = [['auto', 'Automatic'], ['still', 'Still'], ['push', 'Slow push in'], ['punch', 'Punch in'], ['shake', 'Hand-held'], ['tilt', 'Tilted']];
// The same words the studio counts: a long dash also ends a word.
const wordsOf = text => text.replace(/([—–…])(?=\S)/g, '$1 ').split(/\s+/).filter(Boolean);
const newId = () => [...crypto.getRandomValues(new Uint8Array(5))].map(b => b.toString(16).padStart(2, '0')).join('');
// A new shot takes the camera its scene has used least.
const nextCamera = shots => CAMERA.map(([c]) => [c, shots.filter(s => s.camera === c).length]).reduce((a, b) => b[1] < a[1] ? b : a)[0];
const newShot = (like, shots = []) => ({ id: newId(), see: '', move: '', framing: 'medium', camera: nextCamera(shots), characters: like?.characters || [], speech: 'none', speaker: null, text: '', seconds: 3, sounds: [], make_sound: '', make_gain: 0, lips: false, push: 'auto', cut: null });

export default async function stories(view, id) { return id ? builder(view, id) : list(view); }

async function list(view) {
  const grid = h('div', { class: 'list' });
  const load = act(async () => {
    const all = await api('stories');
    grid.replaceChildren(...(all.length ? all.map(row) : [h('div', { class: 'empty' }, h('b', {}, 'No stories yet'), h('p', { class: 'muted' }, 'Write your first story, scene by scene.'))]));
  });
  const row = s => h('div', {}, h('div', { class: 'grow' }, h('b', {}, s.title),
    h('p', { class: 'small muted num' }, `${many(s.shots, 'shot')}, about ${clock(s.seconds)}${s.work ? `, ${bytes(s.work)} of generated parts` : ''}`)),
    s.problems ? h('span', { class: 'badge warn' }, `${many(s.problems, 'thing')} to finish`) : h('span', { class: 'badge ok' }, 'Ready to generate'),
    h('a', { class: 'btn', href: '#stories/' + s.id }, icon('pencil'), 'Write'), h('a', { class: 'btn', href: '#generator/' + s.id }, icon('clapperboard'), 'Generate'),
    btn('Delete', act(async () => {
      if (!await ask({ title: `Delete ${s.title}?`, body: `This deletes the written story and its generated parts (${bytes(s.bytes)}). Finished videos stay. It cannot be undone.`, ok: 'Delete story', danger: true })) return;
      await api('stories/' + s.id, 'DELETE'); load();
    }), { kind: 'ghost danger' }));
  const add = () => sheet({ title: 'New story', ok: 'Start writing', body: field('Title', h('input', { class: 'input', name: 'title', required: true, maxLength: 100 })),
    save: async f => { const s = await api('stories', 'POST', { title: f.elements.title.value }); location.hash = 'stories/' + s.id; } });
  view.append(head('book-open', 'Stories'), h('div', { class: 'page' }, section('Your stories', 'Write what we see and what is said. The generator turns it into video.', btn('New story', add, { kind: 'primary', ic: 'plus' }), grid)));
  await load();
}

async function builder(view, id) {
  const [data, voices, people, sounds, film] = await Promise.all([api('stories/' + id), api('items/voices'), api('items/characters'), api('items/sounds'), api('film/' + id)]);
  const story = data.story, ready = people.filter(c => c.picked), ok = sounds.filter(s => s.ready);
  let problems = data.problems, at = { kind: 'shot', id: story.scenes[0]?.shots[0]?.id };
  if (!at.id) at = { kind: 'story' };
  const left = h('div', { class: 'pane-left' }), mid = h('div', { class: 'pane-mid' }), right = h('div', { class: 'pane-right' });
  const saved = h('small', { class: 'muted', role: 'status' }, 'Saved'), title = h('b', { class: 'cut' }, story.title);

  // Saving: a moment after the last change, one save at a time, and always before leaving.
  let timer, busy = null, dirty = false;
  const save = async () => {
    clearTimeout(timer);
    if (busy) { await busy; }
    if (!dirty) return;
    dirty = false; saved.textContent = 'Saving…';
    busy = api('stories/' + id, 'PUT', story).then(r => { story.updated = r.story.updated; problems = r.problems; saved.textContent = 'Saved'; drawLeft(); drawNotes(); })
      .catch(e => { dirty = true; saved.textContent = 'Not saved'; toast(e.message); throw e; }).finally(() => { busy = null; });
    return busy;
  };
  const changed = () => { dirty = true; saved.textContent = 'Saving…'; clearTimeout(timer); timer = setTimeout(() => save().catch(() => {}), 700); };
  const leaving = e => { if (dirty || busy) { e.preventDefault(); save().catch(() => {}); } };
  addEventListener('beforeunload', leaving);
  addEventListener('hashchange', () => { removeEventListener('beforeunload', leaving); save().catch(() => {}); }, { once: true });

  const shots = () => story.scenes.flatMap(s => s.shots);
  const sceneOf = shotId => story.scenes.find(sc => sc.shots.some(s => s.id === shotId));
  const go = (kind, i) => { at = { kind, id: i }; draw(); mid.scrollTop = right.scrollTop = 0; };
  const input = (o, key, props = {}, tag = 'input') => {
    const el = h(tag, { class: tag === 'input' ? 'input' : '', value: o[key] ?? '', ...props, oninput: () => { o[key] = el.value; props.after?.(); changed(); } });
    return el;
  };
  const choose = (options, value, onpick) => h('select', { onchange: e => { onpick(e.target.value || null); changed(); } }, options.map(([v, l]) => h('option', { value: v ?? '', selected: (v ?? '') === (value ?? '') }, l)));
  const slider = (o, key) => { const out = h('small', { class: 'muted num' }); const say = () => { out.textContent = `${o[key] > 0 ? '+' : ''}${o[key]} dB`; }; o[key] ??= 0; say();
    return field('Volume', h('div', { class: 'row nowrap' }, h('input', { type: 'range', min: -24, max: 12, step: 1, value: o[key], 'aria-label': 'Volume', oninput: e => { o[key] = +e.target.value; say(); changed(); } }), out)); };
  // The shots that share one line: the shot with the line, then every shot after it where the line keeps going.
  const lineOf = s => { const all = sceneOf(s.id)?.shots ?? [s]; let a = all.indexOf(s); while (a > 0 && all[a].speech === 'same') a--; let b = a + 1; while (all[b]?.speech === 'same') b++; return all.slice(a, b); };
  const tight = s => story.pace === 'fast' || lineOf(s).length > 1;
  const guess = s => { if (s.speech === 'none') return s.seconds; const g = lineOf(s); return (g[0].text.length / data.limits.letters + (story.pace === 'fast' ? 0.1 : 0.6)) / g.length; };
  const limit = s => lineOf(s).reduce((t, x) => t + (x.speech === 'on' || x.lips ? data.limits.on : tight(s) ? data.limits.tight : data.limits.other), 0);
  const over = s => !['none', 'same'].includes(s.speech) && s.text.length / data.limits.letters > limit(s);
  const move = (arr, i, by) => { const j = i + by; if (j < 0 || j >= arr.length) return; [arr[i], arr[j]] = [arr[j], arr[i]]; changed(); draw(); };

  const drawLeft = () => {
    let n = 0;
    const item = (kind, o, cls, ...kids) => h('button', { type: 'button', class: 'item ' + cls, 'aria-current': String(at.kind === kind && at.id === o?.id), onclick: () => go(kind, o?.id) }, kids);
    fill(left, item('story', null, '', icon('book-open'), h('span', { class: 'cut' }, 'Story settings')),
      ...story.scenes.flatMap((sc, i) => [item('scene', sc, 'scene', h('span', { class: 'cut' }, `Scene ${i + 1}${sc.place ? ': ' + sc.place : ''}`), problems.some(p => p.scene === sc.id) && icon('triangle-alert')),
        ...sc.shots.map(s => item('shot', s, '', h('span', { class: 'num muted' }, ++n), h('span', { class: 'cut' }, s.see || 'Empty shot'), s.speech === 'same' && h('span', { class: 'muted', title: 'The line before keeps going' }, '↳'), problems.some(p => p.shot === s.id) || over(s) ? h('span', { title: 'Something to finish', class: 'badge warn' }, '!') : h('small', { class: 'muted num' }, guess(s).toFixed(1) + ' s'))),
        h('button', { type: 'button', class: 'item muted', onclick: () => { const s = newShot(sc.shots.at(-1), sc.shots); sc.shots.push(s); changed(); go('shot', s.id); } }, icon('plus'), 'Add shot')]),
      h('button', { type: 'button', class: 'item scene', onclick: () => { const sc = { id: newId(), place: '', time: 'day', background: null, background_gain: 0, shots: [newShot()] }; story.scenes.push(sc); changed(); go('scene', sc.id); } }, icon('plus'), 'Add scene'));
  };

  const notes = h('div', { class: 'notes' });
  const drawNotes = () => {
    const mine = problems.filter(p => at.kind === 'shot' ? p.shot === at.id : at.kind === 'scene' ? p.scene === at.id : !p.shot && !p.scene);
    notes.hidden = !mine.length; notes.replaceChildren(...mine.map(p => h('p', { class: 'small', style: 'color:var(--warn)' }, p.text)));
  };

  function draw() { drawLeft(); drawNotes(); ({ story: drawStory, scene: drawScene, shot: drawShot })[at.kind](); }

  function drawStory() {
    const total = shots().reduce((t, s) => t + guess(s), 0);
    fill(mid, notes, field('Title', input(story, 'title', { maxLength: 100, required: true, after: () => { title.textContent = story.title; } })),
      field('Look of the pictures', input(story, 'look', { maxLength: 800, rows: 5 }, 'textarea'), 'The drawing style of every picture. The light comes from the time of day of each scene.'),
      h('div', { class: 'row' }, h('span', { class: 'small muted' }, 'Fill in:'), data.looks.map(l => btn(l.name, () => { story.look = l.text; story.print = l.print; changed(); drawStory(); }, { disabled: story.look === l.text }))),
      h('p', { class: 'muted num' }, `${many(story.scenes.length, 'scene')}, ${many(shots().length, 'shot')}, about ${clock(total)} long.`));
    fill(right, field('Narrator voice', choose([[null, 'Choose a voice'], ...voices.map(v => [v.id, v.name])], story.narrator, v => { story.narrator = v; })),
      h('div', { class: 'field' }, h('span', {}, 'Movement'), seg([['twos', 'Stepped'], ['smooth', 'Smooth']], story.motion, v => { story.motion = v; changed(); }), h('small', { class: 'muted' }, 'Stepped holds each drawing for two frames, like hand-drawn animation.')),
      h('div', { class: 'field' }, h('span', {}, 'Comic print'), seg([['yes', 'On'], ['no', 'Off']], story.print ? 'yes' : 'no', v => { story.print = v === 'yes'; changed(); }), h('small', { class: 'muted' }, 'Adds fine printed dots and slightly shifted colours to the final video. The pictures and samples show without it.')),
      h('div', { class: 'field' }, h('span', {}, 'Pace'), seg([['normal', 'Normal'], ['fast', 'Fast talk']], story.pace ?? 'normal', v => { story.pace = v; changed(); drawStory(); }), h('small', { class: 'muted' }, 'Fast talk removes the silence around lines and moves the camera. Changing the pace means recording the voices again.')),
      h('div', { class: 'sub' }, h('h3', {}, 'Sound'), field('Music', choose([[null, 'None'], ...ok.filter(s => s.group === 'music').map(s => [s.id, s.name])], story.music, v => { story.music = v; drawStory(); }), 'Plays under the whole video and gets quieter when someone speaks. Upload music on the Sounds page.'), story.music && slider(story, 'music_gain'),
        field('Sound on cuts', choose([[null, 'None'], ...ok.filter(s => s.group === 'effect').map(s => [s.id, s.name])], story.cut_sound, v => { story.cut_sound = v; drawStory(); }), 'Any effect, such as a soft whoosh. Plays when a new line starts.'), story.cut_sound && slider(story, 'cut_gain')),
      h('div', { class: 'field' }, h('span', {}, 'Background light'), seg([['yes', 'Same in every shot'], ['no', 'Redrawn']], story.steady ? 'yes' : 'no', v => { story.steady = v === 'yes'; changed(); drawStory(); }), h('small', { class: 'muted' }, 'The same: characters are placed on the approved background, which never changes. Changing this means making the pictures again.')));
  }

  function drawScene() {
    const sc = story.scenes.find(s => s.id === at.id), i = story.scenes.indexOf(sc);
    if (!sc) return go('story');
    const made = film.places.find(p => p.id === sc.id)?.stages.place, pic = made?.options.find(o => o.n === made.pick);
    fill(mid, notes, h('div', { class: 'frame' + (pic ? '' : ' blank') }, pic ? h('img', { src: `/media/work/${pic.file}?v=${pic.at}`, alt: 'Approved background' }) : h('p', {}, 'The background appears here once you have approved one in the generator. Every shot of this scene then uses it.')),
      pic && h('p', { class: 'small muted' }, 'This background is approved. If you change the place or the light, the background and every picture of this scene must be made again.'),
      field('Where are we?', input(sc, 'place', { maxLength: 400, rows: 3, placeholder: 'A narrow street in an old harbour town, a red door on the left, barrels by the wall' }, 'textarea'), 'Name the objects you want to see. They keep their place in every shot.'), field('Time of day and light', input(sc, 'time', { maxLength: 60, placeholder: 'early morning, soft light' })));
    const bg = ok.find(s => s.id === sc.background);
    fill(right, h('div', { class: 'sub' }, field('Background sound', choose([[null, 'None'], ...ok.filter(s => s.group === 'background').map(s => [s.id, s.name])], sc.background, v => { sc.background = v; drawScene(); }), 'Plays under every shot of this scene.'),
      !bg && sc.place && btn('Make a room sound', act(async () => {
        const s = await api('sounds/describe', 'POST', { prompt: `Quiet background sound of this place, no speech, no music: ${sc.place}`.slice(0, 300), name: `Room: ${sc.place}`.slice(0, 80), group: 'background' });
        await save(); await run('sound', { id: s.id }); toast('Three options are being made. Choose one on the Sounds page.');
      }), { ic: 'sparkles' }),
      bg && [slider(sc, 'background_gain'), h('div', {}, play(`/media/sounds/${bg.id}/sound.flac`, 'Listen', { loop: true }))]),
    order(story.scenes, i, 'scene', `This also deletes its ${many(sc.shots.length, 'shot')}.`));
  }

  const order = (arr, i, what, note) => h('div', { class: 'sub' }, h('div', { class: 'row' }, btn('Move up', () => move(arr, i, -1), { disabled: !i, ic: 'chevron-up' }), btn('Move down', () => move(arr, i, 1), { disabled: i === arr.length - 1, ic: 'chevron-down' })),
    h('div', {}, btn(`Delete ${what}`, act(async () => {
      if (!await ask({ title: `Delete this ${what}?`, body: note, ok: 'Delete', danger: true })) return;
      arr.splice(i, 1); changed(); const next = arr[Math.min(i, arr.length - 1)]; next ? go(what, next.id) : go('story');
    }), { kind: 'ghost danger', ic: 'trash-2' })));

  function drawShot() {
    const sc = sceneOf(at.id), s = sc?.shots.find(x => x.id === at.id);
    if (!s) return go('story');
    const i = sc.shots.indexOf(s), made = film.shots.find(x => x.id === s.id)?.stages.picture, pic = made?.options.find(o => o.n === made.pick);
    const count = h('small', { class: 'muted num', 'aria-live': 'polite' });
    const say = () => {
      suggest.hidden = ['none', 'same'].includes(s.speech) || lineOf(s).length > 1 || s.text.length / data.limits.letters < 2.3 || over(s);
      const len = s.text.length / data.limits.letters;
      count.textContent = !s.text ? 'Leave this empty for a silent shot. The length appears as you type.' : s.speech === 'none' ? 'This line will not be heard. Choose who speaks.' : over(s) ? `About ${len.toFixed(1)} seconds. The limit here is ${limit(s).toFixed(1)}, so shorten it or split it into two shots.` : `About ${len.toFixed(1)} of ${limit(s).toFixed(1)} seconds.`;
      count.style.color = over(s) || s.text && s.speech === 'none' ? 'var(--warn)' : ''; split.hidden = !over(s);
    };
    const split = btn('Split into two shots', () => {
      // Cut at the end of a sentence or a comma near the middle; otherwise at the nearest space.
      const half = s.text.length / 2, near = re => [...s.text.matchAll(re)].map(m => m.index + 1).sort((a, b) => Math.abs(a - half) - Math.abs(b - half))[0];
      const p = [near(/[.!?;,](?=\s)/g), near(/\s/g)].find(x => x && Math.abs(x - half) < half * 0.6);
      if (!p) return toast('This line has no good place to split.');
      const second = { ...structuredClone(s), id: newId(), camera: nextCamera(sc.shots), text: s.text.slice(p).trim(), sounds: [], make_sound: '' };
      s.text = s.text.slice(0, p).trim(); sc.shots.splice(i + 1, 0, second); changed(); draw();
    }, { ic: 'copy' });
    const suggest = btn('Suggest cuts', act(async () => {
      await save(); const more = (await api(`stories/${id}/suggest`, 'POST', { shot: s.id })).shots;
      sc.shots.splice(i + 1, 0, ...more); changed(); draw(); toast(`Added ${many(more.length, 'picture')} to this line. Change or delete them as you like.`);
    }), { ic: 'sparkles', title: 'Add more pictures while this line is spoken' });
    // Typing the first words gives the line to the narrator; clearing them makes the shot silent again.
    let empty = !s.text, given = false;
    const typed = () => {
      if (empty && s.text && s.speech === 'none') { s.speech = 'narrator'; given = true; drawWho(); drawRight(); }
      else if (!s.text && given && s.speech === 'narrator') { s.speech = 'none'; given = false; drawWho(); drawRight(); }
      empty = !s.text; say(); drawLeft();
    };
    const who = h('div', { class: 'cols2' });
    const drawWho = () => {
      const can = s.speech === 'on' ? ready.filter(c => s.characters.includes(c.id)) : ready;
      fill(who, field('Who speaks', choose(SPEECH.filter(x => x[0] !== 'same' || i > 0), s.speech, v => { s.speech = v; if (v === 'on') s.speaker = s.characters.includes(s.speaker) ? s.speaker : s.characters[0] || null; draw(); })),
        (s.speech === 'on' || s.speech === 'off') && field('Character', choose([[null, 'Choose a character'], ...can.map(c => [c.id, c.name])], s.speaker, v => { s.speaker = v; }), s.speech === 'on' && !can.length ? 'Put the character in the picture first, on the right.' : null),
        s.speech === 'on' && s.framing !== 'close' && s.framing !== 'medium' && s.framing !== 'action' && h('small', { style: 'color:var(--warn)' }, 'Lip-sync works best in a close-up or medium shot.'));
      say();
    };
    // A shot that shows more of an earlier line: which word it starts on, and whether the mouth is seen.
    const keepsGoing = () => {
      const g = lineOf(s), text = g[0].text, all = wordsOf(text), k = g.indexOf(s);
      return h('div', { class: 'panel voiceover' }, field('Line / Voiceover', choose(SPEECH.filter(x => x[0] !== 'same' || i > 0), s.speech, v => { s.speech = v; s.lips = false; s.cut = null; draw(); })),
        g[0] === s ? h('small', { style: 'color:var(--warn)' }, 'No line comes before this shot in its scene.') : [h('p', { class: 'muted' }, `“${text}”`),
          h('div', { class: 'cols2' }, field('This picture starts at the word', choose([[null, 'Automatic'], ...all.map((w, n) => [String(n), w]).slice(k, all.length - (g.length - 1 - k) || undefined)], s.cut == null ? null : String(s.cut), v => { s.cut = v == null ? null : +v; })),
            g[0].speech !== 'narrator' && field('Mouth', choose([['no', 'Not moving'], ['yes', 'Speaks (lip-sync)']], s.lips ? 'yes' : 'no', v => { s.lips = v === 'yes'; if (s.lips && g[0].speaker && !s.characters.includes(g[0].speaker)) s.characters = [g[0].speaker, ...s.characters].slice(0, 2); draw(); })))]);
    };
    fill(mid, notes, h('div', { class: 'frame' + (pic ? '' : ' blank') }, pic ? h('img', { src: `/media/work/${pic.file}?v=${pic.at}`, alt: s.see }) : h('p', {}, s.see || 'The picture appears here once you have approved one in the generator.')),
      field('What we see', input(s, 'see', { maxLength: 600, placeholder: 'The courier stands at a red door, holding a small parcel', after: () => drawLeft() }, 'textarea')),
      field('What moves', input(s, 'move', { maxLength: 400, placeholder: 'They look up at the window, their scarf moves in the wind', rows: 2 }, 'textarea')),
      s.speech === 'same' ? keepsGoing() : h('div', { class: 'panel voiceover' }, field('Line / Voiceover', input(s, 'text', { maxLength: 400, rows: 2, placeholder: 'What is said in this shot', after: typed }, 'textarea')), count, h('div', { class: 'row' }, split, suggest), who));

    const slot = n => field(n ? 'Second character' : 'Character in the picture', choose([[null, 'No one'], ...ready.filter(c => c.id !== s.characters[1 - n]).map(c => [c.id, c.name])], s.characters[n], v => {
      const c = [...s.characters]; v ? c[n] = v : c.splice(n, 1); s.characters = c.filter(Boolean); if (s.speech === 'on' && !s.characters.includes(s.speaker)) s.speaker = s.characters[0] || null; draw();
    }));
    const effects = ok.filter(x => x.group === 'effect'), twin = sc.shots.find(x => x !== s && x.camera === s.camera);
    const drawRight = () => fill(right, h('div', { class: 'sub' }, field('Framing', choose(FRAMING, s.framing, v => { s.framing = v; draw(); })), field('Camera', choose(CAMERA, s.camera, v => { s.camera = v; draw(); }), twin ? `Shot ${shots().indexOf(twin) + 1} of this scene uses the same camera.` : 'The place stays the same. Only the camera moves.'), field('Camera move', choose(PUSH, s.push ?? 'auto', v => { s.push = v; }), 'Automatic is still in a normal story, and lively in Fast talk.'), slot(0), s.characters.length > 0 && slot(1)), s.speech === 'none' && h('div', { class: 'sub' }, lengthField(s)),
      h('div', { class: 'sub' }, h('h3', {}, 'Sound effects'), s.sounds.map((e, k) => { const it = ok.find(x => x.id === e.sound);
        return h('div', { class: 'tile' }, h('div', { class: 'row nowrap' }, h('b', { class: 'cut grow' }, it?.name ?? 'Missing sound'), btn('', () => { s.sounds.splice(k, 1); changed(); drawShot(); }, { ic: 'x', kind: 'ghost square', 'aria-label': 'Remove sound' })),
          field('Starts after (seconds)', h('input', { class: 'input', type: 'number', min: 0, max: 8, step: 0.1, value: e.at, oninput: x => { e.at = +x.target.value || 0; changed(); } })), slider(e, 'gain')); }),
      s.sounds.length < 6 && h('select', { 'aria-label': 'Add a sound from the library', onchange: e => { s.sounds.push({ sound: e.target.value, at: 0, gain: 0 }); changed(); drawShot(); } }, h('option', { value: '' }, effects.length ? 'Add from the library…' : 'No effects in the library yet'), effects.map(x => h('option', { value: x.id }, x.name))),
      field('Or describe a new sound', input(s, 'make_sound', { maxLength: 300, rows: 2, placeholder: 'footsteps on wet stone' }, 'textarea'), 'The generator makes 3 options that follow the movement.')),
      order(sc.shots, i, 'shot', 'The text of this shot is deleted.'));
    s.speech === 'same' || drawWho(); drawRight();
  }
  const lengthField = s => { const out = h('small', { class: 'muted num' }, s.seconds.toFixed(1) + ' s');
    return field('Length', h('div', { class: 'row nowrap' }, h('input', { type: 'range', min: 1, max: 5, step: 0.5, value: s.seconds, oninput: e => { s.seconds = +e.target.value; out.textContent = s.seconds.toFixed(1) + ' s'; drawLeft(); changed(); } }), out)); };

  const check = act(async () => {
    await save();
    if (!problems.length) return toast('The story is complete and ready to generate.');
    const d = h('dialog', { onclose: () => d.remove() }, h('form', { method: 'dialog' }, h('h2', {}, `${many(problems.length, 'thing')} to finish`),
      h('div', { class: 'notes' }, problems.map(p => h('button', { type: 'button', onclick: () => { d.close(); p.shot ? go('shot', p.shot) : p.scene ? go('scene', p.scene) : go('story'); } }, p.text))), h('div', { class: 'row' }, h('button', { class: 'btn large' }, 'Close'))));
    document.body.append(d); d.showModal();
  });
  view.append(h('div', { class: 'studio3' }, h('div', { class: 'topbar' }, h('a', { class: 'btn ghost square', href: '#stories', 'aria-label': 'All stories' }, icon('chevron-left')), title, saved, h('span', { class: 'grow' }), btn('Check story', check, { ic: 'check' }),
    btn('Go to generator', act(async () => { await save(); location.hash = 'generator/' + id; }), { kind: 'primary', ic: 'clapperboard' })), h('div', { class: 'panes' }, left, mid, right)));
  draw();
}
