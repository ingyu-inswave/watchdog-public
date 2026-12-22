"""web/mark_keeper.js — 팀원의 화면 마킹이 담당자에게 간다(이슈 #20442 작업 5, #20568 판 4).

DOM 없는 조각(`wdMarkKeeperPure`)은 node 로 잰다: 알림 고르기, 띠의 글, 메모 칸의 단추, 누른 곳의 글. 고르고 적고 보내는 일은 작성자 콘솔과 같은
web/mark.js 가 하므로 두 파일을 함께 실은 가짜 브라우저(`tests/test_mark_multi_js.py` `_BOOT2`)로 갈리는 자리만 잰다.
띠·칸·알림이 실제로 서는 것은 사본 콘솔에서 눈으로 본다(`tests/live/mark-keeper.mjs`)."""
import json
import shutil
import subprocess

import pytest

import ui
from test_mark_multi_js import _run
from test_sessionchat_mark import MARK_SRC


def _pure(expr, pre="", base=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — mark_keeper.js 조각 검사를 건너뛴다")
    p = subprocess.run([node, "-e", "var window={" + base + "};" + ui.MARK_KEEPER_JS + "\nvar P=window.wdMarkKeeperPure;" + pre
                        + "\nconsole.log(JSON.stringify(" + expr + "))"], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def _b(**kw):
    b = {"state": "idle", "n": 0, "full": False, "keeper": "alice", "marks": [], "due": None, "due_text": "", "now": 1000.0, "note": None}
    b.update(kw)
    return b


def _marks(n, gone=0):
    return [{"key": f"k{i:07d}", "memo": f"메모 {i}\n둘째", "title": "이슈", "whole": i == 0, "pic": True, "nopic": "",
             "gone": i < gone} for i in range(n)]


def _note(kind, at=995.0, **kw):
    return {"id": "n1", "kind": kind, "issue": kw.pop("issue", 2511), "why": kw.pop("why", ""), "n": kw.pop("n", 2),
            "group": kw.pop("group", None), "at": at}


def _for(b, **o):
    return _pure(f"P.noteFor({json.dumps(b)},{json.dumps({'now': 1000.0, **o})})")


# ── 알림 고르기 ──────────────────────────────────────────────────────────────

def test_note_for_is_null_while_marking_list_or_box_is_up():
    b = _b(state="wait", n=2, marks=_marks(2), due=1300, due_text="17:01", note=_note("refused"))
    assert _for(b, marking=True) is None
    assert _for(b, open=True) is None
    assert _for(b, box=True) is None


def test_note_for_unsent_note_before_new_event_and_waiting_pill():
    """안 간 알림(거절·인박스)은 닫을 때까지 서고, 보낼 마크 알약보다 먼저다."""
    b = _b(state="wait", n=2, marks=_marks(2), due=1300, due_text="17:01",
           note=_note("refused", at=10.0, issue=20443, why="팀 서버에 담당자 alice 이 없다(아이디가 바뀌었을 수 있다). 관리자가 다시 고른다."))
    got = _for(b)
    assert got["kind"] == "refused" and got["cls"] == "bad" and got["icon"] == "report_problem"
    assert got["title"] == "담당자에게 가지 않았다"
    # 까닭은 첫 문장만, 그 뒤에 글과 그림이 남은 내 이슈
    assert got["sub"] == "팀 서버에 담당자 alice 이 없다(아이디가 바뀌었을 수 있다). 글과 그림은 내 콘솔의 #20443 에 남았고, 거기서 다시 올린다"
    assert got["href"] == "/issues/20443" and got["go"] == "이슈 열기" and got["close"] is True
    # 담당자 없음 → 인박스
    got = _for(_b(note=_note("inbox", at=10.0, issue=None, why="지금은 담당자가 없다.", n=3, group=77)))
    assert got["title"] == "담당자에게 가지 않았다" and got["sub"] == "지금은 담당자가 없다. 마크 3개는 내 인박스에 담았다"
    assert got["href"] == "/inbox/77" and got["go"] == "인박스 열기"


def test_note_for_new_event_then_pill():
    """새 사건(보냄·그림 늦음·못 닿음)은 10초 동안 서고, 지나면 보낼 마크 알약 차례다."""
    b = _b(state="wait", n=1, marks=_marks(1), due=1300, due_text="17:01", note=_note("sent", at=995.0))
    got = _for(b)
    assert got["kind"] == "sent" and got["cls"] == "ok" and got["fill"] is True
    assert got["title"] == "#2511 로 담당자에게 보냈다" and got["sub"] == "진행은 이 이슈에서 본다" and got["href"] == "/issues/2511"
    stale = _for(dict(b, note=_note("sent", at=985.0)))
    assert stale == {"kind": "wait", "pill": True, "icon": "schedule_send", "title": "보낼 마크 1", "sub": "17:01 에 저절로 간다"}
    assert _for(_b(note=_note("sent", at=985.0))) is None
    # 그림이 늦거나 서버가 그림만 안 받은 때는 화면 보내기와 같은 말이다(`web/screensend.js` piclate·picrefused)
    late = _for(_b(note=_note("late")))
    assert (late["cls"], late["icon"], late["title"], late["sub"]) == (
        "warn", "schedule", "#2511 로 글만 보냈다", "그림은 아직 못 올렸다. 팀 서버에 닿으면 저절로 붙는다.")
    pr = _for(_b(note=_note("picrefused")))
    assert (pr["cls"], pr["title"], pr["sub"]) == ("warn", "#2511 로 글만 보냈다", "팀 서버가 그림을 받지 않았다. 그림은 저절로 다시 가지 않는다.")
    q = _for(_b(note=_note("queued", issue=20443)))
    assert (q["cls"], q["icon"], q["title"], q["sub"]) == (
        "warn", "schedule", "아직 보내지 못했다", "내 콘솔의 #20443 에 담아 두었다. 팀 서버에 닿으면 저절로 간다")


def test_note_for_grace_and_sending_are_what_the_person_just_pressed():
    """유예와 보내는 중은 사람이 방금 누른 일이라 지난 안 간 알림보다 위다 — 되돌리기를 가리지 않는다(시제품 noteHtml)."""
    b = _b(state="grace", n=2, marks=_marks(2), due=1007.0, note=_note("refused", at=10.0))
    got = _for(b)
    assert got["kind"] == "grace" and got["undo"] is True and got["left"] == 7
    assert got["title"] == "마크 2개를 담당자에게 보낸다" and got["sub"] == "10초 뒤 간다. 화면을 옮겨도 간다"
    s = _for(dict(b, state="sending"))
    assert (s["kind"], s["icon"], s["title"], s["sub"]) == ("sending", "progress_activity", "보내는 중", "다른 일을 해도 된다")


# ── 띠의 줄 글 ───────────────────────────────────────────────────────────────

def _band(b, **o):
    return _pure(f"P.bandText({json.dumps(b)},{json.dumps(o)})")


def test_band_text_zero_marks():
    t = _band(_b(), marking=True, send=True)
    assert (t["head"], t["sub"], t["list"]) == ("", "눌러서 고르거나 끌어서 그린다 — 그림은 팀원 모두가 본다", False)
    assert [a[:2] for a in t["acts"]] == [["whole", "화면 전체 고르기"], ["off", "끄기"]]
    # 폰에는 끌기가 없다
    assert _band(_b(), marking=True, touch=True)["sub"] == "고칠 자리를 누르세요 — 그림은 팀원 모두가 본다"


def test_band_text_two_marks():
    b = _b(state="wait", n=2, marks=_marks(3, gone=1), due=1300, due_text="17:01")
    t = _band(b, marking=True, send=True)
    assert (t["head"], t["sub"], t["list"]) == ("보낼 마크 2", "17:01 에 저절로 간다", True)
    assert [a[:3] for a in t["acts"]] == [["whole", "화면 전체 고르기", ""], ["off", "2개 보내고 끄기", "pri"]]
    assert [a[:2] for a in t["foot"]] == [["dropall", "모두 빼기"], ["tosend", "화면 보내기"]]
    # 화면 보내기 창이 없는 문서(별도 창·패널)에는 그 단추가 없다
    assert [a[0] for a in _band(b, marking=True)["foot"]] == ["dropall"]
    off = _band(b, send=True)
    assert [a[:3] for a in off["acts"]] == [["on", "이어 찍기", ""], ["go", "2개 보내기", "pri"]]
    assert [a[0] for a in off["foot"]] == ["dropall"]
    # 모두 뺐으면 되돌릴 시간만 말하고, 보내기 대신 닫기다
    gone = _b(state="idle", n=0, marks=_marks(2, gone=2))
    g = _band(gone)
    assert g["sub"] == "10초 안에 되돌릴 수 있다" and [a[:2] for a in g["acts"]] == [["on", "이어 찍기"], ["shut", "닫기"]]
    assert _band(gone, marking=True)["foot"][0] == ["dropall", "모두 빼기", "txt", True]
    assert _band(gone, marking=True)["acts"][1][:2] == ["off", "끄기"]


def test_band_text_full_batch_locks_marking():
    b = _b(state="wait", n=20, full=True, marks=_marks(20), due=1300, due_text="17:01")
    t = _band(b, marking=True)
    assert t["head"] == "보낼 마크 20" and t["sub"] == "한 번에 그림 20장까지다 · 17:01 에 저절로 간다"
    assert t["acts"][0][:4] == ["whole", "화면 전체 고르기", "", True] and t["acts"][1][:3] == ["off", "20개 보내고 끄기", "pri"]
    assert _band(b)["acts"][0][:4] == ["on", "이어 찍기", "", True]


def _box(k, **b):
    return _pure(f"P.boxText({json.dumps(_b(**b))},{k})")


def test_box_text_counts_what_goes():
    assert _box(1) == {"more": "담고 더 찍기", "done": "담당자에게 보내기", "full": False, "jam": "", "first": ""}
    assert _box(1, n=2, room=18)["done"] == "담당자에게 3개 보내기"
    assert _box(1, n=19, room=5)["full"] is True         # 스무 번째 마크를 담으면 더 찍는 단추가 잠긴다
    assert _box(3, n=2, room=3)["full"] is True          # 남은 그림 자리를 다 쓰는 마크도 같다
    assert _box(3, n=2, room=3)["jam"] == ""


def test_box_text_says_how_to_go_on_when_the_batch_is_full():
    """쓰는 마크가 있으면 목록이 안 선다 — 그림이 넘치면 메모 칸이 까닭과 먼저 보내는 단추를 준다."""
    t = _box(4, n=2, room=3, state="wait")
    assert t["jam"] == "한 번에 그림 20장까지다 — 담은 것을 먼저 보내거나, 이 마크의 그림을 3장까지 줄인다" and t["first"] == "담은 2개 먼저 보내기"
    assert _box(0, n=20, full=True, room=0, state="wait")["jam"] == "한 번에 그림 20장까지다 — 담은 것을 먼저 보내야 한다"
    assert _box(0, n=20, full=True, room=5, state="wait")["jam"] == "한 번에 마크 20개까지다 — 담은 것을 먼저 보내야 한다"      # 그림 없는 마크로 찼다
    g = _box(4, n=2, room=3, state="grace")
    assert g["jam"] == "담은 마크 2개를 보내는 중이다 — 다 가면 이 마크를 보낼 수 있다" and g["first"] == ""


# ── 누른 곳의 글 ─────────────────────────────────────────────────────────────

_FAKE = r"""
function el(tag, o){ o = o || {}; var e = {tagName: tag, attrs: o.attrs || {}, innerText: o.text || '', textContent: o.text || '',
  isContentEditable: !!o.ce, labels: o.labels || null, kids: o.kids || [], classList: {contains: function(c){ return (o.cls || []).indexOf(c) >= 0; }},
  getAttribute: function(k){ return k in this.attrs ? this.attrs[k] : null; },
  querySelector: function(){ return this.kids.length ? this.kids[0] : null; },
  cloneNode: function(){ var t = o.plain || ''; return {textContent: t, querySelectorAll: function(){ return []; }}; }};
  return e; }
"""


def test_excerpt_never_carries_input_values():
    ex = lambda js: _pure(f"P.excerpt({js})", _FAKE)
    # 입력칸은 값이 아니라 이름표만 — aria-label, title, label 차례
    assert ex("el('INPUT', {text: '비밀값', attrs: {value: '비밀값', 'aria-label': '토큰'}})") == "토큰"
    assert ex("el('TEXTAREA', {text: '적던 글', attrs: {title: '메모 칸'}})") == "메모 칸"
    assert ex("el('SELECT', {text: '30%40%', labels: [{innerText: '맥락 상한'}]})") == "맥락 상한"
    assert ex("el('INPUT', {text: '비밀값'})") == ""
    assert ex("el('DIV', {text: '적던 글', ce: true})") == ""
    # 입력칸을 품은 요소는 칸을 뺀 글만
    assert ex("el('FORM', {text: '이름 비밀값', kids: [el('INPUT')], plain: ' 이름  '})") == "이름"
    # 보통 요소는 보이는 글, 80자에서 자른다
    assert ex("el('BUTTON', {text: '  전부 보기(2595건) '})") == "전부 보기(2595건)"
    long = _pure("P.excerpt(el('P', {text: '가'.repeat(100)}))", _FAKE)
    assert len(long) == 80 and long.endswith("…")


# ── 잇기 ─────────────────────────────────────────────────────────────────────

def test_mark_js_asks_only_one_name():
    """두 갈래가 갈리는 자리는 `mail` 한 이름으로 묻는다. 지금 갈래의 담기와 팀원 안내 글은 그대로 남는다."""
    src = ui.MARK_JS
    assert "j.to==='keeper'" in src and "mail=window.wdMarkKeeper.start(" in src and src.count("wdMarkKeeper") == 2
    assert "'담은 마크는 내 인박스에만 남는다. 담당자에게는 「화면 보내기」로 보낸다.'" in src
    assert "url=WDB+at" in src and "fetch(url,{method:'POST'" in src   # 앞자리 주소는 post 안에서 붙는다
    assert "post(/*app*/'/inbox/mark',m,save,'',\"담지 못했다\"" in src


def test_shell_bundle_and_float_window_carry_the_keeper_script():
    assert ui.MARK_KEEPER_JS in "\n;\n".join(ui.SHELL_JS_PARTS)
    assert "</" not in ui.MARK_KEEPER_JS              # 별도 창에 인라인으로 실린다
    assert ui.MARK_KEEPER_JS in ui.mark_float("n0")
    # 굽기 자산이 없는 문서(패널·별도 창)가 받아 싣는 주소
    assert "window.wdBakeUrl=" + json.dumps(ui.BAKE_JS_URL) in ui.mark_float("n0")
    assert ui.shell_asset(ui.BAKE_JS_URL.rsplit("/", 1)[1])[0].decode() == ui.BAKE_JS


def test_note_link_gets_console_base_exactly_once():
    """이슈 #20442 — 알림의 href 는 접두 없는 콘솔 안 길이고, 접두는 그리는 자리(noteHref)에서 한 번만 붙는다."""
    b = _b(note=_note("sent"))
    got = _pure("P.noteFor(%s,{now:1000})" % json.dumps(b), base="WD_BASE:'/wd'")
    assert got["href"] == "/issues/2511"
    assert _pure("P.noteHref(%s)" % json.dumps(got), base="WD_BASE:'/wd'") == "/wd/issues/2511"
    assert _pure("P.noteHref({href:'/inbox'})") == "/inbox"


def test_note_for_yields_the_pill_place_to_the_draft():
    """쓰는 마크가 있으면 표지가 알약 자리를 쓴다 — 유예·보내는 중·결과 알림은 그대로 선다."""
    b = _b(state="wait", n=2, marks=_marks(2), due=1300, due_text="17:01")
    assert _for(b)["kind"] == "wait" and _for(b, draft=True) is None
    assert _for(dict(b, state="grace", due=1007.0), draft=True)["kind"] == "grace"
    assert _for(_b(note=_note("sent")), draft=True)["kind"] == "sent"


def test_excerpt_of_an_icon_is_the_label_around_it():
    pre = _FAKE + "function up(e){ e.closest = function(s){ return s === 'select' ? null : {getAttribute: function(k){ return k === 'aria-label' ? '이 마크 빼기' : null; }}; }; return e; }"
    assert _pure("P.excerpt(up(el('SPAN', {text: 'delete_outline', cls: ['msr']})))", pre) == "이 마크 빼기"
    # 펴진 고르기 칸의 줄도 값이다 — 칸의 이름표만
    assert _pure("(function(){ var s = el('SELECT', {text: '가 나', labels: [{innerText: '저장소'}]}), o = el('OPTION', {text: '가'}); o.closest = function(){ return s; }; return P.excerpt(o); })()", _FAKE) == "저장소"


# ── 쓰는 마크가 담당자에게 간다(이슈 #20568 판 4) ───────────────────────────

_MAIL = r"""
El.prototype.replaceWith = function(n){ var p = this.parentElement; p.insertBefore(n, this); this.remove(); };
function batch(o2){ return Object.assign({state: 'idle', n: 0, room: 20, full: false, keeper: 'bob', marks: [], due: null, due_text: '', now: 1000, note: null}, o2); }
function row(k){ return {key: k, memo: '담은 것', title: '이슈', whole: false, pic: true, nopic: '', places: 1, screens: 1, gone: false}; }
async function mate(o2, b, shot){          // 응답까지 마친 팀원 콘솔
  var w = boot2(o2 || {});
  w.doc.createTextNode = function(t){ var e = new El('#text'); e.textContent = t; return e; };
  w.reply(w.calls[0], 200, {to: 'keeper', group: null, n: 0, shot: shot || 'crop', cap: 12, batch: b || batch()}); await flush();
  w.ops = function(){ return w.posts().filter(function(c){ return /mark\/op$/.test(c.url); }).map(function(c){ return /&op=(\w+)/.exec(c.o.body)[1]; }); };
  w.adds = function(){ return w.posts().filter(function(c){ return /mark\/add$/.test(c.url); }); };
  w.body1 = function(c){ var m = {}; c.o.body.parts.forEach(function(p){ m[p[0]] = p[0] === 'payload' ? JSON.parse(p[1]) : p[1]; }); return m; };
  w.words = function(){ return w.box().querySelector('.btns').children.filter(function(b){ return !b.hidden; }).map(function(b){ return b.textContent + (b.disabled ? '(잠김)' : ''); }); };
  return w;
}
"""


def _mate(scenario):
    return _run(_MAIL + scenario, src=MARK_SRC + "\n;\n" + ui.MARK_KEEPER_JS)


def test_teammate_sends_the_draft_to_the_batch_and_the_batch_goes():
    """담당자에게 보내기 — `/mark/add` 에 작성자와 같은 몸으로 담고, 답이 오면 곧바로 `send`(10초 유예)다. 그림은 설정과 무관하게 창 전체에 테를 그린 것이다."""
    got = _mate(r"""
      var w = await mate({bake: false, win: {wdBake: function(){ return Promise.resolve({blob: new Blob(['b']), url: '', masked: 2}); }}});
      w.on(); w.click(); await flush(); await flush(); await flush();
      var note = w.box().querySelector('.marknote').textContent, words = w.words();
      w.memo('줄이 좁다'); w.save();
      var c = w.adds()[0], m = w.body1(c), st = w.win.wdMarkStore.get();
      w.reply(c, 200, batch({state: 'wait', n: 1, room: 19, marks: [row('k1')], due: 1300, due_text: '17:01'})); await flush(); await flush();
      return [note, words, c.url, Object.keys(m), m.payload, [st.at, st.how], w.ops().filter(function(o){ return o !== 'hold' && o !== 'release'; }), w.box(), w.win.wdMark.on(), w.win.wdMarkStore.get()];
    """)
    note, words, url, names, pl, sent, ops, box, on, left = got
    assert note == "지금 화면을 팀원 모두가 본다 — 보낸 뒤에는 지울 수 없다 · 입력칸 2곳은 가렸다"
    assert words == ["담당자에게 보내기", "담고 더 찍기", "버리기"]
    assert url == "/mark/add" and names == ["token", "id", "payload", "pic1"]
    assert pl["places"] == [{"n": 1, "kind": "el", "selector": pl["selector"], "excerpt": "고칠 줄", "note": "", "pic": "pic1", "nopic": "", "shell": None,
                             "rect": {"x": 10, "y": 20, "w": 100, "h": 30}, "masked": 2}]
    assert sent == ["/mark/add", "done"] and ops == ["send"] and box is None and on is False and left is None


def test_mark_thrown_away_while_it_goes_is_not_sent():
    """보내는 사이 「버리기」를 눌렀으면 답이 와도 이어서 보내지 않는다 — 담당자에게 가면 지울 수 없다. 담긴 것은 묶음에 있다고 말한다."""
    got = _mate(r"""
      var w = await mate({}); w.on(); w.click(); await flush(); await flush(); await flush(); w.memo('버릴 것'); w.save();
      w.box().querySelector('.btns').children.filter(function(b){ return b.textContent === '버리기'; })[0].click();
      w.reply(w.adds()[0], 200, batch({state: 'wait', n: 1, room: 19, marks: [row('k1')], due: 1300, due_text: '17:01', now: 1001})); await flush(); await flush();
      return [w.ops().indexOf('send'), w.win.wdMarkStore.get(), w.hint()];
    """)
    assert got == [-1, None, "버리기 전에 이미 담겼다 — 「보낼 마크」에서 뺀다"]


def test_teammate_picture_is_the_whole_window_with_the_ring():
    got = _mate(r"""
      var made = [], w = await mate({}, null, 'crop'), mk = w.doc.createElement;
      w.doc.createElement = function(t){ var e = mk.call(w.doc, t); if (t === 'canvas') made.push(e); return e; };
      w.on(); w.click(); await flush(); await flush(); await flush();
      return made.map(function(c){ return [c.width, c.height, c.draws]; });
    """)
    assert got == [[3200, 1800, [[0, 0], ["ring"], ["ring"]]]]


def test_teammate_takes_the_picture_out_and_puts_it_back():
    """「그림 빼기」는 그림과 누른 곳의 글만 뺀다 — 자리와 메모는 간다. 자리째 빼기와 다른 단추다."""
    got = _mate(r"""
      var w = await mate(); w.on(); w.click(); await flush(); await flush(); await flush();
      function hb(){ return w.box().querySelector('.mkhide'); }
      var r = [hb().tx.textContent]; hb().click();
      r.push(hb().tx.textContent, w.box().querySelector('.mkps').textContent, w.box().querySelector('.marknote').textContent);
      hb().click(); r.push(hb().tx.textContent, w.box().querySelector('.mkps').textContent); hb().click();
      w.memo('그림 없이'); w.save();
      var c = w.last(); r.push(c.url, typeof c.o.body, w.sent().payload);
      return r;
    """)
    assert got[:6] == ["그림 빼기", "그림 넣기", "그림과 누른 곳의 글은 뺐다", "그림 없이 메모와 자리만 간다 — 보낸 뒤에는 지울 수 없다", "그림 빼기", "「고칠 줄」"]
    pl = got[8]
    assert got[6:8] == ["/mark/add", "string"] and pl["excerpt"] == ""
    assert (pl["places"][0]["nopic"], pl["places"][0]["pic"], pl["places"][0]["excerpt"], "masked" in pl["places"][0]) == ("user", "", "", False)


def test_teammate_mark_spans_screens_and_documents():
    """옮긴 문서에서 자리를 더하면 한 마크다 — 앞 화면의 그림과 가린 수도 함께 간다."""
    got = _mate(r"""
      var o = world(), tab = {}, win = {wdBake: function(){ return Promise.resolve({blob: new Blob(['b']), url: '', masked: 1}); }};
      var w = await mate({world: o, tab: tab, path: '/issues', bake: false, win: win}); w.on(); w.click(); w.memo('두 화면'); await settle(); await settle();
      o.leave(w);
      var v = await mate({world: o, tab: tab, path: '/merge', bake: false, win: win}); await settle();
      var chip = !!v.chip(); v.chip().querySelector('.mkc-add').click(); v.click(v.other); await settle(); await settle();
      v.save(); await settle();
      var m = v.body1(v.adds()[0]);
      return [chip, Object.keys(m), m.payload.screens.map(function(s){ return s.path; }), m.payload.places.map(function(p){ return [p.n, p.s, p.pic, p.masked]; }), m.payload.memo];
    """)
    assert got == [True, ["token", "id", "payload", "pic1", "pic2"], ["/issues", "/merge"], [[1, 0, "pic1", 1], [2, 1, "pic2", 1]], "두 화면"]


def test_closing_the_picker_sends_only_without_a_draft():
    """끄면 보낸다(결정 20442.1) — 쓰는 마크가 있으면 고르기만 끝난다. 화면 보내기로 바꾸거나 다른 칸이 이어받은 것은 끄기가 아니다."""
    got = _mate(r"""
      var b = batch({state: 'wait', n: 1, room: 19, marks: [row('k1')], due: 1300, due_text: '17:01'}), r = [];
      function sends(w){ return w.ops().filter(function(o){ return o === 'send'; }).length; }
      var w = await mate({}, b); w.on(); r.push(w.bars()); w.on(); r.push(sends(w));
      w = await mate({}, b); w.on(); w.esc(); r.push(sends(w));
      w = await mate({}, b); w.on(); w.click(); w.more(); w.on(); r.push(sends(w), w.win.wdMark.on());
      w = await mate({}, b); w.on(); w.win.wdMark.set(false); r.push(sends(w), w.win.wdMark.on());
      w = await mate({}); w.on(); w.on(); r.push(sends(w));
      return r;
    """)
    assert got == [["화면 전체 고르기", "1개 보내고 끄기"], 1, 1, 0, False, 0, False, 0]


def test_key_during_grace_undoes_and_picks():
    got = _mate(r"""
      var w = await mate({}, batch({state: 'grace', n: 1, room: 19, marks: [row('k1')], due: 1008})); w.on();
      var r = [w.ops(), w.win.wdMark.on()];
      w.reply(w.last(), 200, batch({state: 'wait', n: 1, room: 19, marks: [row('k1')], due: 1300, now: 1001})); await flush(); await flush();
      r.push(w.win.wdMark.on()); return r;
    """)
    assert got == [["undo"], False, True]


def test_put_and_pick_more_keeps_picking():
    got = _mate(r"""
      var w = await mate({}); w.on(); w.click(); await flush(); await flush(); await flush(); w.memo('하나');
      var ta = w.box().querySelector('.markmemo');
      ta.listeners.keydown.forEach(function(f){ f({key: 'Enter', ctrlKey: true, shiftKey: true, preventDefault: function(){}}); });
      var how = w.win.wdMarkStore.get().how;
      w.reply(w.adds()[0], 200, batch({state: 'wait', n: 1, room: 19, marks: [row('k1')], due: 1300, due_text: '17:01', now: 1001})); await flush(); await flush();
      var r = [how, w.win.wdMark.on(), w.ops().indexOf('send'), w.box(), w.bars()];
      w.click(); r.push(w.words()); return r;
    """)
    assert got == ["more", True, -1, None, ["화면 전체 고르기", "1개 보내고 끄기"], ["담당자에게 2개 보내기", "담고 더 찍기", "버리기"]]


def test_next_document_finishes_a_send_the_last_one_never_heard():
    """「담당자에게 보내기」를 누르고 떠난 문서 — 다음 문서가 받은 것을 확인하면 담긴 채 두지 않고 이어서 보낸다."""
    got = _mate(r"""
      var o = world(), tab = {}, w = await mate({world: o, tab: tab}); w.on(); w.click(); w.memo('떠난다'); await settle(); w.save(); await settle();
      var pl = w.body1(w.adds()[0]).payload; o.leave(w);
      var v = await mate({world: o, tab: tab, path: '/merge'}); await settle();
      var q = v.calls.filter(function(c){ return /inbox\/mark\?id=/.test(c.url); })[0];
      v.reply(q, 200, {sent: {state: 'done', answer: batch({state: 'wait', n: 1}), payload: JSON.stringify(pl), up: 99}}); await flush(); await flush();
      return [/at=%2Fmark%2Fadd/.test(q.url), v.ops(), o.mark()];
    """)
    assert got == [True, ["send"], None]


def test_place_picked_before_the_reply_is_made_safe():
    """설정 응답이 오기 전에 찍은 자리와 인박스 갈래에서 찍어 둔 자리는 입력칸의 값이나 오린 그림을 들고 있을 수 있다 — 글을 다시 짓고 새로 찍는다."""
    got = _mate(r"""
      var o = world(), w = boot2({world: o}); w.doc.createTextNode = function(t){ var e = new El('#text'); e.textContent = t; return e; };
      w.target.tagName = 'INPUT'; w.target.value = '비밀값'; w.target.innerText = ''; w.target.setAttribute('aria-label', '토큰');
      w.on(); w.click(); w.memo('적던 글'); var r = [w.bakes, o.mark().places[0].said];
      w.reply(w.calls[0], 200, {to: 'keeper', group: null, n: 0, shot: 'off', cap: 12, batch: batch()}); await settle(); await settle();
      r.push(w.bakes, o.mark().places[0].said, w.open(), w.box().querySelector('.markmemo').value, w.box().querySelector('.btns').children[0].textContent);
      // 인박스 갈래의 문서가 남긴 자리
      var o2 = world(), a = boot2({world: o2, tab: {}}); a.target.value = '비밀값'; a.target.innerText = ''; await a.cfg('crop'); a.on(); a.click(); await settle(); await settle();
      r.push([o2.mark().places[0].said, o2.mark().places[0].pic]); o2.leave(a);
      var b = await mate({world: o2, tab: {}, path: '/merge'}); await settle();
      r.push([o2.mark().places[0].said, o2.mark().places[0].pic, b.bakes]); return r;
    """)
    assert got == [0, "비밀값", 1, "토큰", True, "적던 글", "담당자에게 보내기", ["비밀값", "ok"], ["", "bad", 0]]


def test_open_box_holds_the_batch():
    """메모 칸이 열린 동안 20초마다 붙들고 접으면 놓는다 — 가려진 탭의 칸은 붙들지 않는다(잊은 칸이 담은 것을 영영 막지 않게)."""
    got = _mate(r"""
      var w = await mate({}); w.on(); w.click(); var r = [w.ops()];
      var t = w.timers.filter(function(x){ return x.ms === 20000; }); t[t.length - 1].f(); r.push(w.ops());
      w.box().querySelector('.mkfold').click(); r.push(w.ops());
      w.go(); w.doc.visibilityState = 'hidden'; w.fire('visibilitychange', {}); t = w.timers.filter(function(x){ return x.ms === 20000; }); t[t.length - 1].f();
      r.push(w.ops().slice(3)); return r;
    """)
    assert got == [["hold"], ["hold", "hold"], ["hold", "hold", "release"], ["hold"]]


def test_author_console_never_writes_the_teammate_fields():
    got = _run(r"""
      var o = world(), w = boot2({world: o}); await w.cfg('crop'); w.on(); w.click(); w.memo('지금 갈래'); await settle(); await settle();
      var p = o.mark().places[0]; w.save();
      return [['safe', 'masked', 'hide'].filter(function(k){ return k in p; }), 'masked' in w.sent().payload.places[0], w.box().querySelector('.mkhide'), w.last().url, 'how' in o.mark()];
    """, src=MARK_SRC + "\n;\n" + ui.MARK_KEEPER_JS)
    assert got == [[], False, None, "/inbox/mark", False]
