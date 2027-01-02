"""팀 설정 — 확인받는 칸의 결과 문장(이슈 #20575 Task 5).

팀 기본값·잠금을 거는 사람이 「이 값이면 팀원 관제소에 무슨 일이 생기나」를 한 줄로 읽고 확인한다. 글은 시안 4절
(`specs/2026-12-21-team-settings-20575-mockups/decisions.md`)의 33칸 문장 그대로다 — 한 줄이라 줄이거나 늘리지 않는다.
시안 뒤에 생긴 조수 낮 교체 두 칸(이슈 #20568)과 단계마다의 동시 수 다섯 칸(이슈 #20610), 방향 세 칸(이슈 #20611 — 승인 없이 합칠지를
정하는 칸이라 확인받는다)은 같은 꼴로 더했다.
이 글이 서버로 가는 `note` 이고 포털 목록에도 선다.

핵심 칸(`defaults.SPECS`)은 `ASK`(확인받음)와 `PLAIN`(확인 없이 건다) 둘 가운데 정확히 하나에 든다 — 새 칸이 생기면
`tests/test_teamset_notes.py` 가 어느 한쪽에 넣으라고 진다. 플러그인 칸은 표가 없고 `Spec.team_ask`(거짓이 아니면 확인받음)가
가르며, 문장이 없으니 `note` 가 값 한 줄 꼴을 낸다.
`ASK` 는 공장값으로 담지 못하는 칸의 목록을 겸한다(이슈 #20509) — 칸을 넣으면 `factory_basket.WHY` 의 갈래에도 넣는다.

`ASK[키]` 는 값 → 문장 표다. 값 글자는 켬·끔 칸이 `"1"`·`"0"`, 고르기 칸이 보기 값, 수 칸이 수 글자이고, `"*"` 는 그 밖의
모든 값(수·글 칸과 보기마다 문장이 같은 칸)이다. 문장의 `{v}` 는 `shown` 이 낸 사람이 읽는 값이다.
"""
import defaults

ASK = {
    "update.auto_install": {
        "1": "팀원의 관제소가 정한 시간대에 새 버전을 깔고 스스로 다시 켜진다.",
        "0": "팀원이 직접 눌러야 새 버전이 깔린다.",
    },
    "merge.auto": {
        "1": "팀원의 머지가 승인 없이 main 에 들어간다.",
        "0": "머지마다 사람이 승인해야 한다.",
    },
    "copy.pc": {        # 팀 값으로는 못 건다(`defaults.per_console`) — 공장값으로 담지 못하는 칸이라 여기 선다
        "": "팀원 관제소가 사본을 보내지 않는다.",
        "*": "팀원의 대화 기록과 저장소가 {v} PC 로 간다.",
    },
    "settle.fork": {        # `settle.*` 는 팀 값으로는 못 건다(`defaults.per_console`) — 공장값으로 담지 못하는 칸이라 여기 선다
        "1": "설계 갈림길을 세션이 권한 쪽으로 묻지 않고 정한다.",
        "0": "설계 갈림길을 사람에게 묻는다.",
    },
    "settle.outside": {
        "1": "판 밖 발견을 세션이 권한 쪽으로 묻지 않고 처분한다.",
        "0": "판 밖 발견의 처분을 사람에게 묻는다.",
    },
    "settle.launch": {
        "1": "후속 이슈를 만들고 띄울지 세션이 권한 쪽으로 묻지 않고 정한다.",
        "0": "후속 이슈를 만들고 띄울지 사람에게 묻는다.",
    },
    "settle.screen": {
        "1": "화면 세부를 세션이 권한 쪽으로 묻지 않고 정한다.",
        "0": "화면 세부를 사람에게 묻는다.",
    },
    "settle.method": {
        "1": "동작 방식을 세션이 권한 쪽으로 묻지 않고 정한다.",
        "0": "동작 방식을 사람에게 묻는다.",
    },
    "settle.brake_pct": {"*": "뒤집은 비율이 {v}를 넘은 종류는 다시 묻는다."},
    "app.files_scope": {    # 팀 값으로는 못 건다(`defaults.per_console`) — 공장값으로 담지 못하는 칸이라 여기 선다
        "all": "팀원 관제소가 폰의 모든 폴더에서 파일 이름을 받아 적는다.",
        "test": "팀원 관제소가 시험 폴더의 파일 이름만 받아 적는다.",
    },
    "term.on": {            # `term.*` 는 팀 값으로는 못 건다(`defaults.per_console`) — 공장값으로 담지 못하는 칸이라 여기 선다
        "1": "팀원의 관제소에서 연결된 PC 의 셸을 열 수 있게 된다.",
        "0": "팀원의 관제소에서 PC 에 붙기가 꺼진다.",
    },
    "term.domain": {
        "1": "팀원이 도메인으로 연 화면에서도 터미널이 열린다.",
        "0": "직접 주소로 연 화면에서만 터미널이 열린다.",
    },
    "usage.team_share": {
        "send": "팀원의 토큰 사용량 합계가 팀 서버로 간다.",
        "off": "팀원의 사용량이 팀 서버로 안 간다.",
    },
    "launch.mode": {
        "probe": "팀원이 띄운 세션이 조사만 하고 멈춘다.",
        "design": "팀원이 띄운 세션이 방법만 내고 멈춘다.",
        "approve": "팀원이 띄운 세션이 방법을 승인받아야 만들어 합친다.",
        "review": "팀원이 띄운 세션이 결과를 승인받아야 합친다.",
        "do": "팀원이 띄운 세션이 승인 없이 원래 코드에 합친다.",
    },
    "launch.auto_mode": {
        "same": "저절로 뜬 이슈도 「방향」 칸을 따른다.",
        "probe": "저절로 뜬 이슈의 세션이 조사만 하고 멈춘다.",
        "design": "저절로 뜬 이슈의 세션이 방법만 내고 멈춘다.",
        "approve": "저절로 뜬 이슈의 세션이 방법을 승인받아야 만들어 합친다.",
        "review": "저절로 뜬 이슈의 세션이 결과를 승인받아야 합친다.",
        "do": "저절로 뜬 이슈의 세션이 승인 없이 원래 코드에 합친다.",
    },
    "launch.spawn_mode": {
        "same": "세션이 찾아 띄운 이슈도 「방향」 칸을 따른다.",
        "probe": "세션이 찾아 띄운 이슈가 조사만 하고 멈춘다.",
        "design": "세션이 찾아 띄운 이슈가 방법만 내고 멈춘다.",
        "approve": "세션이 찾아 띄운 이슈가 방법을 승인받아야 만들어 합친다.",
        "review": "세션이 찾아 띄운 이슈가 결과를 승인받아야 합친다.",
        "do": "세션이 찾아 띄운 이슈가 승인 없이 원래 코드에 합친다.",
    },
    "driver.on": {
        "claude": "팀원의 새 세션이 Claude 로만 뜬다.",
        "api": "팀원의 새 세션이 API 모델로만 뜬다. 플러그인이 없는 관제소에서는 뜨지 않는다.",
        "both": "팀원이 두 구동기를 함께 쓴다.",
    },
    "driver.default": {
        "*": "둘 다 켠 팀원의 새 세션이 {v} 로 뜬다.",
    },
    "driver.role.impl": {
        "": "둘 다 켠 팀원의 구현 일꾼이 그 관제소의 기본 구동기로 돈다.",
        "*": "둘 다 켠 팀원의 구현 일꾼이 {v} 로 돈다.",
    },
    "driver.role.review": {
        "": "둘 다 켠 팀원의 검토 일꾼이 그 관제소의 기본 구동기로 돈다.",
        "*": "둘 다 켠 팀원의 검토 일꾼이 {v} 로 돈다.",
    },
    "launch.perm_mode": {
        "-": "세션이 계획에서 안 멈추고 파일을 고친다.",
        "plan": "팀원이 계획을 승인해야 고치기 시작한다.",
    },
    "launch.skip_perms": {
        "1": "따로 끄지 않으면 지우는 명령도 안 묻는다.",
        "0": "따로 켜지 않으면 명령마다 묻는다.",
    },
    "launch.perm_answer": {
        "auto": "위험하다고 멈춘 명령도 승인 없이 돈다.",
        "ask": "세션이 묻는 명령마다 팀원이 승인해야 한다.",
    },
    "launch.spawn_cap": {
        "*": "팀원 PC 마다 세션이 한꺼번에 {v}까지 돈다.",
    },
    "launch.queue_cap": {
        "0": "승인된 이슈를 팀원이 손으로 띄워야 한다.",
        "*": "팀원 PC 마다 이슈가 저절로 {v}까지 뜬다.",
    },
    "launch.pace": {
        "auto": "계정 여유에 따라 세션 수가 저절로 바뀐다.",
        "stop": "팀원 PC 에서 세션이 저절로 안 뜬다.",
        "low": "저절로 뜨는 세션이 낮음에 정한 수로 준다.",
        "mid": "저절로 뜨는 세션이 상한 그대로 돈다.",
        "high": "저절로 뜨는 세션이 높음에 정한 수로 는다.",
    },
    "launch.queue_low": {
        "0": "낮음이면 저절로 뜨는 이슈가 절반으로 준다.",
        "*": "낮음이면 이슈가 저절로 {v}까지 뜬다.",
    },
    "launch.queue_high": {
        "0": "높음이면 저절로 뜨는 이슈가 두 배까지 는다.",
        "*": "높음이면 이슈가 저절로 {v}까지 뜬다.",
    },
    "launch.spawn_low": {
        "0": "낮음이면 바로 띄우는 세션이 절반으로 준다.",
        "*": "낮음이면 바로 띄우는 세션이 {v}까지 돈다.",
    },
    "launch.spawn_high": {
        "0": "높음이면 바로 띄우는 세션이 두 배까지 는다.",
        "*": "높음이면 바로 띄우는 세션이 {v}까지 돈다.",
    },
    "launch.high_open": {
        "none": "높음이어도 정한 수를 넘겨 띄우지 않는다.",
        "queue": "높음이면 이슈가 수 제한 없이 저절로 뜬다.",
        "spawn": "높음이면 세션을 수 제한 없이 바로 띄운다.",
        "both": "높음이면 둘 다 수 제한 없이 뜬다.",
    },
    "launch.pace_room": {
        "0.3": "여유가 많을 때만 세션 수가 저절로 는다.",
        "0.5": "속도가 절반 밑이면 세션 수가 저절로 는다.",
        "0.7": "여유가 적어도 세션 수가 저절로 는다.",
    },
    "launch.acct_floor": {
        "0": "계정이 다 차도 자동 발사가 안 멈춘다.",
        "*": "주간 사용 {v}까지 이슈가 저절로 뜬다.",
    },
    "launch.team_auto": {
        "1": "팀원 PC 가 팀 이슈를 사람 없이 띄운다.",
        "0": "팀원 PC 가 팀 이슈를 저절로 안 띄우고 안 분류한다.",
    },
    "launch.limit_wake": {
        "any": "한도로 멈춘 세션이 사람 없이 다시 돈다.",
        "after_switch": "계정이 바뀐 뒤에만 멈춘 세션이 다시 돈다.",
        "off": "한도로 멈춘 세션을 팀원이 깨워야 한다.",
    },
    "launch.limit_wake_batch": {
        "1": "멈춘 배치 세션이 사람 없이 다시 돈다.",
        "0": "멈춘 배치 세션이 다음 차례까지 서 있다.",
    },
    "subagent.brake_cut": {
        "*": "subagent 가 맥락 {v}에서 멈추고 보고한다.",
        "0": "subagent 가 맥락을 다 써도 안 멈춘다.",
    },
    "subagent.brake_step": {
        "*": "맥락이 {v} 늘 때마다 다시 멈추라고 한다.",
    },
    "subagent.brake_scope": {
        "all": "리뷰어와 독립 확인자 말고 모두 막이가 걸린다.",
        "impl_ux": "구현과 화면 설계에만 막이가 걸린다.",
    },
    "secretary.swap_at": {
        "*": "조수가 맥락 {v}부터 묻지 않고 교체된다.",
        "0": "낮에는 조수를 저절로 교체하지 않는다.",
    },
    "secretary.swap_idle": {
        "*": "조수가 {v} 쉬면 묻지 않고 교체된다.",
    },
    "issue.tags": {
        "*": "새 이슈가 이 태그의 저장소로 갈 수 있다.",
    },
    "issue.channel": {
        "*": "새 이슈의 전달 채널이 「{v}」로 적힌다.",
    },
    "steward.mode": {
        "run": "이슈를 묻지 않고 승인하고 닫고 병합한다.",
        "suggest": "판단만 적고 승인과 닫기는 사람이 한다.",
    },
    "steward.daily_cap": {
        "*": "하루 {v}까지 이슈를 승인하고 닫고 병합한다.",
    },
    "steward.focus": {
        "*": "이슈 정리자가 이 글대로 우선순위를 바꾼다.",
    },
    "dispose.on": {
        "1": "판 밖 일을 묻지 않고 처분한다.",
        "0": "판 밖 일을 모두 팀원에게 묻는다.",
    },
    "dispose.daily_cap": {
        "*": "판 밖 일을 하루 {v}까지 묻지 않고 처분한다.",
    },
    "dispose.issue_cap": {
        "*": "이슈마다 하루 {v}까지 묻지 않고 처분한다.",
    },
    "dispose.sample_k": {
        "0": "세션의 처분을 사람이 되짚지 않는다.",
        "*": "팀원이 일주일에 {v}씩 처분을 되짚는다.",
    },
    "tmpsweep.pytest_hours": {
        "*": "{v} 지난 시험 자리가 지워진다. 못 되살린다.",
    },
    "tmpsweep.days": {
        "*": "{v} 지난 임시 파일이 지워진다. 못 되살린다.",
    },
    "tmpsweep.pressure_pct": {
        "*": "사용률 {v}부터 더 일찍 지운다. 못 되살린다.",
    },
    "tmpsweep.pressure_days": {
        "*": "차면 {v} 지난 파일도 지운다. 못 되살린다.",
    },
    "talk.voice_keep": {
        "0": "팀원의 녹음 소리를 받아쓰면 바로 지운다.",
        "*": "팀원의 녹음 소리를 {v} 뒤 지운다. 못 되살린다.",
    },
    "mark.to": {
        "keeper": "팀원의 마크와 그림을 팀 모두가 본다.",
        "inbox": "담당자가 팀원의 마크를 못 받는다.",
    },
    "mark.shot": {
        "crop": "마크에 고른 자리만 오린 그림이 붙는다.",
        "ring": "화면의 다른 내용도 그림에 함께 간다.",
        "off": "그림이 안 붙어 받는 세션이 다시 찍는다.",
    },
    "ask.draft_mode": {
        "manual": "팀원이 눌러야 답 초안을 쓴다.",
        "picked": "고른 사람의 요청에 세션이 저절로 뜬다.",
        "auto": "누구의 요청에든 세션이 저절로 뜬다.",
    },
    "ask.draft_from": {
        "*": "이 사람의 요청에 세션이 저절로 뜬다.",
    },
}

# 확인 없이 거는 핵심 칸 — 화면 모양·개인 취향이라 팀 전체의 일이 아니다. `desk.code_open`·`desk.link_open`·`nav.retap`·`nav.find`·`fab.*` 도 화면 모양이다.
PLAIN = frozenset((
    "app.answer",
    "app.answer_watch",
    "ask.draft_effort",
    "ask.draft_model",
    "brief.effort",
    "brief.model",
    "call.again",
    "call.barge",
    "call.hold_say",
    "call.hold_tone",
    "call.idle",
    "call.miss",
    "call.model",
    "call.mute_tone",
    "call.name",
    "call.pause",
    "call.result",
    "call.talk",
    "call.voice",
    "call.wait",
    "chat.answer_push",
    "chat.effort",
    "chat.model",
    "chat.outside",
    "chat.phone_slot",
    "chat.promote_hint",
    "chat.start_dir",
    "desk.code_open",
    "desk.link_open",
    "desk.popout_btn",
    "desk.popout_size",
    "desk.window",
    "fab.breath",
    "fab.load",
    "fab.pcs",
    "fab.users",
    "here.chip",
    "here.effort",
    "here.keep",
    "here.model",
    "here.scope",
    "here.web",
    "idea.cue",
    "idea.end",
    "idea.find",
    "idea.long",
    "idea.model",
    "idea.talk",
    "idea.wait",
    "image.cap",
    "issue.kind",
    "issue.owner",
    "issue.prio",
    "issue.size",
    "issues.layout",
    "issues.log_fold",
    "issues.open_in",
    "around.entry_min",
    "river.big_min",
    "map.place_min",
    "issues.pulse_quiet_min",
    "issues.row_title_lines",
    "launch.ctx_max",
    "launch.effort",
    "launch.impl_effort_cap",
    "launch.model",
    "launch.next_effort",
    "launch.next_model",
    "launch.notify",
    "launch.resume_effort",
    "launch.resume_model",
    "launch.spawn_ctx_max",
    "launch.spawn_effort",
    "launch.spawn_model",
    "line.after_merge",
    "line.bundle",
    "line.hot_wait",
    "line.join",
    "line.skip",
    "mark.portal",
    "mark.quiet",
    "mine.proj_order",
    "mine.week_lead",
    "launch.pc_order",
    "link.alert_min",
    "link.move",
    "nav.find",
    "nav.retap",
    "pc.list",
    "pc.sent",
    "pc.talk",
    "newissue.after_launch",
    "newissue.primary",
    "newissue.where",
    "once.plan_effort",
    "once.plan_model",
    "once.redo_effort",
    "once.redo_model",
    "pc.busy_load",
    "pc.overload_hours",
    "pc.overload_ring",
    "pc.procs",
    "prebuild.first_s",
    "prebuild.keep_s",
    "repo.pick_advance",
    "resv.default_time",
    "resv.first_pick",
    "rules.claude_md_limit",
    "rules.fix_launch",
    "rules.memory_index_target",
    "rules.near_ratio",
    "said.gate",
    "search.find.batch",
    "search.find.customers",
    "search.find.keys",
    "search.find.live",
    "search.find.merge",
    "search.find.settings",
    "search.find.todos",
    "secret.keep",
    "sessions.cost_view",
    "share.often",
    "share.recent",
    "customer.run_min",
    "customer.rows",
    "customer.mail_days",
    "customer.reply_days",
    "todos.fold_days",
    "todos.fold_closed",
    "speed.alert_s",
    "gate.alert_min",
    "gate.full_when",
    "gate.room",
    "gate.shaky",
    "gate.red_again",
    "gate.red_halt",
    "gate.red_end",
    "flaky.launch",
    "stagemap.age_step_min",
    "stagemap.base_days",
    "stagemap.base_pct",
    "stagemap.replay_s",
    "stagemap.skip_lead",
    "stagemap.wall_cycle",
    "stagemap.wall_night",
    "stagemap.wall_now_s",
    "stagemap.wall_replay_s",
    "stagemap.wall_shift",
    "stagemap.window_h",
    "stuck.late_days",
    "stuck.morning",
    "subagent.effort_check",
    "subagent.effort_default",
    "subagent.effort_qa",
    "subagent.effort_recipient",
    "subagent.effort_review",
    "subagent.effort_uiux",
    "subagent.model_check",
    "subagent.model_default",
    "subagent.model_qa",
    "subagent.model_recipient",
    "subagent.model_review",
    "subagent.model_uiux",
    "subagent.read_rule",
    "subagent.ux_round",
    "sweep.wait_hours",
    "talk.focus_line",
    "talk.hold_s",
    "talk.pair",
    "talk.pair_short",
    "talk.sync",
    "talk.sync_mb",
    "talk.voice_listen",
    "talk.voice_rate",
    "talk.voice_read",
    "talk.width",
    # PC 에 붙기의 시한 둘(이슈 #20898) — 팀은 못 내려 준다(`defaults.LOCAL_ONLY`). 켜는 칸 둘은 `ASK` 다
    "term.idle_min",
    "term.keep_min",
    "test.session_full",
    "tool.notify",
    "triage.effort",
    "triage.model",
    "update.auto_at",
    "update.auto_check",
    "update.auto_hours",
    "update.check_every",
    "usage.period",
    "view.fz_desk",
    "view.fz_phone",
    "view.talk_font",
    "view.talk_gap",
    "view.theme",
    "watch.end_ring",
    "watch.hours",
))

# 핵심 칸 = 두 묶음에 든 키. `defaults.SPECS` 는 플러그인이 뒤에 칸을 더하는 전역이라 거기서 재면 시험 환경마다 갈린다.
_CORE = frozenset(ASK) | PLAIN


def asks(s):
    """이 칸을 팀 값으로 걸 때 확인을 받나. 핵심 칸은 `ASK` 표, 플러그인 칸은 `Spec.team_ask` 가 거짓이 아니면 받는다."""
    if s.key in _CORE:
        return s.key in ASK
    return s.team_ask is not False


def _unit(s):
    from settings_page import _unit as unit      # 같은 규칙을 함께 쓴다 — 최상위 import 는 순환이라 함수 안에서
    return unit(s)


def _bool(s, raw):
    if isinstance(raw, bool):
        return raw
    return bool(defaults.coerce_spec(s, None if raw is None else str(raw)))


def _int(s, raw):
    try:
        return int(raw)
    except (TypeError, ValueError):
        return int(s.default)


def _key(s, raw):
    """값을 `ASK` 표의 열쇠 글자로 — 켬·끔은 「1」·「0」, 고르기는 목록 안 값(밖이면 공장값), 수는 수 글자, 글은 「*」."""
    if s.kind == "bool":
        return "1" if _bool(s, raw) else "0"
    if s.kind == "select":
        return str(defaults.coerce_spec(s, None if raw is None else str(raw)))
    if s.kind == "int":
        return str(_int(s, raw))
    return "*"


def shown(s, raw):
    """사람이 읽는 값 — 켬·끔, 보기 라벨, 수+단위(보기에 없는 수도), 글(빈 글은 「빈 값」). 비밀값은 되울리지 않는다."""
    if s.kind == "secret":
        return "비밀값"
    if s.kind == "bool":
        return "켬" if _bool(s, raw) else "끔"
    if s.kind == "text":
        t = "" if raw is None else str(raw)
        return t or "빈 값"
    labels = {str(v): lb for v, lb in s.options}
    k = _key(s, raw)
    if k in labels:
        return labels[k]
    if s.kind == "int":
        return f"{k}{_unit(s)}"
    return k


_DIGIT_FINAL = {"0", "1", "3", "6", "7", "8"}     # 영·일·삼·육·칠·팔 — 받침 있는 읽기


def _josa(word, with_final, without_final):
    """마지막 글자의 받침 있고 없고에 맞는 조사. 한글은 받침을 재고, 숫자는 읽는 소리로, 그 밖은 받침 없는 쪽이다."""
    ch = next((c for c in reversed(word) if c.isalnum()), "")
    if "가" <= ch <= "힣":
        return with_final if (ord(ch) - 0xAC00) % 28 else without_final
    if ch.isdigit():
        return with_final if ch in _DIGIT_FINAL else without_final
    return with_final if ch.lower() in "lmnr" else without_final


def note(s, raw):
    """결과 한 문장. 확인 안 받는 칸은 빈 글. 문장이 없는 플러그인 칸은 값 한 줄 꼴을 낸다."""
    if not asks(s):
        return ""
    v = shown(s, raw)
    table = ASK.get(s.key)
    if table is None:
        return (f"팀원 관제소의 「{s.label}」{_josa(s.label, '이', '가')} "
                f"{v}{_josa(v, '이', '가')} 된다")
    t = table.get(_key(s, raw)) or table.get("*") or ""
    return t.replace("{v}", v)
