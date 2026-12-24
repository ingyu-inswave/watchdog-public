#!/usr/bin/env python3
"""PreToolUse 훅(matcher `Agent|Task`) — 모델·effort 를 안 적은 subagent 호출에 관제소 설정의 값을 채운다(이슈 #20339·#20644).

**왜 훅인가.** subagent 의 모델은 호출의 `model` 인자 > 정의의 `model:`(`inherit` 도 값으로 친다) >
`CLAUDE_CODE_SUBAGENT_MODEL` > 부모 모델 차례로 정해진다(2026-12-12 실측). 모델을 안 적은 호출은 세션 모델(대개 opus)을
물려받아 단순한 옮겨 쓰기까지 비싸게 돈다. effort 도 안 적으면 정의의 값, 정의에도 없으면 세션의 값이다. 사람이 고른 역할별
값(설정 화면 「subagent 모델」 카드, `defaults.SPECS` 의 `subagent.model_*`·`subagent.effort_*` 열두 키)을 이 훅이 호출 입력에
채운다 — 입력의 `model`·`effort` 는 정의의 것보다 앞선다(실측).

**하는 일**
- 모델과 effort 를 따로 본다. 호출에 이미 적힌 것(빈 글이 아닌 문자열)은 손대지 않는다 — 계획서 task 가 정한 opus 같은 이름
  있는 값이 늘 이긴다.
- `subagent_type` 을 `ROLES` 로 모델 키에, `EFFORT_KEYS` 로 effort 키에 잇는다(비었으면 general-purpose). 표에 없는
  종류(Explore·Plan·fork·다른 플러그인 에이전트)와 값이 `inherit`(채우지 않음)인 칸은 채우지 않는다. 채울 것이 하나도 없으면
  출력도 기록도 없다.
- 권한 모드 `auto` 면 채우지 않고 deny 로 되돌린다. 단 훅 없이도 그 값으로 돌 것은 뺀다 — 정의가 박은 모델·effort
  (`PLUGIN_DEFS`·`USER_DEFS`·`PLUGIN_EFFORTS`·`USER_EFFORTS`)이나, 정의 없는 general-purpose 의 모델이면
  `CLAUDE_CODE_SUBAGENT_MODEL` 이 설정값과 같을 때다. 되돌려도 결과가 같아 턴만 버린다(12-12 실측: 정의가 opus 인 셋과 env 가
  sonnet 인 general-purpose 가 매번 되돌려졌다). 남는 것은 사유 한 번에 함께 적어 「인자를 넣어 다시 불러라」고 한다. auto
  모드에서 입력을 바꾸면 자동 승인 검사가 판정을 못 내려 호출이 막힌다(실측). 기록 `action` 은 `ask`.
- 그 밖의 모드는 `updatedInput`(입력 + `model`·`effort`)만 낸다. `permissionDecision` 은 싣지 않는다 — 권한 판정은 평소대로
  간다. **이 훅은 어느 모드에서도 `allow` 를 내지 않는다.**

**기록** — 채우거나 되돌릴 때마다 `<관제소 홈>/subagent-model-fills.jsonl` 에 한 줄
`{"at","session_id","tool_use_id","subagent_type","model","effort","action"}` 을 더한다(`model`·`effort` 는 채우거나 되돌린
것만). 모델을 채운 줄의 `action` 은 `fill`, effort 만 채운 줄은 `fill-effort` 다 — `fill` 은 「모델을 설정이 채움」으로
세인다. subagent 기록의 `meta.json` 이 같은 `toolUseId` 를 들어 「설정이 채운 호출」을 가를 수 있다. 기록이 실패해도 출력은
그대로다.

**설정 읽기** — 관제소 DB(`WATCHDOG_TRACKER_DB`, 없으면 `<관제소 홈>/tracker.db`)의 `setting` 표를 읽기 전용으로 한 번
읽는다. 값의 차례는 잠금 → 내 값 → 팀 기본값 → 공장값이다(`resolve`, `defaults.resolve` 와 같은 차례를 따로 든다 — 팀 값은
`team.srv.cs.<키>` 사본 행, 내 값 표지는 `team.own.<키>`). 행이 없거나 고를 수 없는 값이면 공장값(`FACTORY`)이다 — `defaults.coerce` 의 select 판정과 같고, 표(`ROLES`·
`EFFORT_KEYS`·`CHOICES`·`EFFORTS`·`FACTORY`·`LABELS`)가 `defaults.SPECS` 와 같은지는 `tests/test_subagent_model_hook.py` 가
잰다. 트리 모듈(`defaults`)을 싣지
않는 까닭은 무게다 — 이 훅은 Agent 호출마다 돈다.

**조용히 끝나는 경우**(출력 없이 0) — 환경변수 `WATCHDOG_SUBAGENT_MODEL=off`, 표준입력이 JSON 객체가 아님, 다른 이벤트·도구,
관제소를 못 찾음(`lib/wdtree.py`), DB 를 못 읽음, 예외. 관제소가 없는 머신에서 세션을 막지 않는다(플러그인 훅 공통 계약).
그때 그물은 전역 settings `env.CLAUDE_CODE_SUBAGENT_MODEL` 과 정의의 고정 `model:`·`effort:` 다."""
import datetime
import json
import os
import sqlite3
import sys
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "lib"))
import wdtree  # noqa: E402 — 플러그인 lib/ 의 관제소 찾기

TOOLS = ("Agent", "Task")
INHERIT = "inherit"
CHOICES = ("haiku", "sonnet", "opus", "fable", INHERIT)          # 모델 칸의 보기
EFFORTS = (INHERIT, "low", "medium", "high", "xhigh", "max")     # effort 칸의 보기
LOG_NAME = "subagent-model-fills.jsonl"
OFF_ENV = "WATCHDOG_SUBAGENT_MODEL"

# subagent_type → 설정 키. 빈 값은 general-purpose 와 같다(Agent 도구 기본).
ROLES = {
    "": "subagent.model_default",
    "general-purpose": "subagent.model_default",
    "claude": "subagent.model_default",
    "code-reviewer": "subagent.model_review",
    "watchdog:code-reviewer": "subagent.model_review",
    "watchdog:independent-checker": "subagent.model_check",
    "watchdog:recipient-checker": "subagent.model_recipient",
    "ui-ux-expert": "subagent.model_uiux",
    "qa-expert": "subagent.model_qa",
}
# 모델 키 → 짝 effort 키.
EFFORT_KEYS = {k: k.replace(".model_", ".effort_") for k in ROLES.values()}
# 공장값과 화면 라벨 — `defaults.SPECS` 의 같은 키와 같아야 한다(시험이 잰다).
FACTORY = {
    "subagent.model_default": "sonnet",
    "subagent.model_review": "opus",
    "subagent.model_check": "opus",
    "subagent.model_recipient": "sonnet",
    "subagent.model_uiux": "opus",
    "subagent.model_qa": "opus",
}
FACTORY.update({k: INHERIT for k in EFFORT_KEYS.values()})
# 이 플러그인 정의가 박은 모델(`claude-plugin/agents/*.md` 의 `model:` — 시험이 잰다). auto 모드에서 설정값이 이것과 같으면
# 되돌려도 결과가 같아 턴만 버리므로 건드리지 않는다.
PLUGIN_DEFS = {
    "watchdog:code-reviewer": "opus",
    "watchdog:independent-checker": "opus",
    "watchdog:recipient-checker": "sonnet",
}
# 저장소 밖 사용자 정의(사용자 설정 자리의 `agents/<이름>.md`, claude-home 이 든다)가 박은 모델 — #20339 가 정한 값이다. 플러그인은
# 홈 설정 자리를 읽지 않으니(결정 1103.13) 파일 대신 이 표로 안다. 정의를 바꾸면 이 표도 바꾼다 — 어긋나면 auto 모드에서
# 정의의 모델이 이긴다.
USER_DEFS = {
    "code-reviewer": "opus",
    "ui-ux-expert": "opus",
    "qa-expert": "opus",
}
# 정의가 박은 effort — 위 두 표와 같은 종류를 든다(플러그인 것은 시험이 정의 파일과 견준다).
PLUGIN_EFFORTS = {
    "watchdog:code-reviewer": "high",
    "watchdog:independent-checker": "high",
    "watchdog:recipient-checker": "high",
}
USER_EFFORTS = {
    "code-reviewer": "high",
    "ui-ux-expert": "high",
    "qa-expert": "high",
}
ENV_DEFAULT = "CLAUDE_CODE_SUBAGENT_MODEL"
LABELS = {
    "subagent.model_default": "모델을 안 적은 subagent",
    "subagent.model_review": "머지 리뷰",
    "subagent.model_check": "독립 확인",
    "subagent.model_recipient": "받는 사람 점검",
    "subagent.model_uiux": "화면 설계",
    "subagent.model_qa": "반입물 시험",
    "subagent.effort_default": "effort 를 안 적은 subagent",
    "subagent.effort_review": "머지 리뷰 effort",
    "subagent.effort_check": "독립 확인 effort",
    "subagent.effort_recipient": "받는 사람 점검 effort",
    "subagent.effort_uiux": "화면 설계 effort",
    "subagent.effort_qa": "반입물 시험 effort",
}


def _named(ti, name):
    """호출이 그 인자를 빈 글이 아닌 문자열로 적었나."""
    v = ti.get(name)
    return isinstance(v, str) and bool(v.strip())


def target(data):
    """이 훅 입력이 채울 후보면 `(모델 키, subagent_type)`, 아니면 None(순수). 모델과 effort 를 다 적은 호출·표에 없는 종류는 None."""
    if not isinstance(data, dict) or data.get("hook_event_name") != "PreToolUse":
        return None
    if data.get("tool_name") not in TOOLS:
        return None
    ti = data.get("tool_input")
    if not isinstance(ti, dict):
        return None
    if _named(ti, "model") and _named(ti, "effort"):
        return None
    st = ti.get("subagent_type")
    st = st.strip() if isinstance(st, str) else ""
    key = ROLES.get(st)
    return (key, st or "general-purpose") if key else None


def without_hook(st, key, env_default):
    """훅이 손대지 않으면 이 호출이 돌 모델의 별칭(정의 고정값, 정의 없는 기본 역할이면 전역 기본), 모르면 None(순수)."""
    fixed = PLUGIN_DEFS.get(st) or USER_DEFS.get(st)
    if fixed:
        return fixed
    if key == "subagent.model_default" and isinstance(env_default, str):
        v = env_default.strip().lower()
        for alias in ("sonnet", "opus", "haiku", "fable"):
            if v == alias or v.startswith(f"claude-{alias}"):
                return alias
    return None


def decide(data, settings, env_default=None):
    """훅 입력(dict, `permission_mode` 칸 포함)과 설정값 `{키: 값}` → `(출력 dict 또는 None, 기록 dict 또는 None)`(순수).
    `env_default` 는 `CLAUDE_CODE_SUBAGENT_MODEL` 값(auto 모드 건너뛰기 판정에만 쓴다).

    기록은 `subagent_type`·`action` 에 채우거나 되돌린 `model`·`effort` 이고, 시각·세션·호출 id 는 `main` 이 붙인다."""
    hit = target(data)
    if hit is None or not isinstance(settings, dict):
        return None, None
    key, st = hit
    keys = {"model": key, "effort": EFFORT_KEYS[key]}
    choices = {"model": CHOICES, "effort": EFFORTS}
    fill = {}
    for name, k in keys.items():
        v = settings.get(k)
        if not _named(data["tool_input"], name) and v in choices[name] and v != INHERIT:
            fill[name] = v
    auto = data.get("permission_mode") == "auto"
    if auto:
        # 훅 없이도 그 값으로 돌 것은 되돌리지 않는다. 정의 없는 종류의 effort 는 세션 값이라 모른다.
        same = {"model": without_hook(st, key, env_default),
                "effort": PLUGIN_EFFORTS.get(st) or USER_EFFORTS.get(st)}
        fill = {name: v for name, v in fill.items() if same[name] != v}
    if not fill:
        return None, None
    rec = {"subagent_type": st, **fill}
    if auto:
        if len(fill) == 1:
            (name, v), = fill.items()
            lacks, obj, planned = (("model 이", "을", "opus 를") if name == "model"
                                   else ("effort 가", "을" if v == "medium" else "를", "다른 값을"))
            reason = (f"이 Agent 호출에 {lacks} 없다. 관제소 설정 「subagent 모델」의 {LABELS[keys[name]]}(`{st}`) 값은 {v} 이다. "
                      f"같은 호출을 {name} \"{v}\" {obj} 넣어 다시 불러라(계획서 task 가 {planned} 정했으면 그 값을 넣는다).")
        else:
            args = ", ".join(f'{name} "{v}"' for name, v in fill.items())
            values = ", ".join(f"{LABELS[keys[name]]} {v}" for name, v in fill.items())
            reason = (f"이 Agent 호출에 {'·'.join(fill)} 인자가 없다. 관제소 설정 「subagent 모델」의 값(`{st}`): {values}. "
                      f"같은 호출에 {args} 인자를 넣어 다시 불러라(계획서 task 가 opus 같은 값을 정했으면 그 값을 넣는다).")
        return ({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                        "permissionDecisionReason": reason}},
                dict(rec, action="ask"))
    return ({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                    "updatedInput": dict(data["tool_input"], **fill)}},
            dict(rec, action="fill" if "model" in fill else "fill-effort"))


def _choices(key):
    return EFFORTS if key in EFFORT_KEYS.values() else CHOICES


def coerce(raw, key):
    """저장값 → 쓰는 값. 고를 수 없는 값·행 없음은 공장값(`defaults.coerce` 의 select 판정과 같다)."""
    return raw if raw in _choices(key) else FACTORY[key]


TEAM_PREFIX = "team.srv.cs."        # 팀 값 사본 행(`defaults.TEAM_PREFIX`)
OWN_PREFIX = "team.own."            # 내가 손으로 고른 칸 표지 행(`defaults.OWN_PREFIX`)


def _team_value(text, key):
    """사본 행의 글 → `(값, mode)`, 못 쓰는 사본(없음·깨진 JSON·풀린 자리·고를 수 없는 값)이면 None(`defaults._team_of`)."""
    if not text:
        return None
    try:
        d = json.loads(text)
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    mode, value = d.get("mode"), d.get("value")
    if mode not in ("default", "lock") or not isinstance(value, str) or value not in _choices(key):
        return None
    return value, mode


def resolve(key, row, team_text, marked):
    """한 칸의 값 — 잠금 → 내 값 → 팀 기본값 → 공장값(순수). `defaults._resolve_rows` 와 같은 차례이고, 별도 프로세스라
    트리 모듈을 싣지 않고 따로 둔다 — 두 곳이 같은 표로 같은 답을 내는지는 시험이 행 조합 전수로 잰다.
    내 값은 행이 있고 (표지가 있거나 공장값과 다르다) — 표지 없이 공장값과 같은 옛 행은 내 값이 아니다."""
    team = _team_value(team_text, key)
    if team is not None and team[1] == "lock":
        return team[0]
    if row is not None and (marked or coerce(row, key) != FACTORY[key]):
        return coerce(row, key)
    if team is not None:
        return team[0]
    return coerce(row, key)


def read_settings(db_path):
    """관제소 DB 의 `subagent.*` 모델·effort 값 `{키: 값}` — 읽기 전용 한 번. 못 열거나 못 읽으면 None(아무것도 안 한다).
    값의 차례(잠금·내 값·팀 기본값·공장값)는 `resolve`."""
    keys = tuple(FACTORY)
    want = keys + tuple(TEAM_PREFIX + k for k in keys) + tuple(OWN_PREFIX + k for k in keys)
    try:
        c = sqlite3.connect("file:" + urllib.parse.quote(db_path) + "?mode=ro", uri=True, timeout=1)
        try:
            rows = {k: v for k, v in c.execute(
                f"SELECT key, value FROM setting WHERE key IN ({','.join('?' * len(want))})", want)}
        finally:
            c.close()
    except sqlite3.Error:
        return None
    return {k: resolve(k, rows.get(k), rows.get(TEAM_PREFIX + k), OWN_PREFIX + k in rows) for k in keys}


def db_path(env=None):
    env = os.environ if env is None else env
    return env.get("WATCHDOG_TRACKER_DB") or os.path.join(wdtree.wd_home(env), "tracker.db")


def log(home, data, rec, now=None):
    """기록 한 줄을 더한다. 실패는 삼킨다 — 출력을 바꾸지 않는다."""
    try:
        at = (now or datetime.datetime.now().astimezone()).isoformat(timespec="seconds")
        line = {"at": at, "session_id": data.get("session_id") or "", "tool_use_id": data.get("tool_use_id") or "",
                **rec}
        with open(os.path.join(home, LOG_NAME), "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def main():
    if os.environ.get(OFF_ENV, "").strip().lower() == "off":
        return
    try:
        data = json.load(sys.stdin)
    except Exception:  # noqa: BLE001
        return
    if target(data) is None:
        return
    if not wdtree.tree():
        return
    settings = read_settings(db_path())
    if settings is None:
        return
    out, rec = decide(data, settings, os.environ.get(ENV_DEFAULT))
    if out is None:
        return
    print(json.dumps(out, ensure_ascii=False))
    sys.stdout.flush()
    log(wdtree.wd_home(), data, rec)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001
        pass
    sys.exit(0)
