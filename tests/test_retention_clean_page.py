"""보관 현황 비우기 화면(이슈 #20485 6-2) — 목록·확인·기록·404."""
import json
import pathlib
import re

import pytest

import console
import retention
import retention_clean as rc
import retention_clean_page as page
import retention_clean_states as states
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
