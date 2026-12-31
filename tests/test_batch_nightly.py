"""야간·낡음 잡 철수(#742) · 뒤늦은 카탈로그 항목의 등록 경로(이슈 #164).

두 가지를 잰다.

① **철수**(#742) — EdgeSquare 야간 풀테스트·매뉴얼 낡음 두 트랙은 143 팀 서버로
   옮겼다(#630, 컷오버 2026-09-23). 관제소에는 그 흔적이 카탈로그·러너·게이트·표식
   이름 어디에도 없어야 하고, 라이브 DB 에 남은 옛 행은 사람이 지우기 전까지 **아무것도
   안 띄우고** 접혀야 하며, 배치 화면은 143 리포트를 가리켜야 한다.
② **등록 경로**(`ensure_catalog_jobs`) — `ensure_catalog_seed` 는 "한 번이라도
   심었나" 하나만 보므로 그 마커가 선 **뒤에** 코드로 들어온 항목은 운영 DB 에
   영영 안 나타난다. 그 구멍을 키 단위 마커로 메우되, 메우면서 이 저장소가
   비싸게 배운 세 가지를 깨면 안 된다:
   - 멱등이어야 한다(두 번 돌려도 같은 행)
   - **등록이 곧 발사면 안 된다** — 심은 직후 tick 이 세션을 띄우면 배포가
     ~390MB 세션을 낳는다(`handle_new` 가 같은 이유로 `is_due` 로 미리 소진한다)
   - 사람이 지우거나 끄거나 고친 잡을 되돌리면 안 된다(2026-08-21 사용자 결정)
   이 경로로 처음 들어온 것은 야간 넷이었다 — 지금은 핵심 잡(슬롯이 셋인 이슈 정리 등)으로
   잰다. EdgeSquare 잡(CI 둘·배치 push 등)의 시각 표는 판 D(#998)에서 그 잡과 함께
   `plugins/edgesquare/tests/test_esq_batch_registration.py` 로 옮겼다.

시각 이관(`ensure_catalog_reschedule`, 이슈 #406)은 라이브 DB 에 맞는 행이 0 이라 표와 함께
지웠다(이슈 #1051, 결정 1049.10).
"""

import re

import batch
import tracker
from helpers import LiveConsole

# 금요일 — 하루를 고정해 시각 갈래를 가른다.
FRI_EARLY = "2026-08-21T00:05:00"   # 그날 슬롯이 아직 하나도 안 왔다
FRI_NOON = "2026-08-21T12:00:00"    # 오전 슬롯은 지났고 오후·저녁 슬롯은 아직
FRI_LATE = "2026-08-21T23:50:00"    # 그날 슬롯이 전부 지난 시각
# 월요일 밤 — 평일 잡이 전부 차례인 시각(플러그인의 월요일 잡도 — 그쪽 tests 가 같은 시각을 쓴다).
MON_LATE = "2026-08-24T23:55:00"

# 143 으로 옮겨 #742 에서 걷어낸 열 키 — 야간 넷·낡음 넷에 #630 임시 대조 잡과 낡음
# 초안 SLA(입력이 컷오버로 끊겼다)를 더한 것이다. 이름표(러너·게이트·표식)도 함께 걷었다.
RETIRED = ("esq-nightly-full", "esq-nightly-collect", "esq-nightly-repair",
           "esq-nightly-report", "esq-nightly-parallel-compare",
           "esq-docs-stale-kick", "esq-docs-stale-collect", "esq-docs-stale-draft",
           "esq-docs-stale-report", "esq-docs-stale-sla")
RETIRED_RUNNERS = ("nightly_kick", "nightly_collect", "nightly_report",
                   "docs_stale_kick", "docs_stale_collect", "docs_stale_report",
                   "docs_stale_sla")
RETIRED_GATES = ("nightly_failed", "docs_stale_new")
RETIRED_MARKS = ("nightly_mark_repair",)

# 이 파일의 등록 경로 테스트는 카탈로그 키를 하드코딩으로 나열한다(파생이 아니라 리터럴로 — 새 키가
# 늘 때마다 여기를 의식적으로 고치게 하려는 의도다). 늘어도 여기를 안 고치면 아래 등록 경로 테스트가
# 조용히 못 잡는 게 아니라 **바로 RED** 로 알린다. 일일 브리핑 둘·주간보고 둘·회신 초안 체류 알림은
# 판 G 가 google 플러그인(`plugins/google/tests/test_gjobs.py`)으로 옮겼다.
EFFECT = ("cut-gate-effect",)
# AI 분류기(이슈 #703 spec §8) — issue_summary(#552) 레일 위에서 미판정
# 이슈에 크기·담당·선행조건을 제안하는 command 잡. EFFECT 와 같은 급의
# 단일 항목이라 따로 상수를 둔다.
ISSUE_TRIAGE = ("issue-triage",)
# 이슈 관리인(이슈 #914) — 판정 대기 백로그를 위임 정책 안에서 처리하는 session 잡.
# 게이트(볼 이슈 0건·열린 실행권이면 접는다)와 발사 후 훅(실행권)을 단다. 하루 1회
# 발사 잡(issue-launch)을 걷고 그 자리에 섰다 — 걷은 쪽 그물은 이 파일 끝에 있다.
# 슬롯이 셋(평일 09·13·17시)이라 「지난 슬롯은 소진, 안 온 슬롯은 그대로」 를 한 잡 안에서
# 가를 수 있어 등록 경로의 대표로 쓴다(판 D 전에는 CI 둘이 그 자리였다).
ISSUE_STEWARD = ("issue-steward",)
# 보류 재고(이슈 #1325) — 오래된 보류를 결정으로 묻는 command 잡. 월요일 한 슬롯.
HOLD_REVIEW = ("hold-review",)
# 판 깨우기(이슈 #1779 D3) — 기다림 판의 날짜가 되면 같은 이슈를 다시 띄우는 command 잡. 매일 08:00.
PAN_WAKE = ("pan-wake",)
# 저녁 알림 「세션이 정한 것」(이슈 #1963·#20794) — 정한 것과 위임 처분을 하루 한 번 알림 하나로 보이는 command 잡. 매일 18:30.
DISPOSE_DIGEST = ("dispose-digest",)
# 위임대기 풀기(이슈 #20794) — 보고한 다음 날 아침에 풀고 띄우는 command 잡. 매일 09:10.
DISPOSE_RELEASE = ("dispose-release",)
# 위임 처분 표본 대조(이슈 #1963) — 지난주 위임 처분 K건을 결정으로 묻는 command 잡. 월요일 10:10.
DISPOSE_SAMPLE = ("dispose-sample",)
# 보관 자리 크기 재기(이슈 #2325) — 보관 정책 대장의 자리를 재는 command 잡. 매일 05:10.
RETENTION_MEASURE = ("retention-measure",)
# 토큰 사용량 모으기(이슈 #20436) — 대화 기록을 이어 읽는 command 잡. 매시 :50.
USAGE_SCAN = ("usage-scan",)
# 토큰 사용량 팀에 보내기(이슈 #20436 판 4) — 설정이 켜진 때만 보내는 command 잡. 하루 세 번(09:00·13:00·19:00).
USAGE_SHARE = ("usage-share",)
# 조수 교체(이슈 #20111) — 조수에게 세대를 넘기라고 시키는 command 잡. 매일 04:30.
SECRETARY_RENEW = ("secretary-renew",)
# 조수 낮 교체(이슈 #20568 판 2) — 10분 tick 이 부르고 스케줄은 매일 13:30. 잡이 켜고 끄기와 이력을 든다.
SECRETARY_SWAP = ("secretary-swap",)
# 묵은 이슈 정리(이슈 #20259) — 월요일 10:40
STALE_SWEEP = ("stale-sweep",)
# 임시 폴더 정리(이슈 #20354) — 지우는 command 잡이라 꺼진 채 심긴다. 켜기 전에는 아래 월요일 목록에 안 든다.
TMP_SWEEP = ("tmp-sweep",)
CONSOLE_COPY = ("console-copy",)
# 전체 지도 자리 셈(이슈 #20806) — 이슈의 자리를 셈해 적는 command 잡. 매일 04:50.
MAP_LAYOUT = ("map-layout", "map-names")
# 월요일 밤에 차례가 오는 핵심 잡 — 평일 잡 전부, 월요일 잡(보류 재고·위임 처분 표본 대조), 매일 잡(판 깨우기·저녁 알림·
# 위임대기 풀기·보관 자리 크기 재기·조수 교체·사본 보내기). 금요일 잡(효과 측정)은 안 뜬다. 이것도 파생이 아니라 리터럴이다(위 EFFECT 머리말).
MONDAY = ("issue-triage", "issue-steward", "hold-review", "pan-wake", "dispose-digest", "dispose-release", "dispose-sample",
          "retention-measure", "secretary-renew", "secretary-swap", "stale-sweep", "usage-scan", "usage-share", "console-copy",
          "map-layout", "map-names")


# ── ① 철수(#742) ────────────────────────────────────────────────────────

def test_the_retired_keys_are_gone_from_the_catalog():
    """열 키가 하나라도 남으면 새 설치가 그 잡을 심고 「새 잡 만들기」 목록에도 그 일이
    다시 뜬다 — 143 이 도는 일을 관제소가 겹쳐 돌리는 길이 열린다."""
    assert [k for k in RETIRED if k in batch.CATALOG] == []


def test_the_retired_runner_gate_and_mark_names_are_gone():
    """카탈로그 키만 빼고 이름표를 남기면 걷어낸 코드가 표를 통해 반쯤 산다. 반대로
    남은 잡이 가리키는 이름표까지 지우면 그 잡이 「카탈로그가 없는 실행 이름」 으로
    조용히 접힌다 — 두 방향을 함께 잰다."""
    assert [n for n in RETIRED_RUNNERS if n in batch.RUNNERS] == []
    assert [n for n in RETIRED_GATES if n in batch.GATES] == []
    assert [n for n in RETIRED_MARKS if n in batch.AFTER_LAUNCH] == []
    for key, item in batch.CATALOG.items():
        for field, table in (("run", batch.RUNNERS), ("gate", batch.GATES),
                             ("after_launch", batch.AFTER_LAUNCH)):
            if item.get(field):
                assert item[field] in table, (key, field)


def test_a_leftover_retired_row_folds_closed():
    """카탈로그에서 빼도 라이브 DB 의 옛 행은 안 지워진다 — 지우는 것은 사람 몫이다.
    그때까지 남은 행은 **아무것도 안 띄우고 슬롯도 안 태운다**: tick 은 카탈로그 밖
    행을 아예 안 돌고, 「지금 실행」 이 닿아도 `_launch` 가 「카탈로그에 없는 일이다」
    로 접는다. 화면은 그 행에 「자동 발사 안 함」 을 달아 켜짐인데 왜 안 도는지를 말한다."""
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "esq-nightly-full", "esq-nightly-full",
                                   "EdgeSquare 야간 풀테스트")
    tracker.batch_sched_add(conn, jid, "*", "00:00")
    job = tracker.batch_job(conn, jid)
    conn.close()

    ok, detail, consume = batch._launch(job, {"dow": "*", "at": "00:00"})
    assert (ok, consume) == (False, False)
    assert "카탈로그에 없는 일이다" in detail

    assert batch.run_due(FRI_EARLY) == (0, 0)      # 00:05 — 그 행의 00:00 은 지났다
    conn = tracker.connect()
    assert tracker.batch_schedules(conn, jid)[0]["last_run"] is None, \
        "카탈로그 밖 행의 슬롯을 tick 이 태웠다"
    assert tracker.batch_runs(conn, job_id=jid) == []
    conn.close()

    html = batch.render_page("t", now=FRI_EARLY)
    head = html.index('<span class="bt-name" data-wd-name title="EdgeSquare 야간 풀테스트"')
    assert "자동 발사 안 함" in html[head:html.index("</summary>", head)]


def test_the_batch_screen_has_no_retired_option(monkeypatch):
    """철수의 보이는 쪽 — 걷어낸 일은 「새 잡 만들기」 목록에도 없다(남아 있으면 사람이 손으로
    되살린다). 라우트를 지나며 잰다(렌더 직호출은 `do_GET` 분기를 한 줄도 안 지난다). 「그 일은
    어디서 도는가」 줄(143 야간 봇)은 edgesquare 조각이다 — `test_esq_links.py` 가 잰다(이슈 #1051)."""
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, html = c.get("/batch")
    assert code == 200
    for key in RETIRED:
        assert f'<option value="{key}">' not in html, key


def test_batch_footer_slot_empty_without_plugins(monkeypatch):
    """배치 화면 맨 아래 줄은 조각 자리 `batch.footer` 다(이슈 #1051). 자리 판 안 조각은 `batch.place` 다(이슈 #20223). 조각이 없으면
    그 문단이 없고, 핵심 설명 문단(`batch.timer`)은 남는다."""
    import console
    import plugin_registry
    assert {"batch.footer", "batch.place"} <= set(plugin_registry.FRAGMENT_SLOTS)
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "batch.footer", [])
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "batch.place", [])
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, html = c.get("/batch")
    assert code == 200
    assert "<code>batch.timer</code>" in html
    # 화면 글만 본다 — 인라인 스크립트·스타일은 팀 서버 갈래(이슈 #20223 판 3)의 글을 늘 싣는다
    shown = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", html, flags=re.S)
    assert "팀 서버" not in shown and "nightly/" not in shown
    assert not hasattr(batch, "NIGHTLY_BOT_BASE")


def test_cut_gate_effect_job_is_self_contained_and_friday():
    """효과 측정 잡(#536)은 금요일 아침에 뜨고, 기준선을 payload 안에 든다.

    기준선을 밖에 두면 그 세션이 «다시 재서» 자기 기준을 만든다 — 측정 대상이
    바뀐 뒤의 수치로 기준선을 세우면 비교가 성립하지 않는다(자가 무효화).
    """
    job = batch.CATALOG["cut-gate-effect"]
    assert job["action"] == "session"
    assert job["seed"] == [("4", "08:50")]      # 4 = 금요일(datetime.weekday)
    assert job["seed_enabled"] is False         # 작성자 기록을 재는 잡 — 새 설치에는 꺼진 채(이슈 #20117)
    p = job["payload"]
    assert "decisions.jsonl" in p               # 무엇을 읽는지
    assert "다시 재지 마라" in p and "2.8세대" in p   # 기준선이 박혀 있다
    assert "판 단위" in p                        # 세션 수가 아니라 판
    assert "반사실" in p                         # 가장 강한 지표
    assert "표본이 모자라면 판정하지 마라" in p    # 첫 회차 함정
    assert "#536" in p                          # 결과가 갈 자리


def test_cut_gate_effect_fires_on_friday_only():
    """금요일에만, 그리고 예정 시각 뒤에만 뜬다."""
    job = {"enabled": 1}
    dow, at = batch.CATALOG["cut-gate-effect"]["seed"][0]
    sched = {"enabled": 1, "dow": dow, "at": at, "last_run": ""}
    assert not batch.is_due(job, sched, "2026-09-17T09:00:00")   # 목
    assert not batch.is_due(job, sched, "2026-09-18T08:40:00")   # 금, 시각 전
    assert batch.is_due(job, sched, "2026-09-18T08:50:00")       # 금, 정각
    assert batch.is_due(job, sched, "2026-09-18T14:00:00")       # 금, 늦어도 그날 안
    assert not batch.is_due(job, sched, "2026-09-19T09:00:00")   # 토


# ── ② 등록 경로 ─────────────────────────────────────────────────────────

def test_ensure_catalog_jobs_plants_missing_keys_on_an_already_seeded_db():
    """운영 DB 의 실제 모양 — 옛 카탈로그 잡(여기서는 효과 측정)이 이미 서 있고 시드 마커도
    섰다. 그 상태에서 코드에만 더한 새 항목이 잡으로 나타나야 한다(안
    나타나면 배포해도 아무것도 안 도는 조용한 미실행). 옛 운영 DB 의 첫 둘(주간보고 둘)은
    판 G 가 google 플러그인으로 옮겼다 — 이 그물은 핵심 잡으로 같은 성질을 잰다."""
    conn = tracker.connect()
    for key in EFFECT:
        jid = tracker.batch_job_create(conn, key, key, key)
        tracker.batch_sched_add(conn, jid, "*", "09:00")
    tracker.setting_set(conn, batch.SEED_MARKER_KEY, "1")

    added = batch.ensure_catalog_jobs(conn, FRI_EARLY)

    assert sorted(added) == sorted(ISSUE_TRIAGE + ISSUE_STEWARD + HOLD_REVIEW + PAN_WAKE + DISPOSE_DIGEST + DISPOSE_RELEASE + DISPOSE_SAMPLE
                          + RETENTION_MEASURE + USAGE_SCAN + USAGE_SHARE + SECRETARY_RENEW + SECRETARY_SWAP + STALE_SWEEP + TMP_SWEEP + CONSOLE_COPY + MAP_LAYOUT)
    keys = {(j.get("catalog_key") or "") for j in tracker.batch_jobs(conn)}
    assert set(EFFECT + ISSUE_TRIAGE + ISSUE_STEWARD + HOLD_REVIEW + PAN_WAKE + DISPOSE_DIGEST + DISPOSE_RELEASE + DISPOSE_SAMPLE
                          + RETENTION_MEASURE + USAGE_SCAN + USAGE_SHARE + SECRETARY_RENEW + SECRETARY_SWAP + STALE_SWEEP + TMP_SWEEP + CONSOLE_COPY + MAP_LAYOUT) <= keys
    assert not keys & set(RETIRED), "걷어낸 키가 잡으로 심겼다"
    conn.close()


def test_ensure_catalog_jobs_is_idempotent():
    """두 번 돌려도 같은 행. 배포·tick·화면 조회가 전부 이 길을 지난다 —
    한 번이라도 덧심으면 같은 카탈로그 키의 잡이 둘이 되고, 그때는 한 잡이
    한 tick 에 한 번만 뜬다는 D8 도 못 지킨다(잡이 둘이면 세션도 둘이다)."""
    conn = tracker.connect()
    batch.ensure_catalog_jobs(conn, FRI_EARLY)
    first = [(j["key"], j.get("catalog_key"), j["name"])
             for j in tracker.batch_jobs(conn)]
    first_scheds = [(s["job_id"], s["dow"], s["at"])
                    for s in tracker.batch_schedules(conn)]

    assert batch.ensure_catalog_jobs(conn, FRI_LATE) == []

    assert [(j["key"], j.get("catalog_key"), j["name"])
            for j in tracker.batch_jobs(conn)] == first
    assert [(s["job_id"], s["dow"], s["at"])
            for s in tracker.batch_schedules(conn)] == first_scheds
    conn.close()


def test_registering_does_not_fire_on_the_next_tick():
    """**등록은 발사가 아니다.** 배포가 저녁에 이뤄지면 그날 잡들의 시각은 이미
    지나 있다 — 미리 소진하지 않으면 바로 다음 tick(≤10분)이 세션을 한꺼번에
    띄운다. 판정은 `handle_new` 와 같은 `is_due` 를 되쓴다."""
    conn = tracker.connect()
    tracker.setting_set(conn, batch.SEED_MARKER_KEY, "1")
    conn.close()

    launched, failed = batch.run_due(FRI_LATE)

    assert (launched, failed) == (0, 0), "등록한 tick 이 바로 발사했다"
    conn = tracker.connect()
    keys = {(j.get("catalog_key") or "") for j in tracker.batch_jobs(conn)}
    assert set(ISSUE_STEWARD) <= keys, "등록 자체는 됐어야 한다"
    conn.close()


def test_registering_consumes_the_slot_in_the_same_insert():
    """소진은 **INSERT 한 벌 안에서** 끝나야 한다(독립 리뷰 W7).

    넣고 나서 따로 소진하면 두 커밋 사이가 열린다 — 그 틈에 든 tick 은
    `last_run` 이 NULL 인 due 스케줄을 보고 `batch_sched_claim` 의 CAS
    (`prev=None` 이 실제 값과 맞는다)까지 통과해 **정확히 이 설계가 막으려던
    발사**를 한다. 등록은 매 tick 과 `/batch` GET 마다 도니까 그 틈은 이론이
    아니다.

    재는 것은 함수 호출 순서가 아니라 **DB 에 처음 보인 값**이다 —
    `AFTER INSERT` 트리거가 커밋되는 첫 모습을 박제한다. 두 커밋 판으로
    되돌리면 그 첫 모습이 NULL 이라 이 단언이 깨진다."""
    conn = tracker.connect()
    conn.execute("CREATE TEMP TABLE seen(sid INTEGER, first_run TEXT)")
    conn.execute("CREATE TEMP TRIGGER seen_ins AFTER INSERT ON "
                 "batch_schedule BEGIN "
                 "INSERT INTO seen VALUES(NEW.id, NEW.last_run); END")

    batch.ensure_catalog_jobs(conn, FRI_LATE)

    first = {r[0]: r[1]
             for r in conn.execute("SELECT sid, first_run FROM seen")}
    assert first, "스케줄이 하나도 안 심겼다 — 그물이 아무것도 안 재고 있다"
    for s in tracker.batch_schedules(conn):
        assert first[s["id"]] == s["last_run"], (
            "소진 안 된 채로 DB 에 먼저 보인 스케줄이 있다 — 그 틈에 든 "
            f'tick 이 발사한다: sid={s["id"]} at={s["at"]}')
    steward_ids = {j["id"] for j in tracker.batch_jobs(conn)
                   if (j.get("catalog_key") or "") in ISSUE_STEWARD}
    consumed = [s for s in tracker.batch_schedules(conn)
                if s["job_id"] in steward_ids]
    assert consumed and all(s["last_run"] for s in consumed), \
        "FRI_LATE 는 관리인 세 시각이 다 지난 뒤다 — 소진돼 있어야 한다"
    conn.close()


def test_registering_leaves_a_future_slot_alone():
    """반대쪽 갈래 — 아직 안 온 시각까지 소진하면 그 잡의 첫 실행이 하루 미뤄진다.
    정오에 등록하면 오전 몫은 소진되고 오후·저녁 몫은 오늘 제 시각에 와야 한다.
    **슬롯이 여럿인 잡은 슬롯마다 같은 계약이다** — 하나만 보고 넘어가면 뒤 슬롯이
    등록 순간에 소진되는 회귀를 못 잡는다(이슈 정리는 한 잡 안에 두 갈래가 다 있다)."""
    conn = tracker.connect()
    batch.ensure_catalog_jobs(conn, FRI_NOON)
    jobs = {(j.get("catalog_key") or ""): j for j in tracker.batch_jobs(conn)}
    pending = {(key, s["at"]): s["last_run"] is None
               for key in ("issue-steward",)
               for s in tracker.batch_schedules(conn, jobs[key]["id"])}
    assert pending == {("issue-steward", "09:00"): False,
                       ("issue-steward", "13:00"): True,
                       ("issue-steward", "17:00"): True}
    conn.close()


def test_registering_does_not_touch_a_job_the_user_disabled():
    """사람이 끈 잡을 등록 경로가 되켜면, 끄기가 최대 10분짜리 착각이 된다."""
    conn = tracker.connect()
    batch.ensure_catalog_jobs(conn, FRI_LATE)
    job = [j for j in tracker.batch_jobs(conn)
           if j.get("catalog_key") == "issue-steward"][0]
    tracker.batch_set_enabled(conn, job["id"], False)
    tracker.batch_job_rename(conn, job["id"], "내가 바꾼 이름")
    sched = tracker.batch_schedules(conn, job["id"])[0]
    tracker.batch_sched_set(conn, sched["id"], "1", "23:45")

    batch.ensure_catalog_jobs(conn, FRI_LATE)

    again = tracker.batch_job(conn, job["id"])
    assert again["enabled"] == 0, "꺼 둔 잡이 되켜졌다"
    assert again["name"] == "내가 바꾼 이름", "사람이 바꾼 이름을 되돌렸다"
    s = [x for x in tracker.batch_schedules(conn, job["id"])
         if x["id"] == sched["id"]][0]
    assert (s["dow"], s["at"]) == ("1", "23:45"), "사람이 바꾼 시각을 되돌렸다"
    assert len(tracker.batch_jobs(conn)) == len([i for i in batch.CATALOG.values() if i.get("here", True)]), \
        "고친 잡 옆에 시드 사본이 하나 더 섰다"
    conn.close()


def test_seed_disabled_item_is_planted_off_with_its_past_slot_used(monkeypatch):
    """카탈로그 `seed_enabled: False`(이슈 #1102) — 꺼진 채 심긴다. 켜지 않으면 안 뜨고, 같은 날
    사람이 켜도 등록 시각 앞의 슬롯은 이미 쓴 것이라 그 자리에서 뜨지 않는다(켠 잡과 같은 소진)."""
    # 매시 :50 인 `usage-scan` 은 23:50 슬롯이 이 시험의 시각과 겹쳐 「꺼진 잡이 떴나」를 흐린다 — 뺀다
    monkeypatch.delitem(batch.CATALOG, "usage-scan")
    monkeypatch.delitem(batch.CATALOG, "usage-share")    # 19:00 슬롯도 23:50 에는 지난 슬롯이라 같은 까닭으로 뺀다
    monkeypatch.delitem(batch.CATALOG, "secretary-swap")  # 13:30 슬롯도 정오 뒤 지난 슬롯이라 같은 까닭으로 뺀다(이슈 #20568)
    monkeypatch.delitem(batch.CATALOG, "console-copy")    # 12:30 도 같다(이슈 #20676)
    monkeypatch.delitem(batch.CATALOG, "dispose-digest")  # 18:30 도 같다(이슈 #20794)
    monkeypatch.setitem(batch.CATALOG, "off-seed", {
        "name": "꺼진 채 심는 잡", "action": "command", "run": "issue_triage",
        "seed_enabled": False, "seed": [("4", "09:00"), ("4", "23:55")]})
    monkeypatch.setitem(batch.RUNNERS, "issue_triage", lambda: (True, "스텁"))
    conn = tracker.connect()
    tracker.setting_set(conn, batch.SEED_MARKER_KEY, "1")
    assert "off-seed" in batch.ensure_catalog_jobs(conn, FRI_NOON)
    job = [j for j in tracker.batch_jobs(conn)
           if j.get("catalog_key") == "off-seed"][0]
    assert job["enabled"] == 0, "seed_enabled=False 인데 켜진 채 심겼다"
    marks = {s["at"]: s["last_run"] for s in tracker.batch_schedules(conn, job["id"])}
    assert marks["09:00"] is not None and marks["23:55"] is None, marks
    conn.close()

    assert batch.run_due(FRI_LATE) == (0, 0), "꺼진 채 심긴 잡이 떴다"

    conn = tracker.connect()
    tracker.batch_set_enabled(conn, job["id"], True)
    conn.close()
    assert batch.run_due("2026-08-21T23:58:00") == (1, 0), "켠 뒤 오늘 남은 슬롯이 안 떴다"


def test_seed_disabled_does_not_touch_an_already_planted_job(monkeypatch):
    """이미 심은 관제소(키 마커가 섰거나 그 키의 잡이 이미 있다)의 켜짐은 그대로다 — 타워 8097 이 이 모양이다."""
    monkeypatch.setitem(batch.CATALOG, "off-seed", {
        "name": "꺼진 채 심는 잡", "action": "command", "run": "issue_triage",
        "seed_enabled": False, "seed": [("4", "09:00")]})
    conn = tracker.connect()
    a = tracker.batch_job_create(conn, "off-seed", "off-seed", "옛 시드")   # 마커 없이 잡만 있다
    batch.ensure_catalog_jobs(conn, FRI_NOON)
    assert tracker.batch_job(conn, a)["enabled"] == 1
    tracker.batch_job_delete(conn, a)                                        # 마커가 선 뒤 지웠다
    batch.ensure_catalog_jobs(conn, FRI_NOON)
    assert not [j for j in tracker.batch_jobs(conn) if j.get("catalog_key") == "off-seed"]
    conn.close()


def test_a_deleted_catalog_job_does_not_come_back():
    """키 단위 마커가 지키는 성질 — 사람이 지운 잡은 안 돌아온다(2026-08-21
    사용자 결정). "그 키의 잡이 있나" 로 판정했으면 삭제가 곧 재설치다."""
    conn = tracker.connect()
    batch.ensure_catalog_jobs(conn, FRI_LATE)
    job = [j for j in tracker.batch_jobs(conn)
           if j.get("catalog_key") == "issue-steward"][0]
    tracker.batch_job_delete(conn, job["id"])
    conn.close()

    batch.run_due(FRI_LATE)

    conn = tracker.connect()
    keys = [j.get("catalog_key") for j in tracker.batch_jobs(conn)]
    assert "issue-steward" not in keys, "지운 잡이 되살아났다"
    conn.close()


def test_registering_does_not_duplicate_a_job_that_already_has_the_key():
    """마커가 없는데 그 키의 잡이 이미 있는 경우(사람이 화면에서 먼저
    만들었다) — 손대지 않고 마커만 세운다. 심으면 같은 카탈로그 키의 잡이
    둘이 되어 세션도 둘이 뜬다."""
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "내 이슈 정리", "issue-steward",
                                   "내가 만든 이슈 정리 잡")
    tracker.batch_sched_add(conn, jid, "0", "22:00")

    added = batch.ensure_catalog_jobs(conn, FRI_LATE)

    assert "issue-steward" not in added
    mine = [j for j in tracker.batch_jobs(conn)
            if j.get("catalog_key") == "issue-steward"]
    assert len(mine) == 1 and mine[0]["id"] == jid
    assert tracker.setting_get(
        conn, batch.register_marker_key("issue-steward"), "") == "1"
    conn.close()


def test_a_fresh_install_still_gets_everything_and_still_does_not_fire():
    """신규 설치 갈래 — `ensure_catalog_seed` 가 이제 `ensure_catalog_jobs`
    에 심기를 위임한다. 잡은 전부 서되, 설치 시각이 이미 지난 잡을 그
    tick 이 띄우면 안 된다(옛 시드 루프엔 이 소진이 없었다)."""
    launched, failed = batch.run_due(FRI_LATE)

    assert (launched, failed) == (0, 0)
    conn = tracker.connect()
    assert len(tracker.batch_jobs(conn)) == len([i for i in batch.CATALOG.values() if i.get("here", True)])
    assert tracker.setting_get(conn, batch.SEED_MARKER_KEY, "") == "1"
    conn.close()


def test_registered_jobs_actually_fire_at_their_hour(monkeypatch):
    """등록이 발사를 막는 것이 소진 때문이지 잡이 죽어서가 아님을 잰다 — 금요일 밤에
    등록한 잡이 월요일 제 시각에는 실제로 뜬다.

    **실행·게이트·표식 함수는 전부 스텁으로 바꾼다.** 이 테스트는 `run_due` 를 진짜로
    부르므로 스텁이 빠진 러너는 `gh`·IMAP·Confluence 를 실제로 타고, CI 수리 표식은
    라이브 `~/.watchdog/ci/` 에 쓴다(conftest 가 그 자리를 안 뗀다). 그래서 스텁 표가
    등록된 이름과 **정확히 같은지**부터 단언한다 — 새 러너가 생기면 여기서 먼저 선다.
    표는 핵심 것만이다(루트 conftest 가 테스트마다 핵심 기준으로 돌린다) — 플러그인 잡의
    같은 그물은 그 플러그인 tests 에 있다."""
    runners = {name: (lambda: (True, "스텁")) for name in (
        "issue_triage", "hold_review", "pan_wake", "dispose_digest", "dispose_release", "dispose_sample",
        "retention_measure", "usage_scan", "usage_share", "secretary_renew", "secretary_swap", "stale_sweep", "tmp_sweep", "stray_procs", "console_copy",
        "map_layout", "map_names")}
    assert set(runners) == set(batch.RUNNERS)
    for name, fn in runners.items():
        monkeypatch.setitem(batch.RUNNERS, name, fn)
    # 게이트 스텁은 `manual=` 을 받는다 — 안 받으면 스텁이 **호출조차 안 되고**
    # `_launch` 의 fail-open 이 띄운다(재리뷰 I-7 실측: called=None 인데 launched=True).
    # 그러면 이 테스트가 "게이트를 지난다" 가 아니라 fail-open 을 재게 된다.
    assert set(batch.GATES) == {"steward_has_work", "effect_every_4_weeks"}
    monkeypatch.setitem(batch.GATES, "steward_has_work",
                        lambda manual=False: (True, "볼 이슈 있음"))
    monkeypatch.setitem(batch.GATES, "effect_every_4_weeks",
                        lambda manual=False: (True, "4주 회차"))
    assert set(batch.AFTER_LAUNCH) == {"steward_open_lease"}
    monkeypatch.setitem(batch.AFTER_LAUNCH, "steward_open_lease",
                        lambda note="": (True, "스텁"))
    conn = tracker.connect()
    batch.ensure_catalog_jobs(conn, FRI_LATE)
    conn.close()

    launched, failed = batch.run_due(MON_LATE)

    assert failed == 0
    assert launched == len(MONDAY), (
        "월요일 밤이라 평일 잡만 뜨고 금요일 잡은 안 뜬다")
    conn = tracker.connect()
    key_of = {j["id"]: j.get("catalog_key") for j in tracker.batch_jobs(conn)}
    fired = {key_of[r["job_id"]] for r in tracker.batch_runs(conn, limit=50)}
    assert fired == set(MONDAY)
    conn.close()


def test_run_one_passes_manual_through_to_the_gate():
    """「지금 실행」→ 게이트 배선을 잰다(재리뷰 I-7 M5·M6). 게이트 함수만 재면
    `_fire`·`run_one` 이 `manual` 을 안 넘겨도 전 테스트가 초록이다 — 실측으로
    두 변이가 다 살아남았다."""
    import unittest.mock as mock
    for at, why in (("06:00", "차례일 때"), ("23:59", "차례가 아닐 때")):
        seen = []
        conn = tracker.connect()
        batch.ensure_catalog_jobs(conn, FRI_EARLY)
        job = [j for j in tracker.batch_jobs(conn)
               if j.get("catalog_key") == "issue-steward"][0]
        sched = tracker.batch_schedules(conn, job["id"])[0]
        tracker.batch_sched_set(conn, sched["id"], "*", at)
        conn.close()
        with mock.patch.dict(
                batch.GATES,
                {"steward_has_work": lambda manual=False: (
                    seen.append(manual) or (False, "스텁"))}, clear=False):
            batch.run_one(job["id"], manual=True, now="2026-08-21T12:00:00")
        assert seen == [True], (why, seen)


def test_after_launch_is_one_signature():
    """`GATES` 의 `manual=` 과 같은 결 — note 를 안 받는 표식 함수는 조용히
    TypeError 로 유실되고, 표식 유실의 결과는 게이트 fail-open 과 달리 **다음
    슬롯의 2벌째 발사**다(재리뷰 I-7)."""
    import inspect
    for name, fn in batch.AFTER_LAUNCH.items():
        assert "note" in inspect.signature(fn).parameters, name


def test_the_daily_issue_launch_job_is_retired():
    """#914 — 하루 1회 2건 띄우던 「판정된 이슈 자동 발사」는 tick 의
    `fill_launch_queue` 로 옮겼다. 키·러너·함수가 남으면 두 경로가 같은 대기열을
    겹쳐 띄운다. 운영 DB 의 옛 행은 남아 「자동 발사 안 함」 배지로 보인다
    (#742 선례 — 끄는 것은 사람 몫, 라이브 검증 절차에 있다)."""
    import issues
    assert "issue-launch" not in batch.CATALOG
    assert "issue_launch" not in batch.RUNNERS
    assert not hasattr(issues, "run_launch_batch")


def test_the_tick_fills_the_launch_queue_after_slot_resume():
    """판 밖 발사 재개와 같은 급의 자동 발사 경로라 그 뒤, 정리(sweep_finished) 앞이다.
    마무리 없이 끝난 관리인 회차를 치우는 편승(steward_expire)은 그 사이에 선다(이슈 #914 spec 4.4)."""
    import inspect
    src = inspect.getsource(batch)
    main = src[src.index('if __name__ == "__main__":'):]
    assert (main.index("resume_on_slot(") < main.index("fill_launch_queue(")
            < main.index("steward_expire(") < main.index("sweep_finished("))
