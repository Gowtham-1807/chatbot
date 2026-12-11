/* CENTAC AI chat widget. Embed:
   <script src="https://chat.centacpuducherry.in/widget/centac-widget.js" data-api="https://chat.centacpuducherry.in" defer></script>
   Isolated in a Shadow DOM so it cannot break (or be broken by) the host page styles. No dependencies. */
(function () {
  if (window.__centacWidget) return; window.__centacWidget = true;
  var s = document.currentScript || document.querySelector('script[data-api]');
  var API = ((s && s.getAttribute('data-api')) || '').replace(/\/$/, '');
  var host = document.createElement('div'); host.id = 'centac-ai-root';
  var root = host.attachShadow({ mode: 'open' });
  root.innerHTML = '<style>' +
  ':host{all:initial}*{box-sizing:border-box;font-family:"Segoe UI",system-ui,-apple-system,Roboto,sans-serif}' +
  '.fab{position:fixed;right:20px;bottom:20px;z-index:2147483000;background:#0b4f8a;color:#fff;border:0;border-radius:28px;padding:13px 20px;font-size:15px;font-weight:600;cursor:pointer;box-shadow:0 4px 16px rgba(0,0,0,.25)}' +
  '.fab:focus-visible,button:focus-visible,input:focus-visible{outline:3px solid #f5a623;outline-offset:2px}' +
  '.panel{position:fixed;right:20px;bottom:76px;z-index:2147483000;width:380px;max-width:calc(100vw - 24px);height:560px;max-height:calc(100vh - 100px);background:#fff;border-radius:14px;box-shadow:0 8px 32px rgba(0,0,0,.28);display:none;flex-direction:column;overflow:hidden;border:1px solid #d5dde6}' +
  '.panel.open{display:flex}' +
  '.hd{background:#0b4f8a;color:#fff;padding:12px 14px;display:flex;justify-content:space-between;align-items:center}.hd b{font-size:15px}.hd small{display:block;opacity:.85;font-size:11px}' +
  '.hd button{background:none;border:0;color:#fff;font-size:12px;cursor:pointer;margin-left:8px;text-decoration:underline}' +
  '.msgs{flex:1;overflow-y:auto;padding:12px;background:#f4f7fa;font-size:14px;line-height:1.5}' +
  '.m{margin:0 0 10px;padding:9px 12px;border-radius:12px;max-width:92%;word-wrap:break-word}' +
  '.u{background:#0b4f8a;color:#fff;margin-left:auto;white-space:pre-wrap}.b{background:#fff;color:#1b2733;border:1px solid #dde4ec}' +
  '.b p{margin:0 0 6px}.b p:last-child{margin-bottom:0}.b ul{margin:4px 0 6px;padding-left:18px}.b li{margin:2px 0}' +
  '.tbl{overflow-x:auto;margin:6px 0 8px}.b table{border-collapse:collapse;width:100%;font-size:12.5px}.b th,.b td{border:1px solid #dde4ec;padding:5px 7px;text-align:left;vertical-align:top}.b th{background:#f4f7fa;font-weight:600}' +
  '.note{font-size:12px;color:#8a5a00;background:#fff4dc;border-radius:8px;padding:6px 8px;margin-top:6px}' +
  '.src{font-size:12px;margin-top:8px;border-top:1px solid #e6ecf2;padding-top:6px;color:#44546a}.src a{color:#0b4f8a}' +
  '.fb button{border:1px solid #cfd8e3;background:#fff;border-radius:6px;cursor:pointer;margin-right:4px;font-size:12px;padding:2px 8px}' +
  '.sug{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px}.sug button{border:1px solid #0b4f8a;color:#0b4f8a;background:#fff;border-radius:16px;padding:5px 10px;font-size:12.5px;cursor:pointer}' +
  '.ft{display:flex;gap:8px;padding:10px;border-top:1px solid #dde4ec;background:#fff}.ft input{flex:1;border:1px solid #b9c5d3;border-radius:8px;padding:9px 10px;font-size:14px}' +
  '.ft button{background:#0b4f8a;color:#fff;border:0;border-radius:8px;padding:0 14px;font-weight:600;cursor:pointer}.ft button:disabled{opacity:.5}' +
  '@media(max-width:480px){.panel{right:8px;left:8px;width:auto;bottom:70px;height:calc(100vh - 90px)}.fab{right:12px;bottom:12px}}' +
  '@media(prefers-reduced-motion:no-preference){.panel.open{animation:u .18s ease-out}@keyframes u{from{transform:translateY(8px);opacity:0}}}' +
  '</style>' +
  '<button class="fab" aria-expanded="false" aria-controls="p">Ask CENTAC AI</button>' +
  '<section class="panel" id="p" role="dialog" aria-label="CENTAC AI admission assistant"><div class="hd"><div><b>CENTAC AI</b><small>Answers come from official CENTAC documents</small></div><div><button id="clr">Clear</button><button id="x" aria-label="Close chat">Close</button></div></div>' +
  '<div class="msgs" id="msgs" aria-live="polite"></div>' +
  '<div class="ft"><input id="q" maxlength="500" placeholder="Type your question" aria-label="Your question"><button id="go">Send</button></div></section>';
  var fab = root.querySelector('.fab'), panel = root.getElementById('p'), msgs = root.getElementById('msgs'),
      q = root.getElementById('q'), go = root.getElementById('go'), history = [], busy = false;
  function esc(t) { return String(t).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function inl(t) { return esc(t).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/(^|\s)_(.+?)_(?=\s|$)/g, '$1<i>$2</i>'); }
  function md(t) {
    var lines = String(t || '').replace(/\r\n?/g, '\n').split('\n'), out = [], i = 0;
    function cells(s) { return s.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(function (c) { return c.trim(); }); }
    function isSep(s) { return /^\s*\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$/.test(s); }
    while (i < lines.length) {
      var l = lines[i]; if (!l.trim()) { i++; continue; }
      if (l.indexOf('|') >= 0 && i + 1 < lines.length && isSep(lines[i + 1])) {
        var hdr = cells(l); i += 2; var h = '<div class="tbl"><table><thead><tr>' + hdr.map(function (c) { return '<th>' + inl(c) + '</th>'; }).join('') + '</tr></thead><tbody>';
        while (i < lines.length && lines[i].indexOf('|') >= 0 && lines[i].trim()) {
          var row = cells(lines[i]); h += '<tr>' + hdr.map(function (_, k) { return '<td>' + inl(row[k] || '') + '</td>'; }).join('') + '</tr>'; i++;
        }
        out.push(h + '</tbody></table></div>'); continue;
      }
      if (/^\s*[*-]\s+/.test(l)) {
        var ul = '<ul>'; while (i < lines.length && /^\s*[*-]\s+/.test(lines[i])) { ul += '<li>' + inl(lines[i].replace(/^\s*[*-]\s+/, '')) + '</li>'; i++; }
        out.push(ul + '</ul>'); continue;
      }
      var p = []; while (i < lines.length && lines[i].trim() && !/^\s*[*-]\s+/.test(lines[i]) && !(lines[i].indexOf('|') >= 0 && i + 1 < lines.length && isSep(lines[i + 1]))) { p.push(inl(lines[i])); i++; }
      out.push('<p>' + p.join('<br>') + '</p>');
    }
    return out.join('');
  }
  function add(cls, html) { var d = document.createElement('div'); d.className = 'm ' + cls; d.innerHTML = html; msgs.appendChild(d); msgs.scrollTop = msgs.scrollHeight; return d; }
  function safeUrl(u) { try { var x = new URL(u); return /^https?:$/.test(x.protocol) ? x.href : ''; } catch (e) { return ''; } }
  function welcome() {
    msgs.innerHTML = ''; history = [];
    add('b', 'Hello! Ask me about CENTAC Puducherry admissions: dates, eligibility, counselling, merit lists and seats.');
    fetch(API + '/api/suggestions').then(function (r) { return r.json(); }).then(function (l) {
      var w = document.createElement('div'); w.className = 'sug';
      l.forEach(function (t) { var b = document.createElement('button'); b.textContent = t; b.onclick = function () { send(t); }; w.appendChild(b); });
      msgs.appendChild(w);
    }).catch(function () {});
  }
  function send(text) {
    text = (text || q.value).trim(); if (!text || busy) return;
    busy = true; go.disabled = true; q.value = '';
    var sug = msgs.querySelector('.sug'); if (sug) sug.remove();
    add('u', esc(text)); var wait = add('b', 'Searching official documents…');
    fetch(API + '/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: text, history: history.slice(-6) }) })
      .then(function (r) { if (r.status === 429) throw new Error('You are asking too quickly. Please wait a minute.'); if (!r.ok) throw new Error('Service is unavailable. Please try again shortly.'); return r.json(); })
      .then(function (d) {
        var h = md(d.answer);
        if (d.note) h += '<div class="note">' + esc(d.note) + '</div>';
        if (d.sources && d.sources.length) {
          h += '<div class="src"><b>Sources</b><br>' + d.sources.map(function (s) {
            var u = s.url && safeUrl(s.url), t = esc(s.title) + ', page ' + s.page + (s.date ? ' (' + esc(s.date) + ')' : '') + (s.status === 'superseded' ? ' [older version]' : '');
            return u ? '<a href="' + esc(u) + '" target="_blank" rel="noopener noreferrer">' + t + '</a>' : t;
          }).join('<br>') + '</div>';
        }
        h += '<div class="fb" data-id="' + d.id + '"><button data-r="1" aria-label="Helpful">Helpful</button><button data-r="-1" aria-label="Not helpful">Not helpful</button></div>';
        wait.innerHTML = h;
        history.push({ role: 'user', content: text }, { role: 'assistant', content: d.answer.slice(0, 400) });
      })
      .catch(function (e) { wait.textContent = e.message || 'Something went wrong. Please try again.'; })
      .then(function () { busy = false; go.disabled = false; msgs.scrollTop = msgs.scrollHeight; q.focus(); });
  }
  msgs.addEventListener('click', function (e) {
    var b = e.target.closest('.fb button'); if (!b) return; var id = +b.parentNode.getAttribute('data-id');
    fetch(API + '/api/feedback', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ chat_id: id, rating: +b.getAttribute('data-r') }) });
    b.parentNode.textContent = 'Thanks for your feedback.';
  });
  fab.onclick = function () { var o = panel.classList.toggle('open'); fab.setAttribute('aria-expanded', o); if (o) { if (!msgs.children.length) welcome(); q.focus(); } };
  root.getElementById('x').onclick = function () { panel.classList.remove('open'); fab.setAttribute('aria-expanded', 'false'); fab.focus(); };
  root.getElementById('clr').onclick = welcome;
  go.onclick = function () { send(); };
  q.addEventListener('keydown', function (e) { if (e.key === 'Enter') send(); if (e.key === 'Escape') root.getElementById('x').click(); });
  function mount() { document.body.appendChild(host); }
  if (document.body) mount(); else document.addEventListener('DOMContentLoaded', mount);
})();
