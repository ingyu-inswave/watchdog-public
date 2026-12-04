"""코드 코멘트 우편함(이슈 #746) — 형식·한 번만 전달·경로 관문·용량 상한·청소."""
import fcntl
import os
import threading
import time

import pytest

import codeinbox

SID = "0f0e0d0c-1111-4222-8333-944455556666"
OTHER_SID = "2b2b2b2b-2222-4222-8222-222222222222"


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CODE_INBOX", str(tmp_path / "inbox"))


def test_post_then_claim_delivers_once_and_records_the_time():
    mid = codeinbox.post(SID, "전문", "요약", {"n": 1})
    assert codeinbox.status(SID, mid) == ("pending", "")
    recs = codeinbox.claim(SID)
    assert [r["id"] for r in recs] == [mid] and recs[0]["text"] == "전문"
    assert codeinbox.claim(SID) == []
    state, at = codeinbox.status(SID, mid)
    assert state == "delivered" and at


def test_over_the_cap_the_short_form_rides_with_the_full_text_path():
    full = "가" * (codeinbox.CONTEXT_MAX + 1)
    codeinbox.post(SID, full, "요약본", {})
    rec = codeinbox.claim(SID)[0]
    assert rec["text"].startswith("요약본") and rec["md"] in rec["text"]
    with open(rec["md"], encoding="utf-8") as f:
        assert f.read() == full


def test_malformed_session_id_never_touches_the_filesystem(tmp_path):
    with pytest.raises(ValueError):
        codeinbox.post("../../etc", "x", "x", {})
    assert codeinbox.claim("../x") == [] and not codeinbox.pending_any("../x")
    assert codeinbox.status(SID, "../x") == ("missing", "")
    assert not (tmp_path / "etc").exists()


def test_concurrent_claims_deliver_each_message_exactly_once():
    mids = {codeinbox.post(SID, f"t{i}", "s", {}) for i in range(20)}
    got, lock = [], threading.Lock()

    def worker():
        recs = codeinbox.claim(SID)
        with lock:
            got.extend(r["id"] for r in recs)

    ts = [threading.Thread(target=worker) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(got) == sorted(mids)


def test_joined_stays_under_the_hook_output_cap():
    for _ in range(3):
        codeinbox.post(SID, "나" * 4000, "s", {})
    out = codeinbox.joined(codeinbox.claim(SID))
    assert len(out) < 10000 and "우편이 더 있다" in out


def test_where_roundtrip_and_malformed_ids_are_ignored():
    codeinbox.where_set(SID, "/tmp/wt", "CwdChanged", pid=123)
    w = codeinbox.where_all()
    assert w[SID]["cwd"] == "/tmp/wt" and w[SID]["pid"] == 123 and w[SID]["at"]
    codeinbox.where_set("nope", "/x", "SessionStart")
    assert "nope" not in codeinbox.where_all()


# --- ruling P7: 상한 클램프 -------------------------------------------------

def test_post_clamps_short_and_path_stays_intact_even_when_short_itself_is_huge():
    full = "가" * (codeinbox.CONTEXT_MAX + 1)
    short = "나" * 20000
    codeinbox.post(SID, full, short, {})
    rec = codeinbox.claim(SID)[0]
    assert len(rec["text"]) <= codeinbox.CONTEXT_MAX
    assert rec["md"] in rec["text"]
    with open(rec["md"], encoding="utf-8") as f:
        assert f.read() == full


def test_joined_of_over_cap_posts_stays_under_the_hard_cap():
    for _ in range(3):
        codeinbox.post(SID, "가" * (codeinbox.CONTEXT_MAX + 1), "나" * 20000, {})
    out = codeinbox.joined(codeinbox.claim(SID))
    assert len(out) <= 10000


def test_joined_cuts_an_individually_oversized_record_with_a_visible_marker():
    # post() 를 거치지 않은 손수 만든 레코드 — joined() 자신이 최종 방어선이어야 한다.
    rec = {"id": "x", "at": "", "text": "다" * 15000, "md": "/tmp/fake/whatever.md", "meta": {}}
    out = codeinbox.joined([rec])
    assert len(out) <= 10000
    assert "/tmp/fake/whatever.md" in out and "잘림" in out


# --- ruling P16a: 청소 --------------------------------------------------------

def test_sweep_removes_stale_where_delivered_and_orphan_md_but_keeps_fresh_pending():
    # claim() 은 그 시점에 대기 중인 것 전부를 집는다 — 매 통마다 바로 집어야
    # "이건 집힌 채 신선, 저건 아직 대기" 조합을 만들 수 있다.
    codeinbox.where_set(SID, "/tmp/old", "CwdChanged")
    mid_delivered = codeinbox.post(SID, "전문1", "요약1", {})
    codeinbox.claim(SID)
    mid_fresh_delivered = codeinbox.post(SID, "전문3", "요약3", {})
    codeinbox.claim(SID)                        # 이것도 집혔지만 mtime 은 안 건드린다 — 신선하다
    mid_fresh_pending = codeinbox.post(SID, "전문2", "요약2", {})  # 안 집는다 — 대기로 남긴다

    mroot = codeinbox.root()
    old_time = time.time() - 8 * 86400
    where_file = os.path.join(mroot, "where", SID + ".json")
    delivered_file = os.path.join(mroot, SID, "delivered", mid_delivered + ".json")
    orphan_md = os.path.join(mroot, SID, mid_delivered + ".md")
    fresh_delivered_file = os.path.join(mroot, SID, "delivered", mid_fresh_delivered + ".json")
    fresh_md = os.path.join(mroot, SID, mid_fresh_delivered + ".md")
    os.utime(where_file, (old_time, old_time))
    os.utime(delivered_file, (old_time, old_time))
    os.utime(orphan_md, (old_time, old_time))

    codeinbox.sweep(days=7)

    assert not os.path.exists(where_file)
    assert not os.path.exists(delivered_file)
    assert not os.path.exists(orphan_md)
    assert codeinbox.pending_any(SID)
    assert codeinbox.status(SID, mid_fresh_pending)[0] == "pending"
    # 나이 필터가 실제로 가려낸다는 증거 — 갓 집힌 통은 안 건드린다(전부 지우는 버그였다면
    # 이 둘도 함께 사라졌을 것이다).
    assert os.path.exists(fresh_delivered_file)
    assert os.path.exists(fresh_md)
    assert codeinbox.status(SID, mid_fresh_delivered)[0] == "delivered"


def test_sweep_never_removes_a_pending_messages_full_text_even_if_stale():
    mid = codeinbox.post(SID, "전문", "요약", {})
    mroot = codeinbox.root()
    md_path = os.path.join(mroot, SID, mid + ".md")
    base_dir = os.path.join(mroot, SID)
    old_time = time.time() - 30 * 86400
    os.utime(md_path, (old_time, old_time))
    os.utime(base_dir, (old_time, old_time))   # 세션 폴더 자체도 늙었다 — 그래도 대기 우편이 있다

    codeinbox.sweep(days=7)

    assert os.path.exists(md_path)
    assert codeinbox.pending_any(SID)


def test_sweep_removes_a_session_dir_with_no_pending_mail_lock_included():
    codeinbox.post(SID, "전문", "요약", {})
    codeinbox.claim(SID)                        # 더는 대기 우편이 없다
    lock = codeinbox.lock_path(SID)
    with open(lock, "w", encoding="utf-8") as f:
        f.write("")

    mroot = codeinbox.root()
    base_dir = os.path.join(mroot, SID)
    old_time = time.time() - 8 * 86400
    os.utime(base_dir, (old_time, old_time))

    codeinbox.sweep(days=7)

    assert not os.path.exists(base_dir)
    assert not os.path.exists(lock)


def test_where_set_sweeps_at_most_once_per_hour_and_only_on_session_start(monkeypatch):
    calls = []
    monkeypatch.setattr(codeinbox, "sweep", lambda *a, **k: calls.append(1))

    codeinbox.where_set(SID, "/tmp/x", "CwdChanged")
    assert calls == []                          # SessionStart 가 아니면 안 돈다

    codeinbox.where_set(SID, "/tmp/a", "SessionStart")
    assert len(calls) == 1

    codeinbox.where_set(SID, "/tmp/b", "SessionStart")
    assert len(calls) == 1                      # 한 시간 안 — 스로틀

    marker = os.path.join(codeinbox.root(), ".swept")
    old_time = time.time() - 3601
    os.utime(marker, (old_time, old_time))

    codeinbox.where_set(SID, "/tmp/c", "SessionStart")
    assert len(calls) == 2                      # 마커가 한 시간 넘게 늙었다 — 다시 돈다


# --- 리뷰 라운드 1: sweep() vs claim() 뮤테이션 락 경합 --------------------------

def test_sweep_skips_a_session_whose_mutation_lock_is_held_but_cleans_others():
    """sweep() 도중인 세션의 뮤테이션 락을 테스트가 직접 쥐고 있으면 그 세션은
    통째로 건너뛴다(디렉터리 삭제도 개별 청소도 안 한다) — 다른(안 바쁜) 세션은
    평소대로 청소된다. 락을 놓은 뒤엔 claim()/post() 가 교착 없이 정상 동작한다."""
    codeinbox.post(SID, "전문", "요약", {})
    codeinbox.claim(SID)                         # 더는 대기 우편이 없다 — 삭제 후보로 만든다
    codeinbox.post(OTHER_SID, "전문", "요약", {})
    codeinbox.claim(OTHER_SID)

    mroot = codeinbox.root()
    busy_base = os.path.join(mroot, SID)
    other_base = os.path.join(mroot, OTHER_SID)
    old_time = time.time() - 8 * 86400
    os.utime(busy_base, (old_time, old_time))
    os.utime(other_base, (old_time, old_time))

    lk = open(os.path.join(busy_base, ".mutate.lock"), "a")
    fcntl.flock(lk, fcntl.LOCK_EX)                # 테스트가 SID 의 뮤테이션 락을 쥔다
    try:
        codeinbox.sweep(days=7)
        assert os.path.exists(busy_base)          # 바빠서 건너뛰었다 — 안 지워졌다
        assert not os.path.exists(other_base)      # 안 바쁜 세션은 정상 청소됐다
    finally:
        fcntl.flock(lk, fcntl.LOCK_UN)
        lk.close()

    # 락을 놓은 뒤 — 교착 없이 claim()/post() 가 정상 동작한다.
    mid2 = codeinbox.post(SID, "전문2", "요약2", {})
    recs = codeinbox.claim(SID)
    assert [r["id"] for r in recs] == [mid2]
