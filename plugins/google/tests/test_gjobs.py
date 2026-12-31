"""google 배치 잡 넷의 카탈로그 줄·payload·등록 경로(이슈 #559·#363) — 판 G 이사 커밋 3 이
핵심 `tests/test_batch.py`·`tests/test_batch_nightly.py` 의 google 몫을 옮겼다.

핵심 쪽은 등록 경로의 성질(멱등·등록은 발사가 아니다·사람이 고친 잡을 안 되돌린다)을 핵심 잡으로 잰다.
여기는 이 플러그인 잡의 시각 표·payload 와 「제 시각에 실제로 뜬다」를 잰다. 시각 이관표(`batch.RESCHED_406`)와
그 그물 둘은 라이브 DB 에 맞는 행이 0 이라 함께 지웠다(이슈 #1051, 결정 1049.10). 잡은 테스트마다
`ghelpers.add_jobs()` 로 핵심 표에 넣는다(루트 conftest 가 표를 핵심 기준으로 돌린다)."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import batch  # noqa: E402
import gjobs  # noqa: E402
import tracker  # noqa: E402
from helpers import clocks_in  # noqa: E402

ITEMS = {k: i for k, i, _f in gjobs.JOBS}
FRI_EARLY = "2026-08-21T00:05:00"   # 금요일, 그날 슬롯이 아직 하나도 안 왔다
FRI_NOON = "2026-08-21T12:00:00"    # 오전 슬롯은 지났고 오후·저녁 슬롯은 아직
FRI_LATE = "2026-08-21T23:50:00"    # 그날 슬롯이 전부 지난 시각
MON_LATE = "2026-08-24T23:55:00"    # 평일 잡이 전부 차례인 시각
DAY_BRIEFING = ("day-open", "day-close")
# 월요일 밤에 차례가 오는 잡 — 이 플러그인의 평일 잡 셋과 핵심의 평일 잡 둘, 월요일 잡(보류 재고·위임 처분 표본 대조),
# 매일 잡(판 깨우기·세션이 정한 것), 이 플러그인의 월요일 잡(오래된 초안 정리).
# 목요일 잡(주간보고)과 금요일 잡(효과 측정)은 안 뜬다. 파생이 아니라 리터럴이다.
MONDAY = ("day-open", "day-close", "mail-draft-stale", "issue-triage", "issue-steward",
          "hold-review", "pan-wake", "dispose-digest", "dispose-release", "dispose-sample", "mail-draft-prune",
          "retention-measure", "secretary-renew", "secretary-swap", "console-copy", "stale-sweep", "usage-scan", "usage-share", "map-layout", "map-names")


@pytest.fixture(autouse=True)
def _google_jobs():
    ghelpers.add_jobs()


# ── 카탈로그 줄(순수) ────────────────────────────────────────────────────────

def test_google_payloads_do_not_carry_the_time():
    """핵심 `test_catalog_payloads_do_not_carry_the_time` 와 같은 그물 — 발사기가 `_prefix_line()` 으로
    시각을 채우므로 payload 에 시각·요일 문구가 남으면 잡을 2벌로 복제할 이유가 되살아난다."""
    payloads = {k: v["payload"] for k, v in ITEMS.items() if "payload" in v}
    assert set(payloads) == {"weekly-report", "day-open", "day-close"}
    for key, p in payloads.items():
        assert clocks_in(p) == [], key


def test_google_seed_times_land_on_the_ten_minute_grid():
    """`batch.timer` 가 `OnCalendar=*:0/10` 이라 격자 밖 시각은 다음 tick 으로 밀린다(이슈 #406)."""
    off_grid = [f"{key} {at}" for key, item in ITEMS.items()
                for _dow, at in item.get("seed", ()) if int(at.split(":")[1]) % 10 != 0]
    assert off_grid == []


def test_ai_weekly_report_is_withdrawn():
    """메일 제출 폐지(2026-11-13 공지)로 AI 업무혁신 주간보고 잡을 걷었다(이슈 #1977). 라이브 DB 의 옛
    잡 행은 지우지 않는다(#742 와 같은 철수) — 그 행을 다시 켜도 「카탈로그에 없는 일이다」로 접혀
    세션을 띄우지 않고 슬롯도 태우지 않는다."""
    assert "ai-weekly-report" not in ITEMS
    assert "ai-weekly-report" not in gjobs._FNS
    assert "ai-weekly-report" not in batch.CATALOG
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "ai-weekly-report", "ai-weekly-report", "AI 업무혁신 주간보고 작성")
    tracker.batch_sched_add(conn, jid, "4", "08:40")
    job, sched = tracker.batch_job(conn, jid), tracker.batch_schedules(conn, jid)[0]
    conn.close()
    assert batch._launch(job, sched) == (False, "카탈로그에 없는 일이다: ai-weekly-report", False)


# ── 일일 브리핑 둘(이슈 #559 Task 4) ────────────────────────────────────

def test_day_open_and_day_close_are_registered_as_session_jobs():
    assert batch.CATALOG["day-open"]["action"] == "session"
    assert batch.CATALOG["day-close"]["action"] == "session"


def test_google_session_jobs_launch_in_the_console_repo(monkeypatch):
    """이 플러그인의 세션 잡 셋은 관제소 일이라 관제소 저장소에서 뜬다(이슈 #20179) — 등록 표에서 관제소 저장소를 못 찾으면
    「저장소 없음」(중립 작업 폴더)이다. 사이트 기본 저장소로 떨어지지 않는다."""
    import config
    import repos
    sessions = sorted(k for k, i in ITEMS.items() if i.get("action") == "session")
    assert sessions == ["day-close", "day-open", "weekly-report"]
    for key in sessions:
        assert batch.session_repo(batch.CATALOG[key]) == config.SELF_REPO[0] == "claude", key
    monkeypatch.setattr(config, "SELF_REPO", ("", ""))
    for key in sessions:
        assert batch.session_repo(batch.CATALOG[key]) == repos.NO_REPO, key


def test_day_briefing_payloads_ask_the_console_through_the_cli():
    """수집과 note 와 발행은 `bin/briefing` 으로 콘솔에 시킨다(이슈 #20676) — 세션은 DB 도 산출물 파일도 직접 안 연다. 명령과 지침 스크립트의
    자리는 글자로 적지 않고 `{wd_bin}`·`{wd_dir}` 로 두고, 발사 직전 `prompt_pieces.fill` 이 채운다(이슈 #1052)."""
    import config
    import prompt_pieces
    from test_personal_literals import RULES
    for key, label in (("day-open", "개시"), ("day-close", "마감")):
        raw = batch.CATALOG[key]["payload"]
        assert not RULES["self_loc"].search(raw) and not RULES["deploy_loc"].search(raw), key
        assert "~/.claude/tools/" not in raw and "note.json" not in raw, key
        filled = prompt_pieces.fill_machine(prompt_pieces.fill(raw))   # 실행기가 채운다(이슈 #1153)
        for verb in ("collect", "note", "publish"):
            assert f"{config.CLI_BIN}/briefing {verb} {label}" in filled, (key, verb)
        assert f"{config.DEPLOY_DIR or config.WD_DIR}/plugins/google/briefing.py guide" in filled, key
        assert "300000" in filled, key                # 수집은 240초까지 걸리고 Bash 의 기본 시한은 120초다
        assert "{wd_" not in filled, key


def test_day_briefing_payloads_each_carry_only_their_own_slot():
    """«마감» 지시문이 `open` 을 부르거나 그 반대면 잘못된 날짜·집계 창을
    잰다 — CLI 인자만 겨눈다. 맨 문자열 "open"/"close" 로 검사하면
    `issues_closed`/`issues_closed_machine` 같은 정당한 facts 필드 이름과
    오탐한다(둘 다 부분 문자열로 "close" 를 포함한다)."""
    open_payload = batch.CATALOG["day-open"]["payload"]
    close_payload = batch.CATALOG["day-close"]["payload"]
    assert "--slot open" in open_payload and "collect 개시" in open_payload
    assert "--slot close" not in open_payload and "마감" not in open_payload
    assert "--slot close" in close_payload and "collect 마감" in close_payload
    assert "--slot open" not in close_payload and "개시" not in close_payload


def test_day_briefing_payloads_hand_the_note_contract_to_briefing_guide():
    """note 계약과 작성 규칙은 `briefing.py guide` 가 정본이다(이슈 #602) —
    payload 가 규칙을 다시 들면 검증기와 지시문이 두 파일로 갈라진다."""
    for key, slot in (("day-open", "open"), ("day-close", "close")):
        payload = batch.CATALOG[key]["payload"]
        assert "{wd_dir}/plugins/google/briefing.py guide --slot %s" % slot in payload, key
        assert "schema" not in payload, key


# ── 등록 경로(이슈 #164) ─────────────────────────────────────────────────────

def test_registering_plants_the_google_jobs_on_a_seeded_db():
    """운영 DB 모양 — 옛 주간보고 둘이 이미 서 있고(AI 주간보고 행은 #1977 뒤 카탈로그 밖 고아 행이다) 시드 마커도 섰다. 뒤에 들어온 브리핑 둘·회신 초안
    체류가 잡으로 나타나야 한다(안 나타나면 켜도 아무것도 안 도는 조용한 미실행)."""
    conn = tracker.connect()
    for key in ("weekly-report", "ai-weekly-report"):
        jid = tracker.batch_job_create(conn, key, key, key)
        tracker.batch_sched_add(conn, jid, "*", "09:00")
    tracker.setting_set(conn, batch.SEED_MARKER_KEY, "1")

    added = batch.ensure_catalog_jobs(conn, FRI_EARLY)

    assert set(DAY_BRIEFING + ("mail-draft-stale", "mail-draft-prune")) <= set(added)
    assert not {"weekly-report", "ai-weekly-report"} & set(added)
    conn.close()


def test_registering_leaves_a_future_evening_slot_alone():
    """정오에 등록하면 저녁 브리핑(18:10)은 오늘 제 시각에 와야 하고, 아침 브리핑(08:10)은 소진된다."""
    conn = tracker.connect()
    batch.ensure_catalog_jobs(conn, FRI_NOON)
    jobs = {(j.get("catalog_key") or ""): j for j in tracker.batch_jobs(conn)}
    pending = {(key, s["at"]): s["last_run"] is None
               for key in DAY_BRIEFING
               for s in tracker.batch_schedules(conn, jobs[key]["id"])}
    assert pending == {("day-open", "08:10"): False, ("day-close", "18:10"): True}
    conn.close()


def test_registered_jobs_actually_fire_at_their_hour(monkeypatch):
    """금요일 밤에 등록한 잡이 월요일 제 시각에는 실제로 뜬다(등록의 소진이 잡을 죽이지 않는다).

    **실행·게이트·표식 함수는 전부 스텁이다** — 스텁이 빠진 러너는 IMAP 을 실제로 탄다. 그래서 스텁
    표가 등록된 이름과 **정확히 같은지**부터 단언한다 — 새 러너가 생기면 여기서 먼저 선다."""
    runners = {name: (lambda: (True, "스텁")) for name in ("issue_triage", "hold_review", "pan_wake",
                                                                 "mail_draft_stale", "dispose_digest", "dispose_release",
                                                                 "dispose_sample", "mail_draft_prune",
                                                                 "retention_measure", "usage_scan", "usage_share", "secretary_renew", "secretary_swap", "console_copy", "stale_sweep",
                                                                 "tmp_sweep", "stray_procs", "map_layout", "map_names")}
    assert set(runners) == set(batch.RUNNERS)
    for name, fn in runners.items():
        monkeypatch.setitem(batch.RUNNERS, name, fn)
    assert set(batch.GATES) == {"steward_has_work", "effect_every_4_weeks"}
    monkeypatch.setitem(batch.GATES, "steward_has_work", lambda manual=False: (True, "볼 이슈 있음"))
    monkeypatch.setitem(batch.GATES, "effect_every_4_weeks", lambda manual=False: (True, "4주 회차"))
    assert set(batch.AFTER_LAUNCH) == {"steward_open_lease"}
    monkeypatch.setitem(batch.AFTER_LAUNCH, "steward_open_lease", lambda note="": (True, "스텁"))
    conn = tracker.connect()
    batch.ensure_catalog_jobs(conn, FRI_LATE)
    conn.close()

    launched, failed = batch.run_due(MON_LATE)

    assert failed == 0
    assert launched == len(MONDAY)
    conn = tracker.connect()
    key_of = {j["id"]: j.get("catalog_key") for j in tracker.batch_jobs(conn)}
    fired = {key_of[r["job_id"]] for r in tracker.batch_runs(conn, limit=50)}
    assert fired == set(MONDAY)
    conn.close()
