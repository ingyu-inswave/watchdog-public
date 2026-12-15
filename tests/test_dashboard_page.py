"""dashboard_page·dash_viz — `/dashboard` 화면(이슈 #2386 판 2 Task 4).

본문은 요청 때마다 다시 센다(tracker.db 읽기 전용) — 이 시험은 conftest 가 돌린 임시 tracker.db 에 스키마만 깔고
`render_body` 를 부른다. 플러그인 조각 자리 `dashboard.section` 은 대역으로 바꿔 낀다.
"""
import os
import re

import pytest

import cache
import config
import dash_collect
import dash_viz
import dashboard_page
import plugin_registry
import tracker
import ui
from helpers import LiveConsole

NOW = "2026-12-05T12:48:00"
SLOT = "dashboard.section"


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    """스키마만 있는 tracker.db · 세션 상태 파일 없음 · 조각 자리 비움."""
    conn = tracker.connect()
    conn.commit()
    conn.close()
    monkeypatch.setattr(config, "AGENTS_STATE_PATH", str(tmp_path / "agents-state.json"))
    monkeypatch.setitem(plugin_registry.FRAGMENTS, SLOT, [])


def _acct_section(now, acct_fresh):
    """계정 절 대역 — 급함 행 하나(살펴볼 것 맨 위에 선다)."""
    row = {"key": "acct-active", "name": "edge03 쓰는 중", "cx": "초기화 12-07(월) 14:00", "value": "7일 93%",
           "usual": "고르게 쓰면 70%", "verdict": "urgent", "tail": "오늘 20시쯤 다 씀", "metric": None, "hero": True,
           "stale": False, "viz": dash_viz.meter(93, 70.3, False),
           "sheet": {"title": "계정 한도", "head": "급함 · 오늘 20시쯤 다 씀", "read": "고르게 쓴 속도보다 빠른가",
                     "act": "덜 찬 계정으로 바꾼다", "src": "계정 화면이 읽은 한도", "go": ("계정 화면 열기", "/infra/claude"),
                     "rule": "", "used": "", "nums": [("쓴 양", "93%")], "extra": [], "list_html": "", "empty": ""}}
    return {"key": "acct", "name": "계정·토큰", "short": "계정", "sub": "한도를 얼마나 빨리 쓰나",
            "viz_head": "한도 막대 · 지난 15일", "rows": [row], "hidden": [], "gaps": [], "err": None, "err_btn": None,
            "empty": None, "note": "한도 막대 — 채운 길이: 쓴 양", "src_time": ("계정 한도", "12:04")}


def _plug(fn):
    plugin_registry.FRAGMENTS[SLOT].append(("acct-test", fn))


def _secs(html):
    return re.findall(r'data-sec="([a-z]+)"', html)


# ── 셸 ──────────────────────────────────────────────────────────────

def test_page_shell_skeleton(monkeypatch):
    seen = {}
    real = ui.page

    def spy(title, body, **kw):
        seen.update(kw, title=title)
        return real(title, body, **kw)

    monkeypatch.setattr(ui, "page", spy)
    html = dashboard_page.render_page()
    assert 'data-frag="/dashboard/body"' in html
    assert "살펴볼 것" in html and "불러오는 중" in html
    assert 'data-fail="대시보드를 그리지 못했다"' in html
    assert seen["active"] == "/dashboard" and seen["title"] == "대시보드"
    assert ui.DASHBOARD_CSS in html
    # 메뉴: 「시스템」 묶음이 켜지고 그 안에서 자기 칸이 켜진다(SUBNAV 의 둘째 칸, 이슈 #2386 판 2)
    assert '<a href="/infra" class="on">' in html
    assert 'class="chip on" href="/dashboard" aria-current="page"' in html
    assert 'class="chip" href="/infra"' in html
    assert ui.GROUP["/dashboard"] == "/infra" and ui.HOTKEY_DEFAULTS["/dashboard"] == "5"
    assert [p for p, _l, _i in ui.SUBNAV["/infra"]][:2] == ["/infra", "/dashboard"]


def test_page_passes_acct_to_body():
    html = dashboard_page.render_page(q={"acct": ["1"]})
    assert 'data-frag="/dashboard/body?acct=1"' in html
    got = []
    _plug(lambda now, acct_fresh: got.append(acct_fresh) or _acct_section(now, acct_fresh))
    dashboard_page.render_body({"acct": ["1"]}, now=NOW)
    dashboard_page.render_body({}, now=NOW)
    assert got == [True, False]


# ── 본문 ──────────────────────────────────────────────────────────────

def test_body_renders_sections():
    _plug(_acct_section)
    html = dashboard_page.render_body({}, now=NOW)
    assert _secs(html) == ["look", "acct", "merge", "sess", "mach", "batch"]
    assert re.search(r"<h2>살펴볼 것 \d", html)
    assert html.count('class="rp-row') >= 8
    assert 'data-key="qnow"' in html and 'data-key="snow"' in html
    # 살펴볼 것 행은 제 판을 따로 들고 `look-` 열쇠로 선다
    assert 'data-key="look-acct-active"' in html and 'data-key="look-snow"' in html
    for name in ("priority_high", "history", "remove"):
        assert f">{name}</span>" in html, name
    assert 'class="rp-info"' in html and 'data-rp-primary' in html
    assert "계정 화면 열기" in html and "/infra/claude" in html
    # 조각 행의 미리 그린 그림(한도 막대)이 그대로 선다
    assert "93% 사용" in html


def test_body_without_plugin():
    html = dashboard_page.render_body({}, now=NOW)
    assert _secs(html) == ["look", "merge", "sess", "mach", "batch"]
    with LiveConsole() as c:
        st, body = c.get("/dashboard/body")
        assert st == 200
        assert _secs(body) == ["look", "merge", "sess", "mach", "batch"]
        st, page = c.get("/dashboard")
        assert st == 200 and 'data-frag="/dashboard/body"' in page


def test_body_plugin_raises(capsys):
    def boom(now, acct_fresh):
        raise RuntimeError("계정 캐시 깨짐")

    _plug(boom)
    with LiveConsole() as c:
        st, body = c.get("/dashboard/body")
    assert st == 200
    assert _secs(body) == ["look", "merge", "sess", "mach", "batch"]
    assert "조각 실패" in capsys.readouterr().err


def _bad_row(sec):
    del sec["rows"][0]["stale"]


def _bad_verdict(sec):
    sec["rows"][0]["verdict"] = "danger"


def _bad_short(sec):
    del sec["short"]
    sec["rows"][0]["verdict"] = "warn"


def _bad_no_verdict(sec):
    del sec["rows"][0]["verdict"]


def _bad_list_verdict(sec):
    sec["rows"][0]["verdict"] = ["warn"]           # 해시 못 하는 값 — `in VERDICT` 가 TypeError 를 내면 본문이 500


def test_body_plugin_bad_shape_dropped():
    """dict 가 아니거나 행 목록이 없는 조각 반환은 그 절만 빠진다."""
    _plug(lambda now, acct_fresh: "<p>글</p>")
    _plug(lambda now, acct_fresh: {"key": "x"})
    assert _secs(dashboard_page.render_body({}, now=NOW)) == ["look", "merge", "sess", "mach", "batch"]


@pytest.mark.parametrize("spoil", [_bad_verdict, _bad_short, _bad_no_verdict, _bad_list_verdict])
def test_body_plugin_bad_row_dropped(spoil, capsys):
    """행 하나의 꼴이 어긋난 조각 절은 그 절만 빠지고 핵심 네 절은 선다(200) — 행 키가 빠져 build 가 터지지 않게."""
    def frag(now, acct_fresh):
        sec = _acct_section(now, acct_fresh)
        spoil(sec)
        return sec

    _plug(frag)
    with LiveConsole() as c:
        st, body = c.get("/dashboard/body")
    assert st == 200
    assert _secs(body) == ["look", "merge", "sess", "mach", "batch"]
    assert "조각 절 꼴이 어긋나 뺐다" in capsys.readouterr().err


def test_body_plugin_row_without_stale_kept():
    """`stale` 은 선택 키다 — 없으면 지난 값이 아닌 행으로 친다(절은 산다)."""
    def frag(now, acct_fresh):
        sec = _acct_section(now, acct_fresh)
        _bad_row(sec)
        return sec

    _plug(frag)
    with LiveConsole() as c:
        st, body = c.get("/dashboard/body")
    assert st == 200
    assert _secs(body) == ["look", "acct", "merge", "sess", "mach", "batch"]


def test_body_plugin_bad_row_keeps_last_good(monkeypatch):
    """tracker 못 읽음 + 꼴 어긋난 조각 — 지난 값을 옛 꼴로 오인해 버리지 않는다."""
    dashboard_page.render_body({}, now="2026-12-05T10:00:00")
    monkeypatch.setattr(dash_collect, "open_ro", lambda path=None: (_ for _ in ()).throw(OSError("없다")))

    def frag(now, acct_fresh):
        sec = _acct_section(now, acct_fresh)
        _bad_verdict(sec)
        return sec

    _plug(frag)
    html = dashboard_page.render_body({}, now=NOW)
    assert "아래 값은 10:00 에 읽은 것이다" in html


def test_body_legend_and_question():
    html = dashboard_page.render_body({}, now=NOW)
    assert "지난 24시간(12-04 12:48 금부터)이 평소(그 앞 14일)와 같았나" in html
    legend = re.search(r'<div class="db-legend".*?</div>', html, re.S).group(0)
    assert legend.count("<svg") == 3
    for word in ("평소 범위", "같은 요일", "지난 24시간"):
        assert word in legend
    assert "출처 시각 — 머지·세션·배치 기록 12:48" in html
    assert "12:48 기준" in html
    assert 'aria-label="다시 세기"' in html and 'title="다시 세기"' in html


def test_body_empty_state_go_button():
    """빈 DB — 머지 절은 지금 큐 행 + 문장 + 갈 곳 단추(판단 61)."""
    html = dashboard_page.render_body({}, now=NOW)
    merge = re.search(r'<section class="db-sec" data-sec="merge".*?</section>', html, re.S).group(0)
    assert "이 24시간에 끝난 머지가 없다" in merge
    assert 'href="/merge"' in merge and "머지 큐 열기" in merge
    assert 'data-key="merged"' not in merge


def test_body_gaps_box():
    html = dashboard_page.render_body({}, now=NOW)
    assert html.count('class="db-gap"') == 2      # 세션·장비
    assert "여기서 볼 수 없는 것" in html and "원격 장비별 빠르기" in html


def test_body_saves_last_good():
    dashboard_page.render_body({}, now=NOW)
    rows, _age = cache.load("dashboard-v1", ttl=float("inf"))
    assert rows["now"] == NOW and "series" in rows and len(rows["windows"]) == 29


def test_body_db_error_uses_last_good(monkeypatch):
    dashboard_page.render_body({}, now="2026-12-05T10:00:00")

    def broken(path=None):
        raise OSError("디스크가 없다")

    monkeypatch.setattr(dash_collect, "open_ro", broken)
    html = dashboard_page.render_body({}, now=NOW)
    assert "tracker 기록을 12:48 에 읽으려 했지만 실패했다. 아래 값은 10:00 에 읽은 것이다" in html
    assert 'db-v-err">확인 못 함</span> · 10:00 값' in html
    assert 'class="db-tbtn" href="/dashboard"' in html
    assert "db-vl stale" in html


def test_body_db_error_no_last(monkeypatch):
    monkeypatch.setattr(dash_collect, "open_ro", lambda path=None: (_ for _ in ()).throw(OSError("없다")))
    html = dashboard_page.render_body({}, now=NOW)
    assert "읽지 못했다" in html
    assert _secs(html) == ["look", "merge", "sess", "mach", "batch"]


def test_body_last_good_old_shape_rebuilds_without_it(monkeypatch):
    """지난 값이 옛 꼴(배포를 넘어 산 캐시)이면 지난 값 없이 다시 짓는다(Ruling 3)."""
    cache.save("dashboard-v1", {"now": "2026-12-05T10:00:00", "windows": []})
    monkeypatch.setattr(dash_collect, "open_ro", lambda path=None: (_ for _ in ()).throw(OSError("없다")))
    html = dashboard_page.render_body({}, now=NOW)
    assert "읽지 못했다" in html and "10:00 값" not in html


def test_body_agents_state(tmp_path):
    p = tmp_path / "agents-state.json"
    p.write_text('{"abc12345": "blocked", "def67890": "working"}')
    now = dashboard_page._now()
    html = dashboard_page.render_body({}, now=now)
    assert "답 기다림 1" in html
    assert 'data-key="look-snow"' in html


def _busy(monkeypatch):
    """창마다 게이트 기록이 찬 자료 — 장비 절이 빈 꼴 없이 세 행을 세운다(`test_dash_model._busy` 와 같은 꼴)."""
    real = dash_collect.collect

    def fake(conn, now):
        data = real(conn, now)
        data["source_start"] = {k: "2026-01-01T00:00:00" for k in ("merge", "gate", "laptop", "flaky", "session", "batch")}
        S = data["series"]
        S["merged"] = [30] + [20 + i for i in range(14)] + [25] * 14
        S["failed"], S["flaky"] = [2] * 29, [1] * 29
        S["tot"] = [m + 2 for m in S["merged"]]
        for k in ("launched", "reports", "closed"):
            S[k] = [10] * 29
        S["batch_runs"], S["batch_failed"] = [20] * 29, [1] * 29
        for k in ("wait", "gate", "total", "round", "m_tower", "m_remote", "m_laptop"):
            data["per_win"][k] = [[5.0] * 6 for _ in range(29)]
        return data

    monkeypatch.setattr(dash_collect, "collect", fake)


def test_body_busy_rows_and_panel(monkeypatch):
    """기록이 찬 날 — 절마다 행이 서고 판에 숫자·그림·읽는 글·주 단추가 든다(판단 14)."""
    _busy(monkeypatch)
    html = dashboard_page.render_body({}, now=NOW)
    for key in ("merged", "failed", "wait", "gate", "total", "flaky", "launched", "round", "m-tower", "bfail", "brep"):
        assert f'data-key="{key}"' in html, key
    assert html.count('class="db-sp"') >= 10                 # 행 막대
    assert html.count('class="db-chart"') >= 10              # 판 큰 그림
    assert 'class="db-chart db-sm"' in html                  # 하루 횟수 판의 같은 요일 그림
    assert "일의 양 — 게이트 횟수" in html                    # 장비 판 둘째 그림
    assert "<dt>판정 기준</dt>" in html and "<dt>평소로 센 날</dt>" in html
    assert 'class="db-cx">같은 요일 4번 25·25·33·26건<' in html
    assert 'class="db-pt">머지 실패율<' in html             # 판 제목은 판 이름


def test_machine_names_site(tmp_path, monkeypatch):
    _busy(monkeypatch)
    html = dashboard_page.render_body({}, now=NOW)
    for name in ("이 머신", "원격 게이트", "노트북"):
        assert f"<b>{name}</b>" in html
    site = tmp_path / "site.toml"
    site.write_text('[dashboard.machines]\nlocal = "큰상자"\nremote = "먼상자"\nlaptop = "작은상자"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    assert config.dash_machine_names() == {"local": "큰상자", "remote": "먼상자", "laptop": "작은상자"}
    html = dashboard_page.render_body({}, now=NOW)
    for name in ("큰상자", "먼상자", "작은상자"):
        assert f"<b>{name}</b>" in html
    assert "<b>이 머신</b>" not in html


def test_machine_names_bad_value(tmp_path, monkeypatch):
    site = tmp_path / "site.toml"
    site.write_text('[dashboard.machines]\nlocal = 3\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    with pytest.raises(ValueError):
        config.dash_machine_names()


# ── 그림 ──────────────────────────────────────────────────────────────

def _m(v, band=(2, 8), med=5, kind="count", excluded=()):
    return {"kind": kind, "v": v, "band": band, "med": med, "excluded": list(excluded),
            "same": [{"i": i, "v": 4} for i in (7, 14, 21, 28)], "same_rng": [4, 4]}


WINS = [{"i": i, "s": f"2026-11-{20 - i:02d}T12:48:00", "e": f"2026-11-{21 - i:02d}T12:48:00"} for i in range(15)]
SAME_W = [{"i": i, "s": f"2026-10-{30 - i:02d}T12:48:00", "e": f"2026-10-{31 - i:02d}T12:48:00"} for i in (7, 14, 21, 28)]


def test_spark_bars_and_band():
    v = [9] + [5] * 12 + [None, 5]
    svg = dash_viz.spark(_m(v, excluded=[3]), True, "머지됨 지난 15일")
    assert 'viewBox="0 0 160 24"' in svg and 'aria-label="머지됨 지난 15일"' in svg
    assert svg.count('fill="var(--bar)"') == 1                   # 지난 24시간 하나
    assert svg.count('fill="var(--bar-same)"') == 2              # 창 7·14
    assert 'fill="var(--band)"' in svg and svg.count('stroke="var(--band-edge)"') == 2
    assert 'stroke-dasharray="2 2"' in svg                      # 기록 없는 날은 바닥 점선
    assert 'fill="none" stroke="var(--bar-old)"' in svg          # 평소에서 뺀 날은 속 빈 막대
    assert "--bar-same" not in dash_viz.spark(_m(v), False, "x")


def test_big_and_same_chart():
    m = _m([9] + [5] * 14)
    big = dash_viz.big_chart(m, WINS)
    assert 'viewBox="0 0 448 136"' in big and "지난 24시간" in big and 'stroke-dasharray="4 4"' in big
    assert "<title>" in big
    same = dash_viz.same_chart(m, SAME_W, WINS)
    assert 'viewBox="0 0 448 112"' in same and same.count("<rect") == 1 + 5


def test_meter():
    assert 'fill="var(--warn)"' in dash_viz.meter(93, 70, False)
    assert 'fill="var(--bar)"' in dash_viz.meter(40, 70, False)
    assert 'fill="var(--control-border)"' in dash_viz.meter(93, 70, True)
    assert 'stroke-dasharray="3 2"' not in dash_viz.meter(40, None, False)


# ── 스타일 ────────────────────────────────────────────────────────────

def test_css_tokens_no_hex():
    css = ui.DASHBOARD_CSS
    for tok in ("--bar-old", "--bar-same", "--band", "--band-edge"):
        assert f"{tok}:" in css
    rules = re.sub(r"/\*.*?\*/", "", css, flags=re.S)        # 주석의 이슈 번호(#2386)는 색이 아니다
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", rules)
    assert "144px" in css and "184px" in css and "112px" in css and "168px" in css
    assert os.path.isfile(os.path.join(os.path.dirname(os.path.dirname(__file__)), "web", "dashboard.css"))


def test_body_ends_with_one_usage_link():
    """토큰 사용량 화면으로 가는 길이 본문 맨 끝에 하나 선다(이슈 #20436) — 폰 위쪽 1/3 표(`ui.PHONE_TOP`)를 늘리지 않는다."""
    html = dashboard_page.render_body({}, now=NOW)
    assert html.count('href="/usage"') == 1
    tail = html[html.index('class="db-usage"'):]
    assert tail.endswith("</a></p></div></div>") and "토큰 사용량" in tail and "data_usage" in tail
    assert html.index('class="db-usage"') > max(html.rfind('class="rp-row'), html.rfind("<section"))
