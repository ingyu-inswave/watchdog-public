#!/usr/bin/env python3
"""보관 정책 대장(이슈 #2325) — 지우거나 옮기는 자리의 목록과 그 자리의 크기 기록, 이상 알림.

관제소와 플러그인에는 자리를 비우는 실행기가 여럿 있다(상태 백업 보존, 워크트리 백업 보존, 머지 큐의 남은
워크트리 스윕, 개인 플러그인의 끝난 잡 정리). 그런데 「어느 자리를 누가 언제까지 지키나」 를 한눈에 보는 곳도,
정리 잡이 꺼지거나 실패해 자리가 조용히 커지는 것을 잡는 곳도 없었다. 이 모듈이 그 자리다.

- 대장(`places`): 세 곳에서 모은다. ① 핵심 내장(`core_places`) — 상수는 실행기 모듈의 값을 그 자리에서 읽는다
  (복사하지 않는다 — 실행기 값을 고치면 대장도 같이 바뀐다) ② 플러그인 등록(`reg.retention`) ③ 사이트 설정
  `[retention.places.<키>]`. 같은 키가 사이트에도 있으면 사이트는 **상한 칸만** 덮는다(`OVERRIDABLE`) — 사이트의
  상한은 알림 문턱일 뿐이고 실행기가 무엇을 지우는지는 바꾸지 않는다.
- 측정(`measure`): 자리마다 `du -sx --block-size=1`(겉보기 크기가 아니라 실제 디스크 점유), 바로 아래 항목 수, 그중
  가장 오래된 것의 나이. 핵심 자리는 실행기가 나이로 지우는 항목만 나이에 넣을 수 있다(`age_filter` — 거른 것은
  「나이 판정 밖 N개」로 센다). 그리고 훑기 뿌리마다 `du -x --block-size=1 --max-depth` 한 번으로 대장 밖 큰 자리를
  찾는다(`unlisted` — 같은 바이트를 부모·자식에서 두 번 세지 않고, 뿌리 자신은 자리로 보고하지 않는다). 권한
  때문에 일부만 읽힌 자리는 `partial` 로 남긴다.
- 기록: `config.RETENTION_LOG_PATH` 에 회차마다 한 줄(append-only, 지우지 않는다 — 하루 한 줄). 측정 자식의
  stdout·stderr 는 같은 디렉터리의 `measure.log` 에 붙는다 — 회차마다 몇 줄이라 따로 돌리지 않고, `LOG_MAX_BYTES`
  를 넘으면 띄우기 전에 `measure.log.1` 하나로 밀어 둔다(그 이상은 안 남긴다).
- 판정·알림(`judge`·`apply_alerts`): 상한 초과, 정리 잡 꺼짐·실패·오래 안 돎을 전이 때만 알린다(정리 잡은 자리가 여럿이어도 잡마다 한 통). 전이 상태는
  `config.RETENTION_STATE_PATH` 에 따로 둔다(selfcheck 머리말의 논거 — 한 파일을 둘이 통째로 쓰면 서로 덮는다).
  대장 밖 큰 자리는 회차마다 새로 넘은 것을 알림 **하나**로 묶는다(첫 회차에 수십 건이 한꺼번에 울리지 않게).
- 측정이 멎은 것은 측정 회차가 알릴 수 없으니 5분 tick 의 자체 점검이 잡는다(`selfcheck.check_retention_measure`).

`claude_run.JOBS_FRESH_DAYS` 는 대장에 넣지 않는다 — 끝난 세션을 `jobs/` 에서 되찾을 때의 신선도 창이지 무엇을
지우는 보관 기한이 아니다(그 폴더를 정리하는 것은 개인 플러그인 jobs_sweep 이고, 그쪽이 `reg.retention` 으로 올린다).

배치 잡 `retention-measure`(매일 03:50, 켜진 채 심는다 — 읽기만 한다)가 `run_batch` 를 부르고, `run_batch` 는
`issue_triage` 와 같은 처방(별개 유닛·cgroup 의 자식)으로 `python3 retention.py measure` 를 던지고 즉시 돌아온다.
손으로는 `python3 retention.py measure --dry-run`(기록·알림 없이 결과만 출력)으로 잰다.

**지우지 않는다.** 이 모듈이 디스크에 쓰는 것은 측정 기록 한 줄, 전이 상태 파일, 측정 자식의 `measure.log` 뿐이다.
"""
import datetime as _dt
import json
import math
import os
import re
import subprocess
import sys
import time

if __name__ == "__main__":
    # 플러그인 등록부가 `import retention` 으로 자리를 검사한다 — 같은 모듈을 가리키게 한다(batch 와 같은 처방).
    sys.modules.setdefault("retention", sys.modules[__name__])

import config
import farjobs
import notify
import selfcheck
import sitecfg
import state

GB = 10 ** 9
DAY = 86400
JOB_KEY = "retention-measure"                 # batch.CATALOG 의 측정 잡 키
UNIT = config.unit_name("watchdog-retention-measure")   # 측정 자식의 systemd --user 유닛 이름(이름 있는 벌은 접미, 이슈 #20204)
DISPOSALS = ("비우기", "옮기기", "알림만")
DEFAULT_STALE_DAYS = 3
# 사이트 설정이 핵심·플러그인 자리에서 덮을 수 있는 칸 — 사람이 상한을 고치는 곳이 사이트라서다. 경로·주인·처분·
# 실행기는 그 자리를 지우는 코드가 정본이라 사이트가 바꾸면 대장이 실행기와 어긋난다.
OVERRIDABLE = ("max_age_days", "max_gb", "stale_days", "note")
MEASURE_STALE_SEC = selfcheck.RETENTION_MAX_AGE_SEC   # 화면 낡음 칩과 자체 점검이 같은 문턱을 쓴다
WEEK_SEC = 7 * DAY
DEFAULT_SCAN_ROOTS = ("~", "/var/lib/libvirt", "/srv")
DEFAULT_SCAN_DEPTH = 3
DEFAULT_UNLISTED_MIN_GB = 20
DEFAULT_TIMEOUT_SEC = 1800
UNLISTED_PREFIX = "retention:unlisted:"
JOB_PREFIX = "retention:job:"                 # 정리 잡 전이 칸 — 뒤에 실행기(`batch:<키>`·`unit:<유닛>`)가 붙는다

KEY_RE = re.compile(r"[a-z][a-z0-9_-]*")
RUNNER_RE = re.compile(r"(batch:[a-z][a-z0-9-]*|unit:[A-Za-z0-9@_.:-]+\.service)")
_FIELDS = ("label", "path", "owner", "max_age_days", "max_gb", "disposal", "runner", "stale_days", "consts", "note")
# 핵심 자리만 쓰는 칸 — `age_filter(경로) -> bool` 은 바로 아래 항목 가운데 실행기가 나이로 지우는 것만 참이다.
# 함수라 사이트 TOML 로는 적을 수 없고, 플러그인에는 열지 않는다(실행기와 다른 판정을 대장이 갖게 되면 안 된다).
# `clean_off` 는 정리 잡이 꺼져 실행기·`clean` 을 비운 자리라는 표지다 — 화면이 「정리 잡 없음」 대신 「정리 잡 꺼짐」을 말한다(설계 판단 43).
_CORE_ONLY = ("age_filter", "age_filter_why", "clean_off")
# 비우기 흐름(이슈 #20485 판 3)이 쓰는 칸 — `clean` 은 plan·apply·lock 콜러블 셋(실행기가 배치 잡일 때만),
# `clean_why` 는 「왜 비우기 단추가 없나」 짧은 글·긴 글. 사이트 TOML 로는 적을 수 없다(콜러블).
# `clean_verb` 는 화면이 그 자리를 비우는 일을 부르는 말, `clean_to` 는 옮기는 자리의 받는 곳이다(이슈 #20588, 설계 14.2) —
# 화면은 자리가 아니라 목록 파일·기록 시작 줄에 옮겨 적힌 값을 읽는다(`retention_clean.wording`·`move_of`).
# `clean_hand` 는 사람이 고를 때만 지우는 자리다(이슈 #20846) — `{"lost": 지우면 무엇을 잃나, "age": 나이 칸의 이름}`. 정리 잡이 없는
# (`runner` 가 빈) 자리만 갖고 `far` 를 못 갖는다. 화면은 모두 끈 채 시작하고 고른 줄만 지운다. 만든 자리에는 늘 이 칸이 있고 손 자리가
# 아니면 빈 dict 다.
_CLEAN_FIELDS = ("clean", "clean_why", "clean_verb", "clean_to", "clean_hand")
CLEAN_DELETE, CLEAN_MOVE = CLEAN_VERBS = ("지우기", "옮기기")
_CLEAN_TO_KEYS = {"name", "root", "days", "min_days"}
# `members` — 이름으로 맞는 형제 폴더 여럿을 한 자리로 재는 칸(`~/.cache/i<번호>*` 꼴). 부를 때 읽는 함수(경로 목록)라
# 사이트 TOML 로는 적을 수 없다. `path` 는 그 부모 폴더의 표시용이고 크기·개수·나이는 항목 폴더에서만 난다.
_MEMBERS_FIELD = "members"
CLEAN_API = 4   # 4: `clean_hand`. 3: `clean` 의 `far`. 2: `members`·`clean_verb`·`clean_to` 칸. 플러그인은 `retention.CLEAN_API >= 2` 일 때만 싣는다(1 은 `clean`·`clean_why`)
_CLEAN_HOOKS = ("plan", "apply", "lock")
# `clean` 의 네 번째 칸 `far(값) -> {"plan", "apply"}` 은 없어도 된다(이슈 #20676) — 다른 PC 에서 도는 재기와 지우기다. 값은 그 자리 정리 잡의
# `farjobs` 의 `carry()` 가 관제소에서 뜬 것이고, 온전하지 않으면 던진다. 없는 자리는 다른 PC 에서 손으로 못 비운다(`retention_far`)
LOG_MAX_BYTES = 1_000_000

# 핵심 자리 키 — 플러그인은 이 키를 못 쓴다(`plugin_registry._retention_check`). 머지 큐 스윕은 저장소마다 한 줄이라
# 접두로 막는다.
CORE_KEYS = frozenset({"retention-record", "state-backup", "worktree-archive", "tmp", "here-ask", "voice"})
CORE_KEY_PREFIXES = ("merge-leftover-",)

# 판정 상태 → (알약 종류, 사람 말).
STATUS = {
    "ok": ("ok", "정상"),
    "over": ("bad", "상한 넘음"),
    "job_off": ("warn", "정리 잡 꺼짐"),
    "job_failed": ("bad", "정리 잡 실패"),
    "job_stale": ("warn", "정리 잡 오래 안 돎"),
}


def is_core_key(key):
    return key in CORE_KEYS or any(key.startswith(p) for p in CORE_KEY_PREFIXES)


# ── 대장 ──────────────────────────────────────────────────────────────

def _num(name, v, *, minimum, allow_none=True):
    if v is None and allow_none:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < minimum:
        raise ValueError(f"{name} 는 {minimum} 이상의 수여야 한다: {v!r}")
    return v


def _field(name, v):
    """칸 하나를 재고 다듬는다 — 안 되면 ValueError. 사이트 덮기(`merge_places`)도 같은 규칙을 쓴다."""
    if name == "label":
        if not (isinstance(v, str) and v.strip()):
            raise ValueError(f"label 은 빈 글이 아니어야 한다: {v!r}")
        return v.strip()
    if name in ("owner", "note"):
        if not isinstance(v, str):
            raise ValueError(f"{name} 은 글이어야 한다: {v!r}")
        return v.strip()
    if name in ("max_age_days", "max_gb"):
        return _num(name, v, minimum=0)
    if name == "stale_days":
        return _num(name, v, minimum=1, allow_none=False)
    if name == "disposal":
        if v not in DISPOSALS:
            raise ValueError(f"disposal 은 {DISPOSALS} 중 하나다: {v!r}")
        return v
    if name == "runner":
        if v in ("", None):
            return ""
        if not (isinstance(v, str) and RUNNER_RE.fullmatch(v)):
            raise ValueError(f"runner 는 batch:<잡 키>·unit:<유닛>.service·빈 값 중 하나다: {v!r}")
        return v
    if name == "consts":
        out = []
        for c in v or ():
            if not (isinstance(c, (list, tuple)) and len(c) == 2 and isinstance(c[0], str)):
                raise ValueError(f"consts 는 (이름, 값) 짝의 목록이다: {c!r}")
            out.append((c[0], c[1]))
        return out
    raise ValueError(f"모르는 칸: {name}")


def make_place(key, spec, *, source):
    """대장 한 줄(dict). 칸은 `_FIELDS` 이고 `label`·`path` 만 반드시 있어야 한다. `path` 는 글자나 인자 없는
    함수(부를 때 읽는다)이고 `~` 를 편다. 안 되면 ValueError."""
    if not (isinstance(key, str) and KEY_RE.fullmatch(key)):
        raise ValueError(f"보관 대장 키는 [a-z][a-z0-9_-]* 꼴이다: {key!r}")
    if not isinstance(spec, dict):
        raise ValueError(f"{key}: spec 은 dict 여야 한다")
    extra = sorted(set(spec) - set(_FIELDS) - set(_CORE_ONLY) - set(_CLEAN_FIELDS) - {_MEMBERS_FIELD})
    if extra:
        raise ValueError(f"{key}: 모르는 칸 {extra}")
    core_only = sorted(set(spec) & set(_CORE_ONLY))
    if core_only and source != "core":
        raise ValueError(f"{key}: {core_only} 는 핵심 자리만 쓴다")
    age_filter = spec.get("age_filter")
    if age_filter is not None and not callable(age_filter):
        raise ValueError(f"{key}: age_filter 는 함수여야 한다")
    path = spec.get("path")
    if callable(path):
        path = path()
    if not (isinstance(path, str) and path.strip()):
        raise ValueError(f"{key}: path 는 빈 글이 아니어야 한다: {path!r}")
    members = spec.get(_MEMBERS_FIELD)
    if members is not None:
        if source == "site":
            raise ValueError(f"{key}: members 는 사이트 설정으로 적을 수 없다")
        if not callable(members):
            raise ValueError(f"{key}: members 는 경로 목록을 내는 함수여야 한다")
    clean = _clean_hooks(key, spec, source)
    clean_why = _clean_why(key, spec.get("clean_why"))
    clean_verb, clean_to = _clean_verb(key, spec, source)
    clean_hand = _clean_hand(key, spec, source)
    out = {"key": key, "path": os.path.expanduser(path.strip()), "source": source,
           "label": _field("label", spec.get("label")),
           "owner": _field("owner", spec.get("owner", "")),
           "max_age_days": _field("max_age_days", spec.get("max_age_days")),
           "max_gb": _field("max_gb", spec.get("max_gb")),
           "disposal": _field("disposal", spec.get("disposal", "알림만")),
           "runner": _field("runner", spec.get("runner", "")),
           "stale_days": _field("stale_days", spec.get("stale_days", DEFAULT_STALE_DAYS)),
           "consts": _field("consts", spec.get("consts", [])),
           "note": _field("note", spec.get("note", "")),
           "age_filter": age_filter, "members": members,
           "age_filter_why": str(spec.get("age_filter_why") or ""),
           "clean": clean, "clean_why": clean_why, "clean_verb": clean_verb, "clean_to": clean_to,
           "clean_hand": clean_hand,
           "clean_off": bool(spec.get("clean_off")),
           "site_ignored": []}
    return out


def _clean_hooks(key, spec, source):
    """`clean` 칸 검사 — 없으면 None. 사이트 TOML 은 못 쓰고, 실행기가 배치 잡(`batch:`)인 자리만 갖는다. 손 자리(`clean_hand`)는
    거꾸로 `runner` 가 비어야 하고 `far` 를 못 갖는다."""
    clean = spec.get("clean")
    if clean is None:
        return None
    if source == "site":
        raise ValueError(f"{key}: clean 은 사이트 설정으로 적을 수 없다")
    if not (isinstance(clean, dict) and set(clean) - {"far"} == set(_CLEAN_HOOKS) and all(map(callable, clean.values()))):
        raise ValueError(f"{key}: clean 은 {_CLEAN_HOOKS} 함수 셋을 가진 dict 여야 한다")
    if spec.get("clean_hand") is not None:
        if spec.get("runner") or "far" in clean:
            raise ValueError(f"{key}: clean_hand 자리는 runner 가 비어야 하고 clean.far 를 못 갖는다")
    elif not str(spec.get("runner") or "").startswith("batch:"):
        raise ValueError(f"{key}: clean 은 실행기가 batch:<잡 키> 인 자리만 갖는다")
    return dict(clean)


def _clean_hand(key, spec, source):
    """`clean_hand` 칸 검사 → 손 자리면 `{"lost", "age"}`, 아니면 빈 dict. `lost` 는 확인 화면이 「되돌릴 수 없다」 밑에 적는 글이라 빌 수
    없고, `age` 는 나이 칸의 이름이다(비면 화면의 기본 이름). 옮기는 자리의 글과 섞이지 않게 「옮기기」와 함께 못 쓴다."""
    hand = spec.get("clean_hand")
    if hand is None:
        return {}
    if source == "site":
        raise ValueError(f"{key}: clean_hand 는 사이트 설정으로 적을 수 없다")
    if not (isinstance(hand, dict) and set(hand) <= {"lost", "age"} and isinstance(hand.get("lost"), str) and hand["lost"].strip()
            and isinstance(hand.get("age", ""), str)):
        raise ValueError(f"{key}: clean_hand 는 빈 글이 아닌 lost(와 글 age)를 가진 dict 여야 한다: {hand!r}")
    if spec.get("clean") is None:
        raise ValueError(f"{key}: clean_hand 는 clean 이 있는 자리만 갖는다")
    if spec.get("clean_verb", CLEAN_DELETE) != CLEAN_DELETE:
        raise ValueError(f"{key}: clean_hand 자리는 「{CLEAN_DELETE}」만 한다")
    return {"lost": hand["lost"].strip(), "age": hand.get("age", "").strip()}


def _clean_why(key, why):
    """`clean_why` 칸 검사 — 없으면 None. `short` 는 빈 글이 아닌 글, `long` 은 글(없으면 빈 글)."""
    if why is None:
        return None
    if not (isinstance(why, dict) and isinstance(why.get("short"), str) and why["short"].strip()):
        raise ValueError(f"{key}: clean_why 는 빈 글이 아닌 short 를 가진 dict 여야 한다")
    long = why.get("long", "")
    if not isinstance(long, str):
        raise ValueError(f"{key}: clean_why.long 은 글이어야 한다")
    return {"short": why["short"].strip(), "long": long}


def _clean_verb(key, spec, source):
    """`clean_verb`·`clean_to` 칸 검사 → (말, 받는 곳 dict 또는 None). 「옮기기」면 `clean_to` 가 있어야 하고 「지우기」면 없어야 한다."""
    given = [n for n in ("clean_verb", "clean_to") if n in spec]
    if source == "site" and given:
        raise ValueError(f"{key}: {'·'.join(given)} 는 사이트 설정으로 적을 수 없다")
    verb, to = spec.get("clean_verb", CLEAN_DELETE), spec.get("clean_to")
    if verb not in CLEAN_VERBS:
        raise ValueError(f"{key}: clean_verb 는 {CLEAN_VERBS} 중 하나다: {verb!r}")
    if verb == CLEAN_DELETE:
        if to is not None:
            raise ValueError(f"{key}: clean_to 는 clean_verb 가 「{CLEAN_MOVE}」인 자리만 갖는다")
        return verb, None
    try:
        return verb, check_clean_to(to)
    except ValueError as e:
        raise ValueError(f"{key}: {e}") from None


def check_clean_to(to):
    """옮길 곳 `{"name", "root", "days", "min_days"}` 의 꼴을 재고 그대로 낸다 — 이름은 빈 글이 아니고, 자리는 절대경로, 두는 날수
    `days` 와 모자라도 지키는 날수 `min_days` 는 1 이상 정수에 `min_days` ≤ `days` 다. 안 되면 ValueError."""
    if not (isinstance(to, dict) and set(to) == _CLEAN_TO_KEYS):
        raise ValueError(f"clean_to 는 {sorted(_CLEAN_TO_KEYS)} 칸을 가진 dict 여야 한다: {to!r}")
    if not (isinstance(to["name"], str) and to["name"].strip()):
        raise ValueError(f"clean_to.name 은 빈 글이 아니어야 한다: {to['name']!r}")
    if not (isinstance(to["root"], str) and os.path.isabs(to["root"])):
        raise ValueError(f"clean_to.root 는 절대경로여야 한다: {to['root']!r}")
    if any(type(to[n]) is not int for n in ("days", "min_days")) or not 1 <= to["min_days"] <= to["days"]:
        raise ValueError(f"clean_to 의 날수는 1 ≤ min_days ≤ days 인 정수다: {to['min_days']!r}, {to['days']!r}")
    return dict(to)


def _slug(text):
    return re.sub(r"[^a-z0-9_-]+", "-", str(text).lower()).strip("-") or "x"


def _archive_ages_out(path):
    """`worktree_archive.prune` 이 나이로 지우는 백업인가 — 실행기와 같은 판정(디렉터리이고 `meta.json` 의
    `archived_at` 을 읽을 수 있다). 실행기에 따로 떼어 둔 판정 함수가 없어 그 조건을 여기 그대로 옮겼다 —
    실행기 판정이 바뀌면(이슈 #2328) 여기도 같이 고친다."""
    try:
        with open(os.path.join(path, "meta.json"), encoding="utf-8") as f:
            _dt.datetime.fromisoformat(json.load(f)["archived_at"])
        return os.path.isdir(path)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _repo_paths():
    """등록 저장소마다의 자리 `{키: 글}`."""
    return {k: (spec or {}).get("path") or "" for k, spec in list(config.MERGE_REPOS.items())}


def _tmp_swept():
    """임시 폴더 정리 잡이 켜져 있나."""
    import tmpsweep
    try:
        return tmpsweep.job_on()
    except Exception as e:  # noqa: BLE001 — 잡 표를 못 읽으면 꺼진 것으로 본다(대장은 산다)
        print(f"[retention] 임시 폴더 정리의 켜짐을 못 읽었다: {e}", file=sys.stderr)
        return False


def _tmp_far(given):
    """`tmp` 자리의 `clean["far"]` — 기준은 관제소의 설정이고 산 자리는 그 PC 에서 뜬다. 값의 검사는 `tmpsweep._far` 와 같다."""
    import functools
    import tmpsweep
    if why := farjobs.stale(given):
        raise ValueError(why)
    rule = given.get("rule")
    if not (isinstance(rule, dict) and set(rule) == set(tmpsweep.Rule._fields)
            and all(type(v) in (int, float) and 0 < v < float("inf") for v in rule.values())):
        raise ValueError("지우는 기준이 모자란다")
    rule = tmpsweep.Rule(**rule)
    return {"plan": functools.partial(tmpsweep.clean_plan, rule=rule), "apply": functools.partial(tmpsweep.clean_apply, rule=rule)}


def core_places(known=None):
    """관제소 자신이 지우는 자리. 상수는 실행기 모듈에서 **그 자리에서** 읽는다(복사 금지).

    머지 큐의 남은 워크트리 스윕(`merge_worker.sweep_leftover_worktrees`)은 저장소마다 `.claude/worktrees` 뿌리
    하나라 등록 저장소(`config.MERGE_REPOS`)마다 한 줄을 세운다. `known` 은 DB 에서 읽는 둘 `{"repos", "tmp_swept"}` 이고, 작업자
    PC 의 몸통이 관제소가 뜬 것을 준다."""
    import herask_db
    import merge_worker
    import state_backup
    import tmpsweep
    import voicefile
    import worktree_archive
    out = [make_place("retention-record", {
        "label": "보관 대장 측정 기록", "path": config.RETENTION_DIR, "owner": "관제소 보관 대장",
        "disposal": "알림만", "runner": f"batch:{JOB_KEY}",
        "note": "측정 기록은 지우지 않는다 — 하루 한 줄씩 쌓인다"}, source="core")]
    if state_backup.BACKUP_DIR:
        out.append(make_place("state-backup", {
            "label": "상태 저장소 백업", "path": state_backup.BACKUP_DIR, "owner": "state_backup",
            "max_age_days": state_backup.KEEP_DAYS, "disposal": "비우기",
            "runner": f"unit:{selfcheck.BACKUP_SERVICE_UNIT}",
            "consts": [("state_backup.KEEP_DAYS", state_backup.KEEP_DAYS)],
            "note": "meta.json 을 못 읽는 스냅샷은 지우지 않는다",
            "clean_why": {"short": "백업 때 지움",
                          "long": "스냅샷은 하루 하나이고 상태 백업이 뜰 때 기준을 넘은 것을 지운다 — 정리 사이에 기준을 넘는 것이 생기지 않는다"}},
            source="core"))
    out.append(make_place("worktree-archive", {
        "label": "워크트리 백업", "path": worktree_archive.ARCHIVE_DIR, "owner": "worktree_archive",
        "max_age_days": worktree_archive.PRUNE_DAYS, "disposal": "비우기", "runner": "unit:" + config.unit_name("merge-worker.service"),
        "consts": [("worktree_archive.PRUNE_DAYS", worktree_archive.PRUNE_DAYS)],
        "note": "meta.json 이 없거나 못 읽는 백업은 지우지 않는다",
        "age_filter": _archive_ages_out, "age_filter_why": "meta.json 없음(실행기가 나이로 안 지운다)",
        "clean_why": {"short": "5분마다 돎",
                      "long": "머지 워커가 5분마다 5일 지난 백업을 지운다 — 손으로 만든 폴더(meta.json 없음)는 지우지 않는다(결정 20485.1)"}},
        source="core"))
    swept = _tmp_swept() if known is None else known["tmp_swept"]
    # 정리 잡은 꺼진 채 심는다 — 안 켠 관제소에서 「정리 잡 꺼짐」이 울리지 않게 켜졌을 때만 실행기로 올린다. 나이 상한을 안 적는 까닭은
    # 산 자리와 남의 소유는 아무리 오래돼도 남기 때문이다(적으면 늘 「상한 넘음」이다).
    out.append(make_place("tmp", {
        "label": "임시 폴더", "path": tmpsweep.ROOT, "owner": "tmpsweep", "stale_days": 1,
        "disposal": "비우기" if swept else "알림만", "runner": f"batch:{tmpsweep.JOB_KEY}" if swept else "",
        "note": "지우는 나이는 설정 화면 「임시 폴더 정리」가 정한다" if swept else "정리 잡이 꺼져 있다 — 배치 화면에서 켠다",
        "clean": {"plan": tmpsweep.clean_plan, "apply": tmpsweep.clean_apply, "lock": lambda: config.TMP_SWEEP_LOCK,
                  "far": _tmp_far} if swept else None,
        "clean_off": not swept},
        source="core"))
    # 정리는 새로 물을 때 돈다(`herask_db.sweep`) — 배치 잡이 없고, 오래 안 물으면 파일이 남으므로 나이 상한도 안 적는다
    out.append(make_place("here-ask", {
        "label": "여기서 묻기 기록", "path": herask_db.transcript_dir(), "owner": "herask_db", "disposal": "비우기",
        "note": "지우는 나이는 설정 「여기서 묻기 — 물은 것 두는 날」이 정한다",
        "clean_why": {"short": "새로 물을 때 지움",
                      "long": "하루 한 번, 새로 물을 때 두는 날이 지난 물음과 그 기록 파일을 지운다"}},
        source="core"))
    # 나이 상한은 실행기의 상한에 하루를 얹는다 — 하루 한 번 도는 정리라 상한을 갓 넘긴 파일이 다음 회차까지 남는다
    out.append(make_place("voice", {
        "label": "음성 메시지 소리", "path": voicefile.root(), "owner": "voicefile",
        "max_age_days": voicefile.HARD_DAYS + 1, "disposal": "비우기", "runner": "unit:" + config.unit_name("watchdog.service"),
        "consts": [("voicefile.HARD_DAYS", voicefile.HARD_DAYS)],
        "note": "지우는 나이는 설정 「음성 메시지 소리 두는 날」이 정한다 — 못 받아쓴 소리도 7일을 안 넘긴다",
        "clean_why": {"short": "하루 한 번 지움",
                      "long": "5분 감시 회차가 하루 한 번 기한이 지난 소리를 지운다"}},
        source="core"))
    for rkey, root in (_repo_paths() if known is None else known["repos"]).items():
        if not root:
            continue
        out.append(make_place(f"merge-leftover-{_slug(rkey)}", {
            "label": f"머지 큐 남은 워크트리({rkey})",
            "path": os.path.join(os.path.expanduser(root), ".claude", "worktrees"),
            "owner": "merge_worker", "disposal": "비우기", "runner": "unit:" + config.unit_name("merge-worker.service"),
            "consts": [("merge_worker.LEFTOVER_DAYS", merge_worker.LEFTOVER_DAYS),
                       ("merge_worker.LEFTOVER_LIMIT", merge_worker.LEFTOVER_LIMIT)],
            "note": f"머지된 지 {merge_worker.LEFTOVER_DAYS}일 안의 워크트리만 다시 지운다 — 쓰는 중인 워크트리는 남는다",
            "clean_why": {"short": "5분마다 돎",
                          "long": "머지 워커가 5분마다 기준에 든 것을 지운다 — 남은 것은 기준 밖이다"}},
            source="core"))
    return out


def plugin_places(errors=None):
    """플러그인이 `reg.retention` 으로 올린 자리. 경로 함수는 여기서 부른다."""
    import plugin_registry
    out = []
    for name, key, spec in list(plugin_registry.RETENTIONS):
        try:
            out.append(make_place(key, spec, source=f"plugin:{name}"))
        except Exception as e:  # noqa: BLE001 — 한 줄이 깨져도 대장 전체를 잃지 않는다
            if errors is not None:
                errors.append(f"플러그인 {name} 의 {key}: {e}")
    return out


def merge_places(core, plugin, site, errors):
    """세 출처를 한 목록으로. 플러그인 키가 핵심과 겹치면 뺀다(등록 때 이미 거절된다 — 방어). 사이트 표의 같은 키는
    `OVERRIDABLE` 칸만 덮고 나머지 칸은 `site_ignored` 에 적는다. 사이트의 새 키는 「사이트」 출처 자리다. 잘못된
    사이트 항목은 `errors` 에 한 줄 남기고 건너뛴다(대장 화면 머리에 보인다)."""
    out = {}
    for p in list(core) + list(plugin):
        if p["key"] in out:
            errors.append(f"{p['source']} 의 {p['key']}: 키가 이미 있다 — 뺐다")
            continue
        out[p["key"]] = dict(p)
    for key, tbl in (site or {}).items():
        if not isinstance(tbl, dict):
            errors.append(f"site [retention.places.{key}] 가 표가 아니다")
            continue
        if key in out:
            p = dict(out[key])
            ignored = []
            try:
                for name, v in tbl.items():
                    if name in OVERRIDABLE:
                        p[name] = _field(name, v)
                    else:
                        ignored.append(name)
            except ValueError as e:
                errors.append(f"site [retention.places.{key}]: {e}")
                continue
            p["site_ignored"] = sorted(ignored)
            out[key] = p
            continue
        try:
            out[key] = make_place(key, dict({"label": key}, **tbl), source="site")
        except ValueError as e:
            errors.append(f"site [retention.places.{key}]: {e}")
    return list(out.values())


def places(errors=None, known=None):
    """대장 전체(핵심 → 플러그인 → 사이트 순). `errors` 목록을 주면 건너뛴 항목의 사유가 쌓인다. `known` 은 `core_places` 의 것이다."""
    errors = [] if errors is None else errors
    site = sitecfg.get("retention.places", {})
    if not isinstance(site, dict):
        errors.append("site [retention.places] 가 표가 아니다")
        site = {}
    return merge_places(core_places(known), plugin_places(errors), site, errors)


def scan_settings():
    """대장 밖 훑기 설정 — 사이트 `[retention]` 의 `scan_roots`·`scan_depth`·`unlisted_min_gb`·`measure_timeout_sec`.
    꼴이 틀린 값은 기본값으로 떨어진다."""
    roots = sitecfg.get("retention.scan_roots", list(DEFAULT_SCAN_ROOTS))
    if not (isinstance(roots, list) and all(isinstance(r, str) and r for r in roots)):
        roots = list(DEFAULT_SCAN_ROOTS)
    depth = sitecfg.get("retention.scan_depth", DEFAULT_SCAN_DEPTH)
    if isinstance(depth, bool) or not isinstance(depth, int) or depth < 0:
        depth = DEFAULT_SCAN_DEPTH
    gb = sitecfg.get("retention.unlisted_min_gb", DEFAULT_UNLISTED_MIN_GB)
    if isinstance(gb, bool) or not isinstance(gb, (int, float)) or gb <= 0:
        gb = DEFAULT_UNLISTED_MIN_GB
    tmo = sitecfg.get("retention.measure_timeout_sec", DEFAULT_TIMEOUT_SEC)
    if isinstance(tmo, bool) or not isinstance(tmo, (int, float)) or tmo <= 0:
        tmo = DEFAULT_TIMEOUT_SEC
    return {"roots": [os.path.expanduser(r) for r in roots], "depth": depth,
            "min_bytes": int(gb * GB), "timeout": tmo}


# ── du 파서·대장 밖 계산(순수) ──────────────────────────────────────────

def parse_du_total(out):
    """`du -sb` 출력의 마지막 줄 첫 칸(바이트) 또는 None."""
    lines = [ln for ln in (out or "").splitlines() if ln.strip()]
    if not lines:
        return None
    head = lines[-1].split("\t", 1)[0].strip()
    return int(head) if head.isdigit() else None


def parse_du_tree(out):
    """`du -b --max-depth` 출력 → {경로: 바이트}. 경로에 공백이 있어도 탭 하나로 가른다."""
    tree = {}
    for ln in (out or "").splitlines():
        size, sep, path = ln.partition("\t")
        if sep and size.strip().isdigit() and path:
            tree[path] = int(size)
    return tree


def _under(path, root):
    root = root.rstrip("/") + "/"
    return path == root.rstrip("/") or path.startswith(root) or root == "/"


def unlisted(tree, ledger, min_bytes):
    """대장 밖 큰 자리 [(경로, 잔여 바이트)] — 큰 순.

    `tree` 는 한 훑기 뿌리의 `du --max-depth` 결과, `ledger` 는 {대장 경로: 그 뿌리 훑기 안에서의 바이트}다. 대장
    경로와 같거나 그 아래인 경로는 후보가 아니다. 깊은 쪽부터 「잔여 = 크기 − 그 아래 대장 자리 − 그 아래 이미
    보고한 경로」를 계산해 문턱 이상만 보고한다 — 같은 바이트가 부모와 자식에서 두 번 보고되지 않는다. 훑기 깊이보다
    깊은 대장 자리는 가장 가까운 훑기 조상에서 뺀다."""
    leds = {os.path.normpath(p): b for p, b in ledger.items()}

    def covered(p):
        return any(_under(p, lp) for lp in leds)

    tset = set(tree)
    children = {}
    for p in tree:
        par = os.path.dirname(p)
        if par != p and par in tset:
            children.setdefault(par, []).append(p)
    extra = {}
    for lp, b in leds.items():
        if lp in tset or any(lp != m and _under(lp, m) for m in leds):
            continue
        a = os.path.dirname(lp)
        while a not in tset and a != os.path.dirname(a):
            a = os.path.dirname(a)
        if a in tset and not covered(a):
            extra[a] = extra.get(a, 0) + int(b or 0)
    acc, out = {}, []
    for p in sorted(tree, key=lambda x: x.rstrip("/").count("/"), reverse=True):
        size = tree[p]
        if covered(p):
            acc[p] = size
            continue
        inner = sum(acc.get(c, 0) for c in children.get(p, ())) + extra.get(p, 0)
        resid = size - inner
        if resid >= min_bytes:
            out.append((p, resid))
            acc[p] = size
        else:
            acc[p] = inner
    out.sort(key=lambda x: (-x[1], x[0]))
    return out


def weekly_growth(rounds, key):
    """그 자리의 주간 증가(바이트) — 최신 회차 − (최신 시각 − 7일 이전의 가장 최근 회차). 없으면 None."""
    good = [r for r in rounds if isinstance(r.get("ts"), (int, float))]
    if not good:
        return None
    last = max(good, key=lambda r: r["ts"])
    cur = ((last.get("places") or {}).get(key) or {}).get("bytes")
    if cur is None:
        return None
    base = [r for r in good if r["ts"] <= last["ts"] - WEEK_SEC
            and ((r.get("places") or {}).get(key) or {}).get("bytes") is not None]
    if not base:
        return None
    return cur - max(base, key=lambda r: r["ts"])["places"][key]["bytes"]


def fmt_bytes(b):
    if b is None:
        return "—"
    neg = b < 0
    b = abs(b)
    for unit, n in (("TB", 10 ** 12), ("GB", GB), ("MB", 10 ** 6), ("KB", 10 ** 3)):
        if b >= n:
            s = f"{b / n:.1f}{unit}"
            break
    else:
        s = f"{b}B"
    return ("−" if neg else "") + s


# ── 정리 잡 상태 ───────────────────────────────────────────────────────

def _local_epoch(text):
    try:
        return time.mktime(_dt.datetime.fromisoformat(str(text)).timetuple())
    except (TypeError, ValueError):
        return None


def brief_job_view(brief):
    """`batch.job_briefs` 한 줄 → 잡 보기(`judge`·화면이 읽는 꼴)."""
    return {"kind": "batch", "name": brief.get("name") or "", "enabled": bool(brief.get("enabled")),
            "last_at": _local_epoch(brief.get("last_at")) if brief.get("last_at") else None,
            "last_ok": brief.get("last_ok"), "detail": brief.get("last_detail") or "", "href": "/batch"}


def _run(argv, timeout):
    """(rc, stdout, stderr). 시간 초과·실행 불가는 rc None 이다."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "", "시간 초과"
    except OSError as e:
        return None, "", f"실행 못 함: {e}"
    return p.returncode, p.stdout or "", p.stderr or ""


def unit_timestamp(unit, prop, run=None):
    """유닛 속성 하나의 시각(epoch) 또는 None(모름). `--timestamp=unix` 로 물어 `@<초>` 꼴만 받는다 — 로케일
    문장(`selfcheck._UNIT_PROPS` 머리말이 피한 함정)은 받지 않는다. 빈 값·rc≠0·시간 초과·그 옵션이 없는 옛
    systemd(248 미만)는 모두 None 이다."""
    run = run or _run
    rc, out, _err = run(["systemctl", "--user", "show", unit, f"--property={prop}", "--timestamp=unix"], 10)
    if rc != 0:
        return None
    m = re.search(rf"^{re.escape(prop)}=@(\d+)\s*$", out or "", re.M)
    return int(m.group(1)) if m else None


def unit_job_view(service, status=None, stamp=None):
    """`unit:<서비스>` 정리 잡 보기 — 서비스를 못 읽으면 None. 켜짐은 짝 타이머(`<이름>.timer`)가 떠 있나로,
    마지막 결과는 서비스의 `Result`·`ActiveState` 로 본다. 타이머가 없는 유닛(상주 서비스 등)은 켜짐으로 본다.

    마지막 실행 시각은 서비스의 `ExecMainExitTimestamp` 와 타이머의 `LastTriggerUSec` 중 늦은 것이다. 재부팅이
    서비스 쪽을 지우지만 Persistent 타이머는 발동 시각을 남긴다 — 서비스 쪽만 보면 재부팅 뒤 멀쩡한 잡이
    「오래 안 돎」이 된다. 둘 다 못 읽으면 `last_unknown` 이다 — 판정은 「오래 안 돎」을 내리지 않는다(`judge`)."""
    status = status or selfcheck.unit_status
    stamp = stamp or (lambda unit, prop: unit_timestamp(unit, prop))
    s = status(service)
    if s is None:
        return None
    timer = service[: -len(".service")] + ".timer"
    t = status(timer)
    ok = s.get("result") == "success" and s.get("active_state") != "failed"
    times = [x for x in (stamp(service, "ExecMainExitTimestamp"), stamp(timer, "LastTriggerUSec")) if x]
    return {"kind": "unit", "name": service, "enabled": True if t is None else t.get("active_state") == "active",
            "last_at": max(times) if times else None, "last_unknown": not times, "last_ok": ok,
            "detail": f"result={s.get('result')} · ActiveState={s.get('active_state')}", "href": "/infra/check"}


def job_views(pl):
    """{자리 키: 잡 보기 또는 None} — 실행기가 있는 자리만. 배치 잡은 `batch.job_briefs` 질의 한 번이고, 유닛은
    `systemctl --user show` 를 유닛마다 한 번 묻는다(같은 유닛은 한 번)."""
    keys = sorted({p["runner"][len("batch:"):] for p in pl if p["runner"].startswith("batch:")})
    briefs = {}
    if keys:
        try:
            import batch
            briefs = batch.job_briefs(keys)
        except Exception as e:  # noqa: BLE001 — 잡 표를 못 읽으면 「못 찾음」으로 서고 화면은 산다
            print(f"[retention] 잡 상태를 못 읽었다: {e}", file=sys.stderr)
    units = {}
    out = {}
    for p in pl:
        r = p["runner"]
        if r.startswith("batch:"):
            b = briefs.get(r[len("batch:"):])
            out[p["key"]] = brief_job_view(b) if b else None
        elif r.startswith("unit:"):
            u = r[len("unit:"):]
            if u not in units:
                units[u] = unit_job_view(u)
            out[p["key"]] = units[u]
    return out


# ── 판정(순수) ─────────────────────────────────────────────────────────

def _days(x):
    return f"{x:.0f}일" if x >= 1 else f"{x * 24:.0f}시간"


def judge(place, m, job, now):
    """자리 하나의 판정 — `{"status", "size_ok", "size_why", "job_ok", "job_state", "job_why"}`.

    `size_ok` 는 None(모름 — 측정이 시간 초과)·True·False, `job_ok` 는 실행기가 없으면 None 이다. `status` 는 상한
    넘음이 잡 상태보다 앞선다. 가장 오래된 것의 나이는 하루를 봐준다(정리 잡이 하루 한 번 돌면 나이가 상한 + 하루
    가까이까지 가는 것이 정상이다)."""
    size_ok, why = True, []
    if not m or (m.get("exists") and m.get("bytes") is None):
        size_ok = None
    elif m.get("exists"):
        mg, ma = place.get("max_gb"), place.get("max_age_days")
        if mg is not None and m["bytes"] > mg * GB:
            why.append(f"크기 {fmt_bytes(m['bytes'])} — 상한 {mg:g}GB")
        od = m.get("oldest_days")
        if ma is not None and od is not None and od > ma + 1:
            why.append(f"가장 오래된 것 {_days(od)} — 상한 {ma:g}일")
        size_ok = not why
    job_ok, job_state, job_why = None, None, ""
    if place.get("runner"):
        stale = place.get("stale_days") or DEFAULT_STALE_DAYS
        if job is None:
            job_state, job_why = "job_off", f"정리 잡을 못 찾았다({place['runner']})"
        elif job.get("enabled") is False:
            job_state, job_why = "job_off", f"정리 잡이 꺼져 있다({job.get('name') or place['runner']})"
        elif job.get("last_ok") is False:
            job_state, job_why = "job_failed", f"정리 잡 마지막 실행이 실패했다 — {job.get('detail') or ''}".rstrip(" —")
        elif job.get("last_unknown"):
            job_state, job_why = "ok", "마지막 실행 모름(유닛 시각을 못 읽었다)"
        elif job.get("last_at") is None:
            job_state, job_why = "job_stale", "정리 잡이 한 번도 안 돌았다"
        elif now - job["last_at"] > stale * DAY:
            job_state = "job_stale"
            job_why = f"정리 잡이 {_days((now - job['last_at']) / DAY)} 동안 안 돌았다(기준 {stale:g}일)"
        else:
            job_state = "ok"
        job_ok = job_state == "ok"
    if size_ok is False:
        status = "over"
    elif job_state and job_state != "ok":
        status = job_state
    else:
        status = "ok"
    return {"status": status, "size_ok": size_ok, "size_why": " · ".join(why),
            "job_ok": job_ok, "job_state": job_state, "job_why": job_why}


# ── 측정 ──────────────────────────────────────────────────────────────

def _err_line(stderr):
    lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    head = lines[0][:200]
    return head if len(lines) == 1 else f"{head} 외 {len(lines) - 1}줄"


def _entries(path, now, age_filter=None):
    """(바로 아래 항목 수, 그중 가장 오래된 mtime 의 나이(일), 나이에서 거른 항목 수, 오류 한 줄). 파일이면
    (None, 그 파일의 나이, 0, ""). `age_filter` 가 있으면 그것이 참인 항목만 나이에 넣고 나머지는 센다."""
    try:
        if not os.path.isdir(path):
            return None, round((now - os.stat(path).st_mtime) / DAY, 2), 0, ""
        n, skipped, oldest = 0, 0, None
        with os.scandir(path) as it:
            for e in it:
                n += 1
                if age_filter is not None and not age_filter(e.path):
                    skipped += 1
                    continue
                try:
                    mt = e.stat(follow_symlinks=False).st_mtime
                except OSError:
                    continue
                oldest = mt if oldest is None else min(oldest, mt)
        return n, (round((now - oldest) / DAY, 2) if oldest is not None else None), skipped, ""
    except OSError as e:
        return None, None, 0, f"목록을 못 읽었다: {e.strerror or e}"


def live_members(p):
    """`members` 칸이 있는 자리의 지금 항목 경로(`~` 를 펴고 끝 빗금을 다듬어 중복을 뺀 순서 그대로) — 없는 것과 링크는 뺀다(링크를
    따라가 남의 자리를 이 자리 크기에 넣지 않는다). 칸이 없으면 None. 함수가 던지거나 목록이 아니면 그 예외가 나간다 —
    부르는 쪽이 그 자리 하나의 오류로 받는다."""
    fn = p.get(_MEMBERS_FIELD)
    if fn is None:
        return None
    got = fn()
    if isinstance(got, (str, bytes)) or not hasattr(got, "__iter__"):
        raise ValueError(f"members 가 경로 목록이 아니다: {got!r}")
    out = []
    for m in got:
        if not (isinstance(m, str) and m.strip()):
            raise ValueError(f"members 항목이 빈 글이 아니어야 한다: {m!r}")
        m = os.path.normpath(os.path.expanduser(m.strip()))      # 끝 빗금이 있으면 링크가 링크로 안 보이고 같은 폴더가 둘로 세어진다
        if m not in out and os.path.lexists(m) and not os.path.islink(m):
            out.append(m)
    return out


def members_where(parent, n=None):
    """항목 자리의 위치 글 「<부모> 안 n개」 — 부모 폴더가 이 자리의 바이트 주인처럼 읽히지 않게 한다. 개수를 모르면 「안」까지."""
    return f"{parent} 안 {n}개" if isinstance(n, int) and not isinstance(n, bool) else f"{parent} 안"


def place_where(place, m=None):
    """알림·화면이 자리 줄에 찍는 위치 글 — 보통 자리는 경로, 항목 자리는 `members_where`(`m` 은 그 자리의 측정 줄)."""
    if place.get(_MEMBERS_FIELD):
        return members_where(place["path"], (m or {}).get("members"))
    return place["path"]


def _members_entries(members, now, age_filter=None):
    """항목 폴더들의 (개수, 가장 오래된 mtime 의 나이(일), 나이에서 거른 수) — `_entries` 가 한 폴더의 바로 아래를 세듯 여기는
    항목 자신을 센다."""
    skipped, oldest = 0, None
    for m in members:
        if age_filter is not None and not age_filter(m):
            skipped += 1
            continue
        try:
            mt = os.lstat(m).st_mtime
        except OSError:
            continue                                        # 재는 사이 사라졌다
        oldest = mt if oldest is None else min(oldest, mt)
    return len(members), (round((now - oldest) / DAY, 2) if oldest is not None else None), skipped


def _mount_of(path):
    p = os.path.realpath(path)
    while not os.path.ismount(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return p


MOUNTS_PATH = "/proc/mounts"
# 디스크 행으로 세우지 않는 마운트 — 부팅 파티션(작고 손댈 일이 없다), snap 이미지(읽기 전용 squashfs 수십 개), WSL2 가
# `/usr/src/linux-headers-…` 에 붙이는 커널 헤더 볼륨(97MB 읽기 전용이라 늘 100% — 빈 관제소가 디스크 빨강으로 섰다, 이슈 #20576).
_SKIP_MOUNT_PREFIX = ("/boot", "/snap", "/usr/src")
_SKIP_FSTYPE = {"squashfs", "vfat", "iso9660"}


def disk_mounts(path=None):
    """이 머신에 붙은 디스크의 마운트 지점 — `/proc/mounts` 에서 `/dev/` 블록 장치(loop 제외)만, 부팅·snap·커널 헤더는 뺀다.

    측정이 걸친 파일 시스템만 그리면 측정 자리가 없는 디스크(타워의 `/mnt/hparchive`)가 빠졌다(이슈 #2350 독립 확인
    1회차). 현황 「디스크」 절과 상태 표시줄 타워 판이 같이 읽는다(이슈 #20163). 못 읽으면 빈 목록이다."""
    try:
        with open(path or MOUNTS_PATH, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return []
    return mounts_in(text)


def mounts_in(text):
    """`/proc/mounts` 글(순수) → 디스크의 마운트 지점 — 다른 PC 가 보낸 글도 같은 규칙으로 고른다(`pcperf`, 이슈 #20559)."""
    out = []
    for ln in text.splitlines():
        parts = ln.split()
        if len(parts) < 3:
            continue
        dev, mnt, fstype = parts[0], parts[1].replace("\\040", " "), parts[2]
        if not dev.startswith("/dev/") or dev.startswith("/dev/loop") or fstype in _SKIP_FSTYPE:
            continue
        if any(mnt == p or mnt.startswith(p + "/") for p in _SKIP_MOUNT_PREFIX):
            continue
        out.append(mnt)
    return out


def df_rows(paths):
    """경로들이 걸친 파일 시스템마다 한 줄 `{"path": 마운트 지점, "pct", "used", "size", "avail"}` — 마운트 지점 순.
    `avail` 은 `df` 의 「Avail」(예약 블록을 뺀, 사람이 쓸 수 있는 남은 자리)이다 — 현황 「디스크」 절이 「남은 GB」로 낸다.
    사용률은 `df` 와 같은 식(used / (used + avail), 올림)이다."""
    return df_table(paths, lambda p: os.stat(p).st_dev, _statvfs)


def _statvfs(path):
    mount = _mount_of(path)
    v = os.statvfs(mount)
    return mount, (v.f_blocks, v.f_frsize, v.f_bfree, v.f_bavail)


def df_table(paths, dev_of, vfs_of):
    """`df_rows` 의 셈(순수) — `dev_of(경로)` 는 장치 번호, `vfs_of(경로)` 는 (마운트 지점, (블록 수, 블록 크기, 빈 블록, 쓸 수 있는 블록)).
    못 읽으면 둘 다 `OSError` 다. 다른 PC 의 값도 이 셈을 거친다(`pcperf.SnapFS`, 이슈 #20559)."""
    seen = {}
    for p in paths:
        try:
            dev = dev_of(p)
            if dev in seen:
                continue
            mount, (blocks, frsize, bfree, bavail) = vfs_of(p)
        except OSError:
            continue
        size = blocks * frsize
        used = size - bfree * frsize
        avail = bavail * frsize
        pct = math.ceil(used * 100 / (used + avail)) if used + avail else 0
        seen[dev] = {"path": mount, "pct": pct, "used": used, "size": size, "avail": avail}
    return sorted(seen.values(), key=lambda r: r["path"])


def df_row(path):
    """`path` 가 걸친 파일 시스템 한 줄(`df_rows` 의 첫 줄) 또는 None(못 읽음)."""
    rows = df_rows([path])
    return rows[0] if rows else None


def disk_after(row, freed):
    """`freed` 바이트를 비운 뒤의 디스크 줄 — `used` 는 0 밑으로 안 가고, `pct` 는 `df_rows` 와 같은 식(올림)이다."""
    used = max(row["used"] - freed, 0)
    avail = row["avail"] + freed
    pct = math.ceil(used * 100 / (used + avail)) if used + avail else 0
    return {**row, "pct": pct, "used": used, "avail": avail}


def disk_text(row):
    """보관 현황 화면·비우기 알림·지시문이 쓰는 디스크 글의 유일한 꼴 「사용 N% · XGB 남음」.

    상태 줄(`statusbar`)의 디스크 칸은 디스크 여러 개를 한 줄에 잇는 다른 꼴이라 이 함수를 쓰지 않는다."""
    if not row:
        return "디스크를 모른다"
    return f"사용 {row['pct']}% · {fmt_bytes(row.get('avail'))} 남음"


def disk_change_text(before, after, *, estimate=False):
    """비우기 전후 글 「…남음에서 …남음으로」 — 예상이면 끝에 「(예상)」."""
    return f"{disk_text(before)}에서 {disk_text(after)}으로" + ("(예상)" if estimate else "")


def when_text(at, now):
    """다음 때 글의 유일한 꼴 「내일 04:10(약 20시간 뒤)」 — `at`·`now` 는 로컬 naive `datetime`. None 이면 빈 글."""
    if at is None:
        return ""
    days = (at.date() - now.date()).days
    day = "오늘" if days == 0 else "내일" if days == 1 else at.strftime("%m-%d")
    sec = (at - now).total_seconds()
    if sec < 60:
        gap = "곧"
    elif sec < 3600:
        gap = f"약 {round(sec / 60)}분 뒤"
    elif sec < 48 * 3600:
        gap = f"약 {round(sec / 3600)}시간 뒤"
    else:
        gap = f"약 {round(sec / 86400)}일 뒤"
    return f"{day} {at.strftime('%H:%M')}({gap})"


def next_at(place, now):
    """자리 실행기의 다음 때(로컬 naive `datetime`) 또는 None — 배치 잡은 켜진 스케줄에서, 유닛은 짝 타이머의
    `NextElapseUSecRealtime` 에서 읽는다. 읽기만 한다."""
    runner = place.get("runner") or ""
    if runner.startswith("batch:"):
        import batch
        import tracker
        conn = tracker.connect()
        try:
            return batch.next_run_at(conn, runner[len("batch:"):], now)
        finally:
            conn.close()
    if runner.startswith("unit:") and runner.endswith(".service"):
        ts = unit_timestamp(runner[len("unit:"):-len(".service")] + ".timer", "NextElapseUSecRealtime")
        return _dt.datetime.fromtimestamp(ts) if ts else None
    return None


def scan_roots(roots):
    """훑기 뿌리 정리 — 정규화하고, 다른 뿌리 안에 든 뿌리는 뺀다(같은 바이트를 두 번 훑지 않게). 순서는 지킨다."""
    norm = []
    for r in roots:
        r = os.path.normpath(os.path.expanduser(r))
        if r not in norm:
            norm.append(r)
    return [r for r in norm if not any(o != r and _under(r, o) for o in norm)]


def _ledger_members(ledger_in, members, total, tree, root, root_dev):
    """`members` 자리의 항목을 대장 밖 계산의 `ledger_in` 에 낱개로 넣는다. 훑기 깊이 안(`tree`)에 든 항목은 그 크기를,
    더 깊은 항목은 자리 합계에서 앞의 것들을 뺀 나머지를 첫 항목에 몰아 준다(항목별 크기는 du 합계 한 줄이라 모른다 —
    같은 부모 아래라 가장 가까운 훑기 조상에서 빠지는 양은 같다)."""
    rest, first_deep = total, None
    for m in members:
        lp = os.path.normpath(m)
        if not (_under(lp, root) or _under(root, lp)):
            continue
        if lp in tree:
            ledger_in[lp] = tree[lp]
            rest -= tree[lp]
            continue
        try:
            same = os.stat(lp).st_dev == root_dev
        except OSError:
            same = False
        ledger_in[lp] = 0
        if same and first_deep is None:
            first_deep = lp
    if first_deep is not None:
        ledger_in[first_deep] = max(rest, 0)


def _iso(now):
    return _dt.datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds")


def _measure_members(p, row, now, run, left):
    """`members` 자리 하나를 `row` 에 잰다 → 잰 항목 경로 목록, 목록을 못 읽었으면 None. 함수가 던지면 그 자리의 `err` 만
    남기고 다른 자리는 그대로 잰다. 항목이 없으면 du 를 부르지 않고 0 이다(인자 없는 du 는 지금 폴더를 잰다).

    `row["path"]` 는 부모 폴더일 뿐 이 자리의 바이트 주인이 아니다 — 읽는 쪽이 부모 전체의 크기로 오해하지 않게 줄이
    「항목 자리」라는 사실(`members`: 항목 수, 못 읽으면 None)과 이름(`label`)을 함께 든다. 옛 줄에는 이 칸들이 없다."""
    row["label"], row["members"] = p["label"], None
    try:
        members = live_members(p)
    except Exception as e:  # noqa: BLE001 — 플러그인 함수가 무엇을 던져도 다른 자리의 측정은 산다
        row["exists"] = os.path.lexists(row["path"])
        row["err"] = f"members 를 못 읽었다: {e}"
        return None
    row["members"] = len(members)
    row["exists"] = bool(members) or os.path.lexists(row["path"])
    if not members:
        row.update(bytes=0, entries=0)
        return []
    if left() <= 0:
        rc, out, err = None, "", "시간 초과(측정 예산 소진)"
    else:
        # 항목이 수백 개여도 인자 길이는 문제없다. `--` 는 `-` 로 시작하는 폴더 이름이 옵션이 되지 않게 한다.
        rc, out, err = run(["du", "-sxc", "--block-size=1", "--", *members], max(left(), 1))
    row["bytes"] = parse_du_total(out)
    row["partial"] = rc != 0
    row["err"] = _err_line(err)
    row["entries"], row["oldest_days"], skipped = _members_entries(members, now, p.get("age_filter"))
    if p.get("age_filter") is not None:
        row["age_skipped"] = skipped
    return members


def measure(pl, scan, now=None, run=None):
    """한 회차 측정 → 기록 한 줄(dict). 쓰지 않는다(`run_measure` 가 쓴다). `run(argv, timeout)` 은 `du` 대역 자리다.

    전체 예산은 `scan["timeout"]` 초다 — 자리마다·뿌리마다 남은 예산을 넘겨 주고, 다 쓰면 남은 것은 「시간 초과」로
    남긴다(측정이 다음 날 회차와 겹치지 않게)."""
    run = run or _run
    now = time.time() if now is None else now
    t0 = time.monotonic()
    deadline = t0 + float(scan.get("timeout") or DEFAULT_TIMEOUT_SEC)

    def left():
        return max(deadline - time.monotonic(), 0)

    rec_places = {}
    member_paths = {}                                       # 키 → 이번 회차에 잰 항목 경로(대장 밖 계산이 낱개로 쓴다)
    unread_parents = []                                     # 항목 목록을 못 읽은 자리의 부모 폴더 — 그 안은 이번 회차 대장 밖 후보에서 뺀다
    for p in pl:
        path = p["path"]
        row = {"path": path, "bytes": None, "entries": None, "oldest_days": None, "exists": False,
               "err": "", "partial": False}
        if p.get(_MEMBERS_FIELD):
            got = _measure_members(p, row, now, run, left)
            if got is None:
                unread_parents.append(os.path.normpath(path))
            member_paths[p["key"]] = got
        elif os.path.lexists(path):
            row["exists"] = True
            if left() <= 0:
                rc, out, err = None, "", "시간 초과(측정 예산 소진)"
            else:
                rc, out, err = run(["du", "-sx", "--block-size=1", path], max(left(), 1))
            row["bytes"] = parse_du_total(out)
            row["partial"] = rc != 0
            row["err"] = _err_line(err)
            row["entries"], row["oldest_days"], skipped, e2 = _entries(path, now, p.get("age_filter"))
            if p.get("age_filter") is not None:
                row["age_skipped"] = skipped
            if e2:
                row["err"] = f"{row['err']} · {e2}" if row["err"] else e2
        rec_places[p["key"]] = row

    found, scans = {}, []
    roots = scan_roots(scan.get("roots") or ())
    for root in roots:
        if not os.path.isdir(root):
            continue
        if left() <= 0:
            rc, out, err = None, "", "시간 초과(측정 예산 소진)"
        else:
            rc, out, err = run(["du", "-x", "--block-size=1",
                                f"--max-depth={int(scan.get('depth', DEFAULT_SCAN_DEPTH))}", root], max(left(), 1))
        entry = {"root": root, "partial": rc != 0, "err": _err_line(err)}
        if rc is None:
            entry["timeout"] = True
            scans.append(entry)
            continue
        scans.append(entry)
        tree = parse_du_tree(out)
        try:
            root_dev = os.stat(root).st_dev
        except OSError:
            root_dev = None
        ledger_in = {}
        for p in pl:
            m = rec_places.get(p["key"]) or {}
            if p.get(_MEMBERS_FIELD):
                # 부모 폴더는 대장 자리가 아니다 — 같은 부모의 다른 큰 폴더가 가려지지 않게 항목만 낱개로 넣는다.
                _ledger_members(ledger_in, member_paths.get(p["key"]) or [], m.get("bytes") or 0, tree, root, root_dev)
                continue
            lp = os.path.normpath(p["path"])
            if lp in tree:
                ledger_in[lp] = tree[lp]
            elif _under(lp, root) or _under(root, lp):
                try:
                    same = os.stat(lp).st_dev == root_dev
                except OSError:
                    same = False
                ledger_in[lp] = (m.get("bytes") or 0) if same else 0
        for path, b in unlisted(tree, ledger_in, int(scan.get("min_bytes") or 0)):
            if path in roots:
                continue                                    # 뿌리 자신은 자리가 아니다 — 흩어진 잔여일 뿐이다
            if path in unread_parents or os.path.dirname(path) in unread_parents:
                # 항목을 못 읽었으니 그 항목 폴더들이 대장 밖으로 쏟아진다(부모의 잔여도 그 바이트를 먹는다). 거짓 알림이라
                # 이번 회차만 뺀다 — 까닭은 그 자리의 `err` 가 이미 말한다.
                continue
            if path not in found:
                found[path] = b
    df_paths = [r["path"] for r in rec_places.values() if r["exists"]] + [s["root"] for s in scans]
    return {"ts": int(now), "at": _iso(now), "took_sec": round(time.monotonic() - t0, 1),
            "places": rec_places,
            "unlisted": [{"path": p, "bytes": b} for p, b in sorted(found.items(), key=lambda x: (-x[1], x[0]))],
            "scan": scans, "roots": roots, "df": df_rows(df_paths)}


# ── 기록 ──────────────────────────────────────────────────────────────

def _append(rec):
    path = config.RETENTION_LOG_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _parse_lines(text):
    out = []
    for ln in text.splitlines():
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if isinstance(r, dict) and isinstance(r.get("ts"), (int, float)) and not isinstance(r.get("ts"), bool):
            out.append(r)
    return out


def read_rounds():
    """기록 전체(오래된 순, 측정 실패 줄 포함) — 못 읽으면 []. 하루 한 줄이라 몇 년치도 수 MB 다."""
    try:
        with open(config.RETENTION_LOG_PATH, encoding="utf-8") as f:
            return _parse_lines(f.read())
    except OSError:
        return []


def last_round(ok_only=True):
    """마지막 회차(기본은 측정이 끝난 회차 — `places` 가 있는 줄) 또는 None. 끝 64KB 만 읽는다(5분 tick 이 부른다).
    끝 조각에 맞는 줄이 없으면 전체를 읽는다."""
    path = config.RETENTION_LOG_PATH
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(size - 65536, 0))
            tail = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    rows = [r for r in _parse_lines(tail) if not ok_only or "places" in r]
    if not rows and size > 65536:
        rows = [r for r in read_rounds() if not ok_only or "places" in r]
    return rows[-1] if rows else None


def recent_rounds(span, chunk=262144):
    """마지막 회차부터 `span` 초 앞까지 덮는 회차들(오래된 순, 측정 실패 줄 포함) — 못 읽으면 [].

    현황 「디스크」 절(이슈 #2350)이 30초마다 부른다. 기록 전체(`read_rounds`)를 매번 읽지 않으려고 끝 조각만 읽고,
    그 조각이 `span` 을 못 덮으면 조각을 네 배로 늘려 다시 읽는다. 잘린 첫 줄은 JSON 이 아니라 `_parse_lines` 가 버린다."""
    path = config.RETENTION_LOG_PATH
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            while True:
                f.seek(max(size - chunk, 0))
                rows = _parse_lines(f.read().decode("utf-8", "replace"))
                if size <= chunk or (rows and min(r["ts"] for r in rows) <= max(r["ts"] for r in rows) - span):
                    return rows
                chunk *= 4
    except OSError:
        return []


def _bytes_in(rnd, item):
    """한 회차에서 그 자리의 바이트 — 대장 자리는 키로, 대장 밖 자리는 경로로 찾는다. 없으면 None."""
    if item["key"] is not None:
        return ((rnd.get("places") or {}).get(item["key"]) or {}).get("bytes")
    for u in rnd.get("unlisted") or ():
        if isinstance(u, dict) and u.get("path") == item["path"]:
            return u.get("bytes")
    return None


def top_places(rounds, n):
    """마지막 측정 회차(`places` 가 있는 줄)와, 그 회차의 대장 자리·대장 밖 큰 자리를 합친 크기순 위 n — 「어디가 찼나」
    (현황 「디스크」 절, 이슈 #2350). 자리마다 `{"path", "bytes", "key"(대장 밖이면 None), "growth"}` 이고 `growth` 는
    `weekly_growth` 와 같은 식(최신 − 7일 이전의 가장 최근 회차, 없으면 None)이다. 측정 회차가 없으면 `(None, [])`.

    항목 자리(`members`)의 줄은 `path` 가 부모 폴더뿐이라 바이트 주인이 아니다 — 그 줄에만 `"members"`(항목 수)와 `"label"` 을
    더한다(옛 줄은 이 칸이 없어 보통 줄로 선다). 읽는 쪽이 `retention.members_where` 로 「<부모> 안 n개」를 쓴다."""
    done = [r for r in rounds if "places" in r]
    if not done:
        return None, []
    last = max(done, key=lambda r: r["ts"])
    items = [{"path": row.get("path") or key, "bytes": row["bytes"], "key": key}
             for key, row in (last.get("places") or {}).items()
             if isinstance(row, dict) and isinstance(row.get("bytes"), int)]
    for it in items:
        row = last["places"][it["key"]]
        cnt = row.get("members")
        if isinstance(cnt, int) and not isinstance(cnt, bool):
            it["members"], it["label"] = cnt, str(row.get("label") or it["key"])
    items += [{"path": u["path"], "bytes": u["bytes"], "key": None}
              for u in last.get("unlisted") or () if isinstance(u, dict) and isinstance(u.get("bytes"), int)
              and isinstance(u.get("path"), str)]
    items.sort(key=lambda it: (-it["bytes"], it["path"]))
    base = [r for r in done if r["ts"] <= last["ts"] - WEEK_SEC]
    for it in items[:n]:
        olds = [r for r in base if _bytes_in(r, it) is not None]
        it["growth"] = it["bytes"] - _bytes_in(max(olds, key=lambda r: r["ts"]), it) if olds else None
    return last, items[:n]


def selfcheck_inputs():
    """자체 점검(`selfcheck.check_retention_measure`)의 입력 `(마지막 성공 회차 시각|None, 측정 잡 켜짐, 잡 마지막
    실행 epoch|None)`. 대장은 측정 기록 자리(`retention-record`)를 늘 가지므로 비는 일이 없어 다시 짓지 않는다(5분
    tick 마다 핵심 자리·등록 저장소를 읽지 않게). 측정 잡 상태는 기록이 없을 때만 묻는다(그때만 판정에 쓴다)."""
    last = last_round()
    if last is not None:
        return last["ts"], None, None
    import batch
    brief = batch.job_briefs([JOB_KEY]).get(JOB_KEY) or {}
    at = _local_epoch(brief["last_at"]) if brief.get("last_at") else None
    return None, bool(brief.get("enabled")), at


# ── 알림 ──────────────────────────────────────────────────────────────

def anchor_for_path(path):
    """대장 밖 자리 줄의 id — 경로를 안전한 글자로 접는다(`u-` 접두, 같은 글자로 접히는 경로를 가르려 짧은 해시)."""
    import hashlib
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", path).strip("-")[:60]
    return f"u-{base}-{hashlib.sha1(path.encode('utf-8')).hexdigest()[:6]}"


def _publish(event, title, body, anchor, pc=""):
    """selfcheck `_publish` 와 같은 꼴 — 단추 없음, 실패는 high(4)·warning. 링크는 그 줄로 바로 간다."""
    if event == "to_ok":
        kind, prio, tags = "watch_ok", 3, ["white_check_mark"]
    else:
        kind, prio, tags = "watch_fail", 4, ["warning"]
    # 꼴 하나 — 제목 「🔴 보관: <자리> <무엇>」에서 앞 표지와 「보관:」을 뺀 말이 요지다(대상은 보관 한 곳이라 about 은 「보관」)
    sent, gate = notify.emit_detail(kind, title, body=body, url=f"{config.OPS_SVC_BASE}/retention{f'?pc={pc}' if pc else ''}#{anchor}",
                                    prio=prio, tags=tags, actions=[],
                                    about="보관", gist=re.sub(r"^\S+\s+보관:\s*", "", title))
    if not sent and not gate:
        print(f"[retention] 알림 발송 실패 — {event} {title}: {body}", file=sys.stderr)
    elif gate:
        print(f"[retention] {event} {title} 게이트({gate})로 미발송", file=sys.stderr)


def _job_alerts(pl, views, measured, jobs, st, now, publish):
    """정리 잡 전이 알림 — 같은 실행기를 쓰는 자리를 한 통으로 묶는다(이슈 #20601). 잡 하나가 실패했을 때 자리 수만큼 울리지 않게.

    한 자리라도 걸리면 그 잡은 실패이고, 모두 정상이어야 복구다(자리마다 `stale_days` 가 달라 걸리는 날이 갈릴 수 있다).
    걸린 자리 키는 상태 칸 `places` 에 걸린 차례로 쌓는다 — 복구 글이 그 이름을 적고, 첫 키가 두 알림의 주소가 된다
    (`retract` 가 같은 주소와 제목 끝말 「 정리 잡 정상」으로 실패와 복구를 짝짓는다).
    자리마다 두던 옛 칸 `retention:<키>:job` 은 처음 볼 때 잡 칸으로 옮기고 지운다 — 이미 알린 실패를 다시 알리지 않는다."""
    groups = {}
    for p in pl:
        if p["runner"]:
            groups.setdefault(p["runner"], []).append(p)
    for runner, ps in groups.items():
        k = f"{JOB_PREFIX}{runner}"
        old = {p["key"]: st.pop(f"retention:{p['key']}:job", None) for p in ps}
        was = [key for key, o in old.items() if o and o.get("status") == "fail"]
        if k not in st and was:
            st[k] = {"status": "fail", "since": min(old[key].get("since", now) for key in was), "places": was}
        bad = [p for p in ps if not views[p["key"]]["job_ok"]]
        hit = list((st.get(k) or {}).get("places") or [])       # 전이가 칸을 새로 쓰므로 먼저 읽는다
        ev = state.transition(st, k, not bad, now)
        if bad:
            hit += [p["key"] for p in bad if p["key"] not in hit]
            st[k]["places"] = hit
        if ev is None:
            continue
        by = {p["key"]: p for p in ps}
        shown = bad if ev == "to_fail" else [by[key] for key in hit if key in by] or ps
        if len(ps) == 1:
            who, where = ps[0]["label"], place_where(ps[0], measured.get(ps[0]["key"]))
        else:
            job = next((j for j in (jobs.get(p["key"]) for p in ps) if j), None) or {}
            who = f"「{job.get('name') or runner.split(':', 1)[1]}」"
            head = "걸린 자리" if ev == "to_fail" else "걸렸던 자리"
            where = f"{head} {len(shown)}곳: " + ", ".join(p["label"] for p in shown)
        anchor = hit[0] if hit else ps[0]["key"]
        if ev == "to_fail":
            v = views[bad[0]["key"]]
            whys = list(dict.fromkeys(views[p["key"]]["job_why"] for p in bad))
            publish(ev, f"🔴 보관: {who} {STATUS[v['job_state']][1]}", "\n".join([*whys, where]), anchor)
        else:
            publish(ev, f"✅ 보관: {who} 정리 잡 정상", where, anchor)


def apply_alerts(rec, pl, jobs, st, now, publish=None):
    """측정 회차 끝의 전이 알림 — `st`(전이 상태 dict)를 제자리에서 고친다.

    키: `retention:<키>:size`(상한), `retention:job:<실행기>`(정리 잡, 잡마다 한 통 — `_job_alerts`),
    `retention:unlisted:<경로>`. 크기를 모르는
    회차(시간 초과)는 크기 키를 건드리지 않는다. 대장 밖 자리는 새로 넘은 것을 알림 하나로, 사라진 것을 복구 알림
    하나로 묶고, 사라진 키는 지운다. 훑기가 시간 초과로 못 본 뿌리 아래의 키는 그대로 둔다(모르는 것은 복구가 아니다)."""
    publish = publish or _publish
    measured = rec.get("places") or {}
    views = {}
    for p in pl:
        key, label = p["key"], p["label"]
        v = views[key] = judge(p, measured.get(key), jobs.get(key), now)
        if v["size_ok"] is not None:
            ev = state.transition(st, f"retention:{key}:size", v["size_ok"], now)
            if ev == "to_fail":
                publish(ev, f"🔴 보관: {label} 상한 넘음", f"{v['size_why']}\n{place_where(p, measured.get(key))}", key)
            elif ev == "to_ok":
                publish(ev, f"✅ 보관: {label} 크기 정상", place_where(p, measured.get(key)), key)
    _job_alerts(pl, views, measured, jobs, st, now, publish)
    cur = {u["path"]: u["bytes"] for u in rec.get("unlisted") or []}
    fresh = []
    for path, b in cur.items():
        if state.transition(st, UNLISTED_PREFIX + path, False, now) == "to_fail":
            fresh.append((path, b))
    seen_roots = [s["root"] for s in rec.get("scan") or [] if not s.get("timeout")]
    roots = rec.get("roots")
    roots = [s["root"] for s in rec.get("scan") or []] if roots is None else roots
    gone = []
    for k in [k for k in list(st) if k.startswith(UNLISTED_PREFIX)]:
        path = k[len(UNLISTED_PREFIX):]
        if path in cur:
            continue
        if not any(_under(path, r) for r in roots):
            st.pop(k, None)                                 # 설정에서 뺀 뿌리 — 복구가 아니라 조용히 잊는다
            continue
        if not any(_under(path, r) for r in seen_roots):
            continue
        if state.transition(st, k, True, now) == "to_ok":
            gone.append(path)
        st.pop(k, None)
    if fresh:
        publish("to_fail", f"🔴 보관: 대장에 없는 큰 자리 {len(fresh)}곳",
                "\n".join(f"{p} {fmt_bytes(b)}" for p, b in fresh), "unlisted")
    if gone:
        publish("to_ok", f"✅ 보관: 대장에 없는 큰 자리 {len(gone)}곳이 문턱 밑으로 내려갔다",
                "\n".join(gone), "unlisted")


def far_alerts(pl, st, now, publish=None):
    """다른 PC 의 마지막 측정을 창구로 읽어 상한과 대장 밖 큰 자리를 판정하고 알린다(이슈 #20676). 상태는 PC 마다 따로 두고, 한 번 본 기록은 다시 안 본다.
    못 읽은 PC 와 묵은 기록은 건너뛴다 — 모르는 것은 정상도 탈도 아니다. 그쪽 측정은 이 회차와 나란히 도니 하루 늦게 알릴 수 있다."""
    import farside
    import mirror
    publish = publish or _publish
    try:
        names = [pc for pc in mirror.pcs() if pc != mirror.LOOP]
    except mirror.Unreadable as e:
        print(f"[retention] 다른 PC 를 못 셌다: {e}", file=sys.stderr)
        return
    for pc in names:
        try:
            rounds = json.loads(farside.ask(pc, "retention", {}, timeout=20)[1])["rounds"]
            rec = next((r for r in reversed(rounds) if "places" in r), None)
            box = st.setdefault(f"retention:pc:{pc}", {})
            if rec is None or now - rec["ts"] > MEASURE_STALE_SEC or box.get("ts") == rec["ts"]:
                continue
            apply_alerts(rec, [{**p, "runner": ""} for p in pl], {}, box, now,
                         publish=lambda ev, title, body, anchor, pc=pc: publish(ev, title.replace("보관: ", f"보관: {pc} 의 ", 1), body, anchor, pc))
            box["ts"] = rec["ts"]
        except Exception as e:  # noqa: BLE001 — 한 PC 의 탈이 이 PC 의 기록과 다른 PC 를 막지 않는다
            print(f"[retention] {pc} 의 보관 기록을 못 봤다: {type(e).__name__}: {e}", file=sys.stderr)


def run_measure(dry_run=False, now=None, run=None):
    """측정 한 회차 — 기록 한 줄을 쓰고 전이 알림을 낸다. `dry_run` 이면 아무것도 안 쓰고 안 알린다.
    측정이 예외로 죽어도 기록에는 `err` 한 줄을 남긴다(그 줄은 화면과 자체 점검이 「측정 실패」로 읽는다)."""
    now = time.time() if now is None else now
    try:
        errors = []
        pl = places(errors)
        rec = measure(pl, scan_settings(), now=now, run=run)
        if errors:
            rec["ledger_errors"] = errors
        jobs = job_views(pl)
    except Exception as e:
        if not dry_run:
            _append({"ts": int(now), "at": _iso(now), "err": f"{type(e).__name__}: {e}"})
        raise
    rec["_jobs"] = jobs
    if dry_run:
        return rec
    out = {k: v for k, v in rec.items() if not k.startswith("_")}
    try:
        _append(out)
    except OSError as e:
        # 기록을 못 쓴 회차(디스크 가득 등)일수록 알림이 필요하다 — 멈추지 않고 알림으로 간다.
        print(f"[retention] 측정 기록을 못 썼다 — {e}", file=sys.stderr)
    st = state.load(config.RETENTION_STATE_PATH)
    apply_alerts(rec, pl, jobs, st, now)
    far_alerts(pl, st, now)
    state.save(config.RETENTION_STATE_PATH, st)
    return rec


# ── 배치 진입점 ─────────────────────────────────────────────────────────

def _log_path():
    return os.path.join(config.RETENTION_DIR, "measure.log")


def _is_active(unit):
    p = subprocess.run(["systemctl", "--user", "is-active", unit], capture_output=True, text=True, timeout=30)
    return (p.stdout or "").strip().splitlines()[-1:] == ["active"]


def run_batch():
    """카탈로그 진입점(`batch.RUNNERS["retention_measure"]`) — 측정 자식 유닛을 띄우고 즉시 돌아온다.

    `issue_triage._spawn` 과 같은 처방이다(그 머리말이 근거): `batch.service` 는 oneshot·`KillMode=control-group`
    이라 스레드도 setsid 자식도 tick 이 끝나면 함께 죽는다 — `systemd-run --user --collect` 로 별개 유닛을 판다.
    `du` 가 디스크를 훑으므로 그 유닛은 `Nice=10`·`IOSchedulingClass=idle` 로 돈다(`batch.service` 와 같은 값).
    이미 도는 중이면 새로 안 띄운다. `(ok, 한 줄)` — ok 는 「띄웠다」이고 측정 결과는 기록과 알림이 말한다."""
    import tracker
    log = _log_path()
    os.makedirs(os.path.dirname(log), exist_ok=True)
    try:
        if os.path.getsize(log) > LOG_MAX_BYTES:
            os.replace(log, log + ".1")                     # 한 벌만 남긴다 — 회차마다 몇 줄이라 몇 년에 한 번이다
    except OSError:
        pass
    subprocess.run(["systemctl", "--user", "reset-failed", UNIT], capture_output=True, timeout=30)
    if _is_active(UNIT):
        return True, f"측정이 이미 도는 중이다 — 유닛 {UNIT}(이번 기동은 건너뛴다)"
    argv = ["systemd-run", "--user", f"--unit={UNIT}", "--collect",
            f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
            "--property=Nice=10", "--property=IOSchedulingClass=idle",
            f"--setenv=WATCHDOG_TRACKER_DB={os.environ.get('WATCHDOG_TRACKER_DB', tracker.DB_PATH)}"]
    for name in ("WATCHDOG_SITE", "WATCHDOG_PLUGIN_PATH", "WATCHDOG_PLUGINS", "WATCHDOG_HOME"):
        if name in os.environ:
            argv.append(f"--setenv={name}={os.environ[name]}")
    argv += [f"--working-directory={os.path.dirname(os.path.abspath(__file__))}", "--",
             sys.executable, os.path.abspath(__file__), "measure"]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except Exception as e:  # noqa: BLE001 — 자원 고갈 등 유닛 기동 실패
        return False, f"측정 유닛을 못 띄웠다: {e}"
    if p.returncode != 0:
        return False, f"측정 유닛 기동 실패(rc={p.returncode}): {(p.stderr or p.stdout or '').strip()[:150]}"
    return True, f"측정 시작 — 유닛 {UNIT}"


# ── 작업자 PC 의 몫(이슈 #20676) ────────────────────────────────────────

def _carry():
    home = os.path.expanduser("~").rstrip("/") + "/"
    return {"tmp_swept": _tmp_swept(),
            "repos": {k: "~/" + p[len(home):] if p.startswith(home) else p for k, p in _repo_paths().items()}}


def _step_aside():
    """이 프로세스와 뒤에 띄울 `du` 를 관제소의 측정 유닛과 같은 값으로 낮춘다."""
    os.nice(10)
    try:
        subprocess.run(["ionice", "-c", "3", "-p", str(os.getpid())], capture_output=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def _far(given):
    """작업자에서 도는 몸통 — 재서 그 PC 의 기록에 한 줄 남긴다. 상한과 잡의 판정, 알림은 관제소의 몫이라 여기서 안 한다."""
    if not (isinstance(given, dict) and isinstance(given.get("repos"), dict) and isinstance(given.get("tmp_swept"), bool)):
        return False, "안 쟀다 — 관제소가 준 저장소 목록이 모자란다"
    _step_aside()
    _load_plugins()
    now, errors = time.time(), []
    try:
        rec = measure(places(errors, given), scan_settings(), now=now)
    except Exception as e:
        _append({"ts": int(now), "at": _iso(now), "err": f"{type(e).__name__}: {e}"})
        raise
    _append({**{k: v for k, v in rec.items() if not k.startswith("_")}, **({"ledger_errors": errors} if errors else {})})
    late = sum(1 for m in rec["places"].values() if m.get("partial"))
    return True, (f"자리 {len(rec['places'])}곳을 쟀다 · 대장 밖 큰 자리 {len(rec['unlisted'])}곳 · {rec['took_sec']}초"
                  + (f" · 다 못 잰 자리 {late}곳" if late else ""))


# ── CLI ───────────────────────────────────────────────────────────────

def _load_plugins():
    try:
        import plugin_registry
        plugin_registry.load_headless(("retention",))
    except Exception as e:  # noqa: BLE001 — 플러그인 자리가 빠져도 핵심 자리는 잰다
        print(f"[retention] 플러그인 자리 적재 실패: {e}", file=sys.stderr)


def summary(rec, pl, jobs, now):
    """사람이 읽는 결과 줄들(CLI 출력)."""
    lines = [f"보관 측정 {rec['at']} — 자리 {len(rec['places'])}곳 · 대장 밖 큰 자리 {len(rec['unlisted'])}곳 · "
             f"{rec['took_sec']}초"]
    for d in rec.get("df") or ():
        lines.append(f"  디스크 {d['path']} {d['pct']}% ({fmt_bytes(d['used'])} / {fmt_bytes(d['size'])})")
    by = {p["key"]: p for p in pl}
    order = sorted(rec["places"].items(), key=lambda kv: -(kv[1].get("bytes") or 0))
    for key, m in order:
        p = by.get(key)
        v = judge(p, m, jobs.get(key), now) if p else {"status": "ok", "size_why": "", "job_why": ""}
        why = " · ".join(x for x in (v["size_why"], v["job_why"]) if x)
        old = (f" 가장 오래된 것 {_days(m['oldest_days'])}"
               if m.get("oldest_days") is not None and "가장 오래된 것" not in why else "")
        part = " [일부만 잼]" if m.get("partial") else ""
        if m.get("age_skipped"):
            part += f" [나이 판정 밖 {m['age_skipped']}개 — {(p or {}).get('age_filter_why') or '거름'}]"
        miss = " [없음]" if not m.get("exists") else ""
        lines.append(f"  {STATUS[v['status']][1]:<10} {key:<28} {fmt_bytes(m.get('bytes')):>9}{old}{part}{miss}"
                     + (f" — {why}" if why else "") + (f" ({m['err']})" if m.get("err") else ""))
    for u in rec.get("unlisted") or ():
        lines.append(f"  대장 밖   {u['path']} {fmt_bytes(u['bytes'])}")
    for s in rec.get("scan") or ():
        if s.get("partial"):
            lines.append(f"  훑기 일부만 읽음 {s['root']} — {s['err']}")
    for e in rec.get("ledger_errors") or ():
        lines.append(f"  대장 항목 건너뜀: {e}")
    return lines


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] != "measure" or any(a not in ("measure", "--dry-run") for a in argv):
        print("쓰는 법: retention.py measure [--dry-run]", file=sys.stderr)
        return 2
    dry = "--dry-run" in argv
    _load_plugins()
    now = time.time()
    rec = run_measure(dry_run=dry, now=now)
    pl = places()
    for ln in summary(rec, pl, rec.get("_jobs") or {}, now):
        print(ln)
    if dry:
        print("(--dry-run — 기록·전이 상태·알림 없음)")
    return 0


farjobs.register(JOB_KEY, carry=_carry, far=_far, wall=2700)

if __name__ == "__main__":
    sys.exit(main())
