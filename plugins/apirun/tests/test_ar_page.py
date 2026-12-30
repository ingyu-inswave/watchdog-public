"""API 모델 카드와 자세히 화면(`ar_page`, 이슈 #20686) — 금액 글, 서버의 상태, 비밀이 안 새는지, 등록."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _WD)                 # 핵심

import ar_ledger  # noqa: E402
import ar_limit  # noqa: E402
import ar_page  # noqa: E402
import cache  # noqa: E402
import defaults  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402

KEY = "sk-or-v1-SECRET-0123456789"
LABEL = "sk-or-v1-abc...xyz"
SITE = """[plugins.apirun.places.openrouter]
base_url = "https://openrouter.ai/api/v1"
models = ["flash", "pro", "mini"]
key_file = "{d}/key-or"
[plugins.apirun.places.lab]
base_url = "http://127.0.0.1:9/v1"
models = ["qwen"]
[plugins.apirun.places.spare]
base_url = "https://openrouter.ai/api/v1"
models = ["flash"]
key_file = "{d}/key-spare"
[plugins.apirun.places.broken]
base_url = "https://example.com/v1"
models = []
"""
NOW = datetime(2026, 12, 24, 10, 0)


@pytest.fixture(autouse=True)
def seoul():
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TZ", "Asia/Seoul")
        time.tzset()
        yield
    time.tzset()


@pytest.fixture
def net(monkeypatch):
    """`GET /key` 의 대역. `net["reply"]` 를 갈거나 예외를 넣는다."""
    box = {"reply": {"limit": 800, "limit_remaining": 65.52, "limit_reset": None}, "calls": 0}

    def get(_place):
        box["calls"] += 1
        if isinstance(box["reply"], BaseException):
            raise box["reply"]
        return {"data": {"label": LABEL, "usage": 734.48, **box["reply"]}}
    monkeypatch.setattr(ar_limit, "_get", get)
    return box


@pytest.fixture
def conn(tmp_path, monkeypatch, net):
    """서버 넷이 적힌 관제소. 구동기는 둘 다 켰고 지금은 2026-12-24 10:00 이다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))       # 세션 파일을 진짜 상태 자리에서 읽거나 거기 쓰지 않는다
    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(ar_page, "_now", lambda: NOW)
    key = tmp_path / "key-or"
    key.write_text(KEY)
    key.chmod(0o600)
    site(tmp_path, monkeypatch, SITE.format(d=tmp_path))
    c = tracker.connect()
    c.executescript(ar_ledger.SQL)
    defaults.put(c, "driver.on", "both")
    c.commit()
    yield c
    c.close()


def site(tmp_path, monkeypatch, text):
    f = tmp_path / "site.toml"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(f))


def call(conn, n=1, **over):
    row = {"at": "2026-12-10T00:00:00Z", "sid": "aaaaaaaa-0000", "place": "openrouter", "model": "flash", "sec": 1.0, "code": 200,
           "tok_in": 20000, "tok_cached": 4, "tok_out": 3, "usd": 1.0, "src": "bill", "why": "", "gen": "", **over}
    if row["usd"] is None:
        row["src"] = ""
    with conn:
        conn.executemany(ar_ledger._INSERT, [row] * n)


def bucket(known=0, usd=None, **over):
    base = dict.fromkeys(ar_ledger.Bucket._fields, 0) | {"place": "p", "model": "m", "sid": "s", "known": known, "usd": usd}
    base |= over
    base["calls"] = known + sum(base[k] for k in ("cut", "fail", "nousage", "norate"))
    return ar_ledger.Bucket(**base)


def text(html):
    html = re.sub(r"<(style|script)\b.*?</\1>", "", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def row(html, name):
    """서버 한 행의 글."""
    return text(re.search(rf'<div class="am-row[^>]*data-place="{name}".*?(?=<div class="am-row|<div class="am-ft)', html, re.S).group(0))


def card():
    return ar_page.accounts_section("")["html"]


def frag(**q):
    code, body, ctype = ar_page.fragment("/fragment/api-models", {k: [v] for k, v in q.items()})
    assert (code, ctype) == (200, None)
    return body


def detail(**q):
    code, body, ctype = ar_page.page("/infra/api", {k: [v] for k, v in q.items()})
    assert (code, ctype) == (200, None)
    return body[body.index('<div class="am"'):]


# ── 글 ──────────────────────────────────────────────────

@pytest.mark.parametrize("b, want", [
    (bucket(norate=3), "모름"),
    (bucket(5, 12.47, norate=321), "$12.47 이상"),
    (bucket(1, 0.003), "1센트 밑"),
    (bucket(1, 0.0), "$0.00"),
    (bucket(1, 1234.5), "$1,234.50"),
    (bucket(1, 0.007, cut=1), "$0.00 이상"),        # 모자란 셈을 올려 적지 않는다
    (bucket(2, 12.476, cut=1), "$12.47 이상"),
    (bucket(2, 11.10, cut=1), "$11.10 이상"),
    (bucket(111, sum([0.1] * 111), cut=1), "$11.10 이상"),      # 이진 소수의 11.09999…
    (bucket(2, 1.15, cut=1), "$1.15 이상"),
    (bucket(2, 12.476), "$12.48"),
])
def test_money(b, want):
    assert ar_page.money(b) == want


@pytest.mark.parametrize("b, want", [
    (bucket(2, 1.0, bill=2), "실제 청구액"),
    (bucket(2, 1.0, rate=2), "단가로 계산한 값"),
    (bucket(2, 1.0, bill=1, rate=1), "실제 청구액과 단가로 계산한 값"),
    (bucket(2, 1.0, bill=2, cut=3), "실제 청구액 · 3번은 모름"),
    (bucket(norate=318), "318번 · 단가를 안 적었다"),
    (bucket(norate=2, cut=1), "2번은 단가를 안 적었다 · 1번은 중간에 끊겼다"),
])
def test_source(b, want):
    assert ar_page.source(b) == want


def test_month_edges_are_local_midnight():
    now = datetime(2027, 1, 1, 0, 30)
    since, until = ar_page.month(now)
    assert (since, until) == ("2026-12-31T15:00:00Z", "2027-01-31T15:00:00Z")
    assert ar_page.month(now, back=1) == ("2026-11-30T15:00:00Z", since)


# ── 서버의 상태 ─────────────────────────────────────────

def test_states(conn):
    html = card()
    assert "쓸 수 있음" in row(html, "openrouter") and "키 있음 · flash, pro 외 1개" in row(html, "openrouter")
    assert "쓸 수 있음" in row(html, "lab") and "키 필요 없음 · qwen" in row(html, "lab") and "키를 안 쓴다" in row(html, "lab")
    spare = row(html, "spare")
    assert "키 없음" in spare and "key-spare에 키를 넣고 권한을 600으로 둔다" in spare and "키를 넣으면 보인다" in spare
    assert "설정 고칠 것" in row(html, "broken") and "models 가 비었다" in row(html, "broken")
    assert "API 모델이 꺼져 있다" not in html


def test_key_and_config_come_before_paused_and_paused_before_spent(conn, net):
    net["reply"] = {"limit": 800, "limit_remaining": 0, "limit_reset": None}
    html = frag(view="card")
    assert "한도 다 씀" in row(html, "openrouter") and "모두 합쳐 $800을 다 썼다 · 다시 안 찬다" in row(html, "openrouter")
    defaults.put(conn, "driver.on", "claude")
    conn.commit()
    html = card()
    assert "꺼 둠" in row(html, "openrouter") and "한도 다 씀" not in row(html, "openrouter")
    assert "키 없음" in row(html, "spare") and "설정 고칠 것" in row(html, "broken")
    assert "API 모델이 꺼져 있다." in html and f'href="{ui.addr("/settings?at=driver.on")}"' in html
    assert text(html).index("API 모델이 꺼져 있다.") < text(html).index("openrouter")


@pytest.mark.parametrize("reply, want", [
    ({"limit": 800, "limit_remaining": 65.52, "limit_reset": None}, "$65.52 warning 모두 합쳐 $800의 91%를 썼다 · 다시 안 찬다"),
    ({"limit": 800, "limit_remaining": 400, "limit_reset": "monthly"}, "$400.00 모두 합쳐 $800의 50%를 썼다 · 1월 1일 09:00에 다시 찬다"),
    ({"limit": 800, "limit_remaining": 400, "limit_reset": "yearly"}, "$400.00 모두 합쳐 $800의 50%를 썼다"),
    ({"limit": None, "limit_remaining": None, "limit_reset": None}, "한도가 없다"),
    ({"limit": 12.5, "limit_remaining": -1, "limit_reset": None}, "$0 모두 합쳐 $12.50을 다 썼다 · 다시 안 찬다"),
])
def test_limit_words(conn, net, reply, want):
    net["reply"] = reply
    assert row(frag(view="card"), "openrouter").endswith("키에 남은 한도 " + want)


def test_failed_limit_keeps_the_last_value(conn, net, monkeypatch):
    frag(view="card")
    net["reply"] = TimeoutError("x")
    monkeypatch.setattr(ar_page, "_now", lambda: datetime.fromtimestamp(time.time() + 3 * 3600 + 60))
    html = frag(view="card", fresh="1")
    got = row(html, "openrouter")
    assert "$65.52" in got and "3시간 전 값 · 새로 못 읽었다" in got and "쓸 수 있음" in got
    assert "시한 초과" in html and "한도 3시간 전" in text(html)


def test_never_read_limit_says_why(conn, net):
    net["reply"] = ar_limit._Status("HTTP 401")
    got = row(frag(view="card"), "openrouter")
    assert "한도를 못 읽었다" in got and "HTTP 401" in got and "$" not in got


def test_skeleton_asks_nothing_and_fragment_asks_once(conn, net):
    html = card()
    assert net["calls"] == 0 and "읽는 중…" in row(html, "openrouter")
    assert re.search(r'<section[^>]* data-am-first="[^"]*/fragment/api-models\?view=card"', html)
    assert "data-frag" not in html                            # 못 받으면 그린 금액까지 지우는 길이다(web/frag.js)
    got = frag(view="card")
    assert net["calls"] == 1 and "data-am-first" not in got and got.startswith("<section") and got.endswith("</section>")
    frag(view="card")
    assert net["calls"] == 1                                  # 3분 안
    frag(view="card", fresh="1")
    assert net["calls"] == 2


def test_refresh_button_keeps_its_focus_key(conn):
    for html in (card(), frag(view="card"), detail(), frag(view="detail")):
        assert len(re.findall(r'<button[^>]*data-nav-item data-key="am-refresh"', html)) == 1


# ── 금액 ────────────────────────────────────────────────

def test_amounts(conn):
    call(conn, 2, usd=5.0)
    call(conn, 3, usd=None, why="cut")
    call(conn, usd=0.84, at="2026-12-23T15:00:00Z")           # 오늘 0시 KST
    call(conn, 4, place="lab", model="qwen", usd=None, why="norate", tok_cached=None)
    call(conn, 1, usd=99.0, at="2026-11-30T14:59:59Z")        # 지난달
    got = ar_page.accounts_section("")
    html = got["html"]
    assert "이번 달 내가 쓴 돈 $10.84 이상 7번은 금액 모름" in text(html)
    r = row(html, "openrouter")
    assert "$10.84 이상 실제 청구액 · 3번은 모름" in r and "오늘 $0.84" in r
    assert "모름 4번 · 단가를 안 적었다" in row(html, "lab") and "오늘 안 불렀다" in row(html, "lab")
    assert row(html, "spare").count("안 불렀다") == 2
    assert text(got["sub"]) == "· 아래 API 모델은 이번 달 $10.84 이상"
    assert "모델과 이슈마다 보기" in html and f'href="{ui.addr("/infra/api")}"' in html
    assert "이 관제소를 거친 호출만 센 내 몫" in html


def test_nothing_called(conn):
    got = ar_page.accounts_section("")
    assert got["sub"] == "" and "모델과 이슈마다 보기" not in got["html"] and "이 관제소를 거친 호출만 센 내 몫" in got["html"]
    assert "이번 달에는 API 모델을 부르지 않았다." in detail()
    assert [a[1:] for a in got["acts"]] == [("API 모델", "memory", "api-models")]
    assert got["html"].count('data-pact="api-models"') == 1


def test_link_stays_when_only_last_month_was_called(conn):
    call(conn, at="2026-11-10T00:00:00Z")
    assert "모델과 이슈마다 보기" in card()


def test_no_dash_in_any_cell(conn):
    call(conn, usd=None, why="fail", tok_in=None, tok_cached=None, tok_out=None)
    for html in (card(), detail()):
        assert not re.search(r">\s*[—–-]\s*<", html)


def test_server_gone_from_config_stays_in_the_total(conn):
    call(conn, usd=2.0)
    call(conn, usd=3.0, place="oldie", model="m1", src="rate")
    html = card()
    assert "이번 달 내가 쓴 돈 $5.00" in text(html)
    got = row(html, "oldie")
    assert "설정에 없음" in got and "$3.00 단가로 계산한 값" in got
    assert re.findall(r'data-place="([^"]+)"', html)[-1] == "oldie"


def test_broken_ledger_keeps_servers_and_limits(conn, monkeypatch):
    frag(view="card")
    monkeypatch.setattr(ar_ledger, "read", lambda *a, **k: (_ for _ in ()).throw(sqlite3.DatabaseError("malformed")))
    got = ar_page.accounts_section("")
    for html in (got["html"], detail()):
        assert "쓴 돈의 기록을 못 열어 금액을 모른다" in html and 'data-keep-label="next"' in html
        assert "$65.52" in row(html, "openrouter") and "모름" in row(html, "openrouter") and "안 불렀다" not in html
    assert got["sub"] == ""


def test_no_server_offers_an_example(conn, tmp_path, monkeypatch):
    site(tmp_path, monkeypatch, "")
    html = card()
    assert "적어 둔 API 서버가 없다" in html and "설정 예시 복사" in html and "plugins.apirun.places." in html
    call(conn, usd=3.0, place="oldie")
    html = card()
    assert "적어 둔 API 서버가 없다" in html and "$3.00" in row(html, "oldie")


# ── 자세히 ──────────────────────────────────────────────

def _issue(conn, title, sid, usd, n=1, **over):
    iid = tracker.create(conn, title, size="S")
    tracker.add_session(conn, iid, "", bg_id=sid[:8])
    conn.commit()
    call(conn, n, sid=sid, usd=usd, **over)
    return iid


def test_detail_models_and_issues(conn):
    ids = [_issue(conn, f"일 <b>{i}</b>", f"bbbbbb{i:02d}-1", float(10 - i)) for i in range(7)]
    call(conn, 2, sid="cccccccc-1", usd=None, why="norate", place="lab", model="qwen", tok_cached=None)
    html = detail()
    assert "이번 달 내가 쓴 돈 $49.00 이상 오늘은 안 불렀다." in text(html)
    assert "금액을 모르는 호출 2번은 빼고 셌다. 2번은 lab에 단가를 안 적어서다. 돈이 안 드는 서버는 단가를 0으로 적으면 $0으로 센다." in text(html)
    links = re.findall(r'href="[^"]*/issues/(\d+)"', html)
    assert links == [str(i) for i in ids[:5]]
    assert "그 밖 이슈 2건" in html and "$9.00" in text(html[html.index("그 밖 이슈"):]) and "이슈 없이 부른 것" in html
    assert "일 &lt;b&gt;0&lt;/b&gt;" in html and "<b>0</b>" not in html
    models = html[html.index("모델마다"):html.index("이슈마다")]
    assert "14만" in models and models.index("flash") < models.index("qwen")
    lab = text(models[models.index("qwen"):])
    assert "2번 · 입력 4만 · 캐시 모름 · 출력 6" in lab        # 안 준 토큰은 0 이 아니다


def test_a_workers_money_goes_to_the_callers_issue(conn):
    import ar_state
    iid = _issue(conn, "부른 일", "dddddddd-1", 1.0)
    assert ar_state.folder().startswith(os.environ["WATCHDOG_HOME"])
    for sid, caller in (("11111111-1111-4111-8111-111111111111", "dddddddd-1"), ("22222222-2222-4222-8222-222222222222", "")):
        ar_state.create({"sid": sid, "phase": "up", "pid": 0, "work": {"role": "impl", "caller": caller}})
        call(conn, sid=sid, usd=2.0)
    assert "$3.00" in text(ar_page.usage_real("2000-01-01T00", "2026-12-24T11", iid, ""))
    html = detail()
    mine, loose = html[html.index("이슈마다"):].split("이슈 없이 부른 것")
    assert "부른 일" in mine and "$3.00" in text(mine) and "$2.00" in text(loose)


def test_money_of_a_draft_goes_to_its_request(conn):
    """세션 없이 관제소가 이슈의 일로 부른 일꾼(답 초안). 이슈를 지우면 지운 이슈의 몫이다."""
    import ar_state
    import driver
    iid, gone = (tracker.create(conn, t, size="S") for t in ("온 요청", "지울 요청"))
    for n, i in enumerate((iid, gone), 1):
        sid = f"{n}" * 8 + "-1111-4111-8111-111111111111"
        ar_state.create({"sid": sid, "phase": "up", "pid": 0, "work": {"role": "review", "caller": driver.for_issue(i)}})
        call(conn, sid=sid, usd=float(n))
    assert "$1.00" in text(ar_page.usage_real("2000-01-01T00", "2026-12-24T11", iid, ""))
    assert tracker.delete(conn, gone)
    said = text(detail())
    assert "온 요청" in said and "$1.00" in said and "지운 이슈에서 부른 것 이슈 1건 · 1번 1 $2.00" in said
    assert "이슈 없이" not in said


def test_deleted_issues_have_their_own_line(conn):
    """이슈를 지워도 나간 돈은 남는다. 분류 같은 짧은 일의 돈으로 읽히면 안 된다."""
    _issue(conn, "산 이슈", "aaaaaa01-1", 1.0)
    gone = [_issue(conn, f"지울 {i}", f"bbbbbb0{i}-1", 2.0) for i in range(2)]
    tracker.add_session(conn, gone[0], "", bg_id="bbbbbb09")      # 이슈 하나에 세션 둘
    call(conn, sid="bbbbbb09-1", usd=0.5)
    call(conn, 2, sid="cccccccc-1", usd=0.25)
    for iid in gone:
        assert tracker.delete(conn, iid)
    html = detail()
    issues = text(html[html.index("<h2>이슈마다"):].partition("</section>")[0])
    assert "지운 이슈에서 부른 것 이슈 2건 · 3번 3 $4.50" in issues
    assert "이슈 없이 부른 것 이슈에 안 붙은 세션 · 2번 2 $0.50" in issues
    assert issues.index("산 이슈") < issues.index("지운 이슈에서") < issues.index("이슈 없이")
    assert issues.count("지운 이슈") == 1 and len(re.findall(r'href="[^"]*/issues/', html)) == 1
    assert "내가 쓴 돈 $6.00" in text(html)                    # 1.00 + 4.50 + 0.50


def test_short_calls_are_their_own_line(conn):
    """세션이 아니므로 「이슈에 안 붙은 세션」이 아니고 이슈 링크도 없다. 합계에는 한 번 든다(이슈 #20643)."""
    call(conn, sid="cccccccc-1", usd=1.0)
    call(conn, 3, sid="short:triage", usd=0.25)
    call(conn, 2, sid="short:summary", usd=0.5)
    call(conn, sid="short:<i>x</i>", usd=None, why="fail")
    html = detail()
    issues = html[html.index("<h2>이슈마다"):].partition("</section>")[0]
    assert "짧은 호출 이슈 요약 2번 $1.00 · 이슈 분류 3번 $0.75 · &lt;i&gt;x&lt;/i&gt; 1번 모름 · 모두 6번 6 $1.75 이상" in text(issues)
    assert "이슈 없이 부른 것 이슈에 안 붙은 세션 · 1번 1 $1.00" in text(issues) and "/issues/" not in issues
    assert "내가 쓴 돈 $2.75 이상" in text(html)
    with conn:
        conn.execute("DELETE FROM llm_call WHERE sid NOT LIKE 'short:%'")
    assert "이슈 없이" not in detail() and "짧은 호출" in detail()


def test_detail_last_month(conn):
    call(conn, usd=2.0)
    assert "지난달에는 API 모델을 부르지 않았다." in detail(m="prev")
    call(conn, usd=7.0, at="2026-11-10T00:00:00Z")
    html = detail(m="prev")
    assert "지난달 내가 쓴 돈 $7.00" in text(html) and "11-01(일)부터 11-30(월)까지" in html and "오늘" not in text(html)
    assert re.search(r'data-am-first="[^"]*view=detail&amp;m=prev"', html)
    assert "오늘" not in text(frag(view="detail", m="prev"))


def test_why_sentence_joins_reasons(conn):
    call(conn, usd=None, why="cut")
    call(conn, usd=None, why="nousage")
    call(conn, usd=None, why="fail", place="lab")
    assert "3번은 끊기거나 실패하거나 사용량을 안 줘서다." in text(detail())
    assert "돈이 안 드는 서버는" not in detail()


@pytest.mark.parametrize("stands, first, back", [({}, "API 서버 4개", False), ({"/infra/api": "/infra/claude"}, "모델마다", True)])
def test_server_seat_follows_the_menu(conn, monkeypatch, stands, first, back):
    monkeypatch.setattr(ui, "STANDS", stands)
    call(conn)
    html = detail()
    order = sorted(("API 서버 4개", "모델마다", "이슈마다"), key=html.index)
    assert order[0] == first and ('class="am-back"' in html) == back


# ── 비밀 ────────────────────────────────────────────────

def test_no_secret_reaches_the_screen(conn, net):
    call(conn, usd=1.0, place="<b>x</b>", model="<b>y</b>")
    shots = [frag(view="card"), frag(view="detail"), card(), ar_page.accounts_section("")["sub"], detail()]
    net["reply"] = RuntimeError(f"{KEY} {LABEL}")
    shots += [frag(view="card", fresh="1"), frag(view="detail", fresh="1"), detail()]
    for html in shots:
        for bad in (KEY, "SECRET", LABEL, "734.48", "<b>x</b>", "<b>y</b>"):
            assert bad not in html
    assert "&lt;b&gt;x&lt;/b&gt;" in shots[0]


# ── `/usage` 의 한 줄 ───────────────────────────────────

def test_usage_real(conn):
    real = lambda iid=None, since="2026-12-15T09", until="2026-12-24T11", label="최근 <7일": text(ar_page.usage_real(since, until, iid, label))
    assert real() == ""
    one = _issue(conn, "하나", "dddddddd-1", 1.74, at="2026-12-15T00:00:00Z")      # 그 시간 칸의 첫 초(KST 09시)
    two = _issue(conn, "둘", "eeeeeeee-1", None, why="norate", n=3)
    _issue(conn, "셋", "ffffffff-1", 9.0, at="2026-12-14T23:59:59Z")
    assert real() == "최근 &lt;7일에 API 모델로는 실제로 $1.74를 냈다. 환산 금액에는 넣지 않았다. API 모델 보기"
    assert real(one) == "API 모델로 실제로 낸 돈은 $1.74 다(1번). 환산 금액에는 넣지 않았다."
    assert real(two) == "" and real(two, since="2000-01-01T00") == "API 모델을 3번 불렀는데 실제로 낸 돈은 모른다. 환산 금액에는 넣지 않았다."
    assert real(999999) == ""


def test_usage_real_names_the_short_calls(conn):
    real = lambda iid=None: text(ar_page.usage_real("2026-12-15T09", "2026-12-24T11", iid, "최근 7일"))
    at = "2026-12-20T00:00:00Z"
    one = _issue(conn, "하나", "dddddddd-1", 1.0, at=at)
    call(conn, 2, sid="short:triage", usd=0.25, at=at)
    call(conn, sid="short:summary", usd=0.002, at=at)
    assert "실제로 $1.50을 냈다. 그 가운데 짧은 호출(이슈 분류, 이슈 요약)이 3번, $0.50이다." in real()
    assert "$1.00 이다(1번)" in real(one) and "짧은" not in real(one)
    with conn:
        conn.execute("DELETE FROM llm_call WHERE sid <> 'short:summary'")
    assert "짧은 호출(이슈 요약)이 1번, 1센트 밑이다." in real()
    with conn:
        conn.execute("UPDATE llm_call SET usd=NULL, src='', why='fail'")
    assert "짧은 호출(이슈 요약)이 1번, 금액은 모른다." in real()
    assert ar_page.usage_told(conn, ["dddddddd"]) == set()


def test_usage_real_says_when_the_ledger_is_broken(conn, monkeypatch):
    monkeypatch.setattr(ar_ledger, "read", lambda *a, **k: (_ for _ in ()).throw(sqlite3.DatabaseError("malformed")))
    assert "기록을 못 열었다" in ar_page.usage_real("2026-12-15T09", "2026-12-24T11", None, "최근 7일")


def test_usage_told(conn):
    call(conn, sid="aaaaaaaa-1111-2222", at="2001-01-01T00:00:00Z")
    call(conn, sid="bbbbbbbb-1", usd=None, why="fail")
    call(conn, sid="cccccccc-1")
    assert ar_page.usage_told(conn, ["aaaaaaaa", "bbbbbbbb", "dddddddd"]) == {"aaaaaaaa", "bbbbbbbb"}
    conn.execute("DROP TABLE llm_call")
    assert ar_page.usage_told(conn, ["aaaaaaaa"]) == set()


# ── 브라우저 ────────────────────────────────────────────

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
_LIVE = r"""
const { chromium } = require(process.argv[1]);
const P = JSON.parse(require('fs').readFileSync(0, 'utf8')), out = {};
(async () => {
  const b = await chromium.launch(), page = await b.newPage();
  let mode = 'cut', asked = [];
  await page.route('**/*', (r) => { const u = new URL(r.request().url());
    if (u.pathname === '/') return r.fulfill({ contentType: 'text/html; charset=utf-8', body: P.page });
    if (!u.pathname.endsWith('/fragment/api-models')) return r.fulfill({ status: 404, body: '' });
    asked.push(u.search);
    return mode === 'cut' ? r.abort() : mode === 'down' ? r.fulfill({ status: 503, body: 'x' }) : r.fulfill({ contentType: 'text/html; charset=utf-8', body: P.frag }); });
  const said = (t) => page.waitForFunction((t) => document.querySelector('[data-am-when]').textContent.includes(t), t, { timeout: 5000 });
  const look = () => page.evaluate(() => document.querySelector('.am').innerText.replace(/\s+/g, ' '));
  await page.goto('https://wd.test/'); await said('새로 못 읽었다'); out.cut = await look();
  mode = 'down'; await page.reload(); await said('새로 못 읽었다'); out.down = await look();
  mode = 'ok'; await page.click('[data-am-get]'); await page.waitForFunction(() => document.querySelector('.am').innerText.includes('$65.52'), null, { timeout: 5000 });
  out.again = await look();
  asked = []; await page.reload(); await page.waitForFunction(() => document.querySelector('.am').innerText.includes('$65.52'), null, { timeout: 5000 });
  await page.waitForTimeout(200); out.asked = asked;
  await b.close(); console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_a_failed_first_read_keeps_the_card(conn):
    """콘솔이 다시 뜨는 중이거나 폰이 끊겨도 이미 그린 금액은 남는다."""
    call(conn, usd=5.0)
    page = f"<!doctype html><meta charset=utf-8><body>{card()}<script>{ui.FRAG_JS}</script>"
    p = subprocess.run([shutil.which("node"), "-e", _LIVE, PW], input=json.dumps({"page": page, "frag": frag(view="card")}),
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout)
    for shot in (got["cut"], got["down"]):
        assert "$5.00" in shot and "카드를 불러오지 못했다" not in shot and "읽는 중" not in shot and "한도를 못 읽었다" in shot
    assert "$5.00" in got["again"] and "못 읽었다" not in got["again"]
    assert got["asked"] == ["?view=card"]                      # 한 번만 묻는다


# ── 등록 ────────────────────────────────────────────────

def _child(tmp_path, code):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env |= {"HOME": str(tmp_path), "WATCHDOG_HOME": str(tmp_path / "wd"), "WATCHDOG_TRACKER_DB": str(tmp_path / "t.db"),
            "WATCHDOG_PLUGINS": "apirun", "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_SITE": str(tmp_path / "none.toml"), "PYTHONPATH": _WD}
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=_WD, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    return p.stdout.strip().splitlines()[-1]


def test_headless_does_not_load_the_page(tmp_path):
    assert _child(tmp_path, "import sys, plugin_registry as r\n"
                            "got = r.load_headless(('schema',), only={'apirun'})\n"
                            "print(got, 'ar_page' in sys.modules, 'usage_page' in sys.modules)") == "[('apirun', 'schema')] False False"


def test_console_serves_the_page(tmp_path):
    got = _child(tmp_path, "import sys; sys.path.insert(0, 'tests')\n"
                           "import console, mymenu, ui, plugin_registry as r\n"
                           "from helpers import LiveConsole\n"
                           "mymenu.apply_site_hide()\n"
                           "assert 'ar_page' not in sys.modules\n"
                           "with LiveConsole() as c:\n"
                           "    a, b = c.get('/infra/api'), c.get('/fragment/api-models?view=card')\n"
                           "print(a[0], b[0], 'API 모델' in a[1], ui.HOTKEY_DEFAULTS.get('/infra/api'), len(r.FRAGMENTS['accounts.section']),"
                           " len(r.FRAGMENTS['usage.real']), len(r.FRAGMENTS['usage.told']))")
    assert got == "200 200 True q 1 1 1"
