"""talk — 지난 대화 발화의 파생 캐시(이슈 #619 5단계).

지키는 것. ① 시스템 리마인더는 캐시에 **안 들어간다** — 이 캐시가 있는 이유가
그것이다(안 걷으면 CLAUDE.md 낱말 하나가 수천 세션에 걸린다). ② 도구 왕복
(`tool_result`·`tool_use`·`thinking`·`toolUseResult`)은 발화가 아니다.
③ 부속 세션은 역할 칸으로 갈리고 **부모 세션 id 가 남는다** — 전사 경로에만
있던 정보라 여기서 안 적으면 영영 없다. ④ 두 번째 회차는 바뀐 파일만 다시
읽고, 이어 붙인 자리에 같은 발화를 두 번 담지 않는다.
"""
import ast
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import driver  # noqa: E402
import helpers  # noqa: E402
import talk  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    """원본·캐시 둘 다 임시로 — 라이브 `~/.claude/projects` 를 훑으면 3.9GB 를
    읽고 `~/.watchdog/talk` 에 쓴다."""
    monkeypatch.setattr(talk, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(talk, "TALK_DIR", str(tmp_path / "talk"))
    return tmp_path


def _write(path, recs, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _say(role, text, ts="2026-09-16T10:00:00.000Z", **extra):
    return {"type": role, "timestamp": ts,
            "message": {"content": [{"type": "text", "text": text}]}, **extra}


def _session(slug="-home-user-git-EdgeSquare", sid="s1"):
    return os.path.join(talk.PROJECTS_DIR, slug, sid + ".jsonl")


def _cache_lines(rel):
    with open(os.path.join(talk.TALK_DIR, rel), encoding="utf-8") as f:
        return [ln.rstrip("\n").split("\t") for ln in f if ln.strip()]


# ── 추출 규칙 ───────────────────────────────────────────────────────────

def test_system_reminder_span_is_dropped_but_the_utterance_survives():
    """캐시의 합격 조건. 리마인더를 담으면 CLAUDE.md 한 낱말이 매 세션에 걸려
    잡음이 신호를 덮는다 — 그렇다고 그 행의 **사람 말까지** 버리면 안 된다."""
    _write(_session(), [_say("user",
                             "앞말 <system-reminder>합격선 규칙 전문</system-reminder> 뒷말")])
    talk.refresh()
    rows = _cache_lines("-home-user-git-EdgeSquare/s1.txt")
    assert len(rows) == 1
    assert "합격선" not in rows[0][2]
    assert "앞말" in rows[0][2] and "뒷말" in rows[0][2]


def test_injected_skill_body_is_dropped():
    """스킬 본문은 리마인더와 **같은 잡음인데 채널만 다르다** — 하네스가 평범한
    text 블록으로 밀어 넣어 태그 그물에 안 걸린다(실측 캐시의 21.5%). 사람이
    친 말이 아니므로 버리고, 같은 행의 진짜 발화는 살린다."""
    _write(_session(), [
        _say("user", "Base directory for this skill: /srv/u/.claude/skills/handoff\n\n"
                     "# Handoff\n\n합격선 규칙 전문"),
        _say("user", "이번 판 합격선을 정하자")])
    talk.refresh()
    rows = _cache_lines("-home-user-git-EdgeSquare/s1.txt")
    assert len(rows) == 1
    assert rows[0][2] == "이번 판 합격선을 정하자"


def test_slash_command_wrapper_survives():
    """`<command-name>` 은 잡음이 아니라 **신호**다 — 어느 슬래시 명령을 쳤나."""
    _write(_session(), [_say("user", "<command-name>/sync</command-name>")])
    talk.refresh()
    rows = _cache_lines("-home-user-git-EdgeSquare/s1.txt")
    assert rows and "/sync" in rows[0][2]


def test_unclosed_reminder_is_dropped_to_the_end():
    """잘린 전사엔 닫는 태그가 없는 꼴이 있다 — 남기면 그 한 줄이 CLAUDE.md
    전문이 된다."""
    _write(_session(), [_say("user", "질문 하나 <system-reminder>합격선 규칙 전문")])
    talk.refresh()
    rows = _cache_lines("-home-user-git-EdgeSquare/s1.txt")
    assert rows[0][2] == "질문 하나"


def test_tool_traffic_is_not_an_utterance():
    """도구 왕복은 발화가 아니다 — 담으면 빌드 로그가 검색을 덮는다(판 밖)."""
    _write(_session(), [
        # 실측 꼴 둘 다 둔다 — `content` 는 문자열이 1,382건, 중첩 블록이 15건이다
        # (2026-09-16 표본 25파일). 중첩 쪽을 빼면 "안을 파고들면 새는" 변이를
        # 이 그물이 못 잡는다.
        {"type": "user", "timestamp": "2026-09-16T10:00:01.000Z",
         "message": {"content": [{"type": "tool_result", "content": "빌드 성공 압착"}]}},
        {"type": "user", "timestamp": "2026-09-16T10:00:01.500Z",
         "message": {"content": [{"type": "tool_result",
                                  "content": [{"type": "text", "text": "압착 목록"}]}]}},
        {"type": "assistant", "timestamp": "2026-09-16T10:00:02.000Z",
         "message": {"content": [{"type": "tool_use", "name": "Bash",
                                  "input": {"command": "ls 압착"}},
                                 {"type": "thinking", "thinking": "압착 생각"}]}},
        {"type": "user", "timestamp": "2026-09-16T10:00:03.000Z",
         "toolUseResult": {"stdout": "압착 출력"},
         "message": {"content": [{"type": "text", "text": "압착 출력"}]}},
        {"type": "attachment", "timestamp": "2026-09-16T10:00:04.000Z",
         "attachment": {"type": "environment", "text": "압착 환경"}},
        _say("assistant", "압착 비율을 다시 재겠습니다", ts="2026-09-16T10:00:05.000Z"),
    ])
    talk.refresh()
    rows = _cache_lines("-home-user-git-EdgeSquare/s1.txt")
    assert [r[1] for r in rows] == ["assistant"]
    assert rows[0][2] == "압착 비율을 다시 재겠습니다"


def test_string_content_is_kept():
    """서브에이전트 작업지시서는 `content` 가 문자열이다(실측) — 도구 출력이
    아니라 사람이 친 말과 같은 자리라 담는다."""
    _write(_session(), [{"type": "user", "timestamp": "2026-09-16T10:00:00.000Z",
                         "message": {"content": "작업지시서 한 장"}}])
    talk.refresh()
    assert _cache_lines("-home-user-git-EdgeSquare/s1.txt")[0][2] == "작업지시서 한 장"


def test_newlines_and_tabs_are_folded_into_one_line():
    """한 줄 = 발화 하나가 이 캐시의 형식이다. 탭이 남으면 네 번째 칸이 생겨
    역할·시각을 읽는 쪽이 어긋난다."""
    _write(_session(), [_say("user", "첫 줄\n\t둘째 줄\n\n셋째")])
    talk.refresh()
    rows = _cache_lines("-home-user-git-EdgeSquare/s1.txt")
    assert len(rows) == 1 and len(rows[0]) == 3
    assert rows[0][2] == "첫 줄 둘째 줄 셋째"


# ── 부속 세션(서브에이전트) ──────────────────────────────────────────────

def test_subagent_is_marked_and_keeps_its_parent_session():
    """부모 id 는 전사 **경로에만** 있다 — 여기서 안 적으면 "누가 시킨 일인지"가
    영영 안 보인다(계획서 B3)."""
    src = os.path.join(talk.PROJECTS_DIR, "-home-user--claude",
                       "parent-sid", "subagents", "agent-a759a9f9e.jsonl")
    _write(src, [_say("assistant", "서브에이전트가 한 말")])
    talk.refresh()
    rel = os.path.join("-home-user--claude", "parent-sid", "agent-a759a9f9e.txt")
    rows = _cache_lines(rel)
    assert rows[0][1] == "sub-assistant"
    assert talk.parse_cache_rel(rel) == ("-home-user--claude",
                                         "agent-a759a9f9e", "parent-sid")


def test_sidechain_rows_inside_a_parent_transcript_are_marked_too():
    """옛 꼴에서는 부속 대화가 부모 전사 안에 그대로 들어 있다 — 파일 자리가
    아니라 행의 `isSidechain` 이 그걸 가른다."""
    _write(_session(), [_say("user", "본 대화"),
                        _say("assistant", "부속 대화", isSidechain=True)])
    talk.refresh()
    rows = _cache_lines("-home-user-git-EdgeSquare/s1.txt")
    assert [r[1] for r in rows] == ["user", "sub-assistant"]


def test_workflow_subagent_keeps_its_parent_too():
    """`subagents/` 밑이 한 겹이라고 보면 84개가 통째로 빠진다(2026-09-16 실측)
    — 워크플로가 띄운 서브에이전트는 `subagents/workflows/<wf_…>/` 밑에 산다.
    빠진 것은 세어지지 않으니 그물이 여기 있어야 한다."""
    src = os.path.join(talk.PROJECTS_DIR, "-home-user-git-EdgeSquare",
                       "parent-sid", "subagents", "workflows", "wf_a64ff40f",
                       "agent-a971a7809.jsonl")
    _write(src, [_say("assistant", "워크플로 서브에이전트가 한 말")])
    talk.refresh()
    rel = os.path.join("-home-user-git-EdgeSquare", "parent-sid", "workflows",
                       "wf_a64ff40f", "agent-a971a7809.txt")
    assert _cache_lines(rel)[0][1] == "sub-assistant"
    assert talk.parse_cache_rel(rel) == ("-home-user-git-EdgeSquare",
                                         "agent-a971a7809", "parent-sid")


def test_main_session_cache_path_has_no_parent():
    assert talk.parse_cache_rel(os.path.join("slug", "sid.txt")) == ("slug", "sid", None)


# ── 증분 ────────────────────────────────────────────────────────────────

def test_second_pass_reads_nothing_when_nothing_changed():
    """10분마다 도는 갱신이 매번 3.9GB 를 다시 읽으면 증분이 아니다."""
    _write(_session(), [_say("user", "첫 발화")])
    assert talk.refresh() == (1, 1, 1)
    assert talk.refresh() == (1, 0, 0)


def test_appended_lines_are_resumed_without_duplicating():
    """이어 붙이기의 합격 조건 — 새 발화만 늘고 옛 발화가 두 번 들어가지 않는다."""
    src = _session()
    _write(src, [_say("user", "첫 발화")])
    talk.refresh()
    _write(src, [_say("assistant", "둘째 발화", ts="2026-09-16T10:01:00.000Z")],
           mode="a")
    assert talk.refresh() == (1, 1, 1)
    rows = _cache_lines("-home-user-git-EdgeSquare/s1.txt")
    assert [r[2] for r in rows] == ["첫 발화", "둘째 발화"]


def test_a_half_written_last_line_is_read_next_round():
    """전사는 쓰는 중인 파일이다. 개행이 없는 마지막 줄을 담으면 반쪽 JSON 을
    버리고 그 발화는 영영 안 들어온다."""
    src = _session()
    _write(src, [_say("user", "첫 발화")])
    with open(src, "a", encoding="utf-8") as f:
        f.write(json.dumps(_say("assistant", "쓰는 중"), ensure_ascii=False)[:40])
    talk.refresh()
    assert [r[2] for r in _cache_lines("-home-user-git-EdgeSquare/s1.txt")] == ["첫 발화"]
    with open(src, "a", encoding="utf-8") as f:                 # 남은 절반 + 개행
        rest = json.dumps(_say("assistant", "쓰는 중"), ensure_ascii=False)[40:]
        f.write(rest + "\n")
    talk.refresh()
    assert [r[2] for r in _cache_lines("-home-user-git-EdgeSquare/s1.txt")] == \
        ["첫 발화", "쓰는 중"]


def test_a_rewritten_shorter_transcript_rebuilds_instead_of_appending():
    """원본이 줄면 이어 붙일 자리가 없다 — 틀린 자리에서 이으면 가운데가 빈
    캐시가 되고, 검색은 그걸 모른다."""
    src = _session()
    _write(src, [_say("user", "긴 첫 발화 " * 20)])
    talk.refresh()
    _write(src, [_say("user", "짧아짐")])              # 통째로 덮어쓴다
    talk.refresh()
    rows = _cache_lines("-home-user-git-EdgeSquare/s1.txt")
    assert [r[2] for r in rows] == ["짧아짐"]


def test_deleted_cache_is_rebuilt_even_though_the_source_is_unchanged():
    """스캔 상태와 캐시는 한 몸이다. 캐시만 지웠을 때 "전부 최신" 이라 우기면
    영영 빈 캐시가 된다 — `.scan.db` 를 캐시 옆에 둔 이유가 이것이다."""
    _write(_session(), [_say("user", "첫 발화")])
    talk.refresh()
    os.remove(os.path.join(talk.TALK_DIR, "-home-user-git-EdgeSquare/s1.txt"))
    assert talk.refresh() == (1, 1, 1)
    assert _cache_lines("-home-user-git-EdgeSquare/s1.txt")[0][2] == "첫 발화"


def test_leftover_cache_from_a_dead_round_is_cut_before_resuming():
    """캐시를 쓰고 DB 커밋 전에 죽으면 같은 발화가 두 번 들어간다 — 재개 전에
    기록된 크기로 자른다."""
    src = _session()
    _write(src, [_say("user", "첫 발화")])
    talk.refresh()
    dst = os.path.join(talk.TALK_DIR, "-home-user-git-EdgeSquare/s1.txt")
    with open(dst, "a", encoding="utf-8") as f:          # 죽은 회차가 남긴 잔재
        f.write("2026-09-16T10:00:00.000Z\tuser\t첫 발화\n")
    _write(src, [_say("assistant", "둘째 발화", ts="2026-09-16T10:01:00.000Z")],
           mode="a")
    talk.refresh()
    assert [r[2] for r in _cache_lines("-home-user-git-EdgeSquare/s1.txt")] == \
        ["첫 발화", "둘째 발화"]


def test_broken_json_line_does_not_lose_the_session():
    src = _session()
    _write(src, [_say("user", "첫 발화")])
    with open(src, "a", encoding="utf-8") as f:
        f.write("{망가진 줄\n")
    _write(src, [_say("assistant", "셋째 발화", ts="2026-09-16T10:02:00.000Z")],
           mode="a")
    talk.refresh()
    assert [r[2] for r in _cache_lines("-home-user-git-EdgeSquare/s1.txt")] == \
        ["첫 발화", "셋째 발화"]


def test_stats_counts_sessions_and_lines():
    _write(_session(), [_say("user", "첫 발화"), _say("assistant", "둘째")])
    _write(_session(sid="s2"), [_say("user", "다른 세션")])
    talk.refresh()
    n, lines, total, seen = talk.stats()
    assert (n, lines) == (2, 3) and total > 0 and seen


def test_a_second_runner_backs_off_instead_of_writing_twice():
    """timer 가 도는 중에 사람이 손으로 한 번 더 돌리면 offset 이 어긋나 같은
    발화가 두 번 담긴다 — 락이 그걸 막는다."""
    _write(_session(), [_say("user", "첫 발화")])
    held = talk.acquire_lock()
    try:
        assert talk.refresh() == (0, 0, 0)
    finally:
        held.close()
    assert talk.refresh() == (1, 1, 1)


# ── 검색 경로 불변 ───────────────────────────────────────────────────────

# 질의를 받는 모듈(설계 9.2) — 색인기 `indexer.py` 는 일부러 목록 밖이다(짓고 맞추는 쪽).
# 질의를 받는 모듈 — 2단계(#1409 T12, 설계 9.2 그물 확장)에 이름 매처·자판·이름 색인 읽기·순위·사람별 기록·미리보기·밖 자리
# 파일 보기·0층 자료(palette — 창이 페이지마다 미리 받는다)를 더했다.
SEARCH_PATH_FILES = ("search.py", "searchq.py", "textindex.py", "searchstream.py", "searchrank.py",
                     "namematch.py", "hangul.py", "nameindex.py", "searchrecent.py", "searchpreview.py", "fileview.py",
                     "palette.py", "branchsearch.py", "widefind.py", "linegrep.py", "searchscan.py")
# 검색 경로가 부르면 안 되는 것: talk 캐시 갱신, 색인기의 빌드·갱신 진입점, 스냅샷·심볼 짓기, 스키마·쓰기 연결.
# 색인기 모듈 import 는 AST 로(`import indexer`·`from indexer import …`·`import indexer as x`), 본문 색인 쓰기 SQL 은
# 대소문자를 가리지 않는 정규식으로(`SEARCH_PATH_SQL_WRITE`) 잰다 — 글자 목록만으로는 `from indexer import
# sync_once`·`insert into doc`·`INSERT OR REPLACE INTO doc` 이 빠져나갔다(리뷰 지적 9).
FORBIDDEN_IN_SEARCH_PATH = (
    "talk.refresh(", "indexer.", "codecache.snapshot(", "symbols.build(", "symbols.ensure(",
    "'rebuild'", '"rebuild"', "executescript(", "connect_rw(", "import_module(", "__import__(",
    # 이름 색인(#1409) — 짓기·내걸기·원천 읽기는 색인기 몫이다(설계 9.2)
    "nameindex.publish(", "NameIndex(", "namesrc.",
    # 화면 목록(#20485 6-1) — 짓기·내걸기도 색인기 몫이다(검색 경로는 `current`·`search`·`stale` 로 읽기만)
    "findlist.sync(", "findlist.publish(",
    # 브랜치·워크트리 변경분(#1722 D11) — 슬롯·목록 짓기는 색인기 원천 몫이다
    "changesrc.",
)
FORBIDDEN_MODULES = ("indexer", "namesrc", "changesrc")
SEARCH_PATH_SQL_WRITE = re.compile(
    r"\b(?:insert(?:\s+or\s+\w+)?\s+into|replace\s+into|update(?:\s+or\s+\w+)?|delete\s+from)"
    r"\s+[\"'`\[]?(?:main\.)?(?:doc|fts_\w*|source_state|talk_\w+)\b", re.I)


def _search_path_violations(src):
    """원문의 위반 목록. 글자 목록은 주석·독스트링의 언급도 잡는다(fail-closed) — 「부르지 않는다」 를 적을 땐
    이름을 바꿔 적어라. 파싱이 안 되는 원문은 그 자체가 위반이다."""
    out = [f for f in FORBIDDEN_IN_SEARCH_PATH if f in src]
    out += [f"sql:{m.group(0)}" for m in SEARCH_PATH_SQL_WRITE.finditer(src)]
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return out + [f"syntax:{e}"]
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""] + [f"{node.module}.{a.name}" if node.module else a.name for a in node.names]
        for n in names:
            if set(n.split(".")) & set(FORBIDDEN_MODULES):
                out.append(f"import:{n}")
    return out


def test_search_path_never_triggers_a_refresh():
    """돋보기는 **읽기만** 한다. 갱신 주체는 `talk-index.timer`(대화 캐시)와 본문 색인기(`search.db`·
    심볼 색인)다 — 검색이 갱신을 부르면 타이핑 한 글자가 전사 3.9GB 훑기나 색인 다시 짓기를 트리거한다
    (설계 9.2, 실행 쪽 대비는 `test_search.py::test_search_still_does_not_build_snapshot`·
    `test_search_stream.py::test_stream_does_not_build_anything`·`test_textindex.py::
    test_reader_connection_is_read_only`).

    질의를 받는 새 모듈이 생기면 `SEARCH_PATH_FILES` 에 넣는다. 모듈 이름이 아니라 **부름**을 잰다."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert "indexer.py" not in SEARCH_PATH_FILES
    for name in SEARCH_PATH_FILES:
        src = open(os.path.join(here, name), encoding="utf-8").read()
        assert _search_path_violations(src) == [], name


def test_search_path_net_is_not_empty():
    """빈 그물 막기 — 검사 파일 각각의 실제 원문에 금지된 꼴을 하나씩 심으면 위반이 나온다(변이 검사 — 2단계 새 모듈도
    같은 고리로 돈다: 이름 색인 짓기·내걸기·원천 읽기를 심으면 빨강이다).
    전에 빠져나간 꼴(`from indexer import sync_once`, 소문자·`OR REPLACE` SQL)을 함께 심는다."""
    mutants = [f"_x = {f!r}\n" for f in FORBIDDEN_IN_SEARCH_PATH] + [
        "import indexer\n", "import indexer as ix\n", "from indexer import sync_once\n",
        "from indexer import sync_once as s1\n", "from . import indexer\n",
        "_x = 'insert into doc(id) values (1)'\n", "_x = 'INSERT OR REPLACE INTO doc VALUES (1)'\n",
        "_x = 'insert or ignore into fts_word(rowid) values (1)'\n", "_x = 'UPDATE doc SET title = 1'\n",
        "_x = 'update   source_state set asof = 1'\n", "_x = 'DELETE FROM fts_tri'\n",
        "_x = 'delete from talk_occ'\n", "_x = 'replace into doc values (1)'\n",
        "_x = 'INSERT INTO \"doc\" VALUES (1)'\n", "_x = 'insert into main.doc values (1)'\n",
        "import namesrc\n", "from namesrc import PERSONAL_PARTS\n", "ix = nameindex.NameIndex([], built_at=0, asof=0)\n",
        "nameindex.publish(ix)\n", "_items = namesrc.collect()\n",
        "import changesrc\n", "from changesrc import sync\n",
    ]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in SEARCH_PATH_FILES:
        src = open(os.path.join(here, name), encoding="utf-8").read()
        assert _search_path_violations(src) == [], name
        for m in mutants:
            assert _search_path_violations(src + "\n" + m), (name, m)
    # 읽기만 하는 원문은 깨끗하다
    assert _search_path_violations("import textindex\nres = textindex.search(q, kinds=k)\n"
                                   "_s = 'SELECT id FROM doc WHERE kind = ?'\n") == []


# 검색 경로 가운데 tracker 를 쓰기 연결(`tracker.connect()` — 스키마·이관·쓰기 잠금)로 열면 안 되는 파일. 빠진 셋은
# 까닭이 있다: `search.py`(옛 `/search` 페이지의 이슈·리포트 갈래), `searchrecent.py`(고름을 적는 쓰기),
# `palette.py`(0층 자료 — 동작 행 목록) — 셋 다 이 판에서 길을 바꾸지 않았다(#1409 결정 이력 62).
TRACKER_RO_FILES = tuple(f for f in SEARCH_PATH_FILES if f not in ("search.py", "searchrecent.py", "palette.py"))


def test_search_read_path_never_opens_a_tracker_write_connection():
    """미리보기 같은 읽기 경로는 `mode=ro` 로 연다(#1409 머지 전 리뷰 4). 빈 그물 막기로 심으면 빨강인지도 잰다."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert "searchpreview.py" in TRACKER_RO_FILES
    for name in TRACKER_RO_FILES:
        src = open(os.path.join(here, name), encoding="utf-8").read()
        assert "tracker.connect(" not in src, name
        assert "tracker.connect(" in src + "\nconn = tracker.connect()\n"


def test_other_drivers_records_are_cached_and_resumed(monkeypatch, tmp_path):
    """다른 구동기의 기록(이슈 #20637)도 같은 증분으로 담긴다 — 캐시 자리는 경로만으로 나온다(찾기가 구동기에 안 묻는다)."""
    fake = helpers.fake_driver(monkeypatch, tmp_path)
    _write(_session(), [_say("user", "클로드 글")])
    monkeypatch.setattr(fake, "_ask", lambda *a: None)
    got = fake.start("남색고래 이야기", "i1x1", cwd="/tmp", once=True)
    assert got.rc == 0, got.out
    sid, = fake.row_names()
    rel = os.path.join("api", sid + ".txt")
    assert talk.cache_rel(fake.rows(sid)) == rel and talk.parse_cache_rel(rel) == ("api", sid, None)
    assert talk.refresh()[:2] == (2, 2)
    assert [r[1:] for r in _cache_lines(rel)] == [["user", "남색고래 이야기"], ["assistant", "받았다: 남색고래 이야기"]]
    assert talk.refresh() == (2, 0, 0)
    assert talk.cache_rel(str(tmp_path / "밖" / "notes.jsonl")) is None


def test_unreadable_driver_leaves_claude_records_and_the_old_cache(monkeypatch, tmp_path, capsys):
    fake = helpers.fake_driver(monkeypatch, tmp_path)
    monkeypatch.setattr(driver, "_SAID", set())
    fake.start("먼저", "i1x1", cwd="/tmp", once=True)
    sid, = fake.row_names()
    talk.refresh()
    monkeypatch.setattr(fake, "row_names", lambda: (_ for _ in ()).throw(OSError("디스크")))
    _write(_session(), [_say("user", "클로드 글")])
    assert talk.refresh() == (1, 1, 1)
    assert len(_cache_lines(os.path.join("api", sid + ".txt"))) == 2
    assert "구동기에 기록 목록을 못 물어" in capsys.readouterr().err


def test_stats_on_an_empty_cache_is_zero_not_an_error():
    """캐시 디렉터리가 통째로 없는 것이 정상 경로다(첫 설치·`rm -rf` 뒤) —
    화면이 "색인 N분 전" 을 그리다 죽으면 안 된다."""
    assert talk.stats() == (0, 0, 0, "")
