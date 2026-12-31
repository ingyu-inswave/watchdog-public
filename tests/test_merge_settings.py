"""설정 화면 「머지 큐」 절 — 선언 읽기와 저장소 카드(이슈 #20168).

선언 블록 둘(머지 게이트·내보내기)은 저장소 선언을 보이기만 하고 줄마다 `/code` 의 그 행으로 잇는다. 시점 블록의 작업 행은
`batch` 가 그린다(`tests/test_merge_card_batch.py`). 여기서는 선언 줄·카드 꼴·절 자리를 잰다.
"""
import re
import tomllib
from pathlib import Path

import pytest

import batch
import defaults
import merge_settings
import repos
import tracker

WD = Path(__file__).resolve().parent.parent
OLD = "2026-11-01T00:00:00"

TOML = """schema = 1
[repo]
base = "develop"
[gate]
cmd = ["bin/t", "--timeout", "1500"]
marks = ["a : 실행됨", "b : 실행됨"]
ledger = true
timeout = 3390
[gate.remote]
client = "bin/pc-run"
args = ["t", "--wait"]
local_share = 1560
[push]
how = "batch"
job = "fake-push"
window = true
[[jobs]]
key = "pre"
name = "미리"
action = "command"
run = ["x"]
when = [{ at = "06:20" }]
"""

QUICK = """schema = 1
[repo]
base = "main"
[gate]
cmd = ["bin/full"]
all = ["bin/full", "--no-stop"]
rerun = ["bin/full", "--rerun"]
marks = ["a : 실행됨", "b : 실행됨", "c : 실행됨"]
[gate.quick]
cmd = ["bin/full", "--only", "precheck"]
marks = ["a : 실행됨"]
timeout = 600
full_paths = ["x.py", "y/**"]
full_grep = 'CREATE'
[push]
how = "direct"
after_merge = true
[deploy]
cmd = ["bin/deploy"]
timeout = 600
[merge]
hold_paths = ["db/**"]
[[on.merge]]
key = "after"
name = "머지 뒤 하나"
action = "command"
run = ["true"]
"""

FORK = """schema = 1
[repo]
base = "develop"
[sync]
cmd = ["bin/upstream-sync", "--no-push"]
ref = "upstream/develop"
[gate]
cmd = ["bin/t"]
[push]
how = "direct"
after_merge = true
"""


def _m(text, base=None):
    base = base or tomllib.loads(text)["repo"]["base"]
    m, err = repos.validate_manifest(text, base=base)
    assert m is not None, err
    return m


# ── 선언 읽기 ───────────────────────────────────────────────────────────

def test_decl_lines():
    got = merge_settings.decl_lines(TOML)
    assert (got["gate"], got["gate.cmd"], got["gate.marks"], got["gate.ledger"], got["gate.remote"], got["push"],
            got["jobs.pre"]) == (4, 5, 6, 7, 9, 13, 17)


def test_decl_lines_skip_comments_and_continuations():
    text = "# 머리\nschema = 1\n\n[gate]\n# 주석 = 1\nmarks = [\"a\",\n  \"b\"]\ncmd = [\"x\"]\n[[on.merge]]\nname = \"n\"\nkey = \"k\"\n"
    got = merge_settings.decl_lines(text)
    assert got == {"schema": 2, "gate": 4, "gate.marks": 6, "gate.cmd": 8, "on.merge.k": 9}


@pytest.mark.parametrize("s, w", [(3390, "56분 30초"), (600, "10분"), (5400, "90분"), (45, "45초")])
def test_dur_text(s, w):
    assert merge_settings.dur_text(s) == w


def test_gate_default_timeout_is_the_workers():
    import merge_worker
    assert merge_settings.GATE_TIMEOUT_DEFAULT == merge_worker.GATE_TIMEOUT_SEC


def test_gate_rows_without_quick_rerun_first_then_halt_only_on_a_suspect_base():   # 판단 7, 이슈 #20837
    rows = {r.k: r for r in merge_settings.gate_rows(_m(TOML))}
    assert list(rows) == ["요청마다", "원격", "표지 2", "초록 기록", "빨강이면"]
    v = rows["빨강이면"].v
    assert _plain(v) == ("게이트를 한 번 더 돈다. 또 지면 그 요청만 떨어지고, 기준 브랜치가 의심될 때만 줄이 선다. "
                         "같은 이슈가 세 번 지면 진단 세션을 띄우고, 그래도 지면 묻는다")
    for key in ("gate.red_again", "gate.red_halt", "gate.red_end"):
        assert f'href="/settings?at={key}"' in v
    assert rows["빨강이면"].at == "gate"
    assert "로컬 몫" not in rows["원격"].v and "시한 56분 30초" in rows["요청마다"].v
    assert rows["표지 2"].v == "a · b"                                     # 「: 실행됨」 은 뺀다
    assert rows["원격"].v.startswith("<code>bin/pc-run t --wait</code>")
    assert merge_settings.gate_summary(_m(TOML)) == "t 원격 · 시한 56분 30초 · 빨강이어도 줄은 의심될 때만 선다"


def _plain(html):
    return re.sub(r"<[^>]+>", "", html)


def _red(again="on", halt="suspect", end="diagnose"):
    return {"gate.red_again": again, "gate.red_halt": halt, "gate.red_end": end}


@pytest.mark.parametrize("again, halt, said, head", [
    ("off", "suspect", "다시 돌지 않는다. 그 요청만 떨어지고, 기준 브랜치가 의심될 때만 줄이 선다", "빨강이어도 줄은 의심될 때만 선다"),
    ("on", "always", "게이트를 한 번 더 돈다. 또 지면 그 요청이 떨어지고 줄이 선다", "두 번 지면 줄이 선다"),
    ("off", "always", "다시 돌지 않는다. 그 요청이 떨어지고 줄이 선다", "빨강이면 줄이 선다"),
])
def test_gate_red_words_follow_the_again_and_halt_settings(again, halt, said, head):
    red = _red(again=again, halt=halt)
    rows = {r.k: r for r in merge_settings.gate_rows(_m(TOML), red=red)}
    assert _plain(rows["빨강이면"].v).startswith(said + ". 같은 이슈가 세 번 지면")
    assert merge_settings.gate_summary(_m(TOML), red).endswith(" · " + head)


@pytest.mark.parametrize("end, said", [("card", "같은 이슈가 세 번 지면 바로 묻는다"), ("notify", "같은 이슈가 세 번 지면 알리기만 한다")])
def test_gate_red_words_follow_the_limit_setting(end, said):
    rows = {r.k: r for r in merge_settings.gate_rows(_m(TOML), red=_red(end=end))}
    assert _plain(rows["빨강이면"].v).endswith("줄이 선다. " + said)


def test_card_follows_the_gate_settings(conn):
    _repo(conn)
    card = _card(_section(), "rk")
    assert "게이트를 한 번 더 돈다" in card and "빨강이어도 줄은 의심될 때만 선다" in card
    for key, value in (("gate.red_again", "off"), ("gate.red_halt", "always"), ("gate.red_end", "notify")):
        defaults.put(conn, key, value)
    card = _card(_section(), "rk")
    assert "다시 돌지 않는다" in card and "빨강이면 줄이 선다" in card and "알리기만 한다" in card
    assert "한 번 더 돈다" not in card


def test_full_suite_after_the_merge_is_said_instead_of_first():
    """설정 `gate.full_when` 이 `after` 인 저장소는 게이트 시한이 아니라 「머지 뒤, 그 결과를 보고 배포」를 말한다(이슈 #20816)."""
    rows = {r.k: r for r in merge_settings.gate_rows(_m(QUICK), True)}
    assert list(rows) == ["요청마다", "전체 나중", "표지", "빨강이면"]
    v = rows["전체 나중"].v
    assert "경로 2곳" in v and "<code>bin/full</code>" in v and "머지 뒤 main" in v and "다른 머지 탓이면 배포" in v
    assert "시한" not in v and rows["전체 나중"].at == "gate.cmd"


def test_quick_gate_does_not_stop_the_lane():
    m = _m(QUICK)
    rows = {r.k: r for r in merge_settings.gate_rows(m)}
    assert list(rows) == ["요청마다", "전체 먼저", "표지", "빨강이면"]
    assert rows["요청마다"].v == "짧은 점검 <code>bin/full --only precheck</code> · 시한 10분"
    assert rows["요청마다"].at == "gate.quick"
    assert "경로 2곳" in rows["전체 먼저"].v and "<code>bin/full</code>" in rows["전체 먼저"].v
    assert "시한 20분(기본값)" in rows["전체 먼저"].v                       # gate.timeout 이 없다
    assert rows["표지"].v == "짧은 점검 1 · 전체 시험 3"
    assert "줄은 서지 않는다" in rows["빨강이면"].v and rows["빨강이면"].at == "gate.quick"
    assert "/settings?at=gate.shaky" in rows["빨강이면"].v                  # 흔들린 시험만 남았을 때의 고르기(이슈 #20837)
    assert merge_settings.gate_summary(m) == "짧은 점검 10분 · 빨강이어도 줄은 안 선다"


def test_export_rows_and_missing():
    rows = {r.k: r for r in merge_settings.export_rows(_m(TOML), "가짜 push")}
    assert list(rows) == ["push", "배포", "선언에 없음"]
    assert rows["push"].v == "배치 — 아래 「가짜 push」 시각에 민다 · 근무 창을 지킨다"
    assert rows["배포"].v == "없음" and rows["배포"].at == ""              # C5
    assert rows["선언에 없음"].v == "짧은 점검 · 보류 경로 · 머지 뒤 작업"
    assert merge_settings.export_summary(_m(TOML), "") == "push 배치 · 배포 없음"


def test_export_rows_of_a_full_declaration():
    m = _m(QUICK)
    rows = {r.k: r for r in merge_settings.export_rows(m, "")}
    assert list(rows) == ["push", "배포", "보류 경로", "머지 뒤 작업", "선언에 없음"]
    assert rows["push"].v == "머지 뒤 바로"
    assert rows["배포"].v == "<code>bin/deploy</code> · 시한 10분"
    assert rows["보류 경로"].v == "<code>db/**</code>"
    assert rows["머지 뒤 작업"].v == "머지 뒤 하나" and rows["머지 뒤 작업"].at == "on.merge.after"
    assert rows["선언에 없음"].v == "원격 게이트"
    assert merge_settings.export_summary(m, "") == "push 머지 뒤 바로 · 배포 deploy"


def test_sync_row_comes_first_for_a_fork():                              # 판단 11
    m = _m(FORK)
    rows = merge_settings.gate_rows(m)
    assert rows[0].k == "따라 받기" and rows[0].at == "sync"
    assert rows[0].v == "머지 전에 <code>bin/upstream-sync --no-push</code> 로 upstream/develop 을 받는다 · 시한 5분"
    assert merge_settings.gate_summary(m).startswith("따라 받기 뒤 t · ")
    assert merge_settings.export_rows(m, "")[0].v == "머지 뒤 바로 — 포크 origin 으로"


def test_values_are_escaped():
    text = TOML.replace('cmd = ["bin/t", "--timeout", "1500"]', 'cmd = ["bin/<t>"]')
    assert "<code>bin/&lt;t&gt;</code>" in merge_settings.gate_rows(_m(text))[0].v


def test_summaries_escape_declared_text():                               # 리뷰 Critical — 접힌 머리 한 줄도 선언 글이다
    for cmd in ('["<b>x"]', '["bin/<b>x"]'):
        m = _m(TOML.replace('cmd = ["bin/t", "--timeout", "1500"]', f"cmd = {cmd}"))
        got = merge_settings.gate_summary(m)
        assert "&lt;b&gt;x" in got and "<b>" not in got
    m = _m(QUICK.replace('cmd = ["bin/deploy"]', 'cmd = ["bin/<i>d"]'))
    assert "&lt;i&gt;d" in merge_settings.export_summary(m, "") and "<i>" not in merge_settings.export_summary(m, "")


# ── 카드 ────────────────────────────────────────────────────────────────

def _repo(conn, key="rk", *, on=True, text=TOML, ok=True, path="/없는/자리", base="develop", sha="abc1234def", err=""):
    repos.add(conn, key, github=f"o/{key}", base=base)
    conn.execute("INSERT INTO executor_repo(executor_id,repo_key,local_path,trusted,manifest_sha,manifest_ok,manifest_text,"
                 "manifest_error,reported_at) VALUES('local',?,?,1,?,?,?,?,?)",
                 (key, path, sha, int(ok), text, err or ("" if ok else "TOML 오류: 3행"), OLD))
    conn.execute("UPDATE repo SET enabled=? WHERE key=?", (int(on), key))
    conn.commit()


def _job(conn, key, *, cat="", repo="", at="08:00", on=True):
    jid = tracker.batch_job_create(conn, key, cat, key, enabled=on, repo_key=repo, trigger="schedule")
    if at:
        tracker.batch_sched_add(conn, jid, "*", at)
    conn.commit()
    return jid


@pytest.fixture
def fake_push(monkeypatch):
    monkeypatch.setitem(batch.CATALOG, "fake-push", {"name": "가짜 push", "action": "command", "run": "x"})


def _section(**kw):
    return merge_settings.section_html("T", auto_on=True, auto_href="#set-merge_auto", **kw)


def _card(html, key):
    start = html.index(f'<article class="card rc" id="merge-{key}" tabindex="-1">')
    return html[start:html.index("</article>", start)]


def test_section_has_one_card_per_repo_in_registry_order(conn):
    _repo(conn, "zz")
    _repo(conn, "aa", text=QUICK, base="main")
    html = _section()
    assert re.findall(r'<article class="card rc" id="merge-([^"]+)" tabindex="-1">', html) == ["zz", "aa"]
    assert html.startswith('<section class="mset" id="sec-merge">') and "<h2>머지 큐</h2>" in html
    assert "시점과 켜고 끄기는 여기서 바꾼다" in html and "배치 화면과 같은 값" not in html
    assert '머지 큐 자동 실행 <b>켬</b> · <a href="#set-merge_auto">화면·동작 절에서 바꾼다</a>' in html


def test_card_escapes_a_hostile_declaration(conn):                       # 리뷰 Critical — 저장된 XSS
    hostile = (TOML.replace('cmd = ["bin/t", "--timeout", "1500"]', 'cmd = ["<b>x"]')
               .replace('marks = ["a : 실행됨", "b : 실행됨"]', 'marks = ["<s>m : 실행됨"]').replace('name = "미리"', 'name = "<u>미리"'))
    _repo(conn, text=hostile)
    card = _card(_section(), "rk")
    assert "&lt;b&gt;x" in card and "&lt;s&gt;m" in card
    assert not re.search(r"<(?:b>x|s>|u>)", card)


def test_section_without_repos_points_to_the_repos_screen(conn):
    html = _section()
    assert "등록된 저장소가 없다" in html and 'href="/repos"' in html and "<article" not in html


def test_line_links_open_the_declaration_at_the_commit(conn):
    _repo(conn)
    card = _card(_section(), "rk")
    assert 'href="/code/rk/abc1234def/blob/.watchdog/repo.toml#L5"' in card                  # 요청마다 = gate.cmd
    assert 'aria-label="선언에서 바꾼다 — .watchdog/repo.toml 5행"' in card
    assert '<a href="/code/rk/abc1234def/blob/.watchdog/repo.toml" title=".watchdog/repo.toml">선언에서 바꾼다</a>' in card
    assert '<p class="rc-meta"><span class="mi">기준 develop</span><span class="mi">선언 커밋 abc1234</span><span class="mi">' in card
    assert '켜고 끄기는 <a href="/repos#repo-rk">저장소 화면</a>' in card


def test_without_a_local_path_the_declaration_is_plain_text(conn):
    _repo(conn, path="")
    card = _card(_section(), "rk")
    assert "/code/" not in card and '<span class="ln"></span>' in card and "게이트와 내보내기는 선언에서 바꾼다" in card


def test_broken_declaration_shows_one_alert_and_still_the_times(conn):   # Review Focus 2
    _repo(conn, ok=False)
    _job(conn, "repo.rk.pre", repo="rk")
    _job(conn, "other.thing", repo="rk")                                  # 키 꼴이 아닌 같은 저장소 행 — 카드에 없다
    card = _card(_section(), "rk")
    assert card.count('class="alert"') == 1 and "선언을 못 읽었다" in card and "문법이 틀렸다" in card
    assert 'href="/repos#repo-rk">저장소 화면에서 다시 점검' in card
    assert "<h4>머지 게이트</h4>" not in card and "<h4>내보내기</h4>" not in card
    assert 'data-title="repo.rk.pre"' in card and "other.thing" not in card


def test_disabled_repo_card_says_off_and_links_to_repos(conn):
    _repo(conn, on=False)
    card = _card(_section(), "rk")
    assert '<span class="rstate st-off">' in card and "꺼짐</span>" in card and "켜짐" not in card.split("</h3>")[1][:80]
    assert 'href="/repos#repo-rk"' in card and "머지 게이트" in card                   # 꺼져도 저장된 선언은 읽는다


def test_enabled_repo_card_says_on_in_grey_toggle(conn):                  # r3 판단 79 — 초록 체크는 지난 실행 「성공」 한 뜻
    _repo(conn)
    head = _card(_section(), "rk").split("</h3>")[1][:200]
    assert '<span class="rstate st-on"><span class="msr" aria-hidden="true">toggle_on</span>켜짐</span>' in head
    assert "check_circle" not in head
    css = (Path(__file__).resolve().parent.parent / "web" / "settings.css").read_text()
    assert ".mset .st-on{color:var(--muted)}" in css and ".mset .st-ok" not in css


def test_empty_times_line_for_a_direct_push_repo(conn):                   # 판단 23
    _repo(conn, "fk", text=FORK)
    card = _card(_section(), "fk")
    assert "<h4>시점</h4></div><div class=\"empty\">" in card
    assert "정해진 시각에 도는 작업이 없다 — push 는 머지 뒤 바로 나간다." in card
    assert '<a href="/code/fk/abc1234def/blob/.watchdog/repo.toml">선언에 작업 더하기</a>' in card
    assert "data-mq-jobs" not in card


def test_empty_times_line_without_direct_push(conn):
    _repo(conn, text=TOML.replace('how = "batch"\njob = "fake-push"\nwindow = true', 'how = "none"'))
    card = _card(_section(), "rk")
    assert "정해진 시각에 도는 작업이 없다.</p>" in card


def test_card_rows_carry_the_back_and_push_hint(conn, fake_push):
    _repo(conn)
    pre = _job(conn, "repo.rk.pre", repo="rk", at="06:20")
    push = _job(conn, "fake-push", cat="fake-push", at="07:00")
    card = _card(_section(), "rk")
    assert '<ul class="jobs" data-mq-jobs>' in card
    assert card.index(f'data-job="{pre}"') < card.index(f'data-job="{push}"')
    assert card.count('name="back" value="/settings#merge-rk"') >= 4
    assert card.count('class="hint"') == 1                                  # push 행에만
    assert "배치 — 아래 「fake-push」 시각에 민다" in card                   # 시점 줄의 이름 그대로


def test_saved_banner_reaches_the_card(conn):
    _repo(conn)
    jid = _job(conn, "repo.rk.pre", repo="rk")
    card = _card(_section(saved=jid), "rk")
    assert "저장했다" in card


def test_no_batch_table_names_in_new_module():
    src = (WD / "merge_settings.py").read_text(encoding="utf-8")
    assert "batch_job" not in src and "batch_schedule" not in src


# ── 설정 화면에 싣기(Task 5) ──────────────────────────────────────────────

def test_section_sits_outside_the_save_form_before_the_relay_card():      # 판단 1·14
    import settings_page
    html = settings_page.render_page("T")
    assert html.index("</form>", html.index('class="set-form"')) < html.index('id="sec-merge"') < html.index('id="relay-card"')


def test_settings_loads_engine_then_batch_then_mergeset_scripts():
    import settings_page
    import ui
    html = settings_page.render_page("T")
    assert html.index(ui.SWIPE_JS) < html.index(ui.BATCH_JS) < html.index(ui.MERGESET_JS)


def test_saved_banner_reaches_the_card_through_the_settings_page(conn):
    import settings_page
    _repo(conn)
    jid = _job(conn, "repo.rk.pre", repo="rk")
    html = settings_page.render_page("T", saved=jid)
    assert "저장했다" in _card(html, "rk")


def test_auto_run_line_follows_the_setting(conn):
    import settings_page
    tracker.setting_set(conn, "merge.auto", "0")
    conn.commit()
    html = settings_page.render_page("T")
    assert '머지 큐 자동 실행 <b>끔</b> · <a href="#set-merge_auto">' in html and 'id="set-merge_auto"' in html


def test_broken_section_does_not_take_the_page_down(monkeypatch):
    import settings_page

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(merge_settings, "section_html", boom)
    html = settings_page.render_page("T")
    assert '<section class="mset" id="sec-merge"><h2>머지 큐</h2><p class="meta">못 읽었다: RuntimeError</p></section>' in html
    assert 'id="relay-card"' in html


def test_settings_route_passes_the_banner_query(conn):
    from helpers import LiveConsole
    _repo(conn)
    jid = _job(conn, "repo.rk.pre", repo="rk")
    with LiveConsole() as con:
        st, html = con.get(f"/settings?saved={jid}")
        st2, html2 = con.get("/settings?saved=abc")
    assert st == 200 and "저장했다" in _card(html, "rk")
    assert st2 == 200 and "저장했다" not in _card(html2, "rk")


# ── 착지(이슈 #20223 판 1 Task 6 — 배치 화면 머지 큐 줄이 `/settings?job=<잡>#merge-<키>` 로 온다) ──────

def _landed(html):
    return re.findall(r'<li class="mq-job[^"]*" data-job="(\d+)"[^>]*><details name="mq" open data-landed>', html)


def test_job_query_lands_on_that_card_row_only(conn):
    _repo(conn)
    _repo(conn, "r2")
    a = _job(conn, "repo.rk.pre", repo="rk")
    b = _job(conn, "repo.r2.pre", repo="r2")
    html = _section(job=b)
    assert _landed(html) == [str(b)] and _landed(_card(html, "rk")) == [] and _landed(_card(html, "r2")) == [str(b)]
    assert html.count("data-landed") == 1 and html.count("<details name=\"mq\" open") == 1
    assert _landed(_section(job=a)) == [str(a)]


def test_job_outside_the_cards_is_quietly_ignored(conn):
    _repo(conn)
    _job(conn, "repo.rk.pre", repo="rk")
    stray = _job(conn, "브리핑", cat="")                                   # 카드 밖 잡
    for job in (stray, 99999, None):
        html = _section(job=job)
        assert "data-landed" not in html and 'id="merge-rk"' in html


def test_job_query_lives_with_the_banners(conn):
    import settings_page
    _repo(conn)
    jid = _job(conn, "repo.rk.pre", repo="rk")
    words = {"saved": "저장했다", "raced": "이미 처리됐다", "gated": "조건이 아니라 안 띄웠다"}
    for name, word in words.items():
        card = _card(settings_page.render_page("T", job=jid, **{name: jid}), "rk")
        assert _landed(card) == [str(jid)]
        assert word in card and not any(w in card for k, w in words.items() if k != name), name


def test_settings_route_passes_the_job_query(conn):
    from helpers import LiveConsole
    _repo(conn)
    jid = _job(conn, "repo.rk.pre", repo="rk")
    with LiveConsole() as con:
        st, html = con.get(f"/settings?job={jid}")
        st2, html2 = con.get("/settings?job=abc")
        st3, html3 = con.get(f"/settings?saved={jid}&job={jid}")
    assert st == 200 and _landed(_card(html, "rk")) == [str(jid)]
    assert st2 == 200 and _landed(html2) == [] and 'id="merge-rk"' in html2
    assert st3 == 200 and _landed(_card(html3, "rk")) == [str(jid)] and "저장했다" in _card(html3, "rk")


def test_landed_row_has_its_accent_edge_and_time_fold_css():
    css = (WD / "web" / "settings.css").read_text(encoding="utf-8")
    assert ".mset .mq-job>details[data-landed]>summary{box-shadow:inset 4px 0 0 var(--accent)}" in css
    assert ".mq-ed .ed-fold>summary{" in css


def test_css_has_no_raw_colors_in_the_merge_section():
    css = (WD / "web" / "settings.css").read_text(encoding="utf-8")
    part = css[css.index("/* 「머지 큐」 절(이슈 #20168)"):]
    part = re.sub(r"/\*.*?\*/", "", part, flags=re.S)
    part = re.sub(r"\.app-qrb\{[^}]*\}", "", part)        # QR 은 어두운 화면에서도 흰 바탕이어야 폰이 읽는다(이슈 #20594) — 이 규칙 하나만 뺀다
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", part)


def test_card_row_shows_the_jobs_live_session(conn, monkeypatch):        # 이슈 #20277
    import autorepair
    _repo(conn)
    jid = _job(conn, "repo.rk.pre", repo="rk")
    plain = _card(_section(), "rk")
    assert "mq-live" not in plain
    sess = {"bg": "aaaaaaaa", "sid": "s", "state": "run", "soft": False, "mins": 34, "href": ""}
    monkeypatch.setattr(autorepair, "job_sessions", lambda live, now: {"repo.rk.pre": sess, "other": sess})
    for kw in ({}, {"job": jid}):
        card = _card(_section(**kw), "rk")
        assert card.count('<div class="mq-live">') == 2 and "세션 도는 중 · 34분" in card


def test_unreadable_strip_leaves_the_card(conn, monkeypatch):
    import autorepair
    _repo(conn)
    _job(conn, "repo.rk.pre", repo="rk")
    plain = _section()

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(autorepair, "read_live", boom)
    assert _section() == plain


def test_settings_page_carries_the_strip_style(conn):
    import autorepair
    import settings_page
    assert autorepair.CSS in settings_page.render_page("T")
