const $ = s => document.querySelector(s);
const form = $('#form');
let data = { agents: [], voices: {}, models: {} }, editing = null, current = null;
const chats = {};
const NAMES = ['Dr. Arya', 'Dr. Nila', 'Dr. Kavin', 'Dr. Meera', 'Dr. Ethan', 'Dr. Sofia', 'Dr. Vikram', 'Dr. Olivia', 'Dr. Rohan', 'Dr. Grace'];

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}
async function api(path, method = 'GET', body) {
  const res = await fetch('/api/' + path, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof json.detail === 'string' ? json.detail : 'Please check what you entered.');
  return json;
}

function showProfile(user) {
  const name = user?.name || 'This PC';
  $('#profile').textContent = name.split(' ').map(w => w[0]).slice(0, 2).join('').toUpperCase();
  $('#me').textContent = name;
  $('#mail').textContent = user?.email || 'No sign-in is needed on your own computer.';
  $('#logout').hidden = !user;
}

async function load(state) {
  data = state || await api('state');
  showProfile(data.user);
  if (!data.meetings) {
    $('#join').replaceWith(Object.assign(document.createElement('p'), { textContent: 'Meetings run from the app on your own PC. Here you can chat and speak with your agents.' }));
    document.querySelector('.hero > p').textContent = 'Pick an agent and talk.';
  }
  $('#agents').replaceChildren(...data.agents.map((a, i) => el('article', { className: `agent tone${i % 3}`, style: `--i:${i}` },
    el('span', { className: 'orb' }, a.name.replace(/^Dr\.?\s*/i, '')[0] || 'A'),
    el('h3', {}, a.name), el('p', {}, a.subject), el('small', {}, `${data.voices[a.voice]} · ${data.models[a.model]}`),
    el('div', { className: 'actions' },
      el('button', { className: 'primary', onclick: () => talk(a) }, 'Talk'),
      el('button', { onclick: () => edit(a) }, 'Edit')))));
  $('#join select')?.replaceChildren(...data.agents.map(a => el('option', { value: a.id }, `${a.name} · ${a.subject}`)));
  syncDropdowns();
}

function edit(agent) {
  editing = agent || null;
  form.reset();
  $('#heading').textContent = agent ? 'Edit agent' : 'New agent';
  $('#delete').hidden = !agent;
  if (agent) for (const key of ['name', 'subject', 'voice', 'model', 'notes']) form.elements[key].value = agent[key];
  syncDropdowns();
  $('#editor').showModal();
}

function talk(agent) {
  current = agent;
  $('#who').textContent = agent.name;
  $('#what').textContent = agent.subject;
  renderChat();
  $('#talk').showModal();
}
function renderChat() {
  const list = chats[current.id] || [];
  $('#messages').replaceChildren(...list.map(m => el('p', { className: m.role === 'you' ? 'them' : 'me' }, m.content)));
  if (!list.length) $('#messages').append(el('p', { className: 'hint' }, `Ask ${current.name} about ${current.subject}. Try: "Design a new algorithm for..."`));
  $('#messages').scrollTop = $('#messages').scrollHeight;
}

const player = new Audio();
async function readAloud(text, voice) {
  const res = await fetch('/api/say', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: text.replace(/[*#`_]/g, '').slice(0, 3000), voice }) });
  if (!res.ok) return;
  player.src = URL.createObjectURL(await res.blob());
  $('#orb').classList.add('speaking');
  player.onended = player.onpause = () => $('#orb').classList.remove('speaking');
  player.play();
}

$('#ask').onsubmit = async e => {
  e.preventDefault();
  const agent = current, input = e.target.elements.text, list = (chats[agent.id] ||= []);
  if (!input.value.trim() || $('#orb').classList.contains('thinking')) return;
  list.push({ role: 'user', content: input.value.trim() });
  input.value = '';
  renderChat();
  $('#orb').classList.add('thinking');
  $('#messages').append(el('p', { className: 'them dots' }, el('i'), el('i'), el('i')));
  try {
    const { reply } = await api(`agents/${agent.id}/chat`, 'POST', { history: list });
    list.push({ role: 'you', content: reply });
    if ($('#aloud').checked && $('#talk').open) readAloud(reply, agent.voice);
  } catch (err) { list.push({ role: 'you', content: '⚠ ' + err.message }); }
  $('#orb').classList.remove('thinking');
  if (current === agent) renderChat();
};

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
$('#mic').hidden = !Recognition;
$('#mic').onclick = () => {
  const r = new Recognition();
  r.lang = 'en-IN';
  player.pause();
  $('#mic').classList.add('live');
  r.onresult = e => { $('#ask').elements.text.value = e.results[0][0].transcript; $('#aloud').checked = true; $('#ask').requestSubmit(); };
  r.onend = () => $('#mic').classList.remove('live');
  r.start();
};

async function refreshSessions() {
  const list = await api('sessions').catch(() => []);
  $('#sessions').replaceChildren(...list.map(s => {
    const over = ['left', 'failed'].includes(s.status);
    return el('div', { className: 'session ' + s.status.replace(' ', '-') },
      el('span', { className: 'dot' }),
      el('div', { className: 'info' },
        el('div', {}, el('strong', {}, s.agent), ' · ', s.status),
        el('div', { className: 'link' },
          el('a', { href: s.link, target: '_blank', rel: 'noopener', title: s.link }, s.link),
          el('button', { onclick: e => { navigator.clipboard.writeText(s.link); e.target.textContent = 'Copied'; } }, 'Copy')),
        el('small', { title: s.log.map(l => `${l.who}: ${l.text}`).join('\n') }, s.status !== 'in meeting' ? s.detail : s.log.at(-1)?.who === 'Meeting' ? `Heard: “${s.log.at(-1).text}”` : s.log.at(-1)?.text || s.detail)),
      el('button', { className: over ? '' : 'leave', disabled: s.status === 'leaving', onclick: async e => {
        e.target.disabled = true;
        e.target.textContent = 'Leaving…';
        await api('sessions/' + s.id, 'DELETE').catch(() => {});
        refreshSessions();
      } }, over ? 'Clear' : s.status === 'leaving' ? 'Leaving…' : s.status === 'in meeting' ? 'Leave meeting' : 'Cancel'));
  }));
}

if ($('#join')) $('#join').elements.speaker.value = localStorage.getItem('speaker') || '';
if ($('#join')) $('#join').onsubmit = async e => {
  e.preventDefault();
  const f = e.target.elements, send = e.submitter || e.target.querySelector('.primary');
  $('#error').textContent = '';
  send.disabled = true;
  send.textContent = 'Sending…';
  try {
    await api('sessions', 'POST', { agent_id: f.agent_id.value, link: f.link.value, only_when_named: f.only_when_named.checked, speaker: f.speaker.value });
    localStorage.setItem('speaker', f.speaker.value);
    f.link.value = '';
    await refreshSessions();
  } catch (err) { $('#error').textContent = err.message; }
  send.disabled = false;
  send.textContent = 'Send to meeting';
};
form.onsubmit = async e => {
  e.preventDefault();
  try {
    await api(editing ? 'agents/' + editing.id : 'agents', editing ? 'PUT' : 'POST', Object.fromEntries(new FormData(form)));
    $('#editor').close();
    load();
  } catch (err) { alert(err.message); }
};
$('#delete').onclick = async () => { if (confirm(`Delete ${editing.name}?`)) { await api('agents/' + editing.id, 'DELETE'); $('#editor').close(); load(); } };
$('#suggest').onclick = () => {
  const free = NAMES.filter(n => n !== form.elements.name.value && !data.agents.some(a => a.name === n));
  form.elements.name.value = free[Math.floor(Math.random() * free.length)] || 'Dr. Nova';
};
$('#new').onclick = () => edit();
$('#cancel').onclick = () => $('#editor').close();
$('#close').onclick = () => $('#talk').close();
$('#talk').onclose = () => player.pause();

$('#subjects').replaceChildren(...['Physics', 'Mathematics', 'Chemistry', 'Biology', 'Computer science', 'Economics'].map(s =>
  el('button', { type: 'button', onclick: () => { form.elements.subject.value = s; } }, s)));
api('state').then(async d => {
  for (const key of ['voices', 'models']) form.elements[key.slice(0, -1)].replaceChildren(...Object.entries(d[key]).map(([v, t]) => el('option', { value: v }, t)));
  await load(d); // removes the meeting form on the hosted copy, so menus are attached afterwards
  document.querySelectorAll('select').forEach(dropdown);
});
refreshSessions();
setInterval(refreshSessions, 2000);

async function lookForUpdate() {
  const update = await api('update').catch(() => null);
  if (!update?.available || $('#update').open) return;
  $('#notes').textContent = update.notes;
  $('#progress').textContent = '';
  $('#update').showModal();
}
$('#later').onclick = () => $('#update').close();
$('#now').onclick = async () => {
  $('#now').disabled = $('#later').disabled = true;
  $('#progress').textContent = 'Updating. The app restarts by itself…';
  try {
    await api('update', 'POST');
    await new Promise(r => setTimeout(r, 4000));
    for (let i = 0; i < 60; i++) {
      if (await fetch('/health').then(r => r.ok, () => false)) return location.reload();
      await new Promise(r => setTimeout(r, 1000));
    }
    throw new Error('Close the window and open Subject Agent again.');
  } catch (err) {
    $('#progress').textContent = err.message;
    $('#now').disabled = $('#later').disabled = false;
  }
};
lookForUpdate();
setInterval(lookForUpdate, 30 * 60 * 1000);
