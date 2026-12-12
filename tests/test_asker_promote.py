"""팀으로 올리면 누가 바랐나가 새 번호 행으로 이어진다(이슈 #20259 설계 4.2)."""
import teampromote
import tracker
from test_teampromote import _console, _piled, srv  # noqa: F401 — 가짜 서버 한 벌을 그대로 쓴다


def test_promote_carries_asker(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        tracker.set_asker(conn, iid, "auto")
        new_id = teampromote.promote(conn, iid)
        assert new_id != iid and tracker.get(conn, new_id)["asker"] == "auto"
    finally:
        conn.close()
