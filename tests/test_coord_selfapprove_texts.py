"""#1963 판 3 Task 9 — 이슈 조정자가 새 조각을 스스로 승인하고 멈춘 조각을 묻지 않고 절단하는 글들.

계획을 한 번 승인받은 이슈 조정자는 합격선 안의 S·M 새 조각(`안k`)을 `coord-approve` 로 스스로 승인하고, 합격선
밖의 일은 위임 처분(`issue-dispose`)으로 넘긴다. 멈춘 조각은 묻지 않고 절단으로 닫는다. 결정으로 묻는 것은 그 길이
막힐 때(L·위험·관제소 거절, 남은 일을 가를 수 없음)뿐이다. 그래서 지시문의 「발견」·「멈춤」 줄은 자가 처리 명령을
결정 예시보다 앞에 둔다 — 순서가 거꾸로면 이슈 조정자가 예시부터 베껴 종전처럼 묻는다. 멈춤 사건 글
(`coord._report_stall`)도 같은 말을 해야 한다 — 우편으로 오는 사건 글과 지시문이 서로 다른 일을 시키면 안 된다.
"""
import ast
import importlib.machinery
import importlib.util
import inspect
import os
import re
import shlex
import textwrap

import config
import coord
import prompt_pieces

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _prompt():
    with open(coord.PROMPT_PATH, encoding="utf-8") as f:
        return prompt_pieces.fill_machine(prompt_pieces.fill(f.read()))   # 조정자가 받는 꼴(실행기가 채운다)


def _section(name):
    m = re.search(rf"^## {name}\n(.*?)^## ", _prompt(), re.M | re.S)
    assert m, f"「{name}」 절이 있어야 한다"
    return m.group(1)


def _line(section, head):
    hits = [ln for ln in _section(section).splitlines() if ln.startswith(head)]
    assert len(hits) == 1, f"「{section}」에 {head!r} 로 시작하는 줄이 하나 있어야 한다"
    return hits[0]


def _bin(name):
    path = os.path.join(WD, "bin", name)
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_") + "_selfapprove", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def test_finding_line_self_approves_before_it_asks(tmp_path):
    """「발견」 줄 — `coord-approve` 가 「새 조각 안k 승인」 결정 예시보다 앞이고, 그 명령은 진짜 CLI 파서가 읽는다.
    합격선 밖은 `issue-dispose` 의 등록만·기록만이고, 띄움은 보류 풀림 사건 뒤다."""
    line = _line("굴리기", "  - 발견 → ")
    bin_ = re.escape(config.CLI_BIN)
    approve = re.findall(rf"`({bin_}/coord-approve [^`]*)`", line)
    assert len(approve) == 1, approve
    assert line.index(approve[0]) < line.index("[결정 필요] 새 하위 이슈 안k 승인"), "자가 승인이 묻기보다 앞이어야 한다"
    assert line.index("issue-dispose") < line.index("[결정 필요] 새 하위 이슈 안k 승인")
    assert "보류 풀림 사건이 오면 띄운다" in line
    body = tmp_path / "frag.md"
    body.write_text("하위 이슈 설명\n", encoding="utf-8")
    fill = {"<N>": "1963", "안k": "안3", "<S|M>": "M"}
    # `<조각 설명.md>` 는 낱말 사이에 빈칸이 있는 자리표시(issue-new 줄과 같다) — 나누기 전에 경로로 채운다
    argv = [fill.get(a, a) for a in shlex.split(approve[0].replace("<하위 이슈 설명.md>", str(body)))[1:]]
    parsed = _bin("coord-approve").parse_args(argv)
    assert isinstance(parsed, tuple), parsed
    form, cid = parsed
    assert (cid, form["draft"], form["size"], form["title"]) == (1963, "안3", "M", "<하위 이슈 제목>"), form
    assert form["why"] == "<합격선 안인 까닭>" and form["body"] == "하위 이슈 설명\n", form
    # 아무 조각도 붙들지 않는 안k 도 다음 승인까지 미루지 않는다(옛 끝 문장이 남으면 두 지시가 갈린다)
    assert line.endswith("아무 하위 이슈도 붙들지 않는 `안k` 도 같다 — 합격선 안이면 지금 자가 승인하고, 묻는 경우면 지금 "
                         "묻는다.")
    assert "다음 승인 때 묻는다" not in line


def test_stall_line_closes_before_it_asks():
    """「멈춤」 줄 — `issue-close` 절단 명령이 「조각 #M 멈춤」 결정 예시보다 앞이다(묻지 않고 닫는 것이 먼저다)."""
    line = _line("굴리기", "  - 멈춤 → 「막힘」")
    assert "묻지 말고 " in line
    assert line.index("/bin/issue-close ") < line.index("[결정 필요] 하위 이슈 #M 멈춤"), "절단이 묻기보다 앞이어야 한다"
    assert "남은 일을 하위 이슈 로그·리포트로 가를 수 없을 때만 결정으로 묻는다" in line
    assert "1) 이면 위 명령으로 하위 이슈를 닫는다" in line


def test_role_prompt_no_longer_hands_a_stalled_fragment_to_the_human():
    """「하지 않는 것」 8행 — 멈춘 조각은 다시 띄우지 않고 절단해 남은 일을 넘긴다(사람에게 맡기지 않는다)."""
    line = _line("하지 않는 것", "- 하위 이슈 세션을 독촉하거나 정리하지 않는다.")
    assert line == "- 하위 이슈 세션을 독촉하거나 정리하지 않는다. 멈춘 하위 이슈를 다시 띄우지 않는다 — 절단하고 남은 일을 넘긴다."


def test_role_prompt_plan_section_points_new_drafts_at_self_approval():
    """「계획과 승인」 — 승인 전 금지 줄은 계획 승인 뒤 새로 나온 `안k` 를 자가 승인으로 돌리고, 끝 문장은 띄움이 보류
    풀림 사건 뒤라고 말한다."""
    sec = _section("계획과 승인")
    assert ("**승인 전에는 하위 이슈를 만들지도 띄우지도 않는다.** (계획 승인 뒤 새로 나온 `안k` 는 「발견」 줄의 자가 승인을 "
            "탄다.)") in sec
    assert ("계획을 한 번 승인받으면 하위 이슈마다 다시 묻지 않는다. 진행 중 나온 새 하위 이슈(`안k`)도 합격선 안이고 S·M 이면 아래 "
            "「발견」 줄대로 스스로 승인한다 — 띄움은 보류 풀림 사건 뒤다.") in sec


def test_role_prompt_event_list_has_the_release_event():
    """사건 목록에 보류 풀림 줄 — 풀린 자가 승인 조각은 이 사건 말고 띄울 계기가 없다."""
    line = _line("굴리기", "  - 보류 풀림 → ")
    assert line == ("  - 보류 풀림 → 자가 승인한 하위 이슈가 위임 처분 요약에 실렸다. 원장이 「대기」이고 의존이 풀렸으면 상한 "
                    "안에서 띄운다.")
    held = _line("굴리기", "  - 「위임 처분 요약 뒤에 풀린다」 → ")
    assert held == "  - 「위임 처분 요약 뒤에 풀린다」 → 자가 승인한 하위 이슈다. 보류 풀림 사건이 오면 다시 부른다."


def test_stall_event_text_says_close_without_asking():
    """`_report_stall` 이 우편에 쓰는 사건 글 — 지시문과 같은 말(묻지 말고 절단)을 한다."""
    fn = ast.parse(textwrap.dedent(inspect.getsource(coord._report_stall))).body[0]
    doc = fn.body[0].value if isinstance(fn.body[0], ast.Expr) else None
    lits = [n.value for n in ast.walk(fn) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n is not doc]
    joined = " ".join(lits)
    assert "묻지 말고 절단" in joined
    assert "결정으로 물어라" not in joined


def test_docs_teach_the_same_rule():
    """같은 규칙을 가르치는 문서 둘도 자가 승인·멈춤 자가 처리를 말한다 — 옛 「다음 승인 때 묻는다」·「멈춘 조각도 …
    결정으로 묻는다」가 남지 않는다. 「묶음 보고」라는 이름은 쓰지 않는다."""
    import html
    md = open(os.path.join(WD, "docs", "coordinator.md"), encoding="utf-8").read()
    texts = {"docs/coordinator.md": md}
    guide = os.path.join(WD, "docs", "coordinator-guide.html")
    if os.path.exists(guide):            # 발행본은 안내 HTML 을 뺀다(test_decision_lint 와 같은 자리)
        texts["docs/coordinator-guide.html"] = html.unescape(open(guide, encoding="utf-8").read())
    for name, t in texts.items():
        assert "coord-approve" in t and "보류 풀림" in t, name
        assert "다음 승인 때" not in t, name
        assert "멈춘 하위 이슈도 다시 띄우지 않고 결정으로 묻" not in t, name
        assert "묶음 보고" not in t, name
    assert "이어가기 대신 절단+새 하위 이슈를 결정으로 물어라" not in md
