"""PC 등록부가 팀 갈래로 새지 않는 그물(이슈 #20228 판 2, 작업 10).

자기 PC 에 일을 나누는 모듈 열여덟(`pcs`·`pcagent`·`pc_view`·`bin/pc`, 판 3 의 `pcrun`·`pcsnap`·`bin/pc-run`, 다리 `pclink`·`bin/pc-link`·`slimdb`, 한 줄의 기록 `lineshadow`·`bin/line-shadow`, 한 줄의 자리와 펌프 `lineseat`·`linepump`, 갈 수 있는 일과 점검 `pcgoes`·`pccheck`·`pcready`, 빼기 `pcleave`)은
팀 모드가 아니다 — 관제소 하나가 자기 PC 를 자기 ssh 키로 부른다(`docs/console-paths.md` 「팀 서버」 절 끝 문단).
그래서 두 가지가 0건이어야 한다. 팀 서버 쪽 모듈(`teamapi`·`server`)을 import 하는 줄,
그리고 걷은 표(`session_token`·`session_status`·`transcript_mirror`)를 읽고 쓰는 글.

빨개지면 그 모듈을 고친다. 이 그물을 풀지 않는다 — PC 가 팀 서버나 걷은 표에 기대기 시작하면
「팀 모드 아님」의 가르는 기준이 무너진다.
"""
import ast
import os
import re

import pytest

from helpers import imports_of

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("pcs.py", "pcagent.py", "pc_view.py", "bin/pc", "pcrun.py", "pcsnap.py", "bin/pc-run",
         "pclink.py", "bin/pc-link", "slimdb.py", "lineshadow.py", "bin/line-shadow",
         "lineseat.py", "linepump.py", "pcgoes.py", "pccheck.py", "pcready.py", "pcleave.py")
TEAM_MODULES = frozenset({"teamapi", "server"})
GONE_TABLES = ("session_token", "session_status", "transcript_mirror")


def _src(rel):
    with open(os.path.join(WD, rel), encoding="utf-8") as f:
        return f.read()


def _bad_imports(src):
    """`src` 가 import 하는 팀 쪽 모듈 이름들(없으면 빈 집합)."""
    return {mod for _n, mod in imports_of(ast.parse(src))} & TEAM_MODULES


def _gone_tables(src):
    """`src` 에 낱말로 나오는 걷은 표 이름들(없으면 빈 목록)."""
    return [t for t in GONE_TABLES if re.search(rf"\b{t}\b", src)]


@pytest.mark.parametrize("rel", FILES)
def test_pc_modules_skip_the_team_server(rel):
    assert not _bad_imports(_src(rel))


@pytest.mark.parametrize("rel", FILES)
def test_pc_modules_never_touch_removed_tables(rel):
    assert not _gone_tables(_src(rel))


def test_files_exist():
    """파일 이름이 바뀌어 그물이 빈 곳을 재는 일을 막는다."""
    assert all(os.path.isfile(os.path.join(WD, rel)) for rel in FILES)


def test_net_catches_what_it_guards():
    """같은 도우미에 위반을 먹여 실제로 걸리는지 본다 — 깨끗한 글은 놓아준다."""
    assert _bad_imports("import teamapi\nfrom server import api\n") == {"teamapi", "server"}
    assert _bad_imports("import server.sub\n") == {"server"}
    assert _gone_tables("SELECT * FROM session_token") == ["session_token"]
    assert _gone_tables("x = 'transcript_mirror'") == ["transcript_mirror"]
    assert not _bad_imports("import json\nfrom pcagent import stat\n")
    assert not _gone_tables("session_tokens = 1")        # 낱말 경계 — 다른 이름은 놓아준다
