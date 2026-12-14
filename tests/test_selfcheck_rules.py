"""자체 점검의 「규칙」(이슈 #20293 판 2) — 저장소마다와 공통에 고칠 것이 처음 생기면 한 번, 풀리면 한 번."""
import json
import time

import cache
import rules
import selfcheck
import state
import tracker
from helpers import capture_notes, notices_to_phone

NOW = 2_000_000


def _got(common_fix=0, repos=(("aa", "에이", 0, None),)):
    first = {"title": "규칙 파일이 글자 상한을 넘었다", "kind": "over"}
    probs = [{"st": "fix", "title": first["title"], "kind": "over"}] * common_fix
    return {"common": {"fix": common_fix, "problems": probs},
            "repos": [{"key": k, "name": n, "fix": f, "first": first if f else None, "error": e} for k, n, f, e in repos]}


def test_first_fix_rings_once_then_quiet_then_recovers(monkeypatch):
    notes = capture_notes(monkeypatch)
    notices_to_phone()
    st = {}
    selfcheck.rules_round(st, NOW, _got(repos=(("aa", "에이", 2, None),)))
    selfcheck.rules_round(st, NOW + 300, _got(repos=(("aa", "에이", 3, None),)))      # 더 생겨도 조용
    selfcheck.rules_round(st, NOW + 600, _got())
    titles = [n["title"] for n in notes]
    assert titles == ["이상 · 규칙에 고칠 것이 생겼다 — 에이 규칙 파일이 글자 상한을 넘었다 외 1",
                      "기록 · 규칙 고칠 것이 풀렸다 — 에이"]
    assert "/rules?repo=aa" in notes[0]["url"]


def test_error_repo_gives_no_observation(monkeypatch):
    notes = capture_notes(monkeypatch)
    notices_to_phone()
    st = {}
    selfcheck.rules_round(st, NOW, _got(repos=(("aa", "에이", 1, None),)))
    selfcheck.rules_round(st, NOW + 300, _got(repos=(("aa", "에이", 0, {"kind": "git", "text": "x"}),)))
    assert len(notes) == 1 and st["rules:aa"]["status"] == "fail"           # 복구로 치지 않고 칸도 남긴다


def test_unregistered_repo_state_is_forgotten(monkeypatch):
    capture_notes(monkeypatch)
    st = {}
    selfcheck.rules_round(st, NOW, _got(repos=(("aa", "에이", 1, None), ("bb", "비", 1, None))))
    selfcheck.rules_round(st, NOW + 300, _got(repos=(("aa", "에이", 1, None),)))
    assert "rules:bb" not in st and "rules:aa" in st


def test_common_part_rings_with_none_scope_link(monkeypatch):
    notes = capture_notes(monkeypatch)
    notices_to_phone()
    selfcheck.rules_round({}, NOW, _got(common_fix=1))
    assert notes[0]["title"].startswith("이상 · 규칙에 고칠 것이 생겼다 — 공통") and "/rules?repo=none" in notes[0]["url"]


def test_run_survives_rules_failure_and_keeps_checks_free_of_rules(monkeypatch):
    capture_notes(monkeypatch)
    monkeypatch.setattr(selfcheck, "gather", lambda now: [])
    monkeypatch.setattr(selfcheck, "_rules_data", lambda: (_ for _ in ()).throw(OSError("x")))
    assert selfcheck.run(NOW) == []
    monkeypatch.setattr(selfcheck, "_rules_data", lambda: _got(repos=(("aa", "에이", 1, None),)))
    assert all(not r["name"].startswith("rules:") for r in selfcheck.run(NOW + 300))
    assert "rules:aa" in state.load(selfcheck.config.SELFCHECK_STATE_PATH)


def test_no_data_changes_no_state():
    st = {"rules:aa": {"status": "fail", "since": NOW}}
    assert selfcheck.rules_round(st, NOW + 300, None) == []
    assert st == {"rules:aa": {"status": "fail", "since": NOW}}


def test_rules_data_uses_fresh_cache_else_measures_synchronously(monkeypatch):
    conn = tracker.connect()
    try:
        lim = rules.limits(conn)
    finally:
        conn.close()
    name = rules.cache_name(None, lim)
    calls = []
    monkeypatch.setattr(rules, "measure", lambda scope_key, lim=None: calls.append(scope_key) or {"marker": len(calls)})
    monkeypatch.setattr(cache, "load", lambda n, ttl=cache.TTL_SEC: ({"marker": "hit"}, 5) if (n, ttl) == (name, selfcheck.ALERT_TTL_S) else None)
    assert selfcheck._rules_data() == {"marker": "hit"} and calls == []         # 신선한 캐시는 그대로
    monkeypatch.setattr(cache, "load", lambda n, ttl=cache.TTL_SEC: None)
    seen = {}

    def fake_cached(n, fetch, fresh=False, ttl=cache.TTL_SEC, lag=0.0):
        seen.update(name=n, fresh=fresh)
        return fetch(), None, None, False
    monkeypatch.setattr(cache, "cached", fake_cached)
    assert selfcheck._rules_data() == {"marker": 1} and calls == [None]          # 없으면 기다려 잰다
    assert seen == {"name": name, "fresh": True}


def test_failed_measure_with_stale_cache_is_no_observation(monkeypatch):
    """재기가 실패하고 낡은 캐시 파일이 있어도 그 값으로 전이를 만들지 않는다 — 관찰 없음(상태 불변)."""
    notes = capture_notes(monkeypatch)
    notices_to_phone()
    conn = tracker.connect()
    try:
        name = rules.cache_name(None, rules.limits(conn))
    finally:
        conn.close()
    cache.save(name, _got(repos=(("aa", "에이", 0, None),)))
    path = cache._path(name)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data["ts"] = time.time() - 3 * 86400                                       # 사흘 묵은 값(고칠 것 0)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)

    def boom(scope_key, lim=None):
        raise OSError("재기 실패")
    monkeypatch.setattr(rules, "measure", boom)
    assert selfcheck._rules_data() is None
    st = {"rules:aa": {"status": "fail", "since": NOW}, "rules:common": {"status": "fail", "since": NOW}}
    before = json.loads(json.dumps(st))
    assert selfcheck.rules_round(st, NOW + 300, selfcheck._rules_data()) == []
    assert st == before and notes == []                                        # 낡은 ok 로 복구 알림을 만들지 않는다
