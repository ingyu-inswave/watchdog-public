"""보관 현황 비우기 화면(이슈 #20485 6-2) — 목록·확인·기록·404."""
import fcntl
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest

import console
import retention
import retention_clean as rc
import retention_clean_page as page
import retention_clean_states as states
import retention_hand_place as hand_place
import retention_page
import ui
from test_retention_clean import _ready, place  # noqa: F401 — fixture

TOK = "tok"
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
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


# ── 지우지 않고 다른 디스크로 옮기는 자리(이슈 #20588, 설계 14절) ────────────────

MOVE = {"clean_verb": "옮기기",
        "clean_to": {"name": "HDD", "root": f"{states.HDD}/자리", "days": 14, "min_days": 7}}
DAY = 86400


def test_delete_place_copy_unchanged(monkeypatch, tmp_path):
    """지우는 자리의 글은 옮기는 자리가 생기기 전 코드로 뜬 글과 같다. 지우는 자리의 글을 일부러 바꿨으면 그 파일의 그 줄을 고친다."""
    s = states.Scene(monkeypatch, tmp_path)
    got = states.copy_sheet(s, states.every_state(s))
    assert got.splitlines() == (FIXTURES / "retention_clean_delete_copy.txt").read_text(encoding="utf-8").splitlines()


def test_move_place_never_says_irreversible(monkeypatch, tmp_path):
    s = states.Scene(monkeypatch, tmp_path, **MOVE)
    html = states.markup(s, s.confirm(s.ready()))
    assert "되돌릴 수 없다" not in html and "report_problem" not in html and not DANGER.search(html)
    assert "<h1 tabindex=\"-1\" data-rc-first>4개 · 74.0GB 를 HDD 로 옮긴다</h1>" in html
    assert ("<b>지우지 않고 옮긴다 — 2027-01-04 까지 되찾을 수 있다</b>"
            "<p>원래 자리에는 링크가 남아 옛 경로로 그대로 열린다. 그날이 지나면 정리가 HDD 사본과 링크를 지운다. "
            "HDD 가 모자라면 그 전에 지울 수 있지만 2026-12-28 까지는 둔다.</p>"
            "<p>안에 든 git 워크트리는 옮기지 않고 걷는다. 브랜치는 저장소에 남는다.</p>") in html
    assert ("<dt>옮길 곳</dt><dd>/mnt/hdd/자리<br>디스크 /mnt/hdd 사용 57% · 430.0GB 남음에서 "
            "사용 65% · 356.0GB 남음으로(예상)</dd>") in html
    assert re.search(r'<button type="submit" class="btn sm">.*?shortcut.*? 4개 · 74\.0GB 옮기기</button>', html)
    assert "옮기기 직전에 항목마다" in html and "이번에 옮기지 않는다" in html
    assert "1개 — 이름1(다음 정리가 옮긴다)" in s.confirm(s.ready(), skip="1")


# 옮기는 자리에서도 「지운다」가 맞는 줄 — 보관 현황 안내, HDD 에 둔 날이 지난 뒤, 두 갈래를 함께 부르는 빈 꼴
_DELETE_OK = ("자리는 놓인 디스크마다 묶었다.", "원래 자리에 링크가 남고, 옮긴 뒤 14일이 지나면 지운다",
              "「지울 것 보기」·「옮길 것 보기」에서 비우면", "지우지 않고 옮긴다 — ", "원래 자리에는 링크가 남아",
              "그날이 지나면 정리가 HDD 사본과 링크를 지운다.",
              "큰 것부터 복사해 견준 뒤 원래 자리를 비운다. 지우기보다 오래 걸린다.")


def test_move_place_says_move_in_every_state(monkeypatch, tmp_path):
    s = states.Scene(monkeypatch, tmp_path, **MOVE)
    htmls = states.every_state(s)
    left = {(name, ln) for name, html in htmls.items() for ln in states.copy_lines(s, html)
            if re.search("지[우울운움웠워]|되돌릴|손댄", ln) and not ln.startswith(_DELETE_OK)}
    assert left == set()
    text = {name: " ".join(re.sub(r"<[^>]+>", " ", states.markup(s, h)).split()) for name, h in htmls.items()}
    for name, wants in {
        "보관 현황 · 기록 없음": (
            "옮길 것 보기 재 보기만 한다", "HDD 로 옮긴다 원래 자리에 링크가 남고, 옮긴 뒤 14일이 지나면 지운다",
            "확인을 거친 뒤다. 상한을 넘으면 알린다. 상한까지 앞당겨 비우는 자리는 그 자리 글에 적혀 있다. "
            "「옮길 것 보기」가 있는 자리는 지우지 않고 다른 디스크로 옮긴다.", "손으로 비운 기록",
            "에서 비우면 여기에 때·자리·개수·크기와 비운 목록이 남는다. 정리 잡이 비운 양은 자리마다"),
        "보관 현황 · 정리 잡 꺼짐": ("에서 켜면 「옮길 것 보기」가 선다",),
        "보관 현황 · 도는 중": ("오늘 15:24 손으로 1개 · 5.0GB 옮김", "옮기는 중 HDD 에 2027-01-04 까지", "비운 수",
                         "옮기기 전 사용 85%"),
        "보관 현황 · 기록 여럿": ("옮긴 것 없음", "옮기다 멈춤", "옮기지 않음 — 정리 잡이 도는 중",
                          "일부 못 옮김 HDD 에 2027-01-04 까지 · 못 옮김 1", "옮김 HDD 에 2027-01-04 까지 · 남김 1 — 이름2 · 뺌 1"),
        "목록 · 재는 중": ("보관 자리 — 옮길 것", "아직 아무것도 옮기지 않았다."),
        "목록 · 선 목록": (
            "옮길 것 4 개", "정리가 같은 기준으로 옮긴다. 그때까지", "옮김 크기 이름 폴더 갈래 닫힌 지",
            "이번 목록 밖 2개 · 3.0GB — 옮기지 않는다.", "옮기기 확인으로 다음 화면에서 한 번 더 확인한다. 칸을 끈 항목은 이번에 옮기지 않는다.",
            "쓰는 중이라 옮기지 않는다.", "기준 나이 전 — 옮기지 않는다", "2개는 못 봤다 — 이번 목록 밖이고 옮기지 않는다"),
        "목록 · 10분 지남": ("이 목록으로는 옮기지 않는다", "다시 재서 본 뒤 옮긴다.", "이 목록으로는 옮길 수 없다"),
        "목록 · 재기 시간 상한": ("아무것도 옮기지 않았다.",),
        "목록 · 이미 씀, 번호 없음": ("보관 현황의 「손으로 비운 기록」에서 찾는다.",),
        "목록 · 정리 잡 꺼짐": ("이 자리는 지금 옮기지 않는다",),
        "확인 · 모두 뺌": ("뺀 뒤 옮길 것이 없다 아무것도 옮기지 않았다.",),
        "확인 · 목록 없음": ("옮길 목록이 없다", "shortcut 옮기기"),
        "확인 · 이미 씀": ("그 기록 보기 — 손으로 옮긴 기록 1번",),
        "기록 · 도는 중": ("보관 자리 — 옮기는 중", "손으로 옮긴 기록 1번", "옮기는 중 1 / 4",
                      "큰 것부터 복사해 견준 뒤 원래 자리를 비운다. 지우기보다 오래 걸린다. 화면을 닫아도 계속되고"),
        "기록 · 중간에 멈춤": ("까지 옮긴 것이 확실하다", "옮기던 일이 끝 기록 없이", "옮기다 멈췄다 — 결과 모름. 원본이나 온전한 사본 가운데 "
                         "하나는 남아 있고, 다음 정리가 이어서 옮긴다.", "HDD 에 2027-01-04 까지 있다"),
        "기록 · 끝남": ("보관 자리 — 옮긴 결과", "끝남 1개 · 5.0GB 옮김 · 1개 남김", "옮긴 뒤 잰 값", "= 옮김 1 + 이미 없음 1 + 남김 1 + 뺌 1",
                    "(다음 정리가 옮긴다)", "HDD 에 2027-01-04 까지 있다 — 그때까지 원래 경로로 그대로 열린다",
                    "지울 수 있지만 2026-12-28 까지는 둔다.", "더 둘 것은 표의 「옮긴 곳」 폴더를",
                    "결과 · 옮긴 곳", "옮김 /mnt/hdd/자리/k0.20261221-152610/data"),
        "기록 · 일부 실패": ("일부 못 옮김", "를 못 옮겼다 — 나머지 3개 · 15.0GB 는 옮겼다", "못 옮긴 것은 표 맨 위에 까닭과 함께 있다. "
                       "원본이나 온전한 사본 가운데 하나는 남아 있다. 관제소는 관리자 권한(sudo)으로 옮기지 않는다.", "못 옮김 — 권한이 없다"),
        "기록 · 물러섬": ("보관 자리 — 옮기지 않음", "정리 잡이 도는 중이라 아무것도 옮기지 않았다", "둘이 한 자리를 함께 옮기지 않게"),
        "기록 · 막힘, 0개": ("아무것도 옮기지 않았다",),
        "기록 · 막힘, 일부 한 뒤": ("옮기다 멈췄다 — 1개 · 5.0GB 는 옮겼다", "HDD 에 2027-01-04 까지 있다"),
    }.items():
        for want in wants:
            assert want in text[name], f"{name}: {want}\n{text[name]}"
    assert "까지 있다" not in text["기록 · 물러섬"] and "까지 있다" not in text["기록 · 막힘, 0개"]


def test_move_record_notice_follows_the_calendar(monkeypatch, tmp_path):
    s = states.Scene(monkeypatch, tmp_path, **MOVE)
    no = s.apply()
    on_min, past_min = s.record(no, states.NOW + 7 * DAY), s.record(no, states.NOW + 8 * DAY)
    assert "2026-12-28 까지는 둔다" in on_min and "이미 지웠을 수도 있다" not in on_min
    assert ("HDD 가 모자라 이미 지웠을 수도 있다 — 경로가 안 열리면 지운 것이다." in past_min
            and "까지는 둔다" not in past_min and "2027-01-04 까지 있다" in past_min)
    assert "2027-01-04 까지 있다" in s.record(no, states.NOW + 14 * DAY)
    over = s.record(no, states.NOW + 15 * DAY)
    assert "HDD 에 두는 날이 2027-01-04 로 끝났다 — 경로가 안 열리면 정리가 사본과 링크를 지운 것이다" in over
    assert "까지 있다" not in over and "더 둘 것은" not in over
    assert "HDD 에 2027-01-04 까지" in s.ledger_page(states.NOW + 14 * DAY)
    assert "HDD 에 둔 날 끝남(2027-01-04)" in s.ledger_page(states.NOW + 15 * DAY)


def test_old_records_keep_their_words_when_the_place_changes(monkeypatch, tmp_path):
    """기록의 말은 그때 줄이 정한다 — 자리가 옮기기에서 지우기로 바뀌거나 사라져도, 두 칸이 없는 옛 줄도 그대로다."""
    s = states.Scene(monkeypatch, tmp_path, **MOVE)
    no = s.apply()
    s.place.update(clean_verb="지우기", clean_to=None)
    assert "손으로 옮긴 기록" in s.record(no) and "2027-01-04 까지 있다" in s.record(no)
    html = s.ledger_page()
    assert "손으로 비운 기록" in html and "지울 것 보기</button>" in html and "다른 디스크로 옮긴다" not in html
    rc.append({"no": 9, "kind": "start", "at": "2026-12-21T15:00:00", "key": "cj", "items": [{"key": "a", "bytes": 1}]})
    rc.append({"no": 9, "kind": "item", "key": "a", "result": "removed", "why": "", "bytes": 1})
    assert "손으로 지운 기록 9번" in s.record(9) and "까지 지운 것이 확실하다" in s.record(9)


@pytest.mark.parametrize("to", [None, "HDD", [], {}, {"name": "HDD"}, {**MOVE["clean_to"], "days": "14"},
                                {**MOVE["clean_to"], "days": 10 ** 12}, {**MOVE["clean_to"], "min_days": None}])
def test_damaged_clean_to_does_not_break_the_pages(monkeypatch, tmp_path, to):
    s = states.Scene(monkeypatch, tmp_path, **MOVE)
    html = s.confirm(s.edit(s.ready(), clean_to=to))
    assert "4개 · 74.0GB 를 옮긴다" in html and "되돌릴 수 없다" not in html and "지우지 않고 옮긴다" in html
    assert "까지 되찾을" not in html
    assert "<p>HDD 사본은 정해진 날이 지나면 정리가 지운다.</p>" in html          # 깨진 칸이어도 사본이 지워진다는 약속은 말한다
    assert "그날이 지나면" not in html
    no = s.apply()
    lines = [json.loads(ln) for ln in open(rc.log_path(), encoding="utf-8")]
    with open(rc.log_path(), "w", encoding="utf-8") as f:
        f.writelines(json.dumps({**ln, "clean_to": to} if ln["kind"] == "start" else ln) + "\n" for ln in lines)
    assert "끝남 4개 · 20.0GB 옮김" in s.record(no) and "까지 있다" not in s.record(no)
    assert "옮김" in s.ledger_page()


def test_move_target_on_the_same_disk_shows_no_second_disk_line(monkeypatch, tmp_path):
    """HDD 가 안 붙어 있으면 옮길 곳의 마운트가 이 자리와 같게 읽힌다 — 그 전후 글은 HDD 의 것이 아니다."""
    s = states.Scene(monkeypatch, tmp_path, clean_verb="옮기기", clean_to={**MOVE["clean_to"], "root": "/mnt/안붙음/자리"})
    assert "<dt>옮길 곳</dt><dd>/mnt/안붙음/자리</dd>" in s.confirm(s.ready())


def test_move_refusal_reasons_say_move(monkeypatch, tmp_path):
    s = states.Scene(monkeypatch, tmp_path, **MOVE)

    def full(*_a, **_k):
        raise OSError(28, "자리 없음")
    lid = s.ready()
    with monkeypatch.context() as m:
        m.setattr(rc, "append", full)
        assert rc.op_apply("cj", lid, ()) == ("기록을 남길 수 없어 옮기지 않는다 — 자리 없음", 1)
    with monkeypatch.context() as m:
        m.setattr(rc, "write_list", full)
        assert rc.op_apply("cj", lid, ()) == ("목록을 못 바꿔 옮기지 않는다 — 자리 없음", 1)
    assert rc.read_record(1)["end"]["blocked"] == "목록을 못 바꿔 옮기지 않았다: 자리 없음"
    with monkeypatch.context() as m:
        m.setattr(rc, "log_path", lambda: str(tmp_path))
        assert rc.precheck_apply("cj", lid, ()).startswith("기록을 남길 수 없어 옮기지 않는다 — ")
    monkeypatch.setattr(rc, "SPAWN", lambda argv, unit: (False, "rc=1"))
    rc.op_apply("cj", lid, ())
    assert rc.read_record(2)["end"]["blocked"] == "옮기기 유닛을 못 띄웠다: rc=1"


# ── 잰 뒤 자리의 방식이 바뀌면 거절한다 — 사람이 확인한 글과 실행기가 하는 일이 갈라지지 않게 ──────────

CHANGED = rc.CHANGED_WHY


@pytest.mark.parametrize("spec,after", [
    (MOVE, {"clean_verb": "지우기", "clean_to": None}),                                              # 옮기기 → 지우기
    ({}, MOVE),                                                                                       # 지우기 → 옮기기
    (MOVE, {"clean_to": {**MOVE["clean_to"], "days": 30}}),                                           # 두는 날 바뀜
    (MOVE, {"clean_to": {**MOVE["clean_to"], "root": f"{states.HDD}/다른곳"}}),                      # 받는 곳 바뀜
])
def test_precheck_refuses_when_the_place_way_changed_after_listing(monkeypatch, tmp_path, spec, after):
    s = states.Scene(monkeypatch, tmp_path, **spec)
    lid = s.ready()
    assert rc.precheck_apply("cj", lid, ()) == ""
    s.place.update(after)
    assert rc.precheck_apply("cj", lid, ()) == CHANGED
    html = s.confirm(lid)
    assert CHANGED in html and "rc-replan" in html and "disabled" in html     # 다시 재기 단추가 서고 위험 단추는 잠긴다
    assert rc.op_apply("cj", lid, ())[1] == 0                                   # 직접 부르는 길은 run_apply 가 막는다
    rc.run_apply(1)
    end = rc.read_record(1)["end"]
    assert end["blocked"] == CHANGED and end["counts"]["removed"] == 0


def test_old_list_without_the_verb_fields_passes_on_a_deleting_place(monkeypatch, tmp_path):
    s = states.Scene(monkeypatch, tmp_path)
    lid = s.ready()
    doc = rc.read_list(lid)
    doc.pop("clean_verb"), doc.pop("clean_to")
    rc.write_list(doc)
    assert rc.precheck_apply("cj", lid, ()) == ""
    no = int(rc.op_apply("cj", lid, ())[0].rsplit("/", 1)[1])
    lines = [json.loads(ln) for ln in open(rc.log_path(), encoding="utf-8")]
    with open(rc.log_path(), "w", encoding="utf-8") as f:   # 두 칸이 없는 옛 시작 줄
        f.writelines(json.dumps({k: v for k, v in ln.items() if k not in ("clean_verb", "clean_to")}) + "\n" for ln in lines)
    rc.run_apply(no)
    assert rc.read_record(no)["end"]["blocked"] == "" and rc.read_record(no)["counts"]["removed"] == 4


def test_old_list_without_the_verb_fields_is_refused_when_the_place_now_moves(monkeypatch, tmp_path):
    s = states.Scene(monkeypatch, tmp_path)
    lid = s.ready()
    doc = rc.read_list(lid)
    doc.pop("clean_verb"), doc.pop("clean_to")
    rc.write_list(doc)
    s.place.update(MOVE)
    assert rc.precheck_apply("cj", lid, ()) == CHANGED


def test_record_table_names_the_folder_column_only_when_moving(monkeypatch, tmp_path):
    """옮기는 기록은 아이디 칸 머리가 「폴더」, 지우는 기록은 옛 바이트 그대로 「id」다(목록 화면 표 30번과 같은 규칙)."""
    for spec, head, other in ((MOVE, "<th>폴더</th>", "<th>id</th>"), ({}, "<th>id</th>", "<th>폴더</th>")):
        s = states.Scene(monkeypatch, tmp_path, **spec)
        html = s.record(s.apply())
        assert f"<th>이름</th>{head}<th>결과" in html and other not in html


# ── 손 자리가 아닌 자리는 그대로다(이슈 #20846) ────────────────────────────────

PIN = FIXTURES / "retention_clean_delete_markup.json"


def test_job_places_render_byte_for_byte_as_before(monkeypatch, tmp_path):
    """정리 잡이 있는 자리의 몸통(`states.markup`)과 두 CSS 의 지문. 일부러 화면을 바꿨으면 `WD_REPIN=1` 로 이 시험을 돌려 다시 뜬다."""
    s = states.Scene(monkeypatch, tmp_path)
    every = states.every_state(s)
    got = {name: hashlib.sha256(states.markup(s, h).encode()).hexdigest()[:16] for name, h in every.items()}
    got["CSS 비우기"] = hashlib.sha256(page.CSS.encode()).hexdigest()[:16]
    got["CSS 보관 현황"] = hashlib.sha256(retention_page.CSS.encode()).hexdigest()[:16]
    assert all(h.count("<style>") == every["목록 · 선 목록"].count("<style>") for n, h in every.items() if n.startswith("목록"))
    if os.environ.get("WD_REPIN"):
        PIN.write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    assert got == json.loads(PIN.read_text(encoding="utf-8"))


# ── 사람이 고를 때만 지우는 자리(이슈 #20846) ──────────────────────────────────

BANNED = ("정리 잡", "기다리면", "다음 정리")


@pytest.fixture
def hand(monkeypatch, tmp_path):
    return hand_place.setup(monkeypatch, tmp_path)


def _body(html):
    """화면 글 — 껍데기·CSS·스크립트를 뺀 본문(제목 포함)."""
    title = re.search(r"<title>(.*?)</title>", html)
    html = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
    i = html.index('<div class="rc')
    return (title.group(1) if title else "") + html[i:html.index("<script", i)]


def _text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", _body(html)).split())


def _list(lid):
    return page.handle_get(f"/retention/clean/vm/{lid}", TOK)[1]


def _confirm(lid, **params):
    return page.confirm_page(TOK, {"key": "vm", "list": lid, **params})


def _record(no):
    return page.handle_get(f"/retention/cleaned/{no}", TOK)[1]


def _danger_locked(html):
    buttons = re.findall(r'<button[^>]*class="btn[^"]*\bdanger\b[^>]*>', html)
    assert len(buttons) == 1
    return " disabled" in buttons[0]


def test_hand_list_starts_with_nothing_picked(hand):
    html = _list(hand_place.ready())
    text = _text(html)
    assert "가상 PC 디스크 — 지울 것 고르기" in html
    assert len(_rows(html)) == 2 and len(re.findall(r'<input type="checkbox"[^>]*aria-label="지움', html)) == 2
    assert not re.search(r'<input type="checkbox"[^>]*\bchecked\b', html)
    assert '<input type="hidden" name="skip" value="0,1">' in html
    assert re.search(r'<button type="submit" class="btn rc-go" data-rc-go[^>]*\bdisabled>고른 것 지우기 확인으로</button>', html)
    for s in ("지울 수 있는 것 2개 · 46.9GB", "가상 PC 1개, 디스크 3개", "여기 서는 것은 " + hand_place.CRITERIA,
              "안 고르면 그대로 남는다. 관제소가 저절로 지우지 않는다.",
              "사용 83% · 323.1GB 남음. 모두 지우면 사용 81% · 370.0GB 남음(예상)",
              "지울 줄의 칸을 켜면 눌린다. 안 고른 것은 그대로 남는다.",
              "가상 PC win11-studio-t2003 · 디스크 t2003-os 27.2GB · 디스크 t2003a 4.2GB", "디스크 t1866 15.5GB", hand_place.NOTE,
              "닫힌 지", "36일", "지금은 고를 수 없는 것 2개 · 47.6GB", "다른 가상 PC 가 이 디스크 위에 서 있다 — t2663"):
        assert s in text, s
    assert "<th>id</th>" not in html and 'data-needs="0"' in html


def test_hand_row_with_a_missing_need_cannot_be_picked(hand):
    plan = hand_place.plan_of()
    plan["todo"][0]["needs"] = ["목록에 없는 것"]                      # #2003 이 못 고르면 #1866 도 못 고른다
    hand[2]["plan"] = plan
    html = _list(hand_place.ready())
    assert len(re.findall(r'<input type="checkbox"[^>]*\bdisabled\b', html)) == 2
    assert "지울 수 있는 것 0개" in _text(html)


def test_hand_confirm_names_the_picks_and_the_rest(hand):
    lid = hand_place.ready()
    html = _confirm(lid, skip="1")
    text = _text(html)
    assert not _danger_locked(html) and '<input type="hidden" name="skip" value="1">' in html
    assert "1개 · 31.4GB 를 지운다" in text and "안 고른 것 1개 — 그대로 남는다" in text
    assert "고른 것 #2003 스튜디오 시험 가상 PC win11-studio-t2003 · 디스크 t2003-os 27.2GB" in text
    assert "되돌릴 수 없다. 휴지통을 거치지 않고 바로 지운다. " + hand_place.HAND["lost"] in text
    html = _confirm(lid, skip="none")
    assert not _danger_locked(html) and '<input type="hidden" name="skip" value="none">' in html
    assert "2개 · 46.9GB 를 지운다" in _text(html)


def test_hand_confirm_without_skip_locks_the_button(hand):
    lid = hand_place.ready()
    for params in ({}, {"skip": ""}, {"skip": "0,1"}, {"skip": "7"}, {"skip": "x"}):
        html = _confirm(lid, **params)
        assert _danger_locked(html), params
        assert "0개 · 0B 를 지운다" in _text(html), params
    assert _danger_locked(_confirm(lid, skip="0")) and rc.HAND_NEEDS in _confirm(lid, skip="0")


def test_hand_pick_over_http(hand, monkeypatch):
    """콘솔은 빈 값을 버린다 — 주소와 폼에서 「모두 고름」이 살아남고, 값 없는 누름은 아무것도 못 지우는가."""
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: TOK)
    lid = hand_place.ready()
    with LiveConsole() as c:
        for q in ("", "&skip=", "&skip=0,1"):
            assert _danger_locked(c.get(f"/confirm?name=retention-clean&key=vm&list={lid}{q}")[1]), q
        assert not _danger_locked(c.get(f"/confirm?name=retention-clean&key=vm&list={lid}&skip=none")[1])
        for form in ({"confirm": "1"}, {"confirm": "1", "skip": ""}, {"confirm": "1", "skip": "0"}):
            assert c.post(f"/op?name=retention-clean&key=vm&list={lid}", form, token=TOK)[0] == 409, form
        assert len(hand[1]["spawn"]) == 1 and rc.read_record(1) is None          # 재기 하나뿐이다
        code, loc, _b = c.post(f"/op?name=retention-clean&key=vm&list={lid}", {"confirm": "1", "skip": "none"}, token=TOK)
    assert code == 303 and loc.endswith("/retention/cleaned/1")
    assert [i["key"] for i in rc.read_record(1)["start"]["items"]] == ["t2003", "t1866"]


def _hand_every_page(monkeypatch, tmp_path, hand):
    """손 자리의 화면 상태 모두 → {이름: html}."""
    state = hand[2]

    def ready(**kw):
        state["plan"] = hand_place.plan_of(**kw)
        return hand_place.ready()

    def done(skip, results=None, res=None):
        state["results"], state["res"] = results or {}, res or {}
        no = int(rc.op_apply("vm", ready(), skip)[0].rsplit("/", 1)[1])
        rc.run_apply(no)
        return no

    every = rc.parse_skip("none")
    out = {"재는 중": _list(rc.op_plan("vm")[0].rsplit("/", 1)[1]), "선 목록": _list(ready())}
    lid = ready()
    rc.write_list({**rc.read_list(lid), "ready_at": rc.read_list(lid)["ready_at"] - 601})
    out["10분 지남"], out["확인 10분 지남"] = _list(lid), _confirm(lid, skip="1")
    out["0개"] = _list(ready(todo=[]))
    out["재기 막힘"] = _list(ready(blocked="libvirt 를 못 읽었다"))
    out["넘침과 못 봄"] = _list(ready(over={"n": 3, "bytes": 10 ** 9}, unseen=2, kept_counts={"켜져 있다": 1},
                                  early={"n": 1, "bytes": 10 ** 9, "by_horizon": {"n": 1, "bytes": 10 ** 9}}))
    lid = ready()
    rc.write_list({**rc.read_list(lid), "status": "failed", "err": "까닭"})
    out["재기 멈춤"] = _list(lid)
    lid = ready()
    out["확인"], out["확인 모두"] = _confirm(lid, skip="1"), _confirm(lid, skip="none")
    out["확인 값 없음"], out["확인 함께"] = _confirm(lid), _confirm(lid, skip="0")
    out["확인 목록 없음"] = _confirm("vm-20261221-152400-ffff", skip="1")
    with open(tmp_path / "vm.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        out["확인 잠금"] = _confirm(lid, skip="1")
    no = int(rc.op_apply("vm", lid, (1,))[0].rsplit("/", 1)[1])
    out["확인 이미 씀"] = _confirm(lid, skip="1")
    monkeypatch.setattr(rc, "unit_alive", lambda unit: True)
    out["도는 중"] = _record(no)
    monkeypatch.setattr(rc, "unit_alive", lambda unit: False)
    out["중간에 멈춤"] = _record(no)
    out["끝남"] = _record(done((1,)))
    out["남김과 없음"] = _record(done(every, {"t2003": ("kept", "켜져 있다"), "t1866": ("gone", "벌써 없다")}))
    out["일부 실패"] = _record(done(every, {"t2003": ("failed", "지우지 못했다")}))
    out["물러섬"] = _record(done(every, {"t2003": ("", ""), "t1866": ("", "")}, {"busy": True}))
    out["막힘"] = _record(done(every, {"t2003": ("", ""), "t1866": ("", "")}, {"blocked": "이음을 못 읽었다"}))
    out["막힘, 일부 한 뒤"] = _record(done(every, {"t1866": ("", "")}, {"blocked": "이음을 못 읽었다"}))
    return out


def test_hand_pages_never_promise_a_sweep(hand, monkeypatch, tmp_path):
    every = _hand_every_page(monkeypatch, tmp_path, hand)
    for name, html in every.items():
        for word in BANNED:
            assert word not in _body(html), (name, word)
    said = {name: _text(html) for name, html in every.items()}
    assert "지워도 되는지 가릴 것을 못 읽어 멈췄다 — libvirt 를 못 읽었다" in said["재기 막힘"] and "아무것도 지우지 않았다." in said["재기 막힘"]
    assert "본 2개가 모두 남겨 둘 것이다" in said["0개"] and "기준에 닿으면 여기에 줄로 선다. 그때도 관제소가 저절로 지우지 않는다." in said["0개"]
    assert said["확인 잠금"].count("이 자리를 지우는 일이 이미 돌고 있어 아무것도 지우지 않았다") == 1
    assert "이 자리를 지우는 일이 이미 돌고 있어 아무것도 지우지 않았다" in said["물러섬"]
    assert "하나씩 지운다." in said["도는 중"] and "큰 것부터" not in said["도는 중"]
    assert "본 목록 2개 = 지움 1 + 안 고름 1" in said["끝남"]
    assert "안 고른 것 1개 — #1866 설치 시험(그대로 있다)" in said["끝남"]
    assert "남김 — 켜져 있다" in said["남김과 없음"] and "벌써 없다" not in said["남김과 없음"]
    assert "못 지운 것은 표 맨 위에 까닭과 함께 있다. 다시 재면 아직 남은 것이 목록에 선다." in said["일부 실패"]
    assert "sudo" not in said["일부 실패"]


def test_retention_rows_for_a_hand_place(hand, monkeypatch, tmp_path):
    html = retention_page.render(token=TOK)
    text = " ".join(re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", "", html, flags=re.S)).split())
    assert "name=retention-plan&amp;key=vm" in html and "지울 것 고르기</button>" in html and "재 보기만 한다" in text
    assert "고른 것만 지운다 관제소가 저절로 지우지 않는다." in text
    assert "「지울 것 고르기」가 있는 자리는 정리 잡이 없다. 고르고 확인한 것만 지운다." in text
    monkeypatch.setattr(retention, "places", lambda errors=None, known=None: [])
    assert "지울 것 고르기" not in retention_page.render(token=TOK)


def test_hand_record_rows_never_name_a_sweep():
    def row(start):
        return retention_page._rec_row({"no": 1, "state": "busy", "counts": {"skipped": 2}, "end": {},
                                        "start": {"key": "vm", "label": "자리", **start}}, 0, "개수")
    hand, job = row({"clean_hand": {"lost": "디스크"}}), row({})
    assert rc.HAND_BUSY in hand and "안 고름 2" in hand and "정리 잡" not in hand and "뺌" not in hand
    assert "정리 잡이 도는 중" in job and "뺌 2" in job and "안 고름" not in job


HAND_JS = r"""
const { chromium } = require(process.argv[2]);
const fs = require('fs');
(async () => {
  const b = await chromium.launch(), page = await b.newPage(), out = [];
  await page.setContent(fs.readFileSync(process.argv[3], 'utf8').replace(/<script[\s\S]*?<\/script>/g, ''));
  await page.addScriptTag({ path: process.argv[4] });
  const read = () => page.evaluate(() => ({
    skip: document.querySelector('input[name="skip"]').value, locked: document.querySelector('[data-rc-go]').disabled,
    label: document.querySelector('[data-rc-go]').textContent, why: document.querySelector('[data-rc-why]').textContent,
    disk: document.querySelector('[data-rc-disk]').textContent,
    on: [...document.querySelectorAll('tr.rc-row')].map((r) => r.hasAttribute('data-on')),
    need: [...document.querySelectorAll('tr.rc-row')].map((r) => r.hasAttribute('data-need')),
    off: document.querySelectorAll('tr[data-off]').length }));
  const box = (i) => page.locator('tr.rc-row input').nth(i);
  out.push(await read());
  await box(1).check(); out.push(await read());
  await box(0).check(); out.push(await read());
  await box(1).uncheck(); out.push(await read());
  await box(0).uncheck(); out.push(await read());
  console.log(JSON.stringify(out)); await b.close();
})();
"""

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_hand_script_keeps_the_rules(hand, tmp_path):
    (tmp_path / "list.html").write_text(_list(hand_place.ready()), encoding="utf-8")
    (tmp_path / "run.js").write_text(HAND_JS, encoding="utf-8")
    js = pathlib.Path(__file__).resolve().parent.parent / "web" / "retention_clean.js"
    r = subprocess.run(["node", str(tmp_path / "run.js"), PW, str(tmp_path / "list.html"), str(js)],
                       capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr
    none, under, both, over, again = json.loads(r.stdout)
    zero = "사용 83% · 323.1GB 남음. 모두 지우면 사용 81% · 370.0GB 남음(예상)"
    idle = "지울 줄의 칸을 켜면 눌린다. 안 고른 것은 그대로 남는다."
    ok = "다음 화면에서 한 번 더 확인한다. 안 고른 것은 그대로 남는다."
    assert none == {"skip": "0,1", "locked": True, "label": "고른 것 지우기 확인으로", "why": idle, "disk": zero,
                    "on": [False, False], "need": [False, False], "off": 0}
    assert again == none
    assert under["locked"] and under["why"] == "함께 골라야 하는 줄이 남았다 — 표시된 줄을 본다."
    assert under["skip"] == "0" and under["on"] == [False, True] and under["need"] == [True, False]
    assert both == {"skip": "none", "locked": False, "label": "2개 · 46.9GB 지우기 확인으로", "why": ok,
                    "disk": "사용 83% · 323.1GB 남음에서 사용 81% · 370.0GB 남음으로(예상)", "on": [True, True], "need": [False, False], "off": 0}
    assert not over["locked"] and over["label"] == "1개 · 31.4GB 지우기 확인으로" and over["skip"] == "1"
