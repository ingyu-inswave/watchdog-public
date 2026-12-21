"""이슈 #2416 — 결정만 보고 고른다: 배경 줄 나눔, 이슈 목적 한 줄, 볼 것 링크, 이슈 안 이름 거절."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess

import pytest

import config
import decision_panel
import decisions
import tracker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 12-06 실제 결정(2403.5) — 옛 꼴(목적·볼 것 칸 없음), 배경 다섯 줄이 ` — ` 로 이어진 한 줄이다
OLD_2403 = (
    "[결정 필요] 판 3 합격선, 덧붙임 ③④ 중 무엇을 넣나 — 판 2(공유 결정 판 사진 줄과 기록 그림 줄)는 머지 큐 2194 에서 "
    "게이트를 돌고 있다. — 판 2 독립 확인이 남긴 폰 390 정보 면 기록의 「+3」 칸 잘림은 어느 보기든 이 판에서 고친다. — "
    "묶음 ③은 대화 결정 카드의 「제안대로 n건」, 다 답하면 이어 발사 스위치, 「다음 결정 #번호」다. — 묶음 ④는 20장·300MB "
    "상한 미리 알림과 HEIC 칸, 끌어 놓기, 긴 캡처 폭 맞춤, 카드 숫자 키, 새로 고침 뒤 그림 보존이다. — 시안과 판단표가 이미 "
    "있어 다시 그리지 않고 넣을 만큼만 정한다. — 1) ③만 넣는다 — +3 잘림과 대화 카드 ③ 셋을 고쳐 폰 390·데스크톱 1280 으로 "
    "실측하고, ④는 이슈 밖으로 두고 이 판으로 이슈를 닫는다 (권장, ③은 대화에서 결정을 다 답하고 다음으로 넘어가는 흐름을 "
    "닫는 몫이고, ④는 20장 상한·HEIC·데스크톱 끌어 놓기처럼 드물게 닿는 가장자리라 빼도 답하기가 선다) 2) ③④ 다 넣는다 — "
    "판이 커져 한 세션을 넘길 수 있고 회차를 이어 붙여 끝까지 간다 3) ④만 넣는다 — 대화 카드는 지금대로 두고 그림 손맛 "
    "다섯을 넣는다 4) +3 잘림만 고치고 이슈를 닫는다 — ③④ 모두 하지 않는다 · 기본값(답 없으면): 없음 — 기다린다")

_ASK = dict(title="대화 결정 카드 마무리 범위", goal="결정 카드 한 장만 보고 답하게 한다",
            bg=["사진 줄 변경이 머지 게이트를 돌고 있다.", "시안과 판단표가 이미 있어 다시 그리지 않는다"],
            see=["판단표 => /issues/2403/report/3", "시안 => https://ops.example/code/watchdog/main/blob/a.html"],
            opts=["대화 카드 손맛 셋만 넣는다 => 폰 390 으로 재고 이슈를 닫는다",
                  "그림 손맛 다섯까지 넣는다 => 한 세션을 넘겨 회차를 잇는다"],
            pick=1, why="답하고 넘어가는 흐름을 먼저 닫는다", wait=True)


def _row(text, **kw):
    d = tracker.parse_decision(text)
    row = {"id": 5, "issue_id": 2403, "seq": 5, "body": text, "title": d["title"],
           "options": json.dumps(d["options"], ensure_ascii=False), "default_opt": d["default_opt"],
           "default_note": d["default_note"], "deferred_at": None, "log_id": None, "state": "open",
           "created": "2026-12-06T10:00:00"}
    row.update(kw)
    return row


def _ask(**kw):
    return decisions.compose_decision(**{**_ASK, **kw})


def _composed():
    text, hints = _ask()
    assert hints == [] and text, hints
    return text


# ── 저장 꼴 떼어 내기 ─────────────────────────────────────────────────────

def test_ctx_fields_lifts_goal_and_see():
    goal, see, rest = decisions.ctx_fields(
        "목적: 한 장만 보고 답한다 — 배경 한 줄이다. — 볼 것: 판단표 /issues/1/report/2 — 볼 것: 시안 사본 https://h/x.html")
    assert goal == "한 장만 보고 답한다"
    assert see == [("판단표", "/issues/1/report/2"), ("시안 사본", "https://h/x.html")]
    assert decisions.bg_lines(rest) == ["배경 한 줄이다."]


def test_ctx_fields_splits_several_links_on_one_see_line():
    """한 「볼 것」 줄에 라벨·주소가 여럿이면 주소마다 링크 하나(이슈 #20252) — #20223 결정 20223.8 배경 그대로의 꼴. 지금까지는 앞
    주소들이 라벨 글이 되어 끝 주소(결정서) 하나로 가는 링크 하나로 뭉쳤다."""
    plan = "https://console.example/show/bf063cb9d2e009163881c44d2feef049/2026-12-10-periodic-jobs-20223-pan1-plan.md"
    mock = "https://console.example/show/f73e8e0c45a1904325447d910092bde2/"
    dec = mock + "decisions.md"
    raw = f"목적: 배치 화면이 자리로 묶인다 — 배경이다. — 볼 것: 계획서 {plan} 시안 3회차 {mock} 결정서 {dec}"
    _goal, see, rest = decisions.ctx_fields(raw)
    assert see == [("계획서", plan), ("시안 3회차", mock), ("결정서", dec)]
    assert decisions.bg_lines(rest) == ["배경이다."]
    h = decisions.ctx_html({"see": see})
    assert h.count("<li>") == 3 and f'href="{plan}"' in h and "<span>계획서</span>" in h and plan not in h.split("<span>")[2]
    # 라벨 없는 주소는 주소 글이 라벨, 줄 가운데 쉼표는 주소가 아니다, 관제소 경로도 가른다
    assert decisions.ctx_fields(f"볼 것: {plan} {mock}")[1] == [(plan, plan), (mock, mock)]
    assert decisions.ctx_fields(f"볼 것: 계획서 {plan}, 판단표 /issues/1/report/2")[1] == \
        [("계획서", plan), ("판단표", "/issues/1/report/2")]
    assert decisions.ctx_fields(f"볼 것: 계획서 {plan}. 시안 {mock}")[1] == [("계획서", plan), ("시안", mock)]   # 마침표도 주소가 아니다
    # 「/batch」 처럼 `/` 하나뿐인 라벨 낱말은 줄 가운데서 주소로 떼지 않는다 — 한 링크 그대로
    assert decisions.ctx_fields(f"볼 것: /batch 화면 {mock}")[1] == [("/batch 화면", mock)]


def test_ctx_fields_leaves_old_background_untouched():
    pre = "판 2 는 게이트를 돈다. 시안이 있다 — 볼 것이 없다"
    assert decisions.ctx_fields(pre) == ("", [], pre)
    # 주소가 아닌 끝 낱말·바깥 `//` 주소는 볼 것으로 읽지 않는다 — 배경 줄로 남는다
    assert decisions.ctx_fields("볼 것: 판단표 아직 없음")[1] == []
    assert decisions.ctx_fields("볼 것: 남의 것 //evil.example/x")[1] == []


def test_model_carries_goal_and_see_and_old_model_unchanged():
    m = decisions.decision_model(_row(_composed()))
    assert m["goal"] == _ASK["goal"]
    assert m["see"] == [("판단표", "/issues/2403/report/3"),
                        ("시안", "https://ops.example/code/watchdog/main/blob/a.html")]
    assert decisions.bg_lines(m["pre"]) == _ASK["bg"]
    old = decisions.decision_model(_row(OLD_2403))
    assert old["goal"] == "" and old["see"] == []
    assert len(decisions.bg_lines(old["pre"])) == 5


# ── 화면 ─────────────────────────────────────────────────────────────────

def test_old_decision_background_splits_into_lines_in_sheet_and_card():
    row = _row(OLD_2403)
    m = decision_panel.model(row)
    sheet = decision_panel._what(row, m, 2403, [])
    card = decision_panel._card_pre(m)
    for h in (sheet, card):
        assert h.count("<li>") >= 5, h
        assert "이 이슈가 하려는 것" not in h and 'class="dsee"' not in h
        assert "나머지 2줄 펼치기" in h          # PRE_LINES(3줄)까지 보이고 나머지는 접는다
        assert h.index("<li>판 2(공유") < h.index("<details")
    assert "시안과 판단표가 이미 있어 다시 그리지 않고 넣을 만큼만 정한다.</li>" in card


def test_sheet_shows_goal_then_see_links_then_background_list(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    row = _row(_composed())
    m = decision_panel.model(row)
    h = decision_panel._what(row, m, 2403, [])
    assert '<span class="dgl">이 이슈가 하려는 것</span> 결정 카드 한 장만 보고 답하게 한다' in h
    assert '<a href="/wd/issues/2403/report/3" target="_blank" rel="noopener">' in h
    assert '<a href="https://ops.example/code/watchdog/main/blob/a.html" target="_blank" rel="noopener">' in h
    assert h.index("dgoal") < h.index("dsee") < h.index("<li>사진 줄 변경")
    assert "열기 — 새 탭" not in h          # 볼 것 링크가 섰으니 배경 첫 주소 링크는 겹쳐 내지 않는다
    assert "볼 것:" not in h and "목적:" not in h


def test_talk_card_shows_goal_see_and_lines():
    m = decision_panel.model(_row(_composed()))
    h = decision_panel._card_pre(m)
    assert h.startswith('<div class="dc-ctx"><p class="dgoal">')      # 볼 것이 둘이라 목적 글에 잇지 않는다(이슈 #20562)
    assert h.count('target="_blank"') == 2
    assert "<li>사진 줄 변경이 머지 게이트를 돌고 있다.</li><li>시안과 판단표가" in h


def test_issue_screen_card_shows_goal_and_see_under_head():
    row = _row(_composed())
    h = decisions.decision_area("tok", 2403, [row], on=False)
    assert "이 이슈가 하려는 것" in h and 'href="/issues/2403/report/3" target="_blank"' in h
    assert h.index("dec-t") < h.index("dgoal") < h.index("dsee")


def test_see_and_goal_text_is_escaped():
    m = {"goal": "<b>굵게</b>", "see": [('<img src=x onerror=1>', 'https://h/a?x="1"')]}
    h = decisions.ctx_html(m)
    assert "<b>" not in h and "<img" not in h and "&lt;img" in h
    assert 'href="https://h/a?x=&quot;1&quot;"' in h


def test_decisions_list_row_carries_goal_line():
    row = _row(_composed())
    h = decisions._decision_line(2403, [row], title="대화 결정 카드", word="답은 다음 회차가 읽는다",
                                 now=__import__("datetime").datetime(2026, 12, 6, 11, 0))
    assert '<span class="dl-goal">이 이슈가 하려는 것 · 결정 카드 한 장만 보고 답하게 한다</span>' in h
    old = decisions._decision_line(2403, [_row(OLD_2403)], title="x", word="w",
                                   now=__import__("datetime").datetime(2026, 12, 6, 11, 0))
    assert "dl-goal" not in old


# ── compose 거절과 통과 ────────────────────────────────────────────────────

def test_compose_passes_and_round_trips():
    text = _composed()
    assert " — 목적: 결정 카드 한 장만 보고 답하게 한다 — 사진 줄 변경" in text
    assert " — 볼 것: 판단표 /issues/2403/report/3 — 볼 것: 시안 https://" in text
    assert decisions.lint_decision(text) == []
    d = tracker.parse_decision(text)
    assert d["title"] == _ASK["title"] and len(d["options"]) == 2


def test_compose_rejects_inner_names_in_title_goal_and_options():
    _t, hints = _ask(title="판 3 합격선, 덧붙임 ③④ 중 무엇을 넣나")
    assert hints[0].startswith("--title: 「판 3」·「덧붙임 ③④」 은 이 이슈 안에서만 통하는 이름이다 — 그 판이 하는 일을")
    _t, hints = _ask(goal="묶음 4 를 넣는다")
    assert hints[0].startswith("--goal: 「묶음 4」 은 이 이슈 안에서만")
    _t, hints = _ask(opts=["③만 넣는다 => 이슈를 닫는다", "다 넣는다 => 머지 큐 2194 뒤로 간다"])
    assert [h.split(":")[0] for h in hints] == ["--opt 1번째", "--opt 2번째"], hints
    assert "「대화 카드 손맛 셋만 넣는다」" in hints[0] and "번호는 --bg 에 둔다" in hints[1]


def test_compose_does_not_check_background_for_inner_names():
    text, hints = _ask(bg=["판 2 는 머지 큐 2194 에서 게이트를 돈다.", "묶음 ③은 대화 카드 손맛 셋이다"])
    assert hints == [] and text


def test_compose_rejects_lookable_thing_without_see():
    _t, hints = _ask(see=[], bg=["시안과 판단표가 이미 있다"])
    assert hints == ['--see: 제목·배경이 「시안」 을 말하는데 볼 길이 없다 — 사람이 볼 것을 결정 안에 둔다 — '
                     '--see "<라벨> => <주소|저장소 안 파일 절대경로>"']
    # 배경에 주소가 있으면 지난다 — 보기 글은 보지 않는다
    text, hints = _ask(see=[], bg=["시안은 https://h/x.html 에 있다"])
    assert hints == [] and text
    text, hints = _ask(see=[], bg=["사진 줄이 게이트를 돈다"],
                       opts=["고친다 => 리포트에 관찰로만 남긴다", "둔다 => 그대로다"])
    assert hints == [] and text


def test_compose_rejects_first_decision_without_goal():
    _t, hints = _ask(goal="", require_goal=True)
    assert hints == ["--goal: 이 이슈 첫 결정이다 — --goal 로 이 이슈가 하려는 것을 한 문장으로 적는다"]
    text, hints = _ask(goal="")                 # 물려받기를 안 한 자리(직접 호출)는 목적 없이 조립한다
    assert hints == [] and "목적:" not in text


def test_compose_rejects_bad_see_and_two_sentence_goal():
    _t, hints = _ask(see=["판단표 => 어딘가"])
    assert hints[0].startswith("--see 1번째: 「어딘가」 은 주소가 아니다")
    _t, hints = _ask(see=["판단표만"])
    assert hints[0].startswith("--see 1번째: 「<라벨> => <주소>」 꼴이 아니다")
    _t, hints = _ask(goal="한 장만 보고 답한다. 과정을 외우지 않는다")
    assert any(h.startswith("--goal: 되읽으니 목적이") for h in hints), hints


# ── issue-ask: 물려받기·볼 것 경로 ─────────────────────────────────────────

def _load_ask():
    path = os.path.join(ROOT, "bin", "issue-ask")
    loader = importlib.machinery.SourceFileLoader("issue_ask_2416", path)
    spec = importlib.util.spec_from_loader("issue_ask_2416", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


_ARGV = ["issue-ask", "7", "--title", "배포 순서", "--bg", "배포 리뷰 중에 순서가 어긋난 것을 봤다",
         "--opt", "가 => 된다", "--opt", "나 => 안 된다", "--pick", "1", "--why", "싸다", "--dry-run"]


def _api(mod, monkeypatch, rows=None, fail=None):
    monkeypatch.setattr(mod, "cli_token", lambda: ("tok", "https://ops.example"))
    seen = []

    @contextlib.contextmanager
    def fake(name, path, **kw):
        seen.append(path)
        if fail:
            raise fail
        yield io.BytesIO(json.dumps(rows or []).encode("utf-8"))
    monkeypatch.setattr(mod, "cli_request", fake)
    return seen


def test_latest_goal_takes_newest_decision_with_goal():
    older = _row(_composed(), seq=1)
    newer_text, _h = _ask(goal="새 목적을 적는다")
    rows = [{**older, "options": json.loads(older["options"])},
            {**_row(newer_text, seq=3), "options": json.loads(_row(newer_text)["options"])},
            {**_row(OLD_2403, seq=4), "options": []}]
    assert decisions.latest_goal(rows) == "새 목적을 적는다"
    assert decisions.latest_goal([_row(OLD_2403)]) == ""


def test_issue_ask_inherits_goal_from_prior_decision(monkeypatch, capsys):
    mod = _load_ask()
    prior = _row(_composed(), seq=2)
    seen = _api(mod, monkeypatch, rows=[{**prior, "options": json.loads(prior["options"])}])
    mod.main(_ARGV)
    out, err = capsys.readouterr()
    assert seen == ["/api/decisions?issue=7"]
    assert out.splitlines()[0].startswith("[결정 필요] 배포 순서 — 목적: 결정 카드 한 장만 보고 답하게 한다 — 배포 리뷰")
    assert "목적은 앞 결정(2403.2)에서 물려받았다" in err


def test_issue_ask_rejects_first_decision_without_goal(monkeypatch):
    mod = _load_ask()
    _api(mod, monkeypatch, rows=[])
    with pytest.raises(SystemExit) as e:
        mod.main(_ARGV)
    assert "--goal: 이 이슈 첫 결정이다 — --goal 로 이 이슈가 하려는 것을 한 문장으로 적는다" in str(e.value)


def test_issue_ask_prior_decisions_without_goal_are_not_called_first(monkeypatch):
    """앞 결정이 있는데 목적 줄만 없으면 「첫 결정」이라 말하지 않는다(리뷰 7)."""
    mod = _load_ask()
    _api(mod, monkeypatch, rows=[{**_row(OLD_2403), "options": []}])
    with pytest.raises(SystemExit) as e:
        mod.main(_ARGV)
    msg = str(e.value)
    assert "--goal: 이 이슈의 앞 결정에 목적 줄이 없다 — --goal 로 이 이슈가 하려는 것을 한 문장으로 적는다" in msg
    assert "첫 결정" not in msg


def test_issue_ask_inherited_goal_with_inner_names_points_at_that_decision(monkeypatch):
    """물려받은 목적에 이슈 안 이름이 있으면 그 결정을 짚고 `--goal` 로 바꾸라고 한다(리뷰 7)."""
    mod = _load_ask()
    bad = "[결정 필요] 범위 — 목적: 판 3 을 닫는다 — 배경이 열 자를 넘는다 — 1) 가 — 된다 2) 나 — 안 된다 · 기본값(답 없으면): 1 · 싸다"
    _api(mod, monkeypatch, rows=[{**_row(bad, seq=4, issue_id=7), "options": [], "addr": "7.4"}])
    with pytest.raises(SystemExit) as e:
        mod.main(_ARGV)
    msg = str(e.value)
    assert "--goal: 물려받은 목적(결정 7.4)에 「판 3」 이 있다" in msg
    assert "--goal 로 풀어 쓴 목적을 주면 그것으로 바뀐다" in msg
    # --goal 을 주면 물려받지 않고 그것으로 바뀐다
    mod.main(_ARGV + ["--goal", "배포 순서를 바로잡는다"])


def test_goal_prefix_is_stripped_and_empty_prefix_still_inherits(monkeypatch, capsys):
    """「목적 : X」·「목적: X」 머리말은 떼고 조립한다(리뷰 6). 「목적:」 만 주면 빈 목적이라 물려받기로 간다."""
    for g in ("목적 : 배포 순서를 바로잡는다", "목적：배포 순서를 바로잡는다"):
        text, hints = _ask(goal=g)
        assert hints == [] and " — 목적: 배포 순서를 바로잡는다 — " in text and "목적: 목적" not in text
    mod = _load_ask()
    prior = _row(_composed(), seq=2)
    seen = _api(mod, monkeypatch, rows=[{**prior, "options": json.loads(prior["options"])}])
    mod.main(_ARGV + ["--goal", "목적:"])
    assert seen and " — 목적: 결정 카드 한 장만 보고 답하게 한다 — " in capsys.readouterr().out


def test_issue_ask_dry_run_composes_when_console_unreachable(monkeypatch, capsys):
    import urllib.error
    mod = _load_ask()
    _api(mod, monkeypatch, fail=urllib.error.URLError("refused"))
    mod.main(_ARGV)
    out, err = capsys.readouterr()
    assert out.splitlines()[0].startswith("[결정 필요] 배포 순서 — 배포 리뷰")
    assert "물려받기를 건너뛰었다" in err
    # 올릴 때는 닿지 못하면 멈춘다 — 목적 없이 올리지 않는다
    with pytest.raises(SystemExit) as e:
        mod.main(_ARGV[:-1])
    assert "앞 결정을 읽지 못했다" in str(e.value)


def test_issue_ask_goal_flag_skips_inheritance(monkeypatch, capsys):
    mod = _load_ask()
    seen = _api(mod, monkeypatch)
    mod.main(_ARGV + ["--goal", "배포 순서를 바로잡는다"])
    assert seen == [] and " — 목적: 배포 순서를 바로잡는다 — " in capsys.readouterr().out


def _git(cwd, *a):
    subprocess.run(("git", "-C", cwd) + a, check=True, capture_output=True)


def test_issue_ask_see_path_becomes_code_view_url(tmp_path, monkeypatch, capsys):
    r = tmp_path / "myrepo"
    r.mkdir()
    _git(str(r), "init", "-q", "-b", "main")
    _git(str(r), "config", "user.email", "t@t")
    _git(str(r), "config", "user.name", "t")
    (r / "plan.md").write_text("# 계획\n", encoding="utf-8")
    _git(str(r), "add", "-A")
    _git(str(r), "commit", "-qm", "init")
    monkeypatch.setattr(config, "MERGE_REPOS", {"mine": {"path": str(r)}})
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example:8097")
    mod = _load_ask()
    _api(mod, monkeypatch)
    mod.main(_ARGV + ["--goal", "배포 순서를 바로잡는다", "--see", f"계획서 => {r / 'plan.md'}:1"])
    out = capsys.readouterr().out
    assert " — 볼 것: 계획서 http://ops.example:8097/code/mine/main/blob/plan.md#L1 — " in out
    with pytest.raises(SystemExit) as e:
        mod.main(_ARGV + ["--goal", "배포 순서를 바로잡는다", "--see", f"계획서 => {tmp_path / 'nope.md'}"])
    assert "--see 1번째" in str(e.value) and "없는 파일이다" in str(e.value)


def test_issue_ask_see_path_line_and_anchor(tmp_path, monkeypatch):
    """`<절대경로>:<줄>` 은 `#L<줄>`, `<절대경로>#<닻>` 은 `#<닻>` 이 붙은 주소가 된다(이슈 #20571)."""
    r = tmp_path / "myrepo"
    r.mkdir()
    _git(str(r), "init", "-q", "-b", "main")
    _git(str(r), "config", "user.email", "t@t")
    _git(str(r), "config", "user.name", "t")
    (r / "plan.md").write_text("# 계획\n\n## 여섯 종류\n", encoding="utf-8")
    _git(str(r), "add", "-A")
    _git(str(r), "commit", "-qm", "init")
    monkeypatch.setattr(config, "MERGE_REPOS", {"mine": {"path": str(r)}})
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example:8097")
    mod = _load_ask()
    base = "http://ops.example:8097/code/mine/main/blob/plan.md"
    out, hints, _w = mod.see_items([f"줄 => {r / 'plan.md'}:3", f"절 => {r / 'plan.md'}#여섯-종류",
                                    f"없음 => {r / 'nope.md'}:3"])
    assert out == [f"줄 => {base}#L3", f"절 => {base}#여섯-종류"]
    assert len(hints) == 1 and hints[0].startswith("--see 3번째") and "없는 파일이다" in hints[0]



# ── 리뷰 반영 ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", ["결정 판 3줄 문턱", "묶음 2개를 하나로", "머지 큐 2건이 밀렸다", "공유 판 2단 배치",
                                  "영역별 묶음 5건으로 등록", "첫 판 3개를 띄운다", "끊긴 판 8건", "판 38건", "덧붙임 3개"])
def test_counting_words_are_not_inner_names(text):
    """번호 뒤에 세는 말이 오면 수다 — 이름으로 거절하지 않는다(리뷰 1)."""
    assert decisions.inner_names(text) == []
    _t, hints = _ask(title=text)
    assert not any("이 이슈 안에서만" in h for h in hints), hints


@pytest.mark.parametrize("text,name", [("판 3 합격선", "판 3"), ("판 2 는 게이트를 돈다", "판 2"), ("묶음 ③ 만", "묶음 ③"),
                                       ("머지 큐 2194 에서 돈다", "머지 큐 2194"), ("덧붙임 3 을 넣는다", "덧붙임 3")])
def test_inner_names_still_rejected(text, name):
    assert [f for _k, f, _x in decisions.inner_names(text)] == [name]


@pytest.mark.parametrize("word", ["inspect 로 확인했다", "planner 가 정했다", "explanation 을 붙였다", "respect 한다"])
def test_see_words_need_whole_spec_or_plan(word):
    """`spec`·`plan` 은 낱말일 때만 볼 것을 말한다(리뷰 2)."""
    text, hints = _ask(see=[], bg=[f"배경은 {word}"])
    assert hints == [] and text


@pytest.mark.parametrize("word", ["spec 을 고쳤다", "plan 승인이 남았다", "spec.md 를 고쳤다", "Plan 을 고쳤다"])
def test_see_words_spec_plan_still_trigger(word):
    _t, hints = _ask(see=[], bg=[f"배경은 {word}"])
    assert hints and hints[0].startswith("--see: 제목·배경이")


def test_goal_and_see_do_not_count_toward_background_floor():
    """목적·볼 것 칸만으로 배경 10자 하한을 넘기지 않는다 — compose 도 issue-log 한 줄 검사도(리뷰 3)."""
    _t, hints = _ask(bg=["짧다"], see=[])
    assert any(h.startswith("검사기: 배경:") for h in hints), hints
    line = ("[결정 필요] 범위 — 목적: 결정 카드 한 장만 보고 답하게 한다 — 1) 가 — 된다 2) 나 — 안 된다"
            " · 기본값(답 없으면): 1 · 싸다")
    assert any(p.startswith("배경:") for p in decisions.lint_decision(line))
    line2 = line.replace(" — 1)", " — 볼 것: 판단표 https://h/x.html — 1)")
    assert any(p.startswith("배경:") for p in decisions.lint_decision(line2))
    ok = line.replace(" — 1)", " — 배경이 열 자를 넉넉히 넘는다 — 1)")
    assert decisions.lint_decision(ok) == []


def test_see_label_is_not_linkified_inside_the_link():
    """라벨에 주소가 있어도 링크 안에 <a> 를 겹쳐 만들지 않는다(리뷰 4)."""
    h = decisions.ctx_html({"goal": "", "see": [("https://h/x.html 사본", "https://h/x.html")]})
    assert h.count("<a ") == 1


def test_goal_only_lifted_from_first_segment():
    """「목적:」 은 배경 첫 칸일 때만 목적이다 — 뒤의 것은 배경 글로 남는다(리뷰 5)."""
    goal, _see, rest = decisions.ctx_fields("배경 한 줄이다. — 목적: 뒤에 쓴 말")
    assert goal == "" and decisions.bg_lines(rest) == ["배경 한 줄이다.", "목적: 뒤에 쓴 말"]


def test_old_background_with_newlines_splits_per_line():
    """옛 배경에 든 진짜 줄바꿈도 줄마다 한 칸이다(리뷰 8)."""
    m = {"pre": "첫 줄이다\n둘째 줄이다\n셋째 줄 — 넷째 줄", "metrics": None, "memo": "", "goal": "", "see": []}
    card = decision_panel._card_pre(m)
    assert card.count("<li>") == 4 and "<li>첫 줄이다</li>" in card
    sheet = decision_panel._what({"id": 1, "log_id": None, "body": ""}, m, 1, [])
    assert sheet.count("<li>") == 4


def test_wait_why_is_checked_for_inner_names():
    """`--wait` 의 이유는 카드에 「(권장, …)」 로 선다 — 보기와 같은 잣대로 거절한다(리뷰 9)."""
    _t, hints = _ask(why="판 3 을 먼저 닫는다")
    assert any(h.startswith("--why: 「판 3」 은 이 이슈 안에서만") for h in hints), hints


def test_docs_teach_goal_and_see():
    """판 밖 등록 거절문(diff-report)·구성요소 표가 `--goal`·`--see` 를 가르친다(리뷰 10)."""
    spec = importlib.util.spec_from_file_location("diff_report_2416", os.path.join(ROOT, "diff-report", "diff_report.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with pytest.raises(SystemExit) as e:
        mod.check_next_register_asks([("판 밖", "[판 밖 등록] 끊기 API 등록 여부")])
    assert "--goal" in str(e.value.code) and "--see" in str(e.value.code)
    with open(os.path.join(ROOT, "docs", "components.md"), encoding="utf-8") as f:
        row = next(ln for ln in f if ln.startswith("| `bin/issue-ask` |"))
    assert "`--goal`" in row and "`--see" in row


# ── 배경·메모·보기 속 주소는 결정 페이지처럼 새 창 링크(이슈 #20005) ──────────────

_URL_20005 = "http://dev.example:8185/esq/ui/dev/preview.html?w2xPath=/setting/account.xml"


def test_talk_card_and_sheet_link_bare_urls_in_background_memo_and_options():
    text = ("[결정 필요] 계정 화면 시안 고르기 — 목적: 계정 화면을 정한다 — 시안은 " + _URL_20005 + " 에 떠 있다. — "
            "두 안 중 하나를 고른다. — 1) 가 안 — 표가 된다 " + _URL_20005 + " 참고 2) 나 안 — 카드가 된다 "
            "(권장, " + _URL_20005 + " 처럼 폰에서 읽기 쉽다) · 기본값(답 없으면): 2 · " + _URL_20005 + " 그대로")
    row = _row(text)
    m = decision_panel.model(row)
    link = f'<a href="{_URL_20005}" target="_blank" rel="noopener">'
    card = decision_panel._card_pre(m)
    assert f"<li>시안은 {link}" in card                              # 배경 줄
    assert f"제안 메모: {link}" in card                              # 제안 메모
    opts = [o for q in m["qs"] for o in q["opts"]]
    talk = "".join(decision_panel._card_opt("o5", o) for o in opts)
    sheet = "".join(decision_panel._opt_html("o5", o) for o in opts)
    for h in (talk, sheet):
        assert h.count(link) == 2, h                                 # 보기 머리 속, 권하는 이유 속
        assert f'data-head="가 안 — 표가 된다 {_URL_20005} 참고"' in h   # 속성은 글자 그대로
    assert f"<li>시안은 {link}" in decision_panel._what(row, m, 2387, [])


def test_talk_card_does_not_link_javascript_scheme():
    m = decision_panel.model(_row(OLD_2403.replace("게이트를 돌고 있다.", "javascript:alert(1) 게이트를 돌고 있다.")))
    assert "javascript:alert(1)" in decision_panel._card_pre(m)
    assert 'href="javascript' not in decision_panel._card_pre(m)
