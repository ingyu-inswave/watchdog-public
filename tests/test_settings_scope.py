"""설정의 범위(이슈 #1157) — `defaults.Spec.scope` 전수 표 대조와 사람 키 목록(`people.PERSON_KEYS`)이 소스와 맞는지,
저장이 `setting` 표로 가는지. 팀 모드의 사람별 저장과 관리자 검사는 이슈 #2294 판 B 가 걷었다.
"""
import ast
import os
import sys
import re

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import defaults
import hotkeys
import mylinks
import mymenu
import people
import settings_page
import tracker
import ui

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = "https://discord.com/api/webhooks/123456/abcdEFGH_ij-KL0123"

FREE = next(ch for ch in "abcdefhijklmnopqrstuvwxyz0123456789" if ch not in hotkeys.factory().values())

# 설정 키 전수 표 — (키, scope). `defaults.SPECS` 와 글자 그대로 같아야 한다(한쪽만 늘면 여기서 선다).
SCOPES = {
    "merge.auto": "team",
    "search.find.customers": "team", "search.find.settings": "team", "search.find.keys": "team", "search.find.batch": "team",   # 검색 창에 싣기(이슈 #20485 6-1)
    "search.find.todos": "team", "search.find.merge": "team", "search.find.live": "team",
    "launch.mode": "team", "launch.model": "team", "launch.effort": "team", "launch.perm_mode": "team",
    "launch.next_model": "team", "launch.next_effort": "team",          # 회차 성격 갈래(이슈 #20336)
    "launch.resume_model": "team", "launch.resume_effort": "team",
    "launch.impl_effort_cap": "team",                                     # 단계 상한(이슈 #20356)
    "launch.ctx_max": "team", "launch.team_auto": "team", "launch.skip_perms": "team", "launch.perm_answer": "team", "launch.notify": "team",
    "launch.auto_mode": "team", "launch.spawn_mode": "team",             # 자동 발사의 방향(이슈 #20611)
    "launch.spawn_model": "team", "launch.spawn_effort": "team", "launch.spawn_ctx_max": "team",
    "launch.spawn_cap": "team", "launch.queue_cap": "team",
    "launch.pace": "person", "launch.pace_room": "person",            # 처리량 단계·자동 높임 문턱(이슈 #20511 판 2)
    "launch.queue_low": "team", "launch.queue_high": "team", "launch.spawn_low": "team", "launch.spawn_high": "team", "launch.high_open": "team", "launch.pc_order": "team", "link.alert_min": "team", "link.move": "team",   # 단계마다의 수(이슈 #20610)
    "launch.acct_floor": "team", "launch.team_auto": "team", "launch.limit_wake": "team", "launch.limit_wake_batch": "team",
    "driver.on": "team", "driver.default": "team",                        # 구동기(이슈 #20632)
    "driver.role.impl": "team", "driver.role.review": "team",             # 일꾼의 구동기(이슈 #20731)
    "chat.start_dir": "team", "chat.model": "team", "chat.effort": "team",   # 대화(이슈 #20544)
    "chat.outside": "team", "chat.promote_hint": "team", "chat.answer_push": "team", "chat.phone_slot": "person",
    "nav.find": "person",                                            # 하단 「검색」 칸을 누르면(이슈 #20619)
    "nav.retap": "person",                                           # 켜진 하단 탭을 다시 누르면(이슈 #20564)
    "pc.list": "person", "pc.sent": "person", "pc.talk": "person",   # 세션이 도는 PC 와 보낸 시험(이슈 #20908)
    "fab.breath": "person", "fab.load": "person", "fab.users": "person",   # ＋ 단추의 부하(이슈 #20679)
    "fab.pcs": "person",                                             # PC 여럿의 부하 띠(이슈 #20848)
    "subagent.model_default": "team", "subagent.model_review": "team", "subagent.model_check": "team",   # 이슈 #20339
    "subagent.model_recipient": "team", "subagent.model_uiux": "team", "subagent.model_qa": "team",
    "subagent.effort_default": "team", "subagent.effort_review": "team", "subagent.effort_check": "team",   # 이슈 #20644
    "subagent.effort_recipient": "team", "subagent.effort_uiux": "team", "subagent.effort_qa": "team",
    "brief.model": "team", "brief.effort": "team", "triage.model": "team", "triage.effort": "team",
    "once.plan_model": "team", "once.plan_effort": "team", "once.redo_model": "team", "once.redo_effort": "team",
    "issue.prio": "team", "issue.kind": "team", "issue.owner": "team", "issue.size": "team",
    "issue.tags": "team", "issue.channel": "team",
    "steward.mode": "team", "steward.daily_cap": "team", "steward.focus": "team",
    "settle.fork": "person", "settle.outside": "person", "settle.launch": "person", "settle.screen": "person",
    "settle.method": "person", "settle.brake_pct": "person",   # 묻지 않고 정하기(이슈 #20794)
    "said.gate": "team",                                        # 시킨 말 처리 확인(이슈 #20836)
    "dispose.on": "team", "dispose.daily_cap": "team", "dispose.issue_cap": "team", "dispose.sample_k": "team",
    "tmpsweep.pytest_hours": "team", "tmpsweep.days": "team", "tmpsweep.pressure_pct": "team", "tmpsweep.pressure_days": "team",
    "rules.claude_md_limit": "team", "rules.near_ratio": "team", "rules.memory_index_target": "team",
    "rules.fix_launch": "team",
    "sweep.wait_hours": "team",                                          # 배경 명령을 기다려 주는 시간(이슈 #20818)
    "secret.keep": "team",                                               # 비밀값을 지우는 때(이슈 #20726)
    "update.auto_check": "team", "update.check_every": "team",
    "update.auto_install": "team", "update.auto_at": "team", "update.auto_hours": "team",   # 새 버전 저절로 깔기(이슈 #20877)
    "subagent.brake_cut": "team", "subagent.brake_step": "team", "subagent.brake_scope": "team",   # subagent 맥락(이슈 #20341)
    "subagent.read_rule": "team", "subagent.ux_round": "team",
    "secretary.swap_at": "team", "secretary.swap_idle": "team",         # 조수 낮 교체(이슈 #20568 판 2)
    "image.cap": "team",                                        # 첨부 그림 한 장의 크기(이슈 #20568 판 3)
    "usage.team_share": "team",                                 # 사용량 팀에 보내기(이슈 #20436 판 4)
    "usage.period": "person",                                   # 사용량 화면 첫 기간(이슈 #20436)
    "sessions.cost_view": "person", "issues.row_title_lines": "person", "issues.log_fold": "person",
    "issues.open_in": "person",
    "around.entry_min": "person",
    "river.big_min": "person",                                  # 「최근 2주」의 큰 갈래 크기(이슈 #20806)
    "map.place_min": "team",                                    # 「전체 지도」의 이름이 서는 곳 크기 — 지도는 콘솔에 하나다(이슈 #20806)
    "stuck.late_days": "team", "stuck.morning": "team",         # 막힌 이슈 한 장(이슈 #20795)
    "issues.layout": "person",                                  # 이슈 목록 짜임(이슈 #20762)
    "talk.pair": "person", "talk.pair_short": "person",              # 물음과 답의 짝(이슈 #20883)
    "talk.hold_s": "person",                                          # 보내기 취소 시간(이슈 #20705)
    "talk.sync": "person", "talk.sync_mb": "person",                  # 쓰던 글을 기기 사이에 잇기(이슈 #20783)
    "talk.width": "person", "talk.focus_line": "person", "view.talk_gap": "person", "view.talk_font": "person",   # 대화 글 줄 길이·줄 간격·글꼴(이슈 #20662)
    "issues.pulse_quiet_min": "person",                         # 진행 중 줄의 「출력 없음」 기준(이슈 #20699)
    "newissue.primary": "person", "newissue.after_launch": "person", "newissue.where": "person",   # 새 이슈 창(#20485 판 2)
    "desk.popout_btn": "team", "desk.popout_size": "team",      # 따로 창(이슈 #20297)
    "desk.code_open": "team",                                   # 파일 링크 열기(이슈 #20581)
    "desk.link_open": "team",                                   # 새 창 링크 열기(이슈 #20665)
    "talk.voice_keep": "team",                                  # 음성 메시지 소리 두는 날(이슈 #20346)
    "talk.voice_read": "person", "talk.voice_rate": "person", "talk.voice_listen": "person",   # 음성 대화의 들려주기(이슈 #20349)
    "call.model": "person", "call.voice": "person", "call.pause": "person",   # 통화(이슈 #20871)
    "call.barge": "person", "call.result": "person", "call.idle": "person",
    "call.name": "person", "call.miss": "person", "call.again": "person", "call.wait": "person",
    "call.hold_tone": "person", "call.hold_say": "person", "call.talk": "person", "call.mute_tone": "person",
    "idea.talk": "person", "idea.wait": "person", "idea.long": "person",   # 아이디어 통화(이슈 #20896)
    "idea.cue": "person", "idea.model": "person", "idea.find": "person", "idea.end": "person",
    "desk.window": "team",                                      # 데스크톱 창을 여는 꼴(이슈 #20433)
    "prebuild.first_s": "team",                                 # 방금 지은 화면을 먼저 보이기(이슈 #20669)
    "prebuild.keep_s": "team",                                  # 오래 안 연 이슈 목록도 먼저 보이기(이슈 #20853)
    "speed.alert_s": "team",                                    # 화면이 느려지면 알리기(이슈 #20671)
    "term.on": "team", "term.domain": "team", "term.keep_min": "team", "term.idle_min": "team",   # PC 에 붙기(이슈 #20898)
    "gate.alert_min": "team",                                   # 머지 게이트가 길어지면 알리기(이슈 #20816)
    "gate.shaky": "team",                                       # 흔들린 시험만 남은 머지 요청(이슈 #20837)
    "gate.red_again": "team",                                   # 진 게이트를 한 번 더 돌기(이슈 #20837)
    "gate.red_halt": "team",                                    # 진 요청이 있을 때 머지 줄(이슈 #20837)
    "gate.red_end": "team",                                     # 세 번 진 머지 요청(이슈 #20837)
    "flaky.launch": "team",                                     # 여러 요청을 흔든 시험의 이슈(이슈 #20837)
    "repo.pick_advance": "person",
    "todos.fold_days": "team", "todos.fold_closed": "team",      # 할 일 접기(이슈 #20787) — 낮 묶음은 보는 사람이 없다
    "customer.run_min": "team", "customer.rows": "team", "customer.mail_days": "team", "customer.reply_days": "team",   # 고객 기록(이슈 #20796)
    "share.recent": "person", "share.often": "person",          # 공유 화면의 줄 수(이슈 #20652)
    "here.chip": "person", "here.model": "person", "here.effort": "person", "here.scope": "person",   # 여기서 묻기(이슈 #20628)
    "here.web": "person", "here.keep": "person",
    "view.fz_desk": "person", "view.fz_phone": "person", "view.theme": "person",
    "mine.proj_order": "person",
    "mine.week_lead": "person",
    "tool.notify": "person",                                    # 바깥 도구 알림(이슈 #20434 판 2)
    "stagemap.base_days": "team", "stagemap.base_pct": "team",      # 이슈 스카이라인(이슈 #20328 판 2)
    "stagemap.wall_night": "team", "stagemap.wall_shift": "team",
    "stagemap.window_h": "team", "stagemap.replay_s": "team", "stagemap.skip_lead": "team",     # 다시 보기·전광판 순환(판 3)
    "stagemap.age_step_min": "team", "stagemap.wall_cycle": "team", "stagemap.wall_now_s": "team",
    "stagemap.wall_replay_s": "team", "mark.to": "team", "mark.quiet": "team",
    "mark.portal": "team", "pc.busy_load": "team", "pc.procs": "team",
    "pc.overload_ring": "team", "pc.overload_hours": "team",       # PC 과부하 알림(이슈 #20886)
    "line.skip": "team", "line.after_merge": "team", "line.hot_wait": "team",   # 무거운 시험 한 줄(#20701)
    "line.bundle": "team", "line.join": "team",
    "gate.full_when": "team",                                    # 머지와 배포를 돌리는 파일을 고친 관제소 머지의 전체 시험(이슈 #20816)
    "gate.room": "team",                                         # 머지 시험이 도는 동안 세션의 무거운 실행을 뒤로(이슈 #20816)
    "test.session_full": "team",                                 # 세션이 다시 부르는 전체 시험(이슈 #20708)
    "ask.draft_mode": "person", "ask.draft_from": "person", "ask.draft_model": "person", "ask.draft_effort": "person",   # 답 초안 세션(#20494 판 3)
    "mark.shot": "team",                                        # 마킹 자리의 그림(이슈 #20485 판 2)
    "copy.pc": "team",                                          # 사본을 둘 PC(이슈 #20676)
    "app.files_scope": "team",                                  # 폰에서 받을 폴더(이슈 #20704)
    "app.answer": "team",                                       # 폰 알림에서 바로 답하기(이슈 #20790)
    "app.answer_watch": "team",                                 # 시계에서도 바로 답하기(이슈 #20793)
    "watch.hours": "team", "watch.end_ring": "team",            # 이 일 지켜보기(이슈 #20791)
    "resv.default_time": "team", "resv.first_pick": "team",     # 예약 시각·처음 고를 줄(이슈 #20485 3-2, 계정 여유 기준과 같은 묶음)
}


# ── 표 대조 ─────────────────────────────────────────────────────────────────

def test_every_spec_has_the_expected_scope():
    core = {s.key: s.scope for s in defaults.SPECS if not s.key.startswith(("cal.", "meetings.", "photos.", "premeet.", "thoughts."))}   # 플러그인 칸은 뺀다
    assert core == SCOPES


def test_scope_person_is_exactly_the_person_keys_that_have_a_spec():
    person_specs = {s.key for s in defaults.SPECS if s.scope == "person"}
    assert person_specs <= set(people.PERSON_KEYS)
    # 사람 키 가운데 화면(SPECS)에 안 오르는 것은 각자 전용 화면이 정본이다 — 단축키 /keys, 알림 거르기 /notifications
    assert set(people.PERSON_KEYS) - person_specs == {
        "hk.map", "hk.enabled", "notify.quiet_from", "notify.quiet_to", "notify.quiet_last",
        "notify.mute_kinds", "notify.min_prio", "notify.phone_notice", "notify.digest_at", "notify.deliver",
        "notify.lane.ask", "notify.lane.alert", "notify.lane.result", "notify.lane.log",  # 관심사 갈래(#20415)
        "menu.mine", "menu.tools", "links.mine"}  # 내 링크 목록(#20434) · 설계 #1647 8절 「일부러 고치는 시험」 · 「도구 모두」 차례(#20252)


def test_plugin_settings_default_to_team_scope():
    """플러그인이 옛 여덟 칸 꼴로 낸 `Spec` 도 늘 팀 설정이다(`cal.*`)."""
    s = defaults.Spec("x.y", "ui", "라벨", "", "bool", (), "1", lambda raw: raw == "1")
    assert s.scope == "team"


def _py_files():
    # 원래 체크아웃에는 다른 세션의 워크트리(`.claude/worktrees`·`.worktrees`)가 들어 있다 — 남의 판 코드는 읽지 않는다(이슈 #20535).
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in {"tests", "__pycache__", ".git", "evidence", "docs", "plans", "specs", ".claude", ".worktrees"}]
        for fn in files:
            if fn.endswith(".py"):
                yield os.path.join(dirpath, fn)


def test_every_literal_pref_key_in_the_source_is_a_person_key():
    """`people.pref_get/pref_set` 에 글자로 넘기는 키는 전부 사람 키다 — 새 사람 키를 `PERSON_KEYS` 에 안 올리고
    쓰면 여기서 선다. 거꾸로 `PERSON_KEYS` 의 모든 키는 소스 어딘가에 독자가 있다."""
    used = set()
    text = ""
    for path in _py_files():
        src = open(path, encoding="utf-8").read()
        if os.path.basename(path) != "people.py":             # 키 목록을 정의한 곳은 독자가 아니다
            text += src
        for node in ast.walk(ast.parse(src)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("pref_get", "pref_set") and len(node.args) >= 2
                    and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
                used.add(node.args[1].value)
    assert used <= set(people.PERSON_KEYS), used - set(people.PERSON_KEYS)
    assert {hotkeys.KEY_MAP, hotkeys.KEY_ON, mymenu.KEY, mymenu.TOOLS_KEY, mylinks.KEY} <= set(people.PERSON_KEYS)  # 상수로 넘기는 셋 — 설계 #1647 8절 「일부러 고치는 시험」
    for key in people.PERSON_KEYS:
        assert f'"{key}"' in text, key


# ── 저장은 setting 표 ───────────────────────────────────────────────────────

def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def _full_form(conn, user, **override):
    """화면 폼이 싣는 모양 — 보이는 모든 칸의 현재 값 + 표식. bool 은 켜진 것만(풀린 박스는 안 실린다)."""
    vals = defaults.load(conn, user=user)
    form = {"_form": ["settings"], "token": ["c"]}
    for s in defaults.SPECS:
        name = defaults.form_name(s.key)
        if s.kind == "bool":
            if vals[s.key]:
                form[name] = ["1"]
        elif s.kind != "secret":
            form[name] = [str(vals[s.key])]
    for k, v in override.items():
        form[k] = [v]
    return form


def test_save_goes_to_the_setting_table_and_ignores_unknown_keys():
    settings_page.handle_save(_f(launch_model="sonnet", notify_route="all", notify_discord_webhook=HOOK))
    c = tracker.connect()
    try:
        assert tracker.setting_get(c, "launch.model") == "sonnet"
        assert tracker.setting_get(c, "notify.route") == ""                    # 걷은 팀 칸은 쓰지 않는다
        assert tracker.setting_get(c, "notify.discord_webhook") == ""
        assert c.execute("SELECT COUNT(*) FROM user_setting").fetchone()[0] == 0
    finally:
        c.close()


def test_page_has_no_team_card():
    page = settings_page.render_page("T")
    assert "알림 받는 사람" not in page and "Discord 웹훅" not in page and 'name="notify_route"' not in page
    body = re.sub(r'<aside class="drawer".*?</aside>', "", page, flags=re.S)   # 드로어 줄 이름(`span.dlb`, 이슈 #20485)의 「알림」 화면은 카드가 아니다
    assert ">알림</span>" not in body                                          # 그룹 카드째 없다


def test_full_form_without_changed_writes_only_cells_that_differ_from_the_value_in_force():
    """스크립트 없는 전체 폼(시안 12절 계약) — 지금 듣는 값과 같은 칸은 쓰지 않는다(안 바꾼 칸이 내 값으로 굳지 않게).
    바로 거는 칸(「데스크톱 창」·「보기」)은 전체 폼이 쓰지 않는다 — 행을 만들면 옛 값 옮기기(이슈 #20317 판단 25)가 막힌다."""
    c = tracker.connect()
    form = _full_form(c, None)
    c.close()
    settings_page.handle_save(form)
    c = tracker.connect()
    try:
        have = {r[0] for r in c.execute("SELECT key FROM setting")}
        assert not {s.key for s in defaults.SPECS} & have                    # 아무 칸도 안 썼다
        assert c.execute("SELECT COUNT(*) FROM setting WHERE key LIKE 'team.own.%'").fetchone()[0] == 0
    finally:
        c.close()
    c = tracker.connect()
    form = _full_form(c, None, launch_model="sonnet")            # 한 칸만 바꿔 보낸다
    c.close()
    assert settings_page.handle_save(form) == (200, "", "/settings?done=1")
    c = tracker.connect()
    try:
        assert tracker.setting_get(c, "launch.model") == "sonnet"
        assert tracker.setting_get(c, "team.own.launch.model") == "1"
        live = {s.key for s in defaults.SPECS if s.group in settings_page.LIVE_GROUPS}
        have = {r[0] for r in c.execute("SELECT key FROM setting")}
        assert live and not live & have
    finally:
        c.close()


# ── 단축키는 프로세스 캐시 ──────────────────────────────────────────────────

def test_hotkeys_keep_the_process_cache():
    c = tracker.connect()
    try:
        mapping = dict(hotkeys.factory())
        mapping["/issues"] = FREE
        hotkeys.save(c, mapping, True)
        assert tracker.setting_get(c, hotkeys.KEY_MAP) != ""                # setting 표
        assert ui.hotkeys()["/issues"] == FREE                               # 저장 직후 캐시 warm — 종전 그대로
    finally:
        ui.set_hotkeys(hotkeys.factory(), True)
        c.close()
