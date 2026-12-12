"""#939 역할 이름 — 이슈 조정자·이슈 정리자. 옛 이름이 사람이 읽는 자리에 돌아오지 않게 막고, 운영 DB 이관을 잰다.

용어의 정본은 `GLOSSARY.md` 다. 여기서 막는 것은 쓰지 않기로 한 두 말 — 「관리인」과 단독 「조정자」(「이슈 조정자」는
된다) — 이고, 막는 자리는 사람이 읽는 셋이다: 현행 문서(`docs/*.md`·`docs/*.html`·`CLAUDE.md`), 역할 지시문
(`prompts/*.md`), 코드의 문자열 리터럴(화면·알림·거절문이 여기서 나온다). 코드 주석·docstring·specs·plans 는
이번 판 밖이라 안 잰다."""
import ast
import pathlib
import re

import pytest

import batch
import steward
import tracker
from helpers import module_sources, new_issue, report_name

ROOT = pathlib.Path(__file__).resolve().parent.parent
OLD = re.compile(r"관리인|(?<!이슈 )조정자")
# 이관과 옛 줄 호환만 옛 이름을 글자로 든다 — 그 셋 말고는 리터럴에 나오면 안 된다.
ALLOWED = {("batch.py", "이슈 관리인"), ("batch.py", "관리인:사람"), ("batch.py", "관리인:미룸"),
           ("batch.py", "관리인:제안"), ("steward.py", "관리인")}


def _docs():
    # 관제소 트리 밖 하나(형제 도구 handoff-relay)는 claude-home 에만 있다 — 작업 체크아웃 밖 사본(공개 레포)은 그것을
    # 뺀다(4단계 판 A · 이슈 #2294 판 A, `needs_claude_home` 규칙). 이 머신에 claude-home 이 있는 작업 체크아웃에서는 늘
    # 넣는다 — 없어지면 읽기에서 빨갛게 선다. 등록 PC 의 스냅숏 체크아웃은 claude-home 이 없어 뺀다(이슈 #20228 판 4).
    # 스킬 `session-report` 의 claude-home 사본은 전환에서 지웠다(spec 3.4 표, 갈림길 2) — 대신 정본인 이 트리의 플러그인
    # 스킬을 잰다.
    from helpers import claude_home_here, claude_home_root
    home = claude_home_root()
    outside = [p for p in (home / "tools/handoff-relay/CLAUDE.md",)
               if claude_home_here() or p.is_file()]
    return sorted([*ROOT.glob("docs/*.md"), *ROOT.glob("docs/*.html"), *ROOT.glob("prompts/*.md"),
                   *ROOT.glob("claude-plugin/skills/session-report/SKILL.md"), ROOT / "CLAUDE.md", *outside])


@pytest.mark.parametrize("path", _docs(), ids=lambda p: p.name if ROOT not in p.parents else str(p.relative_to(ROOT)))
def test_current_docs_and_prompts_use_the_new_names(path):
    hits = [f"{i}: {line.strip()[:80]}" for i, line in enumerate(path.read_text().splitlines(), 1)
            if OLD.search(line)]
    assert hits == []


def _literals(path):
    tree = ast.parse(path.read_text())
    docs = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (isinstance(body, list) and body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)):
            docs.add(id(body[0].value))
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def _code_files():
    out = [pathlib.Path(p) for p in module_sources()]       # 최상위 + plugins/<이름>/(#929)
    for p in sorted((ROOT / "bin").iterdir()):
        if p.is_file() and p.read_bytes()[:40].startswith(b"#!") and b"python" in p.read_bytes()[:40]:
            out.append(p)
    return out


def test_code_string_literals_use_the_new_names():
    hits = []
    for p in _code_files():
        # 개인 플러그인(개인 묶음)은 관제소 루트 밖이라 `watchdog-personal/<이름>/…` 로 적는다.
        rel = report_name(p)
        for line, value in _literals(p):
            if OLD.search(value) and (rel, value) not in ALLOWED:
                hits.append(f"{rel}:{line} {value[:60]!r}")
    assert hits == []


def test_the_scan_sees_a_planted_old_name(tmp_path):
    """그물이 실제로 잡는지 — 리터럴은 잡고 주석·docstring 은 안 잡는다."""
    p = tmp_path / "x.py"
    p.write_text('"""조정자 docstring"""\n# 관리인 주석\nA = "현재 조정자"\nB = "이슈 조정자"\n')
    assert [v for _l, v in _literals(p) if OLD.search(v)] == ["현재 조정자"]


# ── 운영 DB 이관(`batch.ensure_rename_939`) ──────────────────────────────

def test_the_old_seed_name_and_tags_move_once(conn):
    jid = tracker.batch_job_create(conn, "issue-steward", "issue-steward", "이슈 관리인")
    a = new_issue(conn, "a", tags="docs,관리인:사람")
    b = new_issue(conn, "b", tags="관리인:미룸,정리자:미룸")        # 새 값이 이미 있다 — 하나로 접힌다
    c = new_issue(conn, "c", tags="관리인:제안")
    tracker.update(conn, c, state="done")
    lines = batch.ensure_rename_939(conn)
    assert tracker.batch_job(conn, jid)["name"] == "이슈 정리"
    assert [tracker.get(conn, i)["tags"] for i in (a, b, c)] == ["docs,정리자:사람", "정리자:미룸",
                                                                   "정리자:제안"]
    assert lines[0] == "잡 issue-steward: 이슈 관리인 → 이슈 정리" and len(lines) == 4
    # 마커가 선 뒤에는 다시 안 본다 — 사람이 옛 이름으로 되돌려도 안 덮는다.
    tracker.batch_job_rename(conn, jid, "이슈 관리인")
    assert batch.ensure_rename_939(conn) == []
    assert tracker.batch_job(conn, jid)["name"] == "이슈 관리인"


def test_a_name_the_person_changed_is_left_alone(conn):
    jid = tracker.batch_job_create(conn, "issue-steward", "issue-steward", "백로그 정리(내 이름)")
    assert batch.ensure_rename_939(conn) == []
    assert tracker.batch_job(conn, jid)["name"] == "백로그 정리(내 이름)"
    assert tracker.setting_get(conn, batch.RENAME939_MARKER, "") == "1"


def test_the_rename_does_not_touch_updated(conn):
    iid = new_issue(conn, "a", tags="관리인:사람")
    before = tracker.get(conn, iid)["updated"]
    batch.ensure_rename_939(conn)
    assert tracker.get(conn, iid)["updated"] == before


def test_the_daily_cap_still_counts_todays_old_heads(conn):
    """배포한 날, 그 전 회차가 옛 줄머리로 남긴 행동도 하루 상한에 든다."""
    iid = new_issue(conn, "a")
    tracker.add_log(conn, iid, "[관리인 승인] 근거 — launched", src=("steward", "launch"))
    tracker.add_log(conn, iid, f"{steward.HEAD_CLOSE} 중복 — 근거", src=("steward", "close"))
    tracker.add_log(conn, iid, "[관리인 제안] 승인 — 근거", src=("steward", "launch"))   # 제안은 안 센다
    assert steward.actions_today(conn) == 2


# ── 배포부터 첫 tick 이관까지의 걸침(리뷰 I-1·I-2) ─────────────────────────

def test_an_old_human_tag_keeps_the_issue_out_of_the_candidates_before_the_migration(conn):
    """콘솔은 배포로 새 값을 읽는데 태그 이관은 다음 tick 이다 — 그 사이 사람 몫 이슈가 후보로 돌아오면 안 된다."""
    human = new_issue(conn, "사람 몫", tags="관리인:사람")
    deferred = new_issue(conn, "미룸", tags="관리인:미룸")
    suggested = new_issue(conn, "제안", tags="관리인:제안")
    plain = new_issue(conn, "보통")
    assert [r["id"] for r in steward._candidate_rows(conn)] == [plain]
    assert {r["id"] for r in steward._candidate_rows(conn, for_action=True)} == {plain, suggested}
    assert not steward.is_candidate(conn, human) and not steward.is_candidate(conn, deferred)


def test_a_round_that_spans_the_deploy_still_reports_its_old_human_lines(conn):
    """회차 중에 배포되면 앞 줄은 옛 줄머리다 — 요약이 안 세면 사람 몫 알림이 통째로 사라진다."""
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    at = "2026-10-06T09:10:00"
    for iid, text, kind in ((a, "[관리인] 사람 몫 — 확인 필요 (권고: 내가)", "steward"),
                            (b, f"{steward.HEAD_LAUNCH} 근거 — launched", "steward"),
                            (b, "[관리인 거절] 승인 — 크기", "cli")):
        conn.execute("INSERT INTO issue_log(issue_id, at, text, src_kind, src_detail, src_session)"
                     " VALUES (?,?,?,?,?,?)", (iid, at, text, kind, "", ""))
    conn.commit()
    tracker.setting_set(conn, "steward.mode_seen", "run")
    d = steward.digest(conn, "2026-10-06T09:00:00")
    assert d["send"] is True and d["title"] == "🗂 이슈 정리자 — 사람 몫 1건"
    assert d["counts"] == {"승인": 1, "사람 몫": 1} and d["rejected"] == 1
    assert f"#{a} 가 — 확인 필요 (권고: 내가)" in d["body"]
