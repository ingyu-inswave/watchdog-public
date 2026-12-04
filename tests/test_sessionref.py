"""세션 제공자 자리(⑦, 이슈 #961 판 B Task 6) — 제공자가 없을 때 핵심 화면이 링크 없이 선다.

예전엔 mangru 가 없어도 세션 배지·발사 줄·대화 검색 행이 `/ai/s/…` 링크를 냈고, 그 링크는
404 였다. 이제 핵심은 `sessionref.get()` 에게만 묻고, 제공자가 없으면 `NULL` 이 빈 값을 내
**링크 없음**이 된다(의도한 새 상태). 제공자가 있을 때 화면이 그대로인지는 각 화면의 기존
테스트가 잰다(콘솔이 꽂는 임시 제공자, 또는 `helpers.fake_sessions`).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import batch  # noqa: E402
import console  # noqa: E402
import issues  # noqa: E402
import livediff  # noqa: E402
import plugin_registry  # noqa: E402
import search  # noqa: E402
import searchq  # noqa: E402
import sessionref  # noqa: E402
import talk  # noqa: E402
import tracker  # noqa: E402
import verdict  # noqa: E402
from helpers import fake_sessions, mark_catalog_registered, no_sessions, sync_index  # noqa: E402

FULL = "9b8aebbc-1111-4222-8333-444455556666"


def test_null_answers_every_method_with_an_empty_value():
    n = sessionref.NULL
    assert all(callable(getattr(n, m)) for m in sessionref.METHODS)
    assert (n.href("s"), n.resolve_refs(["a"]), n.resolve_ref("a"), n.exists("s"),
            n.search("q"), n.by_id(["s"]), n.label({}), n.index_seen()) == (
        "", {}, "", False, [], {}, "", "")


def test_get_falls_back_to_null_without_a_provider(monkeypatch):
    no_sessions(monkeypatch)
    assert sessionref.get() is sessionref.NULL


def test_a_raising_provider_folds_into_the_empty_value(monkeypatch, capsys):
    """제공자 결함 하나가 핵심 화면을 죽이지 않는다 — 감싸개가 빈 값으로 접고 stderr 에 적는다."""
    fake = fake_sessions(monkeypatch)

    def boom(*a):
        raise RuntimeError("색인 잠김")
    monkeypatch.setattr(fake, "search", boom)
    assert sessionref.get().search("q") == []
    assert "search 실패" in capsys.readouterr().err
    assert sessionref.get().href("s1") == "/ai/s/claude-code/s1"   # 다른 메서드는 그대로


def test_session_links_absent_without_provider(tmp_path, monkeypatch):
    """`/issues/<id>` 세션 배지·대화 링크, `/batch` 발사 줄, 검색 대화 행이 링크 없이 그려진다."""
    # 먼저 제공자가 **있으면** 같은 입력에서 링크가 서는지 못 박는다 — 안 그러면 아래
    # 「없음」 단언이 아무것도 안 그린 화면을 보고 초록을 낸다.
    fake = fake_sessions(monkeypatch, refs=[FULL])
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    mark_catalog_registered(conn)
    iid = tracker.create(conn, title="세션 출처", src=("session", "직접", FULL[:8]), size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", FULL, FULL[:8])
    jid = tracker.batch_job_create(conn, "a", "cut-gate-effect", "잡")
    sched = tracker.batch_sched_add(conn, jid, "3", "08:30")
    tracker.batch_mark_run(conn, jid, sched, "08:30", True, f"세션 {FULL[:8]} 발사")
    conn.close()
    root = tmp_path / "talk"
    (root / "esq").mkdir(parents=True)
    (root / "esq" / f"{FULL}.txt").write_text(
        "2026-09-16T08:00:00Z\tuser\t제공자시험낱말\n", encoding="utf-8")
    monkeypatch.setattr(talk, "TALK_DIR", str(root))
    sync_index(["talk"])                  # 대화 1층은 본문 색인에서 나온다(이슈 #1382)
    fake.rows[FULL] = {"session_id": FULL, "custom_title": "제목"}

    def screens():
        detail = issues.render_issue_detail("tok", iid, agents={}, ttyd_base="")[1]
        page = batch.render_page("tok")
        hits = search.find_all(searchq.parse("~제공자시험낱말"), "talk")["talk"]
        return detail, page, hits

    detail, page, hits = screens()
    assert f'href="/ai/s/claude-code/{FULL}"' in detail
    assert f'href="/ai/s/claude-code/{FULL}"' in page
    assert hits[0]["href"] == f"/ai/s/claude-code/{FULL}"

    no_sessions(monkeypatch)
    detail, page, hits = screens()
    assert "/ai/s/" not in detail and FULL[:8] in detail    # 배지는 글자로 남는다
    assert "/ai/s/" not in page and f"세션 {FULL[:8]} 발사" in page
    assert [(h["title"], h["href"]) for h in hits] == [(FULL[:8], "")]
    assert "<a " not in search._talk_rows(hits)


def test_other_link_sites_have_no_link_without_provider(monkeypatch):
    """콘솔 세션 카드·회차 카드·라이브 배지 — 같은 계약."""
    no_sessions(monkeypatch)
    agent = {"id": "abcd1234", "sid": FULL, "name": "n", "kind": "background",
             "state": "working", "cwd": "/tmp"}
    assert "/ai/s/" not in console._agent_card(agent, "tok")
    assert "/ai/s/" not in verdict._session_line({"claude_sid": FULL})
    assert livediff._session_href(FULL) == ""
