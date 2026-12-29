(function () {
  'use strict';
  // De teksten per taal worden bij het bouwen ingevuld (webshop/i18n.py, sleutels die met js_ beginnen).
  var I18N = /*I18N*/{};
  var LANG = document.documentElement.lang || 'nl', T = I18N[LANG] || I18N.nl || {};
  var KEY = 'cart1', body = document.body;
  var D = body.dataset, EXTRA = +D.extra || 0, FREE = +D.free || 0, DEF = +D.def || 395;
  var P = {}, RT = {}, PC = [280, 422], KB = D.kb || '';
  try { P = JSON.parse(D.p || '{}'); RT = JSON.parse(D.rt || '{}'); if (D.pc) PC = JSON.parse(D.pc); } catch (e) {}

  var ICON_DEL = '<svg class="i" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path d="M9 3v1H4v2h1v13a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V6h1V4h-5V3zM7 6h10v13H7zm2 2v9h2V8zm4 0v9h2V8z"/></svg>';
  function fmt(s, o) { return String(s || '').replace(/\{(\w+)\}/g, function (m, k) { return o && o[k] != null ? o[k] : m; }); }
  function load() {
    try { var c = JSON.parse(localStorage.getItem(KEY) || '[]'); return Array.isArray(c) ? c : []; }
    catch (e) { return []; }
  }
  function save(c) { try { localStorage.setItem(KEY, JSON.stringify(c)); } catch (e) {} badge(); }
  function count(c) { return c.reduce(function (a, b) { return a + b.q; }, 0); }
  function badge() {
    var el = document.getElementById('cartlabel'), cn = document.getElementById('cartn'), n = count(load());
    if (el) el.textContent = T.cart;
    if (cn) cn.textContent = n ? '(' + n + ')' : '';
    // Het icoon volgt de inhoud: een gevulde winkelwagen (mdi cart) als er iets in ligt, anders de lege (mdi cart-outline).
    var ic = document.querySelector('#cartlink svg path');
    if (ic) ic.setAttribute('d', n ? CART_FULL : CART_EMPTY);
  }
  var CART_EMPTY = 'M17 18a2 2 0 0 1 2 2 2 2 0 0 1-2 2 2 2 0 0 1-2-2c0-1.11.89-2 2-2M1 2h3.27l.94 2H20a1 1 0 0 1 1 1c0 .17-.05.34-.12.5l-3.58 6.47c-.34.61-1 1.03-1.75 1.03H8.1l-.9 1.63-.03.12a.25.25 0 0 0 .25.25H19v2H7a2 2 0 0 1-2-2c0-.35.09-.68.24-.96l1.36-2.45L3 4H1zm6 16a2 2 0 0 1 2 2 2 2 0 0 1-2 2 2 2 0 0 1-2-2c0-1.11.89-2 2-2m9-7 2.78-5H6.14l2.36 5z';
  var CART_FULL = 'M17 18a2 2 0 0 1 2 2 2 2 0 0 1-2 2 2 2 0 0 1-2-2c0-1.11.89-2 2-2M1 2h3.27l.94 2H20a1 1 0 0 1 1 1c0 .17-.05.34-.12.5l-3.58 6.47c-.34.61-1 1.03-1.75 1.03H8.1l-.9 1.63-.03.12a.25.25 0 0 0 .25.25H19v2H7a2 2 0 0 1-2-2c0-.35.09-.68.24-.96l1.36-2.45L3 4H1zm6 16a2 2 0 0 1 2 2 2 2 0 0 1-2 2 2 2 0 0 1-2-2c0-1.11.89-2 2-2';
  // Zelfde schrijfwijze als eur() in common.py: nl € 9,45 · en € 9.45 · de/fr 9,45 €
  function eur(c) {
    var neg = c < 0 ? '-' : '', a = Math.abs(c), e = Math.floor(a / 100), r = ('0' + (a % 100)).slice(-2);
    var big = e >= 10000;
    if (LANG === 'en') return neg + '€ ' + (big ? String(e).replace(/\B(?=(\d{3})+(?!\d))/g, ',') : e) + '.' + r;
    if (LANG === 'de' || LANG === 'fr')
      return neg + (big ? String(e).replace(/\B(?=(\d{3})+(?!\d))/g, LANG === 'fr' ? ' ' : '.') : e) + ',' + r + ' €';
    return neg + '€ ' + (big ? String(e).replace(/\B(?=(\d{3})+(?!\d))/g, '.') : e) + ',' + r;
  }
  // Zelfde regel als in lib.php (shipping_for): tarief van het land (klein pakje, of groot als één boek groot is)
  // + toeslag per extra boek; OTHER geldt voor landen zonder eigen tarief. Gratis verzenden geldt alleen voor Nederland.
  // Kortingscode (alleen op de afrekenpagina): {code, kind: 'percent'|'shipping', pct}. Korting per prijs half omhoog afgerond, zoals in lib.php.
  // Ansichtkaarten (item.k): één vast tarief (Nederland of buitenland), ongeacht het aantal. Boeken en kaarten samen: het hoogste van de twee.
  function totals(c, country, code) {
    country = country || 'NL';
    var sub = 0, big = 0, n = 0, cn = 0, disc = 0;
    c.forEach(function (i) {
      sub += i.p * i.q;
      if (i.k) cn += i.q; else { n += i.q; if (i.g > big) big = i.g; }
      if (code && code.kind === 'percent') disc += i.q * Math.floor((i.p * code.pct + 50) / 100);
    });
    if (!n && !cn) return { sub: 0, ship: 0, disc: 0, total: 0 };
    var bs = 0, cs = 0;
    if (n) {
      var rate = RT[country] || RT.OTHER || RT.NL || [DEF, DEF];
      bs = (rate[big] != null ? rate[big] : rate[rate.length - 1]) + EXTRA * (n - 1);
    }
    if (cn) cs = country === 'NL' ? PC[0] : (PC[1] != null ? PC[1] : PC[0]);
    var ship = Math.max(bs, cs);
    if (FREE && sub >= FREE && country === 'NL') ship = 0;
    if (code && code.kind === 'shipping') ship = 0;
    return { sub: sub, ship: ship, disc: disc, total: sub - disc + ship };
  }
  function h(tag, attrs) {
    var el = document.createElement(tag);
    for (var k in (attrs || {})) { if (k === 'text') el.textContent = attrs[k]; else el.setAttribute(k, attrs[k]); }
    for (var i = 2; i < arguments.length; i++) if (arguments[i]) el.appendChild(arguments[i]);
    return el;
  }
  function $(id) { return document.getElementById(id); }

  // --- Fotogalerij: een klein plaatje wisselt van plek met de grote foto ---
  var mainImg = document.querySelector('.book img.mi');
  if (mainImg) {
    document.querySelectorAll('.book .thumbs a').forEach(function (a) {
      a.addEventListener('click', function (ev) {
        var t = a.querySelector('img');
        if (!t) return;
        ev.preventDefault();
        var m = { src: mainImg.getAttribute('src'), w: +mainImg.dataset.w, h: +mainImg.dataset.h };
        var n = { src: t.getAttribute('src'), w: +t.dataset.w, h: +t.dataset.h };
        mainImg.setAttribute('src', n.src); mainImg.dataset.w = n.w; mainImg.dataset.h = n.h;
        mainImg.setAttribute('width', n.w); mainImg.setAttribute('height', n.h);
        var tw = 120, th = Math.max(1, Math.round(tw * m.h / m.w));
        t.setAttribute('src', m.src); t.dataset.w = m.w; t.dataset.h = m.h;
        t.setAttribute('width', tw); t.setAttribute('height', th);
        a.setAttribute('href', m.src);
      });
    });
  }

  // --- Snel in de winkelwagen vanuit een overzicht (knop naast de prijs op elk kaartje) ---
  var ICON_QA = '<svg class="i" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path d="M10 0v4H8l4 4l4-4h-2V0M1 2v2h2l3.6 7.6L5.2 14c-.1.3-.2.6-.2 1c0 1.1.9 2 2 2h12v-2H7.4c-.1 0-.2-.1-.2-.2v-.1l.9-1.7h7.4c.7 0 1.4-.4 1.7-1l3.9-7l-1.7-1l-3.9 7h-7L4.3 2M7 18c-1.1 0-2 .9-2 2s.9 2 2 2s2-.9 2-2s-.9-2-2-2m10 0c-1.1 0-2 .9-2 2s.9 2 2 2s2-.9 2-2s-.9-2-2-2"/></svg>';
  var qaMark = function (b) {   // groen als het boek al in de winkelwagen ligt; uit als het maximum is bereikt
    var it = load().filter(function (x) { return x.id === +b.dataset.id; })[0];
    b.classList.toggle('in', !!it);
    b.disabled = !!(it && it.q >= +b.dataset.max);
    var lab = it ? T.in_cart : T.add; b.title = lab; b.setAttribute('aria-label', lab);
  };
  var qaAll = function () { var bs = document.querySelectorAll('button.qa'); for (var bi = 0; bi < bs.length; bi++) qaMark(bs[bi]); };
  document.addEventListener('click', function (e) {
    var b = e.target && e.target.closest ? e.target.closest('button.qa') : null;
    if (!b) return;
    var d = b.dataset, c = load(), it = c.filter(function (x) { return x.id === +d.id; })[0];
    if (it) { if (it.q < +d.max) it.q++; }
    else c.push({ id: +d.id, t: d.title, p: +d.price, s: +d.ship, g: +d.big || 0, u: d.url, m: +d.max, q: 1, i: d.img || '', r: +d.ir || 0 });
    save(c); qaMark(b);
  });
  qaAll();

  // --- Toevoegen aan winkelwagen (boekpagina's) ---
  var add = document.querySelector('button.add');
  if (add) {
    var d = add.dataset;
    var refresh = function () {
      var it = load().filter(function (x) { return x.id === +d.id; })[0];
      var full = it && it.q >= +d.max;
      add.disabled = !!full;
      var lab = add.querySelector('span'); (lab || add).textContent = full ? T.in_cart : T.add;
    };
    add.addEventListener('click', function () {
      var c = load(), it = c.filter(function (x) { return x.id === +d.id; })[0];
      if (it) { if (it.q < +d.max) it.q++; }
      else c.push({ id: +d.id, t: d.title, p: +d.price, s: +d.ship, g: +d.big || 0, u: d.url, m: +d.max, q: 1, i: d.img || '', r: +d.ir || 0 });
      save(c); refresh();
      var m = $('added'); if (m) m.hidden = false;
    });
    refresh();
    // De pagina kan een tijdje oud zijn (de winkel wordt 's nachts opnieuw gebouwd): vraag de actuele voorraad op.
    var buyBox = $('buy'), soldBox = $('soldmsg');
    if (buyBox && soldBox) {
      fetch('/stock.php?id=' + encodeURIComponent(d.id)).then(function (r) { return r.ok ? r.json() : null; }).then(function (r) {
        if (!r || typeof r.amount !== 'number') return;
        if (r.amount <= 0) { buyBox.hidden = true; soldBox.hidden = false; }
        else if (r.amount < +d.max) { d.max = r.amount; refresh(); }
      }).catch(function () {});
    }
  }

  // 'Verder winkelen': boeken, en (alleen Nederlands) ansichtkaarten. Ook bij een lege winkelwagen en op de bedankpagina.
  var moreBtns = function (first) {
    var kn = [first, h('a', { class: 'btn sec', href: P.home || '/', text: T.more_books })];
    if (KB && LANG === 'nl') kn.push(h('a', { class: 'btn sec', href: KB + '/', text: T.more_cards }));
    return h('div', { class: 'cbtns' }, kn[0], kn[1], kn[2] || null);
  };

  // --- Winkelwagenpagina ---
  var cartEl = $('cart');
  if (cartEl) {
    var bookHref = function (u) {
      if (KB && typeof u === 'string' && u.indexOf(KB + '/kaart/') === 0 && /^[\w\/:.\-]+$/.test(u)) return u;   // ansichtkaart op kaarten.severein.nl
      var m = /^\/boek\/([a-z0-9-]+)\/$/.exec(u || '');
      return m ? (P.book || '/boek/') + m[1] + '/' : (P.home || '/');
    };
    var okImg = function (src) {
      return typeof src === 'string' && (/^\/[\w\/.\-]+$/.test(src) || (KB && src.indexOf(KB + '/i/') === 0 && /^[\w\/:.\-]+$/.test(src)));
    };
    var drawCart = function () {
      var c = load(); cartEl.textContent = '';
      if (!c.length) { cartEl.appendChild(h('p', { text: T.empty })); cartEl.appendChild(moreBtns(null)); return; }
      var tb = h('tbody');
      c.forEach(function (i) {
        var rm = h('button', { type: 'button', class: 'ghost', title: T.remove, 'aria-label': T.remove });
        rm.innerHTML = ICON_DEL;  // vaste, eigen SVG (mdi trash-can-outline); geen gegevens van buiten
        rm.addEventListener('click', function () { save(load().filter(function (x) { return x.id !== i.id; })); drawCart(); });
        var thumb = i.i && okImg(i.i) ? h('img', { src: i.i, alt: '', height: 48, width: Math.round(48 * (i.r || 0.7)), loading: 'lazy' }) : null;
        var link = h('a', { href: bookHref(i.u), text: i.t });
        tb.appendChild(h('tr', {}, h('td', {}, thumb ? h('div', { class: 'ci' }, h('a', { href: bookHref(i.u), tabindex: -1, 'aria-hidden': 'true' }, thumb), link) : link),
          h('td', { class: 'n', text: eur(i.p) + (i.q > 1 ? ' × ' + i.q : '') }), h('td', {}, rm)));
      });
      var t = totals(c);
      cartEl.appendChild(h('table', {}, tb));
      cartEl.appendChild(h('p', { text: T.books + ': ' + eur(t.sub) + ' · ' + T.shipping + ': ' + (t.ship ? eur(t.ship) : T.free) }));
      if (FREE && LANG === 'nl') cartEl.appendChild(h('p', { class: 'small', text: t.sub >= FREE ? T.free_got : fmt(T.free_left, { amount: eur(FREE - t.sub) }) }));
      if (Object.keys(RT).length > 1) cartEl.appendChild(h('p', { class: 'small', text: T.abroad }));
      cartEl.appendChild(h('p', { class: 'price', text: T.total + ': ' + eur(t.total) }));
      cartEl.appendChild(moreBtns(h('a', { class: 'btn', href: P.checkout || '/afrekenen/', text: T.checkout })));
    };
    drawCart();
    // Kaarten van kaarten.severein.nl: ?kaarten=260112_01,260112_02 -> prijs en voorraad bij de server opvragen en in de winkelwagen zetten.
    var imp = (new URLSearchParams(location.search).get('kaarten') || '').trim();
    if (imp) {
      fetch('/kaart.php?n=' + encodeURIComponent(imp)).then(function (r) { return r.json(); }).then(function (r) {
        if (r && r.ok) {
          var c = load();
          r.items.forEach(function (k) {
            if (c.some(function (x) { return x.id === k.id; })) return;
            c.push({ id: k.id, t: k.title, p: k.price_cents, s: k.ship_cents, g: 0, k: 1, u: KB ? KB + '/kaart/' + k.n + '/' : '', m: k.max, q: 1, i: k.img || '', r: 1.5 });
          });
          save(c);
          if (r.missing && r.missing.length) {
            var note = h('p', { class: 'small', text: (T.card_gone || 'Niet meer beschikbaar:') + ' ' + r.missing.join(', ') });
            cartEl.parentNode.insertBefore(note, cartEl);
          }
        }
        try { history.replaceState(null, '', location.pathname); } catch (e) {}
        drawCart();
      }).catch(function () { drawCart(); });
    }
  }

  // --- Afrekenen ---
  var form = $('checkout');
  if (form) {
    var sum = $('sum'), msg = $('msg'), btn = form.querySelector('button[type=submit]'), sel = form.querySelector('select[name=country]');
    var country = function () { return sel ? sel.value : 'NL'; };
    var applied = null, codeIn = form.querySelector('input[name=code]'), codeBtn = $('codebtn'), codeMsg = $('codemsg');
    var applyLabel = codeBtn ? codeBtn.textContent : '';   // de tekst staat al in de pagina (f_code_apply)
    var paint = function () {
      var c = load(), t = totals(c, country(), applied);
      var vars = { total: eur(t.total), sub: eur(t.sub), disc: eur(t.disc), ship: t.ship ? eur(t.ship) : T.free };
      sum.textContent = c.length ? fmt(t.disc ? T.sum_disc : T.sum, vars) : T.empty;
      btn.disabled = !c.length;
    };
    paint();
    var showCode = function (text, ok) { if (codeMsg) { codeMsg.hidden = !text; codeMsg.textContent = text || ''; codeMsg.className = 'msg' + (ok ? ' ok' : ''); } };
    var applyCode = function () {
      var v = (codeIn.value || '').trim();
      if (applied && codeBtn.dataset.mode === 'remove') { applied = null; codeIn.value = ''; codeIn.readOnly = false; codeBtn.textContent = applyLabel; codeBtn.dataset.mode = ''; showCode(''); paint(); return; }
      if (!v) return;
      codeBtn.disabled = true;
      fetch('/code.php?c=' + encodeURIComponent(v) + '&lang=' + encodeURIComponent(LANG)).then(function (r) { return r.json(); }).then(function (r) {
        codeBtn.disabled = false;
        if (r.ok) {
          applied = { code: r.code, kind: r.kind, pct: +r.pct || 0 };
          codeIn.value = r.code; codeIn.readOnly = true; codeBtn.textContent = T.code_remove; codeBtn.dataset.mode = 'remove';
          showCode(fmt(applied.kind === 'shipping' ? T.code_ship : T.code_pct, { code: r.code, pct: applied.pct }), true);
        } else { applied = null; showCode(r.error || T.oops); }
        paint();
      }).catch(function () { codeBtn.disabled = false; showCode(T.noconn); });
    };
    if (codeBtn) {
      codeBtn.addEventListener('click', applyCode);
      codeIn.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); applyCode(); } });
    }
    if (sel) sel.addEventListener('change', paint);
    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      var c = load(); if (!c.length) return;
      // Een ingevulde maar nog niet toegepaste code: eerst controleren (en het resultaat tonen) in plaats van hem stilletjes te negeren.
      if (codeIn && !applied && (codeIn.value || '').trim()) { applyCode(); return; }
      var f = new FormData(form), cust = {};
      ['name', 'email', 'street', 'postcode', 'city', 'country', 'note'].forEach(function (k) { cust[k] = (f.get(k) || '').toString().trim(); });
      btn.disabled = true; msg.hidden = false; msg.textContent = T.wait;
      fetch('/checkout.php', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: c.map(function (i) { return { id: i.id, q: i.q }; }), customer: cust, lang: LANG,
          code: applied ? applied.code : '', expected: totals(c, country(), applied).total, hp: (f.get('website') || '').toString() })
      }).then(function (r) { return r.json().catch(function () { return { ok: false, error: T.unexpected }; }); })
        .then(function (r) {
          if (r.ok && r.url) { window.location.href = r.url; return; }
          if (r.unavailable && r.unavailable.length) {
            save(load().filter(function (x) { return r.unavailable.indexOf(x.id) < 0; })); paint();
          }
          if (r.prices) {
            var cc = load(); cc.forEach(function (i) { if (r.prices[i.id]) { i.p = r.prices[i.id].p; i.s = r.prices[i.id].s; i.g = r.prices[i.id].g; } }); save(cc); paint();
          }
          if (r.code_invalid) { applied = null; if (codeIn) { codeIn.readOnly = false; codeBtn.textContent = applyLabel; codeBtn.dataset.mode = ''; } showCode(''); paint(); }
          msg.textContent = r.error || T.oops; btn.disabled = !load().length;
        }).catch(function () { msg.textContent = T.noconn; btn.disabled = false; });
    });
  }

  // --- Bedankpagina: status ophalen, winkelwagen pas leegmaken als betaald ---
  var th = $('thanks');
  if (th) {
    var mb = $('morebtns'); if (mb) mb.appendChild(moreBtns(null));
    var tok = (location.search.match(/[?&]o=([a-f0-9]{32})/) || [])[1], tries = 0;
    var poll = function () {
      if (!tok) { th.textContent = T.t_none; return; }
      fetch('/status.php?o=' + tok).then(function (r) { return r.json(); }).then(function (r) {
        if (r.status === 'paid') { save([]); th.textContent = T.t_paid; }
        else if (r.status === 'open' && tries++ < 12) { th.textContent = T.t_wait; setTimeout(poll, 2500); }
        else if (r.status === 'open') { th.textContent = T.t_open; }
        else { th.textContent = T.t_failed; }
      }).catch(function () { th.textContent = T.t_err; });
    };
    poll();
  }

  // --- Zoeken ---
  var res = $('results');
  if (res) {
    var sp = new URLSearchParams(location.search), q = (sp.get('q') || '').trim(), pl = (sp.get('plaats') || '').trim().slice(0, 60), page = 1;
    var qi = document.querySelector('header input[name=q]'); if (qi) qi.value = q;
    var more = $('more'), info = $('info');
    var card = function (b) {
      var img = b.img ? h('img', { src: b.img, width: b.w, height: b.h, alt: '', loading: 'lazy' }) : null;
      var pr = h('p', { class: 'pr', text: eur(b.price) + ' ' });
      if (b.id && b.max > 0) {
        var qa = h('button', { type: 'button', class: 'qa', 'data-id': b.id, 'data-title': b.title, 'data-price': b.price, 'data-ship': b.ship,
          'data-big': b.big, 'data-max': b.max, 'data-url': b.path, 'data-img': b.img || '', 'data-ir': b.w && b.h ? (b.w / b.h).toFixed(3) : 0 });
        qa.innerHTML = ICON_QA;  // vaste, eigen SVG (mdi cart-arrow-down); geen gegevens van buiten
        qaMark(qa); pr.appendChild(qa);
      }
      return h('li', { class: 'card' }, h('a', { href: b.url }, h('div', { class: 'ph' }, img),
        h('h3', { text: b.title }), h('p', { text: b.author || '' })), pr);
    };
    var run = function () {
      fetch('/search.php?q=' + encodeURIComponent(q) + (pl ? '&plaats=' + encodeURIComponent(pl) : '') + '&page=' + page + '&lang=' + encodeURIComponent(LANG)).then(function (r) { return r.json(); }).then(function (r) {
        if (!r.ok) { info.textContent = r.error || T.s_fail; return; }
        r.items.forEach(function (b) { res.appendChild(card(b)); });
        if (r.cat) {   // niets gevonden, maar de zoekterm hoort bij een categorie: die tonen we eronder
          info.textContent = T.s_trycat + ' ';
          info.appendChild(h('a', { href: r.cat.url, text: '\u201c' + r.cat.label + '\u201d' }));
          info.appendChild(document.createTextNode('.'));
          more.hidden = page * r.per_page >= r.total;
          return;
        }
        info.textContent = (pl ? '\u201c' + pl + '\u201d: ' : '') + (r.meant ? T.s_meant + ' \u201c' + r.meant + '\u201d: ' : '') + (r.total ? r.total + ' ' + (r.total === 1 ? T.s_one : T.s_many) : T.s_none);
        more.hidden = page * r.per_page >= r.total;
      }).catch(function () { info.textContent = T.s_fail; });
    };
    if (q.length >= 2 || pl) { info.textContent = T.s_wait; run(); more.addEventListener('click', function () { page++; run(); }); }
    else info.textContent = T.s_min;
  }

  // Taalkeuze: zoekterm en bestelcode blijven behouden als je van taal wisselt.
  if (location.search) {
    var links = document.querySelectorAll('nav.lang a');
    for (var li = 0; li < links.length; li++) links[li].href += location.search;
  }
  // Zoeken op mobiel: de knop met het vergrootglas opent het zoekveld als venster (zonder JavaScript gaat de knop naar de zoekpagina).
  var sb = document.getElementById('sbtn'), sf = document.getElementById('sform');
  if (sb && sf) {
    var setSearch = function (open) {
      document.body.classList.toggle('so', open);
      sb.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) { var inp = sf.querySelector('input'); if (inp) inp.focus(); } else sb.focus();
    };
    sb.addEventListener('click', function (e) { e.preventDefault(); setSearch(!document.body.classList.contains('so')); });
    var sc = sf.querySelector('.sclose'); if (sc) sc.addEventListener('click', function () { setSearch(false); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && document.body.classList.contains('so')) setSearch(false); });
    document.addEventListener('click', function (e) {
      if (document.body.classList.contains('so') && !sf.contains(e.target) && !sb.contains(e.target)) setSearch(false);
    });
  }

  // Deel-knop "link": kopieert de tekst met de link; zonder JavaScript opent de link gewoon de pagina.
  var cp = document.querySelector('.share a[data-copy]');
  if (cp) cp.addEventListener('click', function (e) {
    e.preventDefault();
    var txt = cp.getAttribute('data-copy'), span = cp.querySelector('span'), old = span.textContent;
    var done = function () { span.textContent = T.js_copied || old; setTimeout(function () { span.textContent = old; }, 2500); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt).then(done, function () { window.prompt('', txt); });
    else window.prompt('', txt);
  });
  badge();
})();
