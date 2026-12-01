/* 今日讀報 app shell — injected by dubao_server.py into every page it serves.
   One set of tabs across newsletter / wisdom / culture desk / flashcards / ideas,
   a due-card badge on 複習, and the ＋想法 button: an idea for improving the app,
   saved with the context that prompted it (page, issue date, the article in view,
   the paragraph in view, any selected text). Lives in server/static/app/, not in
   the generated pages, so it reaches every page — archives included — and can
   change without regenerating anything. */
(function () {
  'use strict';
  if (window.__dubaoShell) return;
  window.__dubaoShell = true;

  var TABS = [
    { key: 'newsletter', href: '/', full: '今日讀報', short: '讀報' },
    { key: 'wisdom', href: '/wisdom.html', full: '每日智慧', short: '智慧' },
    { key: 'obsessions', href: '/obsessions.html', full: '深度專題', short: '專題' },
    { key: 'review', href: '/review.html', full: '複習', short: '複習' },
    { key: 'ideas', href: '/ideas.html', full: '想法', short: '想法' }
  ];
  var BLOCKS = '[data-article-id],[data-section],[data-obsession-id]';

  function pageType(p) {
    if (/^\/(index\.html)?$/.test(p) || /^\/archive\/\d{4}-/.test(p)) return 'newsletter';
    if (/^\/(wisdom\.html|archive\/wisdom\/)/.test(p)) return 'wisdom';
    if (/^\/(obsessions\.html|archive\/obsessions\/)/.test(p)) return 'obsessions';
    if (/^\/review(\.html)?$/.test(p)) return 'review';
    if (/^\/ideas(\.html)?$/.test(p)) return 'ideas';
    return 'other';
  }
  var kind = pageType(location.pathname);
  function text(el) { return el ? el.textContent.replace(/\s+/g, ' ').trim() : ''; }
  function esc(s) { return String(s || '').replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function el(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }

  // --- tabs ---
  var bar = el('nav', 'shell-bar');
  bar.setAttribute('aria-label', 'Pages');
  var inner = el('div', 'shell-bar-in');
  TABS.forEach(function (t, i) {
    var a = el('a', 'shell-tab' + (t.key === kind ? ' on' : ''),
      '<span class="full">' + t.full + '</span><span class="short">' + t.short + '</span>');
    a.href = t.href;
    a.dataset.key = t.key;
    inner.appendChild(a);
    if (i === 2) inner.appendChild(el('span', 'shell-spacer'));
  });
  bar.appendChild(inner);
  document.body.insertBefore(bar, document.body.firstChild);

  fetch('/api/due').then(function (r) { return r.json(); }).then(function (d) {
    var n = (d.cards || []).length;
    if (!n) return;
    var tab = inner.querySelector('[data-key=review]');
    tab.appendChild(el('span', 'shell-badge', n > 99 ? '99+' : String(n)));
    tab.title = n + ' flashcards due';
  }).catch(function () {});

  if (kind === 'ideas') return;   // the ideas page has its own composer

  // --- what the reader is looking at ---
  var lastSel = null;   // {text, block, para, at}
  document.addEventListener('selectionchange', function () {
    var s = window.getSelection(), t = s ? String(s).trim() : '';
    if (!t || !s.rangeCount) return;
    var n = s.getRangeAt(0).commonAncestorContainer;
    if (n.nodeType !== 1) n = n.parentElement;
    if (n && n.closest && n.closest('.shell-sheet')) return;
    lastSel = { text: t.slice(0, 600), block: n && n.closest(BLOCKS), para: n && n.closest('p'), at: Date.now() };
  });

  function inView(sel, root) {
    var mid = window.innerHeight / 2, best = null, bestD = 1e9;
    (root || document).querySelectorAll(sel).forEach(function (b) {
      var r = b.getBoundingClientRect();
      if (!r.height) return;
      var d = (r.top <= mid && r.bottom >= mid) ? 0 : Math.min(Math.abs(r.top - mid), Math.abs(r.bottom - mid));
      if (d < bestD) { best = b; bestD = d; }
    });
    return best;
  }
  function issueDate() {
    var m = text(document.querySelector('.page-header .date')).match(/\d{4}-\d{2}-\d{2}/) ||
            document.title.match(/\d{4}-\d{2}-\d{2}/);
    return m ? m[0] : '';
  }
  function context() {
    var sel = (lastSel && Date.now() - lastSel.at < 5 * 60 * 1000) ? lastSel : null;
    var block = (sel && sel.block) || inView(BLOCKS);
    var para = (sel && sel.para) || (block && inView('p[data-pa]', block));
    var head = block && block.querySelector('.article-headline, .section-title, h2, h3');
    return {
      url: location.pathname, page_type: kind, issue_date: issueDate(), title: document.title,
      article_id: block ? (block.dataset.articleId || block.dataset.section || block.dataset.obsessionId || '') : '',
      headline: text(head), selection: sel ? sel.text : '', excerpt: text(para).slice(0, 600)
    };
  }

  // --- the ＋想法 composer ---
  var btn = el('button', 'shell-idea-btn', '＋想法');
  btn.type = 'button';
  btn.title = 'An idea for improving the app (saved with what you are reading)';
  var bg = el('div', 'shell-sheet-bg');
  var sheet = el('div', 'shell-sheet');
  sheet.setAttribute('role', 'dialog');
  sheet.setAttribute('aria-label', 'New idea');
  var toast = el('div', 'shell-toast');
  document.body.appendChild(btn);
  document.body.appendChild(bg);
  document.body.appendChild(sheet);
  document.body.appendChild(toast);

  var ctx = null;
  function where(c) {
    var label = { newsletter: '今日讀報', wisdom: '每日智慧', obsessions: '深度專題', review: '複習' }[c.page_type] || c.title || c.url;
    return esc(label) + (c.issue_date ? ' ' + esc(c.issue_date) : '') +
      (c.headline ? ' · <b>' + esc(c.headline) + '</b>' : '');
  }
  function render() {
    sheet.innerHTML = '<h3>Idea for improving the app</h3>' +
      (ctx ? '<div class="shell-ctx"><span class="t">About: ' + where(ctx) + '</span>' +
             '<button type="button" data-act="detach">make it general</button></div>' +
             (ctx.selection ? '<p class="shell-sel">' + esc(ctx.selection) + '</p>' : '')
           : '<div class="shell-ctx"><span class="t">About the app in general</span></div>') +
      '<textarea aria-label="Your idea" placeholder="What would make this better? e.g. too many hard words in this one; show the source link; a weekly review of flagged words…"></textarea>' +
      '<div class="shell-row"><button type="button" class="shell-btn primary" data-act="save">Save idea</button>' +
      '<button type="button" class="shell-btn" data-act="close">Cancel</button>' +
      '<span class="shell-note">Kept in the ideas log (想法) with this context. Claude reads it before working on the app.</span></div>';
  }
  function open() {
    ctx = context();
    var keep = sheet.querySelector('textarea') ? sheet.querySelector('textarea').value : '';
    render();
    sheet.querySelector('textarea').value = keep;
    bg.classList.add('open');
    sheet.classList.add('open');
    sheet.querySelector('textarea').focus();
  }
  function close() { bg.classList.remove('open'); sheet.classList.remove('open'); }
  function save() {
    var ta = sheet.querySelector('textarea'), go = sheet.querySelector('[data-act=save]');
    if (!ta.value.trim()) { ta.focus(); return; }
    go.disabled = true;
    go.textContent = 'Saving…';
    fetch('/api/ideas', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: ta.value, context: ctx || {} }) })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function () {
        ta.value = '';
        close();
        toast.textContent = 'Saved to 想法 ✓';
        toast.classList.add('show');
        setTimeout(function () { toast.classList.remove('show'); }, 2200);
      })
      .catch(function () { go.disabled = false; go.textContent = 'Not saved — try again'; });
  }
  btn.addEventListener('click', open);
  bg.addEventListener('click', close);
  sheet.addEventListener('click', function (e) {
    var a = e.target.dataset && e.target.dataset.act;
    if (a === 'close') close();
    else if (a === 'save') save();
    else if (a === 'detach') { var keep = sheet.querySelector('textarea').value; ctx = null; render(); sheet.querySelector('textarea').value = keep; }
  });
  sheet.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') close();
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) save();
  });
})();
