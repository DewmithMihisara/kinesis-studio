import { h, icon, btn, api, act, toast, head, section, field, sheet, play, remove, run, whileOpen, clock } from '../kit.js';
import { progressPanel } from '../live.js';

const LINE = 'Hello. This is how I will sound in your stories, whether the scene is calm or full of danger.';
const media = (v, f) => `/media/voices/${v.id}/${f}.wav?v=${v.preview_at || 0}`;

export default function voices(view) {
  const grid = h('div', { class: 'grid' });
  const load = act(async () => {
    const all = await api('items/voices');
    grid.replaceChildren(...all.map(card));
    if (!all.length) grid.replaceWith(h('div', { class: 'empty' }, h('b', {}, 'No voices yet'), h('p', { class: 'muted' }, 'Add a short, clean recording to make one.')));
  });
  const card = v => h('div', { class: 'tile' },
    h('div', { class: 'top' }, h('div', {}, h('b', { class: 'cut' }, v.name), h('small', { class: 'muted' }, v.builtin ? 'Built-in voice' : `From a ${clock(v.seconds)} sample`)),
      v.ready ? v.match < 0.85 && h('span', { class: 'badge warn', title: 'Heard: ' + v.heard }, 'Some words unclear') : h('span', { class: 'badge' }, 'Not tested yet')),
    h('small', { class: 'muted' }, v.used_by.length ? 'Used by ' + v.used_by.join(', ') : 'Not used yet'),
    h('div', { class: 'row' }, v.ready ? play(media(v, 'preview'), 'Play') : btn('Test voice', act(() => run('voice', { id: v.id }))),
      !v.builtin && play(media(v, 'sample'), 'Sample', { kind: 'ghost' }), btn('Edit', () => edit(v), { kind: 'ghost' }), btn('Delete', remove('voices', v, v.name, load), { kind: 'ghost danger' })));

  const lively = v => h('input', { type: 'range', name: 'exaggeration', min: .25, max: 1, step: .05, value: v });
  function edit(v) {
    sheet({
      title: 'Edit voice', ok: 'Save and test',
      body: [field('Name', h('input', { class: 'input', name: 'name', value: v.name, required: true, maxLength: 60 })),
        field('Expression', lively(v.exaggeration), 'Left is calm and even. Right is lively and dramatic, but less steady.'),
        field('Test line', h('textarea', { name: 'line', maxLength: 300 }, v.line || LINE))],
      save: async f => {
        const lively = +f.exaggeration.value, line = f.line.value;
        await api('voices/' + v.id, 'PATCH', { name: f.name.value, exaggeration: lively, line });
        load();
        if (!v.ready || lively !== v.exaggeration || line !== (v.line || LINE)) await run('voice', { id: v.id });
      },
    });
  }

  function add() {
    let blob = null, rec = null, timer;
    const status = h('small', { class: 'muted num' }, '10 to 20 seconds of one person speaking clearly, without music or echo.');
    const pick = h('input', { type: 'file', accept: 'audio/*,video/*', hidden: true, onchange: () => { blob = pick.files[0]; if (blob) status.textContent = blob.name; } });
    const mic = btn('Record', async () => {
      if (rec?.state === 'recording') { rec.stop(); return; }
      let stream;
      try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false } }); }
      catch { status.textContent = 'No microphone could be used. Check that one is connected and allowed in the browser.'; return; }
      const parts = [], began = Date.now();
      rec = new MediaRecorder(stream);
      rec.ondataavailable = e => parts.push(e.data);
      rec.onstop = () => { clearInterval(timer); stream.getTracks().forEach(t => t.stop()); blob = new Blob(parts, { type: rec.mimeType }); mic.lastChild.textContent = 'Record again'; status.textContent = `Recorded ${clock((Date.now() - began) / 1000)}`; };
      rec.start(); mic.lastChild.textContent = 'Stop recording';
      timer = setInterval(() => { const s = (Date.now() - began) / 1000; status.textContent = `Recording ${clock(s)}`; if (s >= 30) rec.stop(); }, 250);
    }, { ic: 'mic' });
    const d = sheet({
      title: 'Add a voice', ok: 'Add voice',
      body: [field('Name', h('input', { class: 'input', name: 'name', required: true, maxLength: 60, placeholder: 'For example, Old captain' })),
        h('div', { class: 'drop' }, h('div', { class: 'row' }, btn('Choose a file', () => pick.click(), { ic: 'upload' }), mic, pick), status),
        h('label', { class: 'check' }, h('input', { type: 'checkbox', name: 'ok' }), 'This is my voice, or I have permission from the person to use it.')],
      save: async f => {
        if (rec?.state === 'recording') throw new Error('Stop the recording first.');
        if (!blob) throw new Error('Choose a file or record a sample first.');
        const v = await api(`voices?name=${encodeURIComponent(f.name.value)}&permission=${f.ok.checked}`, 'POST', new Blob([blob]));
        load(); toast(`${v.name} was added with ${Math.round(v.seconds)} seconds of speech.` + (v.seconds < 10 ? ' A longer sample would sound closer.' : ''));
        await run('voice', { id: v.id });
      },
    });
    d.addEventListener('close', () => { if (rec?.state === 'recording') rec.stop(); });
  }

  view.append(head('mic', 'Voices'), h('div', { class: 'page' }, progressPanel(j => j.type === 'voice'),
    section('Voice library', 'Voices you can give to a narrator or a character.', btn('Add voice', add, { kind: 'primary', ic: 'plus' }), grid)));
  whileOpen(grid, load);
  return load();
}
