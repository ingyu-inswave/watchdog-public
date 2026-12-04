"""이슈 #2173 — 표지 줄을 담아 보낸 판 장부·합격선 글이 이슈 본문에 표지를 겹치지 않는다.

설계 문서의 표지 블록을 `awk '/이정표:시작/,/이정표:끝/'` 로 뽑아 `issue-milestone` 으로 보내면 표지 줄까지
담긴다. 서버가 그 글을 다시 표지로 감싸 한 번 등록에 시작 2 · 끝 2, 두 번 등록에 시작 2 · 끝 3 이 됐고, 꺼낸
장부 글 맨 앞에 안쪽 시작 표지가 섞였다(2026-11-28 실측). 맨 앞·맨 끝의 자기 표지 한 쌍은 벗기고, 그 밖에
남은 구획 표지 줄은 400 으로 거절한다. 합격선(`issue-scope`)도 같은 `_apply_marked` 를 써서 같은 꼴이었다.
"""
import pytest

import issues
import notify
import tracker

LEDGER = "### 판 1/2 — 가\n상태: 진행\n\n### 판 2/2 — 나"
KINDS = [
    ("milestone", issues.handle_milestone_api, issues.milestone_section,
     issues.MILESTONE_BEGIN, issues.MILESTONE_END),
    ("scope", issues.handle_scope_api, issues.scope_section,
     issues.SCOPE_BEGIN, issues.SCOPE_END),
]


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(notify, "emit", lambda *a, **kw: None)
    c = tracker.connect()
    yield c
    c.close()


def _count(body, marker):
    return sum(1 for line in body.split("\n") if line.strip() == marker)


@pytest.mark.parametrize("name,api,section,begin,end", KINDS)
def test_wrapped_text_registers_twice_with_one_marker_pair(conn, name, api, section, begin, end):
    """awk 로 뽑은 꼴(앞뒤 표지 + 꼬리 개행) 그대로 두 번 보내도 본문의 표지는 한 쌍, 꺼낸 글에 표지가 없다."""
    iid = tracker.create(conn, "트랙", body="본문", size="M")
    wrapped = f"{begin}\n{LEDGER}\n{end}\n"
    for _ in range(2):
        assert api(iid, wrapped)[0] == 200
    body = tracker.get(conn, iid)["body"]
    assert (_count(body, begin), _count(body, end)) == (1, 1)
    assert section(body) == LEDGER
    assert body.startswith("본문")


@pytest.mark.parametrize("name,api,section,begin,end", KINDS)
def test_inner_marker_line_is_refused_without_change(conn, name, api, section, begin, end):
    """벗긴 뒤에도 표지 줄이 남으면 400 · 본문 그대로 · 사유 한 줄에 그 표지와 「빼고 보낸다」."""
    iid = tracker.create(conn, "트랙", body="본문", size="M")
    for bad in (f"{LEDGER}\n{end}",                       # 끝 표지만
                f"{begin}\n{LEDGER}",                     # 시작 표지만
                f"{begin}\n{begin}\n{LEDGER}\n{end}\n{end}",  # 이미 겹친 본문을 통째 뽑은 꼴
                f"{LEDGER}\n{issues.LEDGER_BEGIN}\n표\n{issues.LEDGER_END}"):  # 남의 구획 표지
        code, why = api(iid, bad)
        assert code == 400, bad
        assert "\n" not in why and "빼고 보낸다" in why
        assert tracker.get(conn, iid)["body"] == "본문"


@pytest.mark.parametrize("name,api,section,begin,end", KINDS)
def test_quoted_marker_inside_text_still_passes(conn, name, api, section, begin, end):
    """줄 머리에 단독으로 서지 않은 인용(백틱·문장 중간·들여쓰기)은 구획이 아니다 — 거절하지 않는다(#1676 잣대)."""
    iid = tracker.create(conn, "트랙", body="본문", size="M")
    text = f"{LEDGER}\n표지 `{begin}` 는 서버가 두른다\n    {end}"
    assert api(iid, text)[0] == 200
    assert section(tracker.get(conn, iid)["body"]) == text


@pytest.mark.parametrize("name,api,section,begin,end", KINDS)
def test_markers_only_is_empty(conn, name, api, section, begin, end):
    """표지 한 쌍뿐인 글은 빈 글이다 — 종전 빈 글 사유로 400."""
    iid = tracker.create(conn, "트랙", body="본문", size="M")
    code, why = api(iid, f"{begin}\n\n{end}\n")
    assert code == 400 and "비었다" in why


def test_other_kind_pair_is_not_stripped():
    """벗기는 것은 그 구획의 자기 표지 한 쌍뿐이다 — 합격선 글을 이정표 표지로 감싸 보내면 거절한다."""
    text = f"{issues.MILESTONE_BEGIN}\n합격선\n{issues.MILESTONE_END}"
    out, why = issues.marked_text(text, issues.SCOPE_BEGIN, issues.SCOPE_END)
    assert why and issues.MILESTONE_BEGIN in why


@pytest.mark.parametrize("name,flag", [("issue-milestone", "--help"), ("issue-milestone", "-h"),
                                       ("issue-scope", "--help")])
def test_cli_help_tells_to_leave_markers_out(tmp_path, name, flag):
    """두 명령의 도움말이 「표지 줄은 빼고 보낸다」를 싣고 관제소에 아무것도 보내지 않는다."""
    import os
    import subprocess
    import sys
    wd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, WATCHDOG_OPS="http://127.0.0.1:9", WATCHDOG_TOKEN="dummy", HOME=str(tmp_path))
    r = subprocess.run([sys.executable, os.path.join(wd, "bin", name), flag], cwd=wd, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith(f"{name} — ") and "#2173" in r.stdout
    assert "닿지 못했다" not in r.stderr
