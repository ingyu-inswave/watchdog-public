"""web/mineline.js 앞 절(순수 함수 `window.wdMineLine`)과 서버 정본 `mineline.py` 의 대조(이슈 #20152 판 2).

같은 사례 표(`tests/mineline_cases.py`)를 Python 과 node 가 돌려 결과 dict 전체가 같아야 한다 — 두 벌 풀기가 갈리지 않는다(Review Focus 1).
node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess
from datetime import date

import pytest

import mineline
import ui
from mineline_cases import CASES, NAMES, TODAY

_STUB = """
var noop = function(){};
var document = {addEventListener: noop, querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }};
var W = {addEventListener: noop, document: document};
(new Function('window', 'document', %s))(W, document);
var L = W.wdMineLine;
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — mineline.js 순수 함수 검사를 건너뛴다")
    js = _STUB % json.dumps(ui.MINELINE_JS) + body
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_parse_parity():
    texts = sorted({(t, tuple(lit)) for t, lit, _k, _w in CASES})
    got = _run("var C = %s, N = %s; console.log(JSON.stringify(C.map(function(c){ return L.parse(c[0], N, %s, c[1]); })));"
               % (json.dumps([[t, list(lit)] for t, lit in texts], ensure_ascii=False), json.dumps(NAMES, ensure_ascii=False),
                  json.dumps(TODAY)))
    today = date.fromisoformat(TODAY)
    for (t, lit), js in zip(texts, got):
        assert js == mineline.parse(t, NAMES, today, lit), t


def _days(t):
    return _run("console.log(JSON.stringify(L.days(%s)));" % json.dumps(t))


def test_days():
    d = _days("2026-12-09")
    assert [x["label"] for x in d] == ["오늘", "내일", "12/11(금)", "12/14(월)"]
    assert [x["put"] for x in d] == ["~오늘", "~내일", "~12/11", "~12/14"]
    assert [x["label"] for x in _days("2026-12-11")] == ["오늘", "내일", "12/14(월)", "12/18(금)"]
    assert [x["label"] for x in _days("2026-12-13")][2:] == ["12/18(금)", "12/21(월)"]


def _put(text, btn, lit=()):
    return _run("var N = %s, t = %s, lit = %s, r = L.parse(t, N, %s, lit), b = %s;"
                "if (typeof b.day === 'number') b = L.days(%s)[b.day];"
                "console.log(JSON.stringify(L.put(t, b, r)));"
                % (json.dumps(NAMES, ensure_ascii=False), json.dumps(text, ensure_ascii=False),
                   json.dumps(list(lit), ensure_ascii=False), json.dumps(TODAY), json.dumps(btn, ensure_ascii=False),
                   json.dumps(TODAY)))


def _proj(name):
    return {"k": "proj", "name": name, "put": "#" + mineline.bare(name)}


def test_put():
    assert _put("~금 18:00 전화", {"day": 0}) == "~오늘 18:00 전화 "
    assert _put("~오늘 전화", {"day": 0}) == "전화"
    assert _put("전화", {"day": 1}) == "전화 ~내일 "
    assert _put("#가나 전화", _proj("사내")) == "#사내 전화 "
    assert _put("#사내 전화", _proj("사내")) == "전화"
    assert _put("#사 전화", _proj("사아증권")) == "#사아증권 전화 "
    assert _put("~금 18:00 전화", {"day": 1}, ["~금"]) == "~금 18:00 전화 ~내일 "


def test_proj_buttons():
    names = NAMES[:7] + ["가나 은행 본점"]
    r = _run("var N = %s; console.log(JSON.stringify([L.projButtons(N, true, false), L.projButtons(N, false, false),"
             " L.projButtons(N, false, true)]));" % json.dumps(names, ensure_ascii=False))
    phone, desk, full = r
    assert len(phone["few"]) == 3 and phone["more"] == 8
    assert len(desk["few"]) == 6 and desk["more"] == 8
    assert len(full["few"]) == 8 and full["more"] == 0
    assert full["few"][-1]["put"] == "#가나은행본점"
    assert full["few"][-1]["label"] == "가나 은행 본점"


def _wk(day):
    return {"k": "rec", "day": day}


def test_put_week():
    assert _put("보고", _wk("목")) == "보고 ~매주목 "
    assert _put("~매주목 보고", _wk("월")) == "~매주월목 보고 "
    assert _put("~매주목 보고", _wk("목")) == "보고"
    assert _put("~금 18:00 보고", _wk("목")) == "~매주목 18:00 보고 "
    assert _put("~매주 월,목 18:00 보고", _wk("화")) == "~매주월화목 18:00 보고 "
    # 매주가 걸린 글에 기한 「내일」 단추 — 매주 조각이 그 날짜로 바뀐다
    assert _put("~매주목 보고", {"day": 1}) == "~내일 보고 "


def test_week_buttons():
    r = _run("console.log(JSON.stringify([L.weekButtons(''), L.weekButtons('목토'), L.weekButtons('일')]));")
    plain, sat, sun = r
    assert [b["label"] for b in plain] == ["월", "화", "수", "목", "금"]
    assert not any(b["on"] for b in plain)
    assert all(b["k"] == "rec" and b["day"] == b["label"] for b in plain)
    assert [b["label"] for b in sat][-1] == "토"
    assert [b["day"] for b in sat if b["on"]] == ["목", "토"]
    assert [b["label"] for b in sun] == ["월", "화", "수", "목", "금", "일"]


def test_days_not_pressed_with_rec():
    # 눌림 판정은 `pressed` 하나 — `put` 과 작업 7 의 그리기(paint)가 같이 부른다. 그리기 쪽은 작업 7 이 `test_mineline_js` 장면으로 잰다
    r = _run("var N = %s, t0 = %s, d = L.days(t0)[1], a = L.parse('~매주목 보고', N, t0), b = L.parse('~내일 보고', N, t0);"
             "console.log(JSON.stringify([d.date, a.due, L.pressed(a, d), L.pressed(b, d), L.put('~매주목 보고', d, a),"
             " L.pressed(a, {k: 'rec', day: '목'}), L.pressed(a, {k: 'rec', day: '월'})]));"
             % (json.dumps(NAMES, ensure_ascii=False), json.dumps(TODAY)))
    assert r[0] == r[1] == "2026-12-10"       # 매주 목의 차례가 「내일」 단추 날짜와 같다
    assert r[2] is False and r[3] is True      # 매주가 걸리면 날짜 단추는 눌린 꼴이 아니다
    assert r[4] == "~내일 보고 "               # 눌린 꼴이 아니니 누르면 조각을 빼지 않고 날짜로 바꾼다
    assert r[5] is True and r[6] is False


def test_wk_matches_python_word():
    import mineweek
    days = ["목", "월목", "토일", "목월", ""]
    got = _run("console.log(JSON.stringify(%s.map(L.wk)));" % json.dumps(days, ensure_ascii=False))
    assert got == [mineweek.word(d) for d in days]
    btn = _run("console.log(JSON.stringify(%s.map(function(d){ return L.weekButtons(d).map(function(b){ return b.day; }).join(''); })));"
               % json.dumps(days, ensure_ascii=False))
    assert btn == [mineweek.buttons(d) for d in days]
