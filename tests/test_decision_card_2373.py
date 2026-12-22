"""이슈 #2373 — 판 밖 등록 결정의 수치 칸과 결정 카드 배경 줄 나눔."""
import json

import decisions
import tracker

# 12-04 실제 결정(2348.1)의 배경 — 「—」 없이 마침표로 이은 세 문장
_BG_2348 = ("#2344 가 18:04 에 머지됐지만 이 이슈의 재개 발사가 「산 세션 8ccb854f」 가드에 launch-blocked 로 막혔고"
            " 재시도가 없었다. 원인은 관제소 발사 구조(batch.resume_on_merge 대기자 길에 등록 세션 예외 없음)라 이 판"
            "(대화 목록 화면) 밖이다. 위임 처분은 오늘 상한 15건에 닿아 거절됐다")

_METRIC = "수치: 크기 S · 고칠 자리 2곳 · 안 하면 머지 순서를 잘못 읽는다(하루 1번)(실측, 11-30~12-04 로그 5건)"

_REG = (f"{tracker.DECISION_PREFIX} [판 밖 등록] 머지 큐 요약이 보류 행을 건너뛴다 — 당기기 판 리뷰 중 봤다."
        f" 고치면 「지금 처리」 판정까지 바뀌어 이 판 밖이다 — {_METRIC}"
        " — 1) 이 판에서 이어서 고친다 — 이 판에 요약 순서 수정이 더해진다"
        " 2) 후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다 — 이 판이 머지되면 S 수리 세션이 뜬다"
        " 3) 후속 이슈로 등록만 해 둔다 — 사람이 띄워야 뜬다"
        " 4) 기록만 남긴다 — 리포트에만 남는다 · 기본값(답 없으면): 2 · 화면 판과 섞지 않는다")


def _row(text):
    d = tracker.parse_decision(text)
    return {"id": 7, "issue_id": 1, "seq": 1, "body": text, "title": d["title"],
            "options": json.dumps(d["options"], ensure_ascii=False), "default_opt": d["default_opt"],
            "default_note": d["default_note"], "deferred_at": None}


# ── 배경 줄 나눔 ──────────────────────────────────────────────────────────

def test_bg_lines_split_on_sentence_end():
    assert decisions.bg_lines(_BG_2348) == [
        "#2344 가 18:04 에 머지됐지만 이 이슈의 재개 발사가 「산 세션 8ccb854f」 가드에 launch-blocked 로 막혔고 재시도가 없었다.",
        "원인은 관제소 발사 구조(batch.resume_on_merge 대기자 길에 등록 세션 예외 없음)라 이 판(대화 목록 화면) 밖이다.",
        "위임 처분은 오늘 상한 15건에 닿아 거절됐다",
    ]


def test_bg_lines_split_on_dash_but_not_inside_brackets():
    t = "리뷰 중 봤다 — 고칠 곳은 「a — b」 사이(c — d)다 — 이 판 밖이다"
    assert decisions.bg_lines(t) == ["리뷰 중 봤다", "고칠 곳은 「a — b」 사이(c — d)다", "이 판 밖이다"]


def test_bg_lines_keeps_dots_inside_words_and_parens():
    t = "고칠 자리는 web/flow.js refreshList(이 판 밖이다. 크기 S)다. 버전 1.5 에서 봤다"
    assert decisions.bg_lines(t) == ["고칠 자리는 web/flow.js refreshList(이 판 밖이다. 크기 S)다.", "버전 1.5 에서 봤다"]


def test_bg_lines_single_sentence_is_one_line():
    assert decisions.bg_lines("문서는 여기 있다") == ["문서는 여기 있다"]
    assert decisions.bg_lines("") == []


# ── 수치 칸 ───────────────────────────────────────────────────────────────

def test_reg_metrics_parses_and_strips():
    mt, rest = decisions.reg_metrics(f"리뷰 중 봤다 — {_METRIC}")
    assert mt == {"size": "S", "spots": 2, "impact": "머지 순서를 잘못 읽는다(하루 1번)", "basis": "실측",
                  "why": "11-30~12-04 로그 5건"}
    assert rest == "리뷰 중 봤다"


def test_reg_metrics_estimate_without_reason_and_mid_text():
    mt, rest = decisions.reg_metrics("앞 글 · 수치: 크기 M · 고칠 자리 4곳 · 안 하면 드물게 헛알림(추정) · 뒤 글")
    assert (mt["size"], mt["spots"], mt["basis"], mt["why"]) == ("M", 4, "추정", "")
    assert rest == "앞 글 뒤 글"


def test_reg_metrics_absent():
    assert decisions.reg_metrics(_BG_2348) == (None, _BG_2348)
    # 칸이 하나라도 빠지면 수치로 읽지 않는다 — 반쪽 수치를 머리에 내지 않는다
    assert decisions.reg_metrics("수치: 크기 S · 안 하면 헛알림(실측)")[0] is None


def test_model_carries_metrics_and_background_without_them():
    m = decisions.decision_model(_row(_REG))
    assert m["metrics"]["size"] == "S" and m["metrics"]["spots"] == 2
    assert "수치:" not in m["pre"]
    assert m["pre"].startswith("당기기 판 리뷰 중 봤다.")
    assert m["proposal"]["opt"] == 2       # 수치 칸이 보기·기본값 읽기를 흔들지 않는다
    assert len(m["opts"]) == 4 and m["opts"][0].startswith("이 판에서 이어서")


def test_card_shows_metric_line_under_title_and_listed_background():
    row = _row(_REG)
    h = decisions._open_row("tok", row, decisions.decision_model(row), af="", dk="", kept="")
    head_end = h.index("</div>", h.index('class="dec-h"'))
    assert h.index('<p class="regm">') == head_end + len("</div>")       # 제목 줄 바로 아래 — 접힌 카드에서도 보인다
    assert '<span class="dtag rsz">크기 S</span>' in h and "고칠 자리 2곳" in h
    assert '<span class="dtag meas">실측</span>' in h and "(11-30~12-04 로그 5건)" in h
    assert '<ul class="bgl"><li>당기기 판 리뷰 중 봤다.</li><li>고치면' in h
    assert "수치: 크기" not in h.split('class="srcd"')[0]                # 원문 접이 밖에는 수치 칸 글이 남지 않는다


def test_card_without_metrics_unchanged_head():
    row = _row(f"{tracker.DECISION_PREFIX} 옛 결정 — {_BG_2348} — 1) 가 — 된다 2) 나 — 안 된다 · 기본값(답 없으면): 1 · 이유")
    h = decisions._open_row("tok", row, decisions.decision_model(row), af="", dk="", kept="")
    assert 'class="regm"' not in h
    assert h.count("<li>") >= 3


# ── 검사기 — 판 밖 등록은 수치 칸이 있어야 올라간다 ─────────────────────────

def test_lint_rejects_register_without_metrics():
    old = _REG.replace(f" — {_METRIC}", "")
    probs = decisions.lint_decision(old)
    assert len(probs) == 1 and probs[0].startswith("수치: 판 밖 등록 결정은")
    assert "issue-ask --register" in probs[0]
    assert decisions.lint_decision(_REG) == []


def test_lint_metrics_only_for_register_title():
    plain = _REG.replace("[판 밖 등록] ", "").replace(f" — {_METRIC}", "")
    assert decisions.lint_decision(plain) == []
    # 배경에 「[판 밖 등록]」 이 나와도 제목 머리표가 아니면 묻지 않는다
    mention = plain.replace("당기기 판 리뷰 중 봤다.", "[판 밖 등록] 결정 둘을 본 뒤 봤다.")
    assert decisions.lint_decision(mention) == []


def test_lint_message_points_to_issue_ask():
    assert "issue-ask --help" in decisions.lint_message(["x"])


# ── 칸별 등록(issue-ask) ──────────────────────────────────────────────────

_ASK = dict(title="머지 큐 요약 카드가 맨 앞 보류 행을 건너뛴다",
            bg=["당기기 판 리뷰 중 봤다.", "고치면 「지금 처리」 판정까지 바뀌어 — 아니, 이 판 밖이다"],
            opts=["이 판에서 이어서 고친다 => 이 판에 요약 순서 수정이 더해진다",
                  "후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다 => 이 판이 머지되면 S 수리 세션이 뜬다",
                  "기록만 남긴다 => 리포트에만 남는다"],
            pick=2, why="화면 판과 섞지 않는다",
            register={"size": "S", "spots": 1, "impact": "보류 행이 있을 때마다 다음 차례를 잘못 읽는다",
                      "basis": "실측", "why": "12-04 큐 로그 3번"})


def _ask(**kw):
    return decisions.compose_decision(**{**_ASK, **kw})


def test_compose_round_trips_to_card():
    text, hints = _ask(bg=["당기기 판 리뷰 중 봤다.", "고치면 「지금 처리」 판정까지 바뀌어 이 판 밖이다"])
    assert hints == [] and text.startswith("[결정 필요] [판 밖 등록] 머지 큐 요약 카드가")
    m = decisions.decision_model(_row(text))
    assert decisions.bg_lines(m["pre"]) == ["당기기 판 리뷰 중 봤다.", "고치면 「지금 처리」 판정까지 바뀌어 이 판 밖이다"]
    assert m["metrics"] == {"size": "S", "spots": 1, "impact": "보류 행이 있을 때마다 다음 차례를 잘못 읽는다",
                            "basis": "실측", "why": "12-04 큐 로그 3번"}
    assert m["proposal"]["opt"] == 2 and len(m["opts"]) == 3
    assert decisions.lint_decision(text) == []


def test_compose_wait_puts_reason_on_pick_and_no_default():
    text, hints = _ask(register=None, wait=True, bg=["눈으로 볼 화면이라 답을 기다린다"])
    assert hints == []
    d = tracker.parse_decision(text)
    assert d["default_opt"] is None and d["options"][1].endswith("(권장, 화면 판과 섞지 않는다)")
    assert text.endswith("기본값(답 없으면): 없음 — 기다린다")


def test_compose_hints_name_the_flag():
    _t, hints = _ask()                     # 둘째 --bg 의 「 — 」
    assert hints == ["--bg 2번째: 「 — 」 가 있어 카드에서 두 줄로 갈린다 — 쉼표로 바꾸거나 --bg 를 둘로 나눈다"]
    text, hints = _ask(bg=["리뷰 중 봤다. 판 밖이다"])
    assert text == "" and hints[0].startswith("--bg 1번째: 되읽으니 배경이 2줄로 갈린다")
    _t, hints = _ask(bg=["리뷰 중 봤다"], opts=["고친다 => 1) 단계와 2) 단계가 더해진다", "둔다 => 그대로다"])
    assert any(h.startswith("--opt 1번째: 되읽으니") for h in hints), hints
    _t, hints = _ask(bg=["리뷰 중 봤다"], title="요약 카드 · 보류 행")
    assert hints[0].startswith("--title: 「—」·「·」 가 있다")
    _t, hints = _ask(bg=["리뷰 중 봤다"], register={**_ASK["register"], "impact": "자주 틀린다(실측)", "basis": "감"})
    assert [h.split(":")[0] for h in hints] == ["--impact", "--basis"]


def test_issue_ask_cli_dry_run_and_hints(capsys, monkeypatch):
    import os
    import runpy
    import pytest
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-ask")
    base = ["issue-ask", "7", "--title", "배포 순서", "--bg", "배포 리뷰 중에 순서가 어긋난 것을 봤다", "--opt", "가 => 된다",
            "--opt", "나 => 안 된다", "--pick", "1", "--why", "싸다", "--note", "알아 둘 것 한 줄", "--dry-run"]
    # 토큰이 없으면 목적 물려받기(#2416)를 건너뛰고 조립만 보인다 — 환경 토큰이 있어도 진짜 콘솔을 읽지 않게 뗀다
    monkeypatch.delenv("WATCHDOG_TOKEN", raising=False)
    monkeypatch.setattr("sys.argv", base)
    runpy.run_path(path, run_name="__main__")
    out = capsys.readouterr().out.splitlines()
    assert out == ["[결정 필요] 배포 순서 — 배포 리뷰 중에 순서가 어긋난 것을 봤다 — 1) 가 — 된다 2) 나 — 안 된다 · 기본값(답 없으면): 1 · 싸다",
                   "알릴 말: 알아 둘 것 한 줄"]
    monkeypatch.setattr("sys.argv", base[:-1] + ["--size", "S", "--dry-run"])
    with pytest.raises(SystemExit) as e:
        runpy.run_path(path, run_name="__main__")
    assert "--register: 수치 칸" in str(e.value)


def test_taught_issue_ask_examples_compose_without_hints():
    """스킬 ⑤ 가 가르치는 `issue-ask` 예시가 힌트 없이 조립되고 검사기를 지난다 — 예시가 틀리면 세션이 그대로 따라 친다."""
    import os
    import re
    import runpy
    import shlex
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    mod = runpy.run_path(os.path.join(root, "bin", "issue-ask"))
    with open(os.path.join(root, "claude-plugin", "skills", "session-report", "SKILL.md"), encoding="utf-8") as f:
        skill = f.read()
    cmds = [re.sub(r"\\\n\s*", " ", m) for m in re.findall(r"^watchdog issue-ask <이슈번호> (?:[^\n]*\\\n)*[^\n]*", skill, re.M)]
    assert len(cmds) >= 2, cmds
    for c in cmds:
        argv = [a.replace("<이슈번호>", "7") for a in shlex.split(c)][2:]
        a = mod["parse_args"](argv)
        text, hints, _notes = mod["build"](a)
        assert hints == [] and text, (c, hints)
        assert decisions.lint_decision(text, approve=a.approve or "") == []      # 승인 카드는 그 종류로만 통과한다(이슈 #20611)


# ── 리뷰 반영(머지 전 code-reviewer) ────────────────────────────────────────

def test_lint_does_not_count_metric_as_background():
    """수치 칸 글만으로 배경 10자 하한을 넘기지 않는다 — 배경 없는 판 밖 등록은 「배경」으로 거절된다."""
    t = (f"{tracker.DECISION_PREFIX} [판 밖 등록] 요약 카드 — {_METRIC}"
         " — 1) 고친다 — 더해진다 2) 둔다 — 그대로다 · 기본값(답 없으면): 1 · 싸다")
    probs = decisions.lint_decision(t)
    assert any(p.startswith("배경:") for p in probs), probs
    assert not any(p.startswith("수치:") for p in probs), probs
    assert decisions.lint_decision(_REG) == []        # 배경이 있는 판 밖 등록은 그대로 지난다


def test_decision_panel_shows_metric_line():
    """`/now` 결정 패널도 배경에서 뗀 수치 칸을 한 줄로 다시 그린다 — 안 그리면 수치가 그 화면에서 사라진다."""
    import decision_panel
    row = _row(_REG)
    h = decision_panel._what(row, decisions.decision_model(row), 1, [])
    assert "크기 S · 고칠 자리 2곳 · 안 하면 머지 순서를 잘못 읽는다" in h
    assert "(실측, 11-30~12-04 로그 5건)" in h


def test_issue_ask_accepts_markdown_in_background():
    """배경 줄의 백틱은 화면이 벗겨 그린다 — 되읽기 대조도 벗긴 글끼리 대서 거절하지 않는다."""
    import os
    import runpy
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    mod = runpy.run_path(os.path.join(root, "bin", "issue-ask"))
    argv = ["7", "--title", "끊기 API 가 로그인 없이 불린다", "--bg", "시험 중 `/api/stop` 이 토큰 없이 200 을 냈다.",
            "--opt", "고친다 => 인증 검사가 더해진다", "--opt", "둔다 => 그대로다", "--pick", "1", "--why", "싸다"]
    text, hints, _notes = mod["build"](mod["_parser"]().parse_args(argv))
    assert hints == [] and text, hints
