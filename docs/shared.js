/* Shared JS for all 今日讀報 page types.

   Pronunciation popup (desktop + mobile):
   - New pages define READINGS_URL. Each <span class="c"> carries data-w, the
     index of the word it belongs to in that JSON's `words` table, and each
     word carries its zhuyin *as used in this sentence* (Taiwan standard), a
     gloss, and an audio id. Paragraphs may carry data-pa (paragraph audio id).
   - Old archive pages define only GLOSSARY_URL (or inline GLOSSARY); they fall
     back to the legacy longest-match lookup, which is context-blind.
   - Desktop: hover a character (short delay) to see its word; click to pin.
     Mobile: tap a character. ▶ plays the word; ▶ by a paragraph plays it.
   - ▶ plays SITE_ROOT + "audio/<id>.wav": the agentbox web app stitches the
     word from the Ministry of Education's human syllable recordings, in the
     readings the popup shows. If unavailable, ▶ greys out and offers the
     device's zh-TW voice, which picks its own reading for polyphones. */

(function () {
  'use strict';

  var ROOT = (typeof SITE_ROOT === 'string') ? SITE_ROOT : '';
  var readings = null;            // {words: [...], paras: {...}}
  var glossary = {};              // legacy

  if (typeof GLOSSARY === 'object' && GLOSSARY !== null) glossary = GLOSSARY;
  if (typeof READINGS_URL === 'string' && READINGS_URL) {
    fetch(READINGS_URL).then(function (r) { return r.json(); })
      .then(function (d) { readings = d; })
      .catch(function () {});
  } else if (typeof GLOSSARY_URL === 'string' && GLOSSARY_URL) {
    fetch(GLOSSARY_URL).then(function (r) { return r.json(); })
      .then(function (d) { glossary = d; })
      .catch(function () {});
  }

  // === Translation toggles ===
  document.querySelectorAll('.translation-toggle').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var container = btn.closest('.article') || btn.closest('.wisdom-section') ||
                      btn.closest('.obsession-section') || btn.parentElement;
      var enDiv = container.querySelector('.article-body-en') || container.querySelector('.section-body-en');
      if (!enDiv) return;
      var isHidden = enDiv.hidden;
      enDiv.hidden = !isHidden;
      btn.textContent = isHidden ? '隱藏翻譯 Hide Translation' : '顯示翻譯 Show Translation';
    });
  });

  // === Audio ===
  // One persistent element, played synchronously inside the tap/click handler:
  // iOS only allows audio started directly by a user gesture. Missing clips are
  // synthesized on demand by the agentbox server; if that fails, ▶ greys out
  // and a second button offers the device voice (which may misread polyphones).
  var player = new Audio();
  player.preload = 'none';
  function play(audioId, btn, onFail) {
    if (window.speechSynthesis) speechSynthesis.cancel();
    if (!audioId) { if (onFail) onFail(); return; }
    player.onerror = function () {
      if (btn) { btn.disabled = true; btn.classList.add('audio-off'); }
      if (onFail) onFail();
    };
    player.src = ROOT + 'audio/' + audioId + '.wav';
    var p = player.play();
    if (p && p.catch) p.catch(function (err) { if (err && err.name !== 'AbortError') player.onerror(); });
  }
  function speakDevice(text) {
    if (!('speechSynthesis' in window)) return;
    var u = new SpeechSynthesisUtterance(text);
    u.lang = 'zh-TW';
    var v = speechSynthesis.getVoices().filter(function (x) { return /zh[-_]TW/i.test(x.lang); })[0];
    if (v) u.voice = v;
    speechSynthesis.cancel();
    speechSynthesis.speak(u);
  }

  // === Popup ===
  var popup = document.getElementById('char-popup');
  if (!popup) return;
  function ensure(id, cls, tag, parent) {
    var el = document.getElementById(id);
    if (!el) { el = document.createElement(tag || 'div'); el.id = id; el.className = cls; (parent || popup).appendChild(el); }
    return el;
  }
  var popupChar = ensure('popup-char', 'char-popup-char');
  var popupZhuyin = ensure('popup-zhuyin', 'char-popup-zhuyin');
  var popupDef = ensure('popup-def', 'char-popup-def');
  var popupPlay = ensure('popup-play', 'char-popup-play', 'button');
  var popupNote = ensure('popup-note', 'char-popup-note');
  var popupFlag = ensure('popup-flag', 'char-popup-flag', 'button');
  popupFlag.type = 'button';
  popupFlag.setAttribute('aria-label', 'Flag as challenging');
  popupPlay.type = 'button';
  popupPlay.textContent = '▶';
  popupPlay.setAttribute('aria-label', 'Play pronunciation');
  var closeBtn = document.getElementById('popup-close');
  var lookupToggle = document.getElementById('lookup-toggle');
  if (lookupToggle) lookupToggle.style.display = 'none';   // tap now always looks up

  var current = null;      // {text, zhuyin[], gloss, audio, spans[]}
  var pinned = false;

  function blockSpans(span) {
    var parent = span.closest('p, h2, li') || span.parentElement;
    return [].slice.call(parent.querySelectorAll('.c'));
  }

  function lookupReadings(span) {
    if (!readings || span.dataset.w === undefined) return null;
    var w = readings.words[+span.dataset.w];
    if (!w) return null;
    // The word table is deduplicated, so the same data-w can occur several
    // times in a paragraph: highlight only the contiguous run around the
    // tapped character, at most the word's length.
    var all = blockSpans(span), i = all.indexOf(span), n = Array.from(w.t).length;
    var lo = i, hi = i;
    while (hi - lo + 1 < n && lo > 0 && all[lo - 1].dataset.w === span.dataset.w) lo--;
    while (hi - lo + 1 < n && hi < all.length - 1 && all[hi + 1].dataset.w === span.dataset.w) hi++;
    return { text: w.t, zhuyin: w.p || w.z, gloss: w.g || '', audio: w.a || null,
             spans: all.slice(lo, hi + 1), unchecked: !!w.u };
  }

  function lookupLegacy(span) {
    var spans = blockSpans(span);
    var idx = spans.indexOf(span);
    var chars = spans.map(function (s) { return s.textContent; });
    var best = null;
    for (var len = Math.min(6, chars.length); len >= 1 && !best; len--) {
      for (var st = Math.max(0, idx - len + 1); st <= Math.min(idx, chars.length - len); st++) {
        var cand = chars.slice(st, st + len).join('');
        if (glossary[cand]) { best = { text: cand, e: glossary[cand], spans: spans.slice(st, st + len) }; break; }
      }
    }
    if (!best) return { text: span.textContent, zhuyin: [], gloss: '(no reading available)', audio: null, spans: [span], legacy: true };
    return { text: best.text, zhuyin: String(best.e.zhuyin || '').split(/\s+/), gloss: best.e.english || '',
             audio: null, spans: best.spans, legacy: true };
  }

  function renderZhuyin(text, zhuyin) {
    popupZhuyin.textContent = '';
    var chars = Array.from(text);
    chars.forEach(function (ch, i) {
      var col = document.createElement('span');
      col.className = 'zy-col';
      var c = document.createElement('span'); c.className = 'zy-char'; c.textContent = ch;
      var z = document.createElement('span'); z.className = 'zy-read'; z.textContent = zhuyin[i] || '';
      col.appendChild(c); col.appendChild(z);
      popupZhuyin.appendChild(col);
    });
  }

  function position(span) {
    var rect = span.getBoundingClientRect();
    var w = Math.min(300, window.innerWidth - 16), margin = 8, gap = 6;
    popup.style.width = w + 'px';
    popup.classList.add('visible');
    var h = popup.offsetHeight;
    var left = Math.max(margin, Math.min(rect.left + rect.width / 2 - w / 2, window.innerWidth - w - margin));
    var top = rect.top - h - gap;
    if (top < margin) top = rect.bottom + gap;
    popup.style.left = left + 'px';
    popup.style.top = top + 'px';
  }

  function clearHighlight() {
    document.querySelectorAll('.c.touch-selected').forEach(function (el) { el.classList.remove('touch-selected'); });
  }

  function show(span) {
    if (!span.textContent.trim() || /^[，。、「」：；！？（）—…《》〈〉]$/.test(span.textContent)) return;
    var m = lookupReadings(span) || lookupLegacy(span);
    current = m;
    popupChar.textContent = m.text;
    popupChar.style.display = 'none';            // the zhuyin columns show the word
    renderZhuyin(m.text, m.zhuyin);
    popupDef.textContent = m.gloss;
    popupNote.textContent = (m.legacy || m.unchecked) ? 'dictionary reading — not checked in context' : '';
    popupPlay.disabled = false; popupPlay.classList.remove('audio-off');
    popupFlag.textContent = '⚑ hard word';
    popupFlag.classList.remove('flagged');
    popupFlag.style.display = (m.legacy || !m.zhuyin.length) ? 'none' : '';
    current.sentence = sentenceAround(span);
    clearHighlight();
    m.spans.forEach(function (s) { s.classList.add('touch-selected'); });
    position(span);
  }

  function hide() {
    popup.classList.remove('visible');
    clearHighlight();
    current = null;
    pinned = false;
  }

  popupPlay.addEventListener('click', function (e) {
    e.stopPropagation();
    if (!current) return;
    var text = current.text;
    play(current.audio, popupPlay, function () {
      popupNote.textContent = '';
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'char-popup-device';
      b.textContent = 'device voice (may misread)';
      b.addEventListener('click', function (ev) { ev.stopPropagation(); speakDevice(text); });
      popupNote.appendChild(b);
    });
  });
  if (closeBtn) closeBtn.addEventListener('click', function (e) { e.stopPropagation(); hide(); });

  // ⚑ Flag a word as challenging: it goes to the flashcards and comes back in
  // upcoming articles (server/study.py). Needs the agentbox app; on a static
  // host the button just reports that it's unavailable.
  function sentenceAround(span) {
    var block = span.closest('p, h2, li') || span.parentElement;
    var text = block.textContent.replace(/\s+/g, '');
    var spans = blockSpans(span), i = spans.indexOf(span), pos = 0;
    for (var k = 0; k < i; k++) pos += spans[k].textContent.length;
    var start = Math.max(text.lastIndexOf('。', pos - 1), text.lastIndexOf('！', pos - 1), text.lastIndexOf('？', pos - 1)) + 1;
    var ends = ['。', '！', '？'].map(function (p) { var e = text.indexOf(p, pos); return e < 0 ? text.length : e + 1; });
    return text.slice(start, Math.min.apply(null, ends)).slice(0, 200);
  }
  popupFlag.addEventListener('click', function (e) {
    e.stopPropagation();
    if (!current || current.legacy) return;
    var w = readings && current.spans[0] ? readings.words[+current.spans[0].dataset.w] : null;
    fetch(ROOT + 'api/flag', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ t: current.text, z: w ? w.z : [], p: w ? w.p : current.zhuyin, g: current.gloss,
                             a: current.audio, sentence: current.sentence, page: location.pathname })
    }).then(function (r) { return r.ok ? r.json() : Promise.reject(); })
      .then(function () { popupFlag.textContent = '⚑ flagged — on your flashcards'; popupFlag.classList.add('flagged'); })
      .catch(function () { popupFlag.textContent = '⚑ unavailable here'; });
  });

  // Comprehension questions: answer in characters; Claude on agentbox gives
  // feedback (server/study.py). Past answers come back on reload. On a static
  // host (no API) the question boxes are hidden.
  var comps = document.querySelectorAll('.comp');
  function compText(el) { return el ? el.textContent.replace(/\s+/g, '') : ''; }
  function compEsc(t) { var d = document.createElement('div'); d.textContent = t || ''; return d.innerHTML; }
  function renderFeedback(box, fb) {
    var out = box.querySelector('.comp-fb');
    if (!fb || fb.error) { out.innerHTML = '<p class="comp-err">' + compEsc((fb && fb.error) || 'Something went wrong; try again.') + '</p>'; return; }
    var label = { correct: '✓ 正確', partly: '△ 部分正確', incorrect: '✗ 再想想' }[fb.verdict] || '';
    out.innerHTML = '<p class="comp-verdict comp-' + compEsc(fb.verdict) + '">' + label + '</p>' +
      '<p>' + compEsc(fb.comprehension) + '</p>' +
      (fb.language ? '<p>' + compEsc(fb.language) + '</p>' : '') +
      (fb.corrected ? '<p class="comp-zh"><span class="comp-lbl">改寫</span>' + compEsc(fb.corrected) + '</p>' : '') +
      (fb.model_answer ? '<p class="comp-zh"><span class="comp-lbl">參考答案</span>' + compEsc(fb.model_answer) + '</p>' : '');
  }
  if (comps.length) {
    fetch(ROOT + 'api/answers?page=' + encodeURIComponent(location.pathname))
      .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
      .then(function (d) {
        (d.answers || []).forEach(function (a) {
          var box = document.querySelector('.comp[data-qid="' + a.qid + '"]');
          if (!box) return;
          box.querySelector('.comp-a').value = a.answer || '';
          renderFeedback(box, a.feedback);
        });
      })
      .catch(function () {
        [].forEach.call(document.querySelectorAll('.comp-block'), function (b) { b.hidden = true; });
      });
  }
  [].forEach.call(comps, function (box) {
    var btn = box.querySelector('.comp-send'), ta = box.querySelector('.comp-a');
    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      var answer = ta.value.trim();
      if (!answer || btn.disabled) return;
      var art = box.closest('article');
      btn.disabled = true; btn.textContent = '批改中…';
      box.querySelector('.comp-fb').innerHTML = '';
      fetch(ROOT + 'api/answer', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ page: location.pathname, qid: box.dataset.qid, answer: answer,
                               question: compText(box.querySelector('.comp-q')),
                               article: compText(art && art.querySelector('.article-body-zh')) })
      }).then(function (r) { return r.json(); })
        .then(function (fb) { renderFeedback(box, fb); })
        .catch(function () { renderFeedback(box, { error: 'Couldn’t reach the tutor; try again.' }); })
        .then(function () { btn.disabled = false; btn.textContent = '送出'; });
    });
  });

  // Pointer Events: a mouse hovers (with a short delay), touch and pen tap.
  // Branching per event (not per device) handles iPads with trackpads and
  // touchscreen laptops.
  var hoverTimer = null, leaveTimer = null, lastPointer = 'mouse';
  document.addEventListener('pointerdown', function (e) { lastPointer = e.pointerType; }, true);

  document.addEventListener('pointerover', function (e) {
    if (e.pointerType !== 'mouse') return;
    if (popup.contains(e.target)) { clearTimeout(leaveTimer); return; }
    var span = e.target.closest && e.target.closest('.c');
    if (!span) {
      clearTimeout(hoverTimer);
      if (!pinned && popup.classList.contains('visible')) {
        clearTimeout(leaveTimer);
        leaveTimer = setTimeout(hide, 350);
      }
      return;
    }
    if (pinned) return;
    clearTimeout(leaveTimer);
    clearTimeout(hoverTimer);
    hoverTimer = setTimeout(function () { show(span); }, 180);
  });

  // Click (mouse) / tap (touch): show and pin. A scroll gesture never fires
  // click, so swiping through text doesn't open popups.
  document.addEventListener('click', function (e) {
    if (popup.contains(e.target)) return;
    var span = e.target.closest && e.target.closest('.c');
    if (span) { clearTimeout(hoverTimer); show(span); pinned = true; return; }
    if (e.target.closest && e.target.closest('.para-play')) return;
    if (popup.classList.contains('visible')) hide();
  });
  window.addEventListener('scroll', function () {
    if (lastPointer !== 'mouse' && popup.classList.contains('visible')) hide();
  }, { passive: true });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') hide(); });

})();
