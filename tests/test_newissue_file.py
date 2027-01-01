"""이슈 만들기 함수 `newissue.file`(이슈 #20897 판 2, 설계 4.3·4.4) — 여러 건을 뒤에서 만드는 쪽과 새 이슈 창이 함께 쓴다."""
import pytest

import issues
import newissue
import repos
import tracker

SRC = "idea:b1#1"


@pytest.fixture(autouse=True)
def _web(conn):
    repos.add(conn, "edge", github="own/edge", base="main", label="엣지")
    tracker.set_src("web", newissue.SRC_DETAIL)
    yield
    tracker.clear_src()


def _file(conn, **kw):
    kw = {"title": "폰 불편", "body": "본문", "repo": "edge", "launches": False, "src_detail": newissue.SRC_DETAIL, **kw}
    return newissue.file(conn, **kw)


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]


def test_만들고_출처와_저장소를_적는다(conn):
    got = _file(conn, source=SRC)
    row = tracker.get(conn, got.iid)
    assert (got.why, got.got, got.warned) == ("", None, False)
    assert (row["title"], row["body"], row["source"], row["src_kind"], row["src_detail"]) == (
        "폰 불편", "본문", SRC, "web", newissue.SRC_DETAIL)
    assert repos.repo_key_for(conn, got.iid) == "edge"


@pytest.mark.parametrize("repo, key", [("", ""), (repos.NO_REPO, repos.NO_REPO)])
def test_저장소를_안_정하거나_없음으로_만든다(conn, repo, key):
    assert repos.repo_key_for(conn, _file(conn, repo=repo).iid) == key


def test_같은_source_면_이슈_하나에_같은_번호다(conn):
    a = _file(conn, source=SRC, dedup=False)
    b = _file(conn, source=SRC, dedup=False, title="고친 제목")
    assert a.iid == b.iid and b.why == "" and _count(conn) == 1
    assert _file(conn, source="idea:b1#2", dedup=False).iid != a.iid        # 제목이 같아도 다른 건이다


def test_create_core_는_팀으로_올린_이슈의_지금_번호를_준다(conn, monkeypatch):
    a = _file(conn, source=SRC).iid
    monkeypatch.setattr(tracker, "forward_sealed", lambda c, iid: {a: 777}.get(iid, iid))
    assert issues.create_core(conn, {"title": ["x"], "body": [""]}, source=SRC) == (777, "", "")


def test_앞선_찾기를_비켜_간_겹침도_그_번호다(conn, monkeypatch):
    """찾은 뒤 만들기 앞에 다른 프로세스가 먼저 만든 경우 — 유니크 색인이 막고 그 번호를 준다."""
    a = _file(conn, source=SRC).iid
    real, asked = tracker.row_by_source_any_kind, []

    def late(c, source):
        asked.append(source)
        return None if len(asked) == 1 else real(c, source)
    monkeypatch.setattr(tracker, "row_by_source_any_kind", late)
    assert _file(conn, source=SRC, dedup=False).iid == a and _count(conn) == 1


def test_before_가_거절하면_안_만든다(conn):
    got = _file(conn, before=lambda: {"why": "이미 만들었다", "issue": 5}, after=lambda iid: pytest.fail("안 만들었다"))
    assert got.iid is None and got.why == "이미 만들었다" and got.got == {"why": "이미 만들었다", "issue": 5}
    assert _count(conn) == 0


@pytest.mark.parametrize("after", [lambda iid: False, lambda iid: 1 / 0])
def test_after_가_지면_이슈는_남고_알린다(conn, after, capsys):
    got = _file(conn, after=after)
    assert got.warned and got.why == "" and tracker.get(conn, got.iid) is not None


def test_after_는_찾은_이슈에도_불린다(conn):
    seen = []
    a = _file(conn, source=SRC, after=seen.append)
    assert a.warned                                     # `append` 는 None 을 낸다 — 됐다고 말하지 않으면 안 된 것이다
    _file(conn, source=SRC, after=lambda iid: seen.append(iid) or True)
    assert seen == [a.iid, a.iid]


def test_before_와_after_는_씨앗_잠금_안이다(conn):
    held = []
    _file(conn, before=lambda: held.append(newissue._SEED_LOCK.locked()), after=lambda iid: held.append(newissue._SEED_LOCK.locked()) or True)
    assert held == [True, True] and not newissue._SEED_LOCK.locked()


def test_보통_만들기는_씨앗_잠금을_안_기다린다(conn):
    with newissue._SEED_LOCK:
        assert _file(conn).iid


def test_모르는_저장소와_빈_제목은_까닭으로_진다(conn):
    got = _file(conn, repo="nope")
    assert got.iid is None and got.code == 400 and got.why and got.got is None
    assert _file(conn, title="").iid is None and _count(conn) == 0
