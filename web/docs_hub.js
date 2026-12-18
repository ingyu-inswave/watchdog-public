/* 문서 허브 거르기(이슈 #1619, #1611 판단 기록 결정 7·9·17·18·24·30·33·34·36·38) — `docs_page.render_index` 가 화면 끝에
   인라인으로 싣는다. 행은 서버가 다 그렸고 이 스크립트는 숨기고 칠하고 거른 절 줄만 짓는다(스크립트가 없으면 거르지 않은 허브).
   - 칸은 공용 거르기 칸(`ui.filter_box`, 이슈 #20007 판 3)이고 공용 모듈(`window.wdFilter`, web/filterbox.js — 이 스크립트
     앞에 실린다)에 엔진만 넘긴다. 지우기·Esc(한 번에 지우고 한 번 더에 초점을 뺀다)·주소 `?q=`(replaceState)·칸 안 「문서·절
     n건」(보이는 문서 줄 + 거른 절 줄)은 모듈 몫이다. 세는 줄은 치는 동안에도 편수 그대로다(칸 안 수가 대신한다).
   - 맞음: 공백으로 가른 조각이 모두 들어 있으면 맞다(공용 규칙 `wdFilter.match`, 판단 45). 글자 정리는 검색 창과 같은
     함수(`window._srch.normQ` — 셸 번들의 search.js)를 앞에 둔다. 문서는 「제목 + 파일 이름」에서, 절은 「문서 제목 + 절 머리」에서 찾되 조각 하나는 절 머리에 있어야 한다
     (결정 24 — 절이 문서 제목을 물려받는다). 제목이 맞은 안내서는 절 줄을 가리지 않고 맞은 글자만 칠한다. 다른 문서의 맞은
     절은 문서 아래에 6줄, 넘으면 「절 N개 더 보기」. 매뉴얼 칸은 벌 이름과 키로만 거른다. 한 줄 설명은 찾지 않는다.
   - 펼친 절·더 보기·감사 기록 펼침은 `history.state.dh` 에 둔다 — 문서를 읽고 뒤로 돌아오면 그대로다(결정 18).
   - 키(결정 36): 위·아래로 줄 옮기기(문서 줄·거른 절 줄·「더 보기」·매뉴얼 칸), Enter 고른 줄 열기(고른 줄이 없으면 본문에서
     찾기 — 글이 있으면 모듈의 `top` 이, 빈 칸이면 이 스크립트의 칸 안 키가 한다). `/` 는 keys.js 가 `data-wd-find` 칸으로,
     `f` 는 `data-wd-filter` 칸으로 보낸다. 치면 맨 위 줄이 골라진다. 폰에서는 고른 줄을 칠하지 않는다.
   - 폰(프로필 5절 판정)에서 안내서 절 줄은 「N ∨」 단추로 그 자리에서 편다. 제목이 맞으면 저절로 펴진다.
   - 「본문에서 찾기」(결정 17·30, 이슈 #2203): 세는 줄 끝과 0건 상자의 단추. 치는 동안 글(「본문에서 「…」 찾기」)과 주소의 q 를
     갈아 끼운다. 누르면 같은 화면에서 검색 창을 문서 탭으로 연다(`window._sw.open`) — 창이 없으면 단추 주소(페이지 꼴)로 간다. */
(function(){
  'use strict';
  /* 단추 글(결정 30) — 친 말이 없으면 「본문에서 찾기」 */
  function bodyLabel(q){
    q = String(q == null ? '' : q).trim();
    return q ? '본문에서 「' + q + '」 찾기' : '본문에서 찾기';
  }
  /* Enter 가 할 일(결정 36) — 고른 줄이 있으면 그 줄을 열고(open), 없으면 본문에서 찾는다(body) */
  function enterAct(sel, n){
    return sel >= 0 && sel < n ? 'open' : 'body';
  }
  function boot(){
    var root = document.querySelector('[data-dh]');
    if (!root) return;
    var inp = root.querySelector('[data-dh-q]');
    if (!inp) return;
    var hint = root.querySelector('[data-dh-hint]'), W = window.wdFilter,
        zero = root.querySelector('[data-dh-zero]'), con = root.querySelector('[data-dh-console]'),
        brand = root.querySelector('[data-dh-brand]');
    var bodies = [].slice.call(root.querySelectorAll('[data-dh-body]'));
    var mq = window.matchMedia ? window.matchMedia('(max-width:1179px) and (pointer:coarse)') : null;
    function phone(){ return !!(mq && mq.matches); }
    function norm(s){
      var S = window._srch;
      if (S && S.normQ) return S.normQ(s);
      return String(s == null ? '' : s).normalize('NFKC').toLowerCase().replace(/\s+/g, ' ').trim();
    }
    function terms(q){ return norm(q).split(' ').filter(Boolean); }
    /* 낱말 모두 — 공용 규칙(`wdFilter.match`)에 정리한 글자를 넘긴다. 모듈이 없으면 같은 뜻의 부분 일치 */
    function hasAll(s, T){
      if (!T.length) return false;
      if (W) return W.match(T.join(' '), [], s);
      for (var i = 0; i < T.length; i++) if (s.indexOf(T[i]) < 0) return false;
      return true;
    }
    function hasAny(s, T){ for (var i = 0; i < T.length; i++) if (s.indexOf(T[i]) >= 0) return true; return false; }
    function esc(s){ return String(s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
    /* 맞은 글자 칠 — 정리한 글자와 원문의 길이가 같을 때만 자리를 옮겨 쓴다(NFKC 가 길이를 바꾸면 칠하지 않는다) */
    function hl(text, T){
      text = String(text || '');
      var low = text.toLowerCase(), m = [], out = '', at = 0;
      if (!T.length || norm(text).length !== text.trim().replace(/\s+/g, ' ').length) return esc(text);
      T.forEach(function(t){ var i = low.indexOf(t); while (t && i >= 0){ m.push([i, i + t.length]); i = low.indexOf(t, i + t.length); } });
      m.sort(function(a, b){ return a[0] - b[0] || b[1] - a[1]; });
      m.forEach(function(x){ if (x[0] < at) return; out += esc(text.slice(at, x[0])) + '<mark>' + esc(text.slice(x[0], x[1])) + '</mark>'; at = x[1]; });
      return out + esc(text.slice(at));
    }
    function paint(el, T){
      if (!el) return;
      var t = el.getAttribute('data-t');
      if (t === null){ t = el.textContent; el.setAttribute('data-t', t); }
      el.innerHTML = hl(t, T);
    }
    function all(el, s){ return el ? [].slice.call(el.querySelectorAll(s)) : []; }

    var docs = all(root, '[data-dh-doc]').map(function(el){
      var secs = [];
      try { secs = JSON.parse(el.getAttribute('data-secs') || '[]'); } catch (_) { secs = []; }
      var title = el.getAttribute('data-title') || '', name = el.getAttribute('data-name') || '', row = el.querySelector('.dh-row');
      return {el: el, name: name, title: title, nt: norm(title), nn: norm(name), guide: el.hasAttribute('data-guide'),
        href: row ? row.getAttribute('href') : '', tEl: el.querySelector('[data-dh-t]'),
        fEls: all(el, '[data-dh-f]'), strip: el.querySelector('[data-dh-strip]'), links: all(el, '[data-dh-sec]'),
        hits: el.querySelector('[data-dh-hits]'), line: el.querySelector('.dh-line'),
        secs: secs.map(function(s){ return {h: s[0], a: s[1], p: s[2] || '', nh: norm(s[0])}; })};
    });
    var groups = all(root, '[data-dh-grp]').map(function(g){
      var n = g.querySelector('[data-dh-gn]');
      return {el: g, n: n, n0: n ? n.textContent : '', fold: g.tagName === 'DETAILS', docs: docs.filter(function(d){ return g.contains(d.el); })};
    });
    var cols = all(root, '[data-dh-col]'), colWrap = root.querySelector('[data-dh-cols]');
    var cells = all(brand, 'a.row').map(function(a){
      var nm = a.querySelector('.row-name'), key = a.querySelector('.row-detail');
      return {el: a, nmEl: nm, n: norm((nm ? nm.textContent : '') + ' ' + (key ? key.textContent : ''))};
    });
    var brandCard = brand && brand.querySelector('.card');

    var cur = '', sel = -1, moved = false;
    var st = (history.state && history.state.dh) || {}, open = st.open || {}, more = st.more || {}, rec = st.rec;
    function save(){
      try { var s = Object.assign({}, history.state || {}); s.dh = {open: open, more: more, rec: rec}; history.replaceState(s, ''); } catch (_) {}
    }
    function hitRows(d, hits, T){
      var show = more[d.name] ? hits : hits.slice(0, 6), h = '';
      show.forEach(function(s){
        h += '<a class="dh-hit" data-dh-nav href="' + esc(d.href + '#' + encodeURIComponent(s.a)) + '"><span class="dh-hh">' + hl(s.h, T) +
          '</span><span class="dh-hp">' + esc(s.p) + '</span></a>';
      });
      if (hits.length > show.length)
        h += '<button class="dh-more" type="button" data-dh-nav data-dh-more="' + esc(d.name) + '">' +
          '<span class="msr" aria-hidden="true">expand_more</span>절 ' + (hits.length - show.length) + '개 더 보기</button>';
      return h;
    }
    function navs(){
      return all(root, '[data-dh-nav],[data-dh-brand] a.row').filter(function(el){ return el.getClientRects().length > 0; });
    }
    function paintSel(scroll){
      var list = navs();
      if (sel >= list.length) sel = list.length - 1;
      all(root, '.dh-line.on,.dh-hit.on,.dh-more.on,[data-dh-brand] a.row.on').forEach(function(el){ el.classList.remove('on'); });
      all(root, '[aria-selected]').forEach(function(el){ el.removeAttribute('aria-selected'); });
      var el = sel >= 0 ? list[sel] : null;
      if (!el) return;
      el.setAttribute('aria-selected', 'true');
      (el.classList.contains('dh-row') ? el.parentNode : el).classList.add('on');
      if (scroll && el.scrollIntoView) el.scrollIntoView({block: 'nearest'});
    }
    function setBody(q){
      bodies.forEach(function(b){
        if (b.hasAttribute('data-dh-ico')) {      /* 도구 줄의 아이콘만 단추 — 이름은 그대로, 친 말은 툴팁 꼬리에 */
          var t = String(q || '').trim(), tip = t ? '본문에서 찾기 — 「' + t + '」' : '본문에서 찾기';
          b.setAttribute('data-tip', tip); b.setAttribute('title', tip);
        } else {
          var bt = b.querySelector('[data-dh-bt]') || b;
          bt.textContent = bodyLabel(q);
        }
        try {
          var u = new URL(b.getAttribute('href'), location.href);
          u.searchParams.set('q', String(q || '').trim());
          b.setAttribute('href', u.pathname + u.search);
        } catch (_) {}
      });
    }
    function toBody(){
      if (window._sw && window._sw.open){ window._sw.open('doc', {q: cur.trim()}); return; }
      if (bodies[0]) location.href = bodies[0].getAttribute('href');
    }
    function apply(q, keepSel){
      cur = String(q || '');
      setBody(cur);
      var T = terms(cur), typing = T.length > 0, nDoc = 0, nSec = 0, nBrand = 0;
      docs.forEach(function(d){
        var self = typing && hasAll(d.nt + ' ' + d.nn, T),
            hits = typing ? d.secs.filter(function(s){ return hasAll(d.nt + ' ' + s.nh, T) && hasAny(s.nh, T); }) : [],
            show = !typing || self || hits.length > 0, strip = d.guide && (!typing || self);
        d.el.hidden = !show;
        if (!show) return;
        if (typing){ nDoc++; nSec += hits.length; }
        paint(d.tEl, T);
        d.fEls.forEach(function(f){ paint(f, T); });
        d.el.classList.toggle('byname', typing && hasAll(d.nn, T) && !hasAll(d.nt, T));
        if (d.strip){
          d.strip.hidden = !strip;
          if (strip) d.links.forEach(function(a){ paint(a, T); });
        }
        if (d.hits) d.hits.innerHTML = typing && !strip && hits.length ? hitRows(d, hits, T) : '';
        if (d.guide){
          var o = d.name in open ? !!open[d.name] : (typing && self);
          d.el.classList.toggle('open', o);
          var tg = d.el.querySelector('[data-dh-tgl]');
          if (tg) tg.setAttribute('aria-expanded', o ? 'true' : 'false');
        }
      });
      groups.forEach(function(g){
        var n = g.docs.filter(function(d){ return !d.el.hidden; }).length;
        g.el.hidden = typing && !n;
        if (g.n) g.n.textContent = typing ? n + '편' : g.n0;
        if (g.fold){
          if (typing && n){ if (g.was === undefined) g.was = g.el.open; g.el.open = true; }
          else if (!typing && g.was !== undefined){ g.el.open = g.was; g.was = undefined; }
        }
      });
      var two = cols.filter(function(c){ var v = all(c, '[data-dh-grp]').some(function(g){ return !g.hidden; }); c.hidden = !v; return v; }).length > 1;
      if (colWrap) colWrap.classList.toggle('two', two);
      cells.forEach(function(c){
        var ok = !typing || hasAll(c.n, T);
        c.el.hidden = !ok;
        if (ok && typing) nBrand++;
        paint(c.nmEl, T);
      });
      if (brand) brand.hidden = typing && !nBrand && cells.length > 0;
      var none = typing && !nDoc && !nBrand;
      if (hint) hint.hidden = !typing || none;
      if (zero){
        zero.hidden = !none;
        all(zero, '[data-dh-zq]').forEach(function(s){ s.textContent = cur.trim(); });
      }
      if (con) con.hidden = none;
      if (none && brand) brand.hidden = true;
      if (!keepSel){ sel = typing ? 0 : -1; moved = false; }
      paintSel(false);
      return {n: nDoc + nSec};
    }
    /* Enter(결정 36) — 고른 줄을 열고, 없으면 본문에서 찾는다 */
    function enter(){
      var list = navs();
      if (enterAct(sel, list.length) === 'open') list[sel].click();
      else toBody();
    }
    /* 0건 문구의 매뉴얼 몫 — 제공자가 그린 칸에서 센다(핵심은 제공자 이름을 모른다) */
    (function(){
      var zb = zero && zero.querySelector('[data-dh-zb]');
      if (!zb || !cells.length) return;
      var n = 0, t = brandCard && brandCard.querySelector('.card-title');
      cells.forEach(function(c){ var m = /(\d+)/.exec((c.el.querySelector('.pill') || {}).textContent || ''); if (m) n += +m[1]; });
      zb.querySelector('[data-dh-zbt]').textContent = t ? t.textContent : '';
      zb.querySelector('[data-dh-zbn]').textContent = String(n);
      zb.hidden = false;
    })();

    /* 칸 안 키 — 공용 모듈보다 먼저 단다. ↑↓ 와 빈 칸 Enter 는 여기서 끝내고, Esc·글이 있는 Enter 는 모듈이 한다 */
    inp.addEventListener('keydown', function(e){
      if (e.isComposing || e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey) return;
      var k = e.key, list;
      if (k === 'ArrowDown' || k === 'ArrowUp'){
        list = navs();
        if (!list.length) return;
        if (k === 'ArrowDown') sel = (sel < 0 && !moved && !cur.trim()) ? 0 : Math.min(list.length - 1, sel + 1);
        else sel = Math.max(0, sel - 1);
        moved = true;
        paintSel(true);
      } else if (k === 'Enter' && !inp.value.trim()){
        enter();
      } else return;
      e.preventDefault();
      e.stopPropagation();
    });
    root.addEventListener('click', function(e){
      var b = e.target.closest && e.target.closest('[data-dh-body]');
      if (b && window._sw && window._sw.open && !(e.ctrlKey || e.metaKey || e.shiftKey || e.button)){
        e.preventDefault();
        toBody();
        return;
      }
      var t = e.target.closest && e.target.closest('[data-dh-tgl],[data-dh-more]');
      if (!t) return;
      e.preventDefault();
      if (t.hasAttribute('data-dh-more')){
        more[t.getAttribute('data-dh-more')] = true;
        var list0 = navs(), at = list0.indexOf(t);
        apply(cur, true);
        if (at >= 0){ sel = at; paintSel(false); }
      } else {
        var d = t.closest('[data-dh-doc]'), nm = d && d.getAttribute('data-name');
        if (!nm) return;
        open[nm] = !d.classList.contains('open');
        d.classList.toggle('open', open[nm]);
        t.setAttribute('aria-expanded', open[nm] ? 'true' : 'false');
      }
      save();
    });
    groups.forEach(function(g){
      if (!g.fold) return;
      if (typeof rec === 'boolean') g.el.open = rec;
      g.el.addEventListener('toggle', function(){ if (!terms(cur).length){ rec = g.el.open; save(); } });
    });
    if (mq && mq.addEventListener) mq.addEventListener('change', function(){ paintSel(false); });
    /* 0건 줄은 이 화면 몫(`data-dh-zero` — 단추가 「본문에서 찾기」)이라 모듈의 공용 0건 줄은 없다(zero → null) */
    if (W) W.mount(inp, {apply: function(q){ return apply(q, false); }, top: function(){ enter(); return false; },
                         zero: function(){ return null; }});
    else inp.addEventListener('input', function(){ apply(inp.value); });
    if (!W || !inp.value.trim()) apply(inp.value, false);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
