// Local AI controls for Open WebUI: a floating dock with "Models", "Secret chat", help and "Quit".
// The supervisor copies this file into Open WebUI's static folder as loader.js at each start and
// fills in its own address below. Model names, RAM limits and help text come from GET /status.
(() => {
  const CONTROL = '__LOCAL_AI_CONTROL__';
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const isSecret = () => new URLSearchParams(location.search).get('temporary-chat') === 'true';

  const dock = document.createElement('div');
  dock.id = 'lai-dock';
  dock.innerHTML = `
    <span class="lai-dot" title="No model running"></span>
    <button class="lai-btn" id="lai-models" title="Start and stop models">Models</button>
    <button class="lai-btn" id="lai-secret" title="Start a chat that is never saved"></button>
    <button class="lai-btn" id="lai-help" title="Which model to use, and how">?</button>
    <button class="lai-btn lai-stop" id="lai-stop" title="Stop all models and the chat interface">Quit</button>
    <span class="lai-confirm" hidden>Stop everything?
      <button class="lai-btn lai-stop" id="lai-yes">Quit</button>
      <button class="lai-btn" id="lai-no">Cancel</button>
    </span>`;

  const panel = document.createElement('div');
  panel.id = 'lai-panel';
  panel.hidden = true;

  let models = {};         // latest model states from the supervisor
  let ram = { total: 0, safe: 0 };
  let features = { search: false, pi: false };
  let listChanged = false; // a model started or stopped since this page loaded

  const render = () => {
    const secret = isSecret();
    dock.classList.toggle('lai-secret-on', secret);
    dock.querySelector('#lai-secret').innerHTML = secret
      ? '<span class="lai-ico">●</span> Secret chat · not saved'
      : '<span class="lai-ico">◌</span> Secret chat';
  };

  const confirmMode = (on) => {
    dock.querySelector('.lai-confirm').hidden = !on;
    for (const id of ['#lai-stop', '#lai-secret', '#lai-help', '#lai-models']) dock.querySelector(id).hidden = on;
  };

  const LABEL = { off: 'Off', loading: 'Loading…', ready: 'Running', stopping: 'Stopping…', failed: 'Failed to start' };

  const renderPanel = () => {
    const rows = Object.entries(models).map(([key, m]) => {
      const busy = m.state === 'loading' || m.state === 'stopping';
      const on = m.state === 'ready' || m.state === 'loading';
      return `<div class="lai-row lai-${m.state}">
        <div><b>${esc(m.name)}</b> <span class="lai-muted">${m.tag ? '· ' + esc(m.tag) + ' ' : ''}· ~${esc(m.ram)} GB</span>
          <div class="lai-state">${LABEL[m.state] || m.state}</div></div>
        <button class="lai-btn ${on ? 'lai-stop' : 'lai-go'}" data-model="${esc(key)}" data-act="${on ? 'stop' : 'start'}"
          ${busy && m.state === 'stopping' ? 'disabled' : ''}>${on ? 'Stop' : 'Start'}</button>
      </div>`;
    }).join('');
    const used = Object.values(models).filter(m => m.state === 'ready' || m.state === 'loading')
      .reduce((a, m) => a + m.ram, 0);
    const warn = ram.safe && used > ram.safe ? ' lai-warn' : '';
    panel.innerHTML = `
      <div class="lai-panel-head"><b>Models</b><button class="lai-x" id="lai-panel-close" aria-label="Close">×</button></div>
      ${rows || '<p class="lai-muted">Cannot reach the Local AI supervisor.</p>'}
      <div class="lai-ram${warn}">Models use about ${used} GB${ram.total ? ` of ${ram.total} GB` : ''}.${warn ? ' Your Mac can get slow.' : ''}</div>
      ${listChanged ? '<button class="lai-btn lai-reload" id="lai-reload">Reload page to update the model list</button>' : ''}`;
  };

  const updateDot = () => {
    const running = Object.values(models).filter(m => m.state === 'ready').map(m => m.name);
    const dot = dock.querySelector('.lai-dot');
    dot.classList.toggle('lai-off', running.length === 0);
    dot.title = running.length ? 'Running: ' + running.join(', ') : 'No model running';
  };

  let prevStates = null;
  const check = async () => {
    try {
      const r = await fetch(CONTROL + '/status', { cache: 'no-store' });
      if (!r.ok) throw new Error();
      const s = await r.json();
      models = s.models || {};
      ram = s.ram || ram;
      features = s.features || features;
      const states = JSON.stringify(Object.fromEntries(Object.entries(models).map(([k, m]) => [k, m.state === 'ready'])));
      if (prevStates !== null && states !== prevStates) listChanged = true;
      prevStates = states;
      dock.classList.remove('lai-nosup');
    } catch (_) { models = {}; dock.classList.add('lai-nosup'); }
    updateDot();
    if (!panel.hidden) renderPanel();
  };

  const act = async (key, action) => {
    try {
      await fetch(`${CONTROL}/model/${key}/${action}`, { method: 'POST', headers: { 'X-Local-AI': 'model' } });
    } catch (_) { /* the next status check shows the result */ }
    check();
  };

  const helpHTML = () => {
    const rows = Object.values(models).map((m) =>
      `<tr><td><b>${esc(m.name)}</b>${m.tag ? ' · ' + esc(m.tag) : ''}</td><td>${esc(m.description)} Uses about ${esc(m.ram)} GB.</td></tr>`).join('');
    const piRows = features.pi ? `
        <tr><td><b>… + pi agent</b></td><td>The same models inside the <b>pi</b> harness. pi plans, searches, reads pages and searches again before it answers. Slower, better for research. 🔧 lines show each tool step. Shown only while its model runs.</td></tr>
        <tr><td><b>… + pi agent · thinks</b></td><td>The same pi models with thinking on. Slower but more careful. Click "Thought for …" to read the thinking.</td></tr>` : '';
    const piTerminal = features.pi ? `
      <h3>pi with all its tools (terminal)</h3>
      <p>In the browser, pi can only search and read web pages. For the full coding agent (read, edit and run files),
        <code>cd</code> into a project folder and run <code>scripts/pi-local</code>. It starts Local AI and a model if needed,
        and stops only what it started.</p>` : '';
    const search = features.search ? ' Web searches send only the search words to search engines, through the local SearXNG.' : '';
    return `
    <div class="lai-card lai-help"><button class="lai-x" id="lai-help-close" aria-label="Close">×</button>
      <h2>How to use Local AI</h2>
      <h3>Start a model</h3>
      <p>No model loads when the app opens. Click <b>Models</b>, then <b>Start</b> next to each model you want.
        When it shows "Running", reload the page and pick it in the model list. Click <b>Stop</b> to free its memory.</p>
      <h3>Pick a model</h3>
      <table>${rows}${piRows}</table>${piTerminal}
      <h3>Privacy</h3>
      <p><b>Secret chat</b> is never saved.${search} Everything else stays on this Mac.</p>
      <h3>When you finish</h3>
      <p>Click <b>Quit</b> to stop all models and the chat interface. Closing the tab does not stop them.</p>
    </div>`;
  };

  const help = () => {
    const o = document.createElement('div');
    o.id = 'lai-overlay'; o.className = 'lai-help-overlay'; o.innerHTML = helpHTML();
    o.addEventListener('click', (e) => { if (e.target === o || e.target.id === 'lai-help-close') o.remove(); });
    document.addEventListener('keydown', function esc(e) { if (e.key === 'Escape') { o.remove(); document.removeEventListener('keydown', esc); } });
    document.body.appendChild(o);
  };

  const stopped = () => {
    const o = document.createElement('div');
    o.id = 'lai-overlay';
    o.innerHTML = `<div class="lai-card"><h2>Local AI stopped</h2>
      <p>Your Mac's memory and GPU are free again. You can close this tab.</p>
      <p class="lai-muted">To start again, open the <b>Local AI</b> app.</p></div>`;
    document.body.appendChild(o);
  };

  let fastPoll = null;
  const togglePanel = (open) => {
    panel.hidden = !open;
    clearInterval(fastPoll);
    if (open) { renderPanel(); check(); fastPoll = setInterval(check, 2000); }
  };

  dock.addEventListener('click', async (e) => {
    const id = e.target.closest('button')?.id;
    if (id === 'lai-models') togglePanel(panel.hidden);
    else if (id === 'lai-secret') {
      // A full page load gives a clean, unsaved temporary chat.
      location.href = isSecret() ? '/' : '/?temporary-chat=true';
    } else if (id === 'lai-help') help();
    else if (id === 'lai-stop') { togglePanel(false); confirmMode(true); }
    else if (id === 'lai-no') confirmMode(false);
    else if (id === 'lai-yes') {
      try {
        await fetch(CONTROL + '/stop', { method: 'POST', headers: { 'X-Local-AI': 'stop' } });
      } catch (_) { /* the server may close before it answers */ }
      stopped();
    }
  });

  panel.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.id === 'lai-panel-close') togglePanel(false);
    else if (b.id === 'lai-reload') location.reload();
    else if (b.dataset.model) { b.disabled = true; act(b.dataset.model, b.dataset.act); }
  });

  const mount = () => {
    if (!document.body) return setTimeout(mount, 50);
    document.body.appendChild(dock);
    document.body.appendChild(panel);
    render(); check();
    setInterval(() => { if (panel.hidden) check(); }, 15000);
    // Open the panel on first load when no model runs, so the user sees where to start one.
    setTimeout(() => {
      if (Object.keys(models).length && !Object.values(models).some(m => m.state !== 'off')) togglePanel(true);
    }, 1500);
    // Open WebUI is a single-page app: re-render when the URL changes.
    let last = location.href;
    setInterval(() => { if (location.href !== last) { last = location.href; render(); } }, 400);
  };
  mount();
})();
