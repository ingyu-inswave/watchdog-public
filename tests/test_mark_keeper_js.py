"""web/mark_keeper.js — 팀원의 화면 마킹이 담당자에게 간다(이슈 #20442 작업 5).

DOM 없는 조각(`wdMarkKeeperPure`)은 node 로 잰다: 알림 고르기, 띠의 줄 글, 누른 곳의 글, 테두리 좌표, 열쇠.
띠·상자·알림이 실제로 서는 것은 사본 콘솔에서 눈으로 본다(작업 7 의 라이브 하네스)."""
import json
import re
import shutil
import subprocess

import pytest

import ui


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
    assert (t["head"], t["sub"], t["who"]) == ("고칠 자리를 누르세요", "그림은 팀원 모두가 본다", True)
    assert [a[:2] for a in t["acts"]] == [["whole", "화면 전체"], ["tosend", "화면 보내기"], ["off", "끄기"]]
    # 화면 보내기 창이 없는 문서(별도 창·패널)에는 그 단추가 없다
    assert [a[0] for a in _band(_b(), marking=True)["acts"]] == ["whole", "off"]


def test_band_text_two_marks():
    b = _b(state="wait", n=2, marks=_marks(3, gone=1), due=1300, due_text="17:01")
    t = _band(b, marking=True, send=True)
    assert (t["head"], t["sub"], t.get("who")) == ("보낼 마크 2", "17:01 에 저절로 간다", None)
    assert [a[:3] for a in t["acts"]] == [["whole", "화면 전체", ""], ["off", "2개 보내고 끄기", "pri"]]
    assert [a[:2] for a in t["foot"]] == [["dropall", "모두 빼기"], ["tosend", "화면 보내기"], ["away", "다른 화면에서 더 찍기"]]
    off = _band(b)
    assert [a[:3] for a in off["acts"]] == [["on", "이어 찍기", ""], ["off", "2개 보내기", "pri"]]
    assert [a[0] for a in off["foot"]] == ["dropall"]
    # 모두 뺐으면 되돌릴 시간만 말하고, 보내기 대신 닫기다
    gone = _b(state="idle", n=0, marks=_marks(2, gone=2))
    g = _band(gone)
    assert g["sub"] == "10초 안에 되돌릴 수 있다" and [a[:2] for a in g["acts"]] == [["on", "이어 찍기"], ["shut", "닫기"]]
    assert all(a[3] for a in _band(gone, marking=True)["foot"] if a[0] in ("dropall", "away"))


def test_band_text_twenty_marks_locks_marking():
    b = _b(state="wait", n=20, full=True, marks=_marks(20), due=1300, due_text="17:01")
    t = _band(b, marking=True)
    assert t["head"] == "보낼 마크 20" and t["sub"] == "한 번에 20곳까지다 · 17:01 에 저절로 간다"
    assert t["acts"][0][:4] == ["whole", "화면 전체", "", True] and t["acts"][1][:3] == ["off", "20개 보내고 끄기", "pri"]
    assert _band(b)["acts"][0][:4] == ["on", "이어 찍기", "", True]


def test_box_text_counts_what_goes():
    assert _pure("P.boxText(0)") == {"more": "담고 더 찍기", "done": "담당자에게 보내기", "full": False}
    assert _pure("P.boxText(2)") == {"more": "담고 더 찍기", "done": "담당자에게 3개 보내기", "full": False}
    assert _pure("P.boxText(19)")["full"] is True        # 스무 번째를 담으면 더 찍는 단추가 잠긴다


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


# ── 테두리 좌표 ──────────────────────────────────────────────────────────────

def test_ring_scales_by_image_over_window():
    """그림은 기기 배율만큼 크다 — 누른 순간의 창 좌표를 그림/창 비로 옮긴다. 테두리는 자리에서 4px 밖이다."""
    assert _pure("P.ring({x: 100, y: 50, w: 200, h: 40}, 1280, 900, 1280, 900)") == \
        {"x": 96, "y": 46, "w": 208, "h": 48, "outer": 6, "inner": 3}
    assert _pure("P.ring({x: 100, y: 50, w: 200, h: 40}, 780, 1688, 390, 844)") == \
        {"x": 192, "y": 92, "w": 416, "h": 96, "outer": 12, "inner": 6}


def test_key_is_what_the_server_takes():
    keys = _pure("[P.key(1765800000000, 0.123456789), P.key(0, 0), P.key(1765800000000, 0.999999999999)]")
    assert all(re.fullmatch(r"[a-z0-9]{8,40}", k) for k in keys), keys
    assert len(set(keys)) == 3


# ── 잇기 ─────────────────────────────────────────────────────────────────────

def test_mark_js_hands_over_only_when_to_is_keeper():
    src = ui.MARK_JS
    assert "j.to==='keeper'" in src and "wdMarkKeeper.start(" in src
    # 지금 갈래의 담기·알약·팀원 안내 글은 그대로 남는다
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


def test_press_guard_is_per_box():
    """둘째 누름 막기(600ms)는 같은 상자의 둘째 누름만 막는다 — 앞 상자를 담은 직후 새 상자에서 바로 누른 첫 누름은 받는다(작업 7 라이브에서
    Ctrl+Shift+Enter 가 말없이 사라지던 자리)."""
    r = _pure("[P.pressOk({}, 1000, 600), P.pressOk({go: 900}, 1000, 600), P.pressOk({go: 300}, 1000, 600),"
              " P.pressOk({busy: true}, 1000, 600), P.pressOk(null, 1000, 600)]")
    assert r == [True, False, True, False, False]


def test_take_has_no_cross_box_guard():
    """담기는 전역 마지막 누름 시각을 보지 않는다 — 막기는 상자에 붙는다."""
    js = ui.MARK_KEEPER_JS
    assert "lastGo" not in js
    assert "if (!pressOk(box, Date.now(), againMs())) return;" in js


def test_note_link_gets_console_base_exactly_once():
    """이슈 #20442 — 알림의 href 는 접두 없는 콘솔 안 길이고, 접두는 그리는 자리(noteHref)에서 한 번만 붙는다."""
    b = _b(note=_note("sent"))
    got = _pure("P.noteFor(%s,{now:1000})" % json.dumps(b), base="WD_BASE:'/wd'")
    assert got["href"] == "/issues/2511"
    assert _pure("P.noteHref(%s)" % json.dumps(got), base="WD_BASE:'/wd'") == "/wd/issues/2511"
    assert _pure("P.noteHref({href:'/inbox'})") == "/inbox"
