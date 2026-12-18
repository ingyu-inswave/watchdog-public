"""보관 현황 비우기 화면(이슈 #20485 6-2) — 목록·확인·기록·404."""
import re

import pytest

import console
import retention
import retention_clean as rc
import retention_clean_page as page
import ui
from test_retention_clean import _ready, place  # noqa: F401 — fixture

TOK = "tok"
DANGER = re.compile(r'<button[^>]*class="btn[^"]*\b(?:danger|stop)\b')


def _rows(html):
    return re.findall(r'<tr class="rc-row"', html)


def test_list_page_shows_every_row_and_the_confirm_after_the_last(place):
    lid = _ready(place)
    code, html = page.handle_get(f"/retention/clean/cj/{lid}", TOK)
    assert code == 200 and len(_rows(html)) == 100 and "이번 목록 밖 5개" in html
    assert html.rfind('class="rc-row"') < html.index("지우기 확인으로")
    assert not DANGER.search(html) and 'name="name" value="retention-clean"' in html
    assert "사용 " in html and "(예상)" in html and 'data-pact="rc-replan"' in html


def test_planning_page_refreshes_and_offers_nothing(place):
    path, _c = rc.op_plan("cj")
    code, html = page.handle_get(path, TOK)
    assert code == 200 and 'name="wd-refresh" content="2"' in html and "재는 중" in html
    assert "지우기 확인으로" not in html


def test_expired_list_locks_the_confirm(place):
    lid = _ready(place)
    rc.write_list({**rc.read_list(lid), "ready_at": 0})
    _c, html = page.handle_get(f"/retention/clean/cj/{lid}", TOK)
    assert "잰 지 10분이 지났다" in html and re.search(r'<button[^>]*disabled[^>]*>.{0,300}?지우기 확인으로', html, re.S)


def test_list_page_without_job_has_no_confirm(place, monkeypatch):
    lid = _ready(place)
    monkeypatch.setattr(retention, "job_views", lambda pl: {"cj": {"enabled": False}})
    _c, html = page.handle_get(f"/retention/clean/cj/{lid}", TOK)
    assert "정리 잡이 꺼져 있다" in html and "지우기 확인으로" not in html


def test_unknown_place_is_404(place, monkeypatch):
    lid = _ready(place)
    monkeypatch.setattr(retention, "places", lambda errors=None: [])
    code, html = page.handle_get(f"/retention/clean/cj/{lid}", TOK)
    assert code == 404 and "이 자리는 지금 대장에 없다" in html
    assert page.handle_get("/retention/cleaned/77", TOK)[0] == 404


def test_confirm_page_is_short_and_has_one_danger_button(place):
    lid = _ready(place)
    code, html = console.handle_confirm("retention-clean", TOK, {"key": "cj", "list": lid, "skip": "1"})
    assert code == 200 and "99개 · " in html and "를 지운다" in html and "뺀 것" in html and "이름1" in html
    assert "되돌릴 수 없다" in html and len(_rows(html)) == 0
    danger = list(DANGER.finditer(html))
    assert len(danger) == 1 and html.index("목록으로") < danger[0].start()
    assert f'action="{ui.url("/op")}?name=retention-clean&amp;key=cj&amp;list={lid}"' in html
    for k, v in (("confirm", "1"), ("token", TOK), ("skip", "1")):
        assert f'<input type="hidden" name="{k}" value="{v}">' in html


def test_refused_apply_redraws_the_confirm_with_a_band(place, monkeypatch):
    lid = _ready(place)
    monkeypatch.setattr(console, "_read_token", lambda: TOK)
    monkeypatch.setattr(rc, "lock_free", lambda path: False)
    code, html = console.handle_op(TOK, "retention-clean", {"key": "cj", "list": lid, "skip": ""}, True)
    assert code == 409 and "정리 잡이 도는 중이다" in html
    assert re.search(r"<button(?=[^>]*\bdisabled\b)[^>]*\bdanger\b", html)


def test_record_page_done_counts_add_up(place):
    lid = _ready(place)
    rc.op_apply("cj", lid, (1,))
    rc.run_apply(1)
    _c, html = page.handle_get("/retention/cleaned/1", TOK)
    assert "98개 · " in html and "지움" in html and "본 목록 100개 = 지움 98 + 이미 없음 1 + 뺌 1" in html


def test_record_page_cut_says_unknown(place):
    lid = _ready(place)
    rc.op_apply("cj", lid, ())
    rc.append({"no": 1, "kind": "item", "key": "k0", "result": "removed", "why": "", "bytes": 1})
    _c, html = page.handle_get("/retention/cleaned/1", TOK)
    assert "결과 모름" in html and "중간에 멈" in html


def test_console_serves_the_two_subtrees(place, monkeypatch):
    from helpers import LiveConsole
    lid = _ready(place)
    monkeypatch.setattr(console, "_read_token", lambda: TOK)
    with LiveConsole() as c:
        assert c.get(f"/retention/clean/cj/{lid}")[0] == 200
        assert c.get("/retention/cleaned/9")[0] == 404


# ── 브리프 밖에 더한 지킴 시험(이슈 #20485 6-2 Task 6) ────────────────────────

def test_used_list_redirects_to_its_record(place):
    lid = _ready(place)
    rc.op_apply("cj", lid, ())
    assert page.handle_get(f"/retention/clean/cj/{lid}", TOK) == (302, "/retention/cleaned/1")


def test_second_press_409_links_to_the_record(place, monkeypatch):
    lid = _ready(place)
    monkeypatch.setattr(console, "_read_token", lambda: TOK)
    rc.op_apply("cj", lid, ())
    code, html = console.handle_op(TOK, "retention-clean", {"key": "cj", "list": lid, "skip": ""}, True)
    assert code == 409 and "이 목록은 이미 썼다" in html
    assert f'href="{ui.url("/retention/cleaned/1")}"' in html
    assert re.search(r"<button(?=[^>]*\bdisabled\b)[^>]*\bdanger\b", html)


def test_race_refusal_after_precheck_redraws_the_confirm(place, monkeypatch):
    lid = _ready(place)
    monkeypatch.setattr(console, "_read_token", lambda: TOK)
    monkeypatch.setattr(rc, "op_apply", lambda key, list, skip: ("뺀 뒤 지울 것이 없다", 1))
    code, html = console.handle_op(TOK, "retention-clean", {"key": "cj", "list": lid, "skip": ""}, True)
    assert code == 409 and "뺀 뒤 지울 것이 없다" in html and "를 지운다" in html


def test_spawn_failures_read_as_failed_and_blocked_not_unknown(place, monkeypatch):
    monkeypatch.setattr(rc, "SPAWN", lambda argv, unit: (False, "rc=1: 없음"))
    path, _c = rc.op_plan("cj")
    _code, html = page.handle_get(path, TOK)
    assert "재기가 끝나지 않고 멈췄다" in html and "재기 유닛을 못 띄웠다" in html and 'data-pact="rc-replan"' in html
    monkeypatch.setattr(rc, "SPAWN", lambda argv, unit: (True, ""))
    lid = _ready(place)
    monkeypatch.setattr(rc, "SPAWN", lambda argv, unit: (False, "rc=1: 없음"))
    rc.op_apply("cj", lid, ())
    _code, html = page.handle_get("/retention/cleaned/1", TOK)
    assert "아무것도 지우지 않았다" in html and "지우기 유닛을 못 띄웠다" in html and "결과 모름" not in html


def test_running_record_refreshes(place, monkeypatch):
    lid = _ready(place)
    rc.op_apply("cj", lid, ())
    monkeypatch.setattr(rc, "unit_alive", lambda unit: True)
    rc.append({"no": 1, "kind": "item", "key": "k0", "result": "removed", "why": "", "bytes": 1})
    _c, html = page.handle_get("/retention/cleaned/1", TOK)
    assert 'name="wd-refresh" content="2"' in html and "지우는 중 1 / 100" in html


def test_zero_list_has_no_table_and_no_confirm(place, monkeypatch):
    def empty(now, horizon=None, budget_sec=None, progress=None):
        return {"criteria": ["기준"], "exact": [], "todo": [], "over": {"n": 0, "bytes": 0}, "kept": [],
                "kept_counts": {"기준 나이 안": 7}, "early": {"n": 0, "bytes": None, "by_horizon": {"n": 0, "bytes": 0}},
                "unseen": 0, "blocked": ""}
    place[0]["clean"]["plan"] = empty
    lid = _ready(place)
    _c, html = page.handle_get(f"/retention/clean/cj/{lid}", TOK)
    assert "check_circle_outline" in html and "기준 나이 안 7개" in html
    assert "<thead>" not in html and "지우기 확인으로" not in html


def test_other_retention_addresses_are_404():
    assert page.handle_get("/retention/clean/cj", TOK)[0] == 404
    assert page.handle_get("/retention/cleaned/x1", TOK)[0] == 404
    assert page.handle_get("/retention/whatever", TOK)[0] == 404


@pytest.mark.parametrize("nbytes", [None, 0])
def test_unmeasured_early_bytes_show_no_size(place, nbytes):
    """기준 나이 전 크기 — 임시 폴더 실행기는 못 잰 값을 None, 세션 폴더 실행기는 0 으로 낸다. 둘 다 크기 글을 빼고 「0B」를 내지 않는다."""
    orig = place[0]["clean"]["plan"]

    def plan(now, horizon=None, budget_sec=None, progress=None):
        doc = orig(now, horizon=horizon, budget_sec=budget_sec, progress=progress)
        return {**doc, "early": {"n": 3, "bytes": nbytes, "by_horizon": {"n": 0, "bytes": 0}}}
    place[0]["clean"]["plan"] = plan
    lid = _ready(place)
    _c, html = page.handle_get(f"/retention/clean/cj/{lid}", TOK)
    line = html.split("기준 나이 전 — 지우지 않는다", 1)[1].split("</p>", 1)[0]
    assert "3개." in line and "0B" not in line
