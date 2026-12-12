"""팀원의 콘솔에서 온 본문을 처음 열 때 받기(이슈 #20129) — 음성·영상 첨부(`/file/<f>/media`)와 리포트 본문
(`/report/<r>`, 내려받기 `?dl=1` 포함)이 디스크에 없으면 그 자리가 팀 서버에서 받는다. 개인 번호의 첨부·리포트는 서버에
묻지 않는다. 라우트를 진짜 소켓으로 지난다(`LiveConsole`) — 렌더 함수만 부르면 `do_GET` 의 분기를 한 줄도 안 지난다."""
import hashlib
import os

import pytest

import console
import issue_file
import issue_report
import team_fixture
import teamapply
import teamschema
import teamsync
import tracker
from helpers import LiveConsole

TEAM = 150
WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 60 + b"voice-20129" * 8
PAGE = b"<!doctype html><html><body><h1>old report 20129</h1></body></html>"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    c = tracker.connect()
    team_fixture.joined(c)
    team_fixture.team_issue(c, TEAM, title="팀", assignee="alice", size="S")
    yield c
    c.close()


def _apply(conn, fn, row):
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="alice", after=[])
    with teamschema.applying(conn, "t"):
        fn(conn, row, ctx)


def _file_meta(conn, fid, data, iid=TEAM):
    _apply(conn, teamapply.apply_file_meta, {"id": fid, "issue_id": iid, "name": "voice.webm", "bytes": len(data),
                                             "created": "2026-12-08T18:47:00", "note": "", "evidence": 0,
                                             "sha256": _sha(data)})


def _report_meta(conn, rid, data, iid=TEAM):
    _apply(conn, teamapply.apply_report_meta, {"id": rid, "issue_id": iid, "title": "옛 리포트", "bytes": len(data),
                                               "created": "2026-10-01T10:00:00", "verdict": "", "commit_sha": "",
                                               "no_change_reason": "", "sha256": _sha(data), "bundle_files": 0,
                                               "bundle_bytes": 0})


def _blob_calls(api):
    return [c for c in api.calls if c[1].startswith(("/files/", "/reports/"))]


def test_opening_a_teammates_media_fetches_it_once(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _file_meta(conn, 700, WEBM)
    with LiveConsole() as c:
        assert c.get(f"/issues/{TEAM}/file/700/media")[0] == 404          # 서버에 못 닿았다 — 줄은 남는다
        teamsync.mark_up(conn)
        api.on("GET", "/files/700", 200, WEBM, {"X-File-Sha256": _sha(WEBM)})
        code, text = c.get(f"/issues/{TEAM}/file/700/media")
        assert code == 200 and "voice-20129" in text
        n = len(_blob_calls(api))
        assert c.get(f"/issues/{TEAM}/file/700/media")[0] == 200
        assert len(_blob_calls(api)) == n                                  # 받은 뒤에는 디스크에서
    with open(issue_file.path_for(TEAM, 700), "rb") as f:
        assert f.read() == WEBM


@pytest.mark.parametrize("query", ["", "?dl=1"])
def test_opening_an_old_report_fetches_it(conn, monkeypatch, query):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/reports/400", 200, PAGE, {"X-Report-Sha256": _sha(PAGE)})
    _report_meta(conn, 400, PAGE)
    conn.execute("UPDATE team_fetch SET state='lazy' WHERE kind='report' AND id=400")   # 닫힌 지 30일 넘은 이슈의 줄
    conn.commit()
    with LiveConsole() as c:
        code, text = c.get(f"/issues/{TEAM}/report/400{query}")
    assert code == 200 and "old report 20129" in text
    assert [c[1] for c in _blob_calls(api)] == ["/reports/400"]
    assert os.path.exists(issue_report.path_for(TEAM, 400))


def test_a_report_of_another_issue_is_not_fetched(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/reports/400", 200, PAGE, {"X-Report-Sha256": _sha(PAGE)})
    _report_meta(conn, 400, PAGE)
    team_fixture.team_issue(conn, 151, title="다른 팀 이슈")
    with LiveConsole() as c:
        assert c.get("/issues/151/report/400")[0] == 404                  # 이슈 경계 — 남의 리포트 번호로 받지 않는다
    assert _blob_calls(api) == []


def test_personal_numbers_never_ask_the_server(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/", 200, b"", {})
    mine = tracker.create(conn, "개인 일", size="S")
    assert not team_fixture.RANGES["issue"][0] <= mine <= team_fixture.RANGES["issue"][1]
    fid = issue_file.save(conn, mine, "voice.webm", WEBM)
    rid = issue_report.save(conn, mine, "리포트", PAGE)
    os.remove(issue_file.path_for(mine, fid))                              # 본문이 사라졌다
    os.remove(issue_report.path_for(mine, rid))
    with LiveConsole() as c:
        assert c.get(f"/issues/{mine}/file/{fid}/media")[0] == 404
        assert c.get(f"/issues/{mine}/report/{rid}")[0] == 404
    assert _blob_calls(api) == []


def test_without_a_team_nothing_is_asked(monkeypatch):
    """합류하지 않은 콘솔 — 첨부·리포트가 없어도 서버 몫을 싣지 않고 404 다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    c0 = tracker.connect()
    try:
        iid = tracker.create(c0, "합류 전", size="S")
        fid = issue_file.save(c0, iid, "voice.webm", WEBM)
        rid = issue_report.save(c0, iid, "리포트", PAGE)
        os.remove(issue_file.path_for(iid, fid))
        os.remove(issue_report.path_for(iid, rid))
        assert tracker.fetch_team_blob(c0, "file", iid, fid, issue_file.path_for(iid, fid)) is False
    finally:
        c0.close()
    with LiveConsole() as c:
        assert c.get(f"/issues/{iid}/file/{fid}/media")[0] == 404
        assert c.get(f"/issues/{iid}/report/{rid}")[0] == 404
