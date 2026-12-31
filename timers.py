"""이 기계의 systemd 타이머 — 허용 목록·상태 판정·캐시·끈 기록(이슈 #20223 판 2).

`/batch` 가 이 기계의 타이머를 한글 이름으로 보이고(켜고 끄기·지금 돌리기·지난 결과), 실패를 건강 줄에 올린다.
이 모듈은 화면 밖 몸통이다 — 무엇을 보일지(허용 목록), 상태를 어떻게 읽고 판정하는지, 읽은 것을 어디에 두는지.

- **허용 목록**: 핵심 여섯(`CORE_TIMERS`)은 여기 상수고, 플러그인 타이머는 그 플러그인이 `reg.timer` 로 코드에 등록한다
  (`plugin_registry.TIMERS`). 핵심은 공개 발행 트리라 개인·프로젝트 유닛 이름을 둘 수 없고, 꺼진 플러그인의 타이머가
  화면에 남으면 안 된다. 화면 글이 명령이 되지 않는 원칙은 그대로다 — 등록은 코드에서만 생긴다.
- **상태 읽기**: `systemctl show` 를 유닛마다 부르지 않고 한 번에 여러 유닛을 묻는다(블록은 빈 줄로 갈린다). 다음·지난
  시각은 `list-timers --all --output=json` 한 번(실시간 µs — 단조 timer 의 다음 시각은 실시간으로 못 바꾼다).
  판정 기준은 `selfcheck.unit_status` 를 따른다 — `LoadState=not-found` 는 없음, 반쪽 값은 못 읽음(가짜 초록 금지).
- **끈 기록**(`~/.watchdog/timers-off.json`): 화면 끄기가 쓰고 켜기가 지운다. 배포 도구(`units.check`·`units.install`)가
  그 이름을 건너뛴다. 엔진은 기록에 있어도 무시한다 — 엔진은 화면에서 못 끄므로 옛 기록이 배포를 막지 않게.
- 경로 기본값은 **부를 때** 정한다(모듈 머리에서 정하면 시험 격리가 못 바꾼다).
"""
import json
import os
import re
import subprocess
import tempfile
import time

import config
import plugin_registry
import wdhome

CORE_TIMERS = (   # (유닛, 화면 이름, 갈래) — 설계서 2.3.1 표
    ("watchdog", "관제소 점검", "engine"),
    ("merge-worker", "머지 워커 안전망", "engine"),
    ("batch", "배치 확인", "engine"),
    ("talk-index", "대화 색인", "engine"),
    ("issue-remind", "이슈 알림", "user"),
    ("backup-state", "관제소 상태 백업", "user"),
)
KINDS = ("engine", "user", "system")
ENGINE = frozenset(u for u, _n, k in CORE_TIMERS if k == "engine")   # 화면에서 못 끈다(보기만)
# 끄기 확인 글에 더하는 한 줄(화면 결정서 T14) — 그 타이머를 끄면 무엇이 멈추나. 플러그인 타이머는 `reg.timer(note=…)` 가 든다.
CORE_NOTES = {
    "issue-remind": "이슈 알림의 「다시 챙길 날」이 이 타이머에 기댄다 — 끈 동안 아침 알림이 오지 않는다.",
    "backup-state": "관제소 점검의 백업 점검과 보관 정리가 이 유닛에 기댄다 — 끄면 하루 뒤 백업 점검이 빨강이 된다.",
}
UNIT_RE = re.compile(r"[a-z][a-z0-9-]*")
_OWNER_RE = re.compile(r"[a-z0-9-]+")

# `systemctl show` 에 묻는 속성 — Id 로 블록을 가른다.
_PROPS = ("Id", "LoadState", "Description", "ActiveState", "UnitFileState", "Result", "ExecMainStatus",
          "ExecMainStartTimestamp", "ExecMainExitTimestamp", "TimersCalendar", "TimersMonotonic", "Persistent")
_SHOW_TIMEOUT = 15
_ACT_TIMEOUT = 30


# 시험 격리 자리 — 루트 conftest 가 시험마다 tmp 경로로 덮는다(이슈 #20426). 비면 부를 때 wdhome 뿌리에서 정한다.
CACHE_PATH = ""
OFF_PATH = ""


def _cache_path(path=None):
    p = path or CACHE_PATH or wdhome.path("timers-cache.json")
    wdhome.refuse_live_in_test(p, "타이머 캐시")   # 시험이 이 기계의 실제 타이머 상태로 화면을 그리지 않게(이슈 #20426)
    return p


def _off_path(path=None):
    p = path or OFF_PATH or wdhome.path("timers-off.json")
    wdhome.refuse_live_in_test(p, "타이머 끈 기록")
    return p


# ── 허용 목록 ────────────────────────────────────────────────────────────

def check_entry(unit, name, kind, owner):
    """플러그인이 등록하려는 한 줄의 꼴을 잰다(`ValueError`). 엔진은 핵심만 쥔다 — 플러그인은 user·system 뿐이다."""
    if not (isinstance(unit, str) and UNIT_RE.fullmatch(unit)):
        raise ValueError(f"타이머 유닛은 [a-z][a-z0-9-]* 꼴이다(.timer 를 붙이지 않는다): {unit!r}")
    if not (isinstance(name, str) and name.strip()):
        raise ValueError(f"타이머 화면 이름이 비었다: {unit}")
    if kind not in KINDS:
        raise ValueError(f"타이머 갈래는 {KINDS} 중 하나다: {kind!r}")
    if kind == "engine":
        raise ValueError(f"engine 갈래는 핵심 타이머만 쓴다: {unit}")
    if owner is not None and not (isinstance(owner, str) and _OWNER_RE.fullmatch(owner)):
        raise ValueError(f"타이머 owner 는 None 이나 [a-z0-9-]+ 다: {owner!r}")


def allowlist():
    """유닛 → {"unit","name","kind","owner","plugin","note"}. 핵심 owner·plugin 은 None(관제소 자리). `note` 는 끄기 확인 글에
    더하는 한 줄(핵심 `CORE_NOTES`, 플러그인 `plugin_registry.TIMER_NOTES`)이고 없으면 빈 글이다. 겹침은 `ValueError`
    (정상 경로에선 싣는 쪽 `_timers_check` 가 먼저 걸러 여기까지 안 온다)."""
    out = {}
    for unit, name, kind in CORE_TIMERS:
        out[unit] = {"unit": unit, "name": name, "kind": kind, "owner": None, "plugin": None,
                     "note": CORE_NOTES.get(unit, "")}
    notes = getattr(plugin_registry, "TIMER_NOTES", {})
    for plugin, unit, name, kind, owner in list(plugin_registry.TIMERS):
        if unit in out:
            raise ValueError(f"타이머 유닛이 겹친다: {unit} ({plugin})")
        out[unit] = {"unit": unit, "name": name, "kind": kind, "owner": owner, "plugin": plugin,
                     "note": notes.get(unit, "")}
    return out


def toggleable(unit):
    """화면에서 켜고 끌 수 있나 — 허용 목록에 있고 갈래가 user 인 것만."""
    ent = allowlist().get(unit)
    return bool(ent) and ent["kind"] == "user"


# ── 읽기: systemctl 출력 파서 ─────────────────────────────────────────────

def parse_show(text):
    """`systemctl show a b …` 출력 → {Id: {키: [값…]}}. 블록은 빈 줄로 갈리고, 같은 키가 여러 줄이면 목록이다
    (`TimersMonotonic` 이 두 줄로 나온다 — 12-14 실측). Id 없는 블록은 버린다."""
    out = {}
    for block in re.split(r"\n\s*\n", text or ""):
        props = {}
        for line in block.splitlines():
            k, sep, v = line.partition("=")
            if sep and k.strip():
                props.setdefault(k.strip(), []).append(v.strip())
        ident = (props.get("Id") or [""])[0]
        if ident:
            out[ident] = props
    return out


_TS_RE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")


def ts_to_s(v):
    """`systemctl show` 의 시각 글(`Mon 2026-12-14 21:08:18 KST`, 또는 `--timestamp=unix` 의 `@1765…`) → epoch 초. 빈 값·
    못 읽는 글은 None. 시간대 글자는 이 기계 지역 시각이라 보고 버린다(systemctl 이 이 기계 시간대로 찍는다)."""
    v = (v or "").strip()
    if v.startswith("@") and v[1:].isdecimal():
        return int(v[1:]) or None
    m = _TS_RE.search(v)
    if not m:
        return None
    try:
        return int(time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")))
    except (ValueError, OverflowError):
        return None


def _usec_to_s(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        return None
    return int(v) // 1_000_000


def parse_list_timers(text):
    """`list-timers --all --output=json` → {유닛(.timer 뗌): {"next": epoch|None, "last": epoch|None}}. 실시간 µs 를 초로
    바꾸고 0·누락은 None 이다(한 번도 안 돈 타이머는 last 가 0 으로 온다). 못 읽는 글은 빈 사전."""
    try:
        rows = json.loads(text or "")
    except (ValueError, TypeError):
        return {}
    out = {}
    if not isinstance(rows, list):
        return out
    for row in rows:
        unit = row.get("unit") if isinstance(row, dict) else None
        if isinstance(unit, str) and unit.endswith(".timer"):
            out[unit[:-len(".timer")]] = {"next": _usec_to_s(row.get("next")), "last": _usec_to_s(row.get("last"))}
    return out


_DOW = {"Mon": "월", "Tue": "화", "Wed": "수", "Thu": "목", "Fri": "금", "Sat": "토", "Sun": "일"}
_SPAN_UNITS = {"s": "초", "sec": "초", "min": "분", "h": "시간", "hr": "시간", "d": "일", "day": "일"}
_PROP_RE = re.compile(r"\b(OnCalendar|OnUnitActiveUSec|OnUnitInactiveUSec|OnBootUSec|OnStartupUSec|OnActiveUSec)=([^;}]*)")
_CAL_DAILY_RE = re.compile(r"\*-\*-\* (\d\d:\d\d):(\d\d)")
_CAL_DOW_RE = re.compile(r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \*-\*-\* (\d\d:\d\d):(\d\d)")
_CAL_EVERY_RE = re.compile(r"\*-\*-\* \*:(?:0|00)/(\d+)(?::00)?")


def _clock(hm, sec):
    return hm if sec == "00" else f"{hm}:{sec}"


def _calendar_text(v):
    m = _CAL_EVERY_RE.fullmatch(v)
    if m:
        return f"{int(m.group(1))}분마다"
    m = _CAL_DAILY_RE.fullmatch(v)
    if m:
        return f"매일 {_clock(m.group(1), m.group(2))}"
    m = _CAL_DOW_RE.fullmatch(v)
    if m:
        return f"{_DOW[m.group(1)]} {_clock(m.group(2), m.group(3))}"
    return v


def _span_text(v):
    """`5min`·`1h`·`1h 30min` → `5분마다`·`1시간마다`·`1시간 30분마다`. 모르는 꼴은 원문."""
    parts = v.split()
    out = []
    for p in parts:
        m = re.fullmatch(r"(\d+)([a-z]+)", p)
        if not m or m.group(2) not in _SPAN_UNITS:
            return v
        out.append(f"{m.group(1)}{_SPAN_UNITS[m.group(2)]}")
    return (" ".join(out) + "마다") if out else v


def schedule_text(lines):
    """`TimersCalendar`·`TimersMonotonic` 줄(`{ OnCalendar=… ; next_elapse=… }` 꼴, 겉틀 없어도 된다) → 사람 글.
    `OnBootUSec` 은 부팅 직후 한 번이라 일정이 아니므로 뺀다. 못 읽는 OnCalendar 는 값 원문을 그대로 낸다."""
    out = []
    for line in lines or ():
        for m in _PROP_RE.finditer(line):
            key, val = m.group(1), m.group(2).strip()
            if key in ("OnBootUSec", "OnStartupUSec", "OnActiveUSec") or not val:
                continue
            out.append(_calendar_text(val) if key == "OnCalendar" else _span_text(val))
    return ", ".join(out)


# ── 판정 ─────────────────────────────────────────────────────────────────

def _first(block, key):
    vals = (block or {}).get(key) or []
    return vals[0] if vals else None


def judge(snap):
    """snap = {"timer": 타이머 블록, "service": 서비스 블록}(`parse_show` 의 한 블록씩, 못 읽으면 빈 사전) →
    {"kind","last","why"}.

    kind: missing(이 기계에 없음) · unknown(값이 반쪽 — 못 읽음) · off(타이머가 멈춰 있다 — 꺼짐) · running(서비스가 도는 중) · fail(마지막이 실패) ·
    on(타이머가 돈다 — 부팅 뒤 켜지지 않는 채 돌면 `why` 가 말하고 타일의 부팅 칸이 보인다). last 는 따로 ok·fail·none(한 번도 안 돎) — 꺼진 타이머의 마지막 실패도 보이게 한다.
    타이머 유닛이 없으면(`LoadState=not-found`) 서비스만 있어도 missing 이다 — 화면이 켜고 끌 대상이 없다."""
    t, s = snap.get("timer") or {}, snap.get("service") or {}
    if _first(t, "LoadState") == "not-found":
        return {"kind": "missing", "last": "none", "why": "이 기계에 없다"}
    if _first(t, "ActiveState") is None or not _first(t, "UnitFileState") or _first(s, "ActiveState") is None:
        return {"kind": "unknown", "last": "none", "why": "상태를 못 읽었다"}

    active = _first(s, "ActiveState")
    enabled = _first(t, "UnitFileState") == "enabled"
    result, status = _first(s, "Result"), _first(s, "ExecMainStatus")
    failed = (active == "failed" or (result not in (None, "", "success")) or (status not in (None, "", "0")))
    if failed:
        last, bad = "fail", f"마지막 실행 실패({result or active}, 종료 {status if status is not None else '?'})"
    elif _first(s, "ExecMainExitTimestamp"):
        last, bad = "ok", ""
    else:
        last, bad = "none", ""

    if _first(t, "ActiveState") != "active":
        # 멈춘 타이머 — 부팅 뒤 켜지는지(enabled)와 상관없이 지금 돌지 않으니 꺼짐이다
        return {"kind": "off", "last": last, "why": "꺼져 있다" + (f" — {bad}" if bad else "")}
    if active in ("active", "activating", "deactivating", "reloading"):
        return {"kind": "running", "last": last, "why": "지금 도는 중"}
    if failed:
        return {"kind": "fail", "last": "fail", "why": bad}
    return {"kind": "on", "last": last, "why": "" if enabled else "지금은 돌지만 부팅 뒤엔 꺼진 채다"}


# ── 묻기 ─────────────────────────────────────────────────────────────────

def _run(argv, timeout):
    """(rc, stdout, stderr). 시간 초과·실행 불가는 rc None. 셸을 거치지 않는다."""
    try:
        p = subprocess.run(argv, shell=False, capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "", "시간 초과"
    except OSError as e:
        return None, "", f"실행 못 함: {e}"
    return p.returncode, p.stdout or "", p.stderr or ""


def _un(unit, ext):
    """허용 목록 맨 이름 → 이 벌의 유닛 이름(`issue-remind` → `issue-remind-pub.timer`). 기본 벌은 `<유닛>.<ext>` 그대로다.
    허용 목록·캐시·끈 기록의 키는 맨 이름이고, systemctl 에 건네는 글자와 그 출력의 Id·키 찾기만 이 이름을 쓴다(이슈 #20204)."""
    return config.unit_name(f"{unit}.{ext}")


def _sctl(system):
    return ["systemctl"] if system else ["systemctl", "--user"]


def snapshot_all(units, *, system=False, run=None):
    """유닛들의 타이머·서비스 블록을 한 번에 묻는다 → {유닛: {"timer": 블록, "service": 블록}}. 못 읽은 블록은 빈
    사전이라 `judge` 가 unknown 으로 낸다(가짜 초록 금지). `run(argv, timeout) -> (rc, out, err)` 는 부르는 쪽이 바꿔 끼운다."""
    return _snapshot(units, system, run or _run)[0]


def _snapshot(units, system, run):
    """`snapshot_all` 의 몸통 — (블록들, 읽기 실패 한 줄). systemctl 이 rc 0 이 아니면 그 stderr 첫 줄(없으면 rc)을 낸다."""
    units = list(units)
    if not units:
        return {}, ""
    argv = _sctl(system) + ["show", f"--property={','.join(_PROPS)}"]
    for u in units:
        argv += [_un(u, "timer"), _un(u, "service")]
    rc, out, err = run(argv, _SHOW_TIMEOUT)
    blocks = parse_show(out) if rc == 0 else {}
    fail = "" if rc == 0 else ((err or "").strip().splitlines() or [f"rc={rc}"])[0][:200]
    return ({u: {"timer": blocks.get(_un(u, "timer"), {}), "service": blocks.get(_un(u, "service"), {})} for u in units}, fail)


def _list_times(system, run):
    rc, out, _err = run(_sctl(system) + ["list-timers", "--all", "--output=json"], _SHOW_TIMEOUT)
    return parse_list_timers(out) if rc == 0 else {}


def _collect(ents, run):
    """허용 목록 줄들(`allowlist` 값)을 물어 ({유닛: 캐시 칸}, 읽기 실패 한 줄)을 짓는다 — user·system 범위를 따로 묻는다.

    칸의 화면 몫(화면 결정서 T10·T11): `result`·`status`·`svc`(서비스 ActiveState)는 실패 꼬리와 펼친 칸의 raw 세 값,
    `exit_at`·`start_at` 은 서비스가 마지막으로 끝난·시작한 때(epoch), `persistent` 는 꺼진 동안 놓친 몫을 켜자마자 도나,
    `boot` 는 UnitFileState(부팅 뒤 켜지나), `mono` 는 달력 일정 없이 「n분마다」로만 도는 단조 타이머다(다음 시각 대신 주기를 쓴다). `says` 는 실패에 덧붙일 한 마디다(`_says`,
    없으면 칸도 없다)."""
    cells, fails = {}, []
    for system in (False, True):
        part = [e["unit"] for e in ents if (e["kind"] == "system") == system]
        if not part:
            continue
        snap, fail = _snapshot(part, system, run)
        times = _list_times(system, run)
        if fail:
            fails.append(fail)
        for u in part:
            ent = next(e for e in ents if e["unit"] == u)
            t, s = snap[u]["timer"], snap[u]["service"]
            j = judge(snap[u])
            lt = times.get(_un(u, "timer")[:-len(".timer")]) or {}
            cal, mono = t.get("TimersCalendar") or [], t.get("TimersMonotonic") or []
            cells[u] = {"name": ent["name"], "kind": ent["kind"], "owner": ent["owner"], "plugin": ent["plugin"],
                        "state": j["kind"], "last": j["last"], "why": j["why"], "schedule": schedule_text(cal + mono),
                        "desc": _first(t, "Description") or "",
                        "next": lt.get("next"), "last_at": lt.get("last"),
                        "result": _first(s, "Result") or "", "status": _first(s, "ExecMainStatus") or "",
                        "svc": _first(s, "ActiveState") or "",
                        "exit_at": ts_to_s(_first(s, "ExecMainExitTimestamp")),
                        "start_at": ts_to_s(_first(s, "ExecMainStartTimestamp")),
                        "persistent": _first(t, "Persistent") == "yes", "boot": _first(t, "UnitFileState") or "",
                        "mono": bool(mono) and not cal}
            says = _says(u, cells[u])
            if says:
                cells[u]["says"] = says
    return cells, " · ".join(dict.fromkeys(fails))


def start_at(unit, run=None):
    """허용 목록의 맨 이름 → 그 서비스가 마지막으로 시작한 때(epoch). 못 읽으면 None."""
    return ts_to_s(_first(snapshot_all([unit], run=run)[unit]["service"], "ExecMainStartTimestamp"))


def _says(unit, cell):
    """실패한 타이머에 덧붙일 한 마디 — 지금은 백업 하나다(이슈 #20872). 실패는 다 같은 빨강이라, 스냅샷을 못 뜬 밤과 떠 놓고
    진 밤이 안 갈렸다. 화면은 이 값을 캐시에서 읽을 뿐 백업 디스크를 안 만진다."""
    if unit != "backup-state" or cell["state"] != "fail":
        return ""
    import state_backup  # 함수 안에서 싣는다 — 실패한 때만 쓴다
    return state_backup.run_word(cell["start_at"])


# ── 파일 ─────────────────────────────────────────────────────────────────

def _write_json(path, obj):
    """같은 디렉터리에 임시 파일을 쓰고 바꿔치기한다 — 읽는 쪽이 반쪽 파일을 못 본다."""
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".timers.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_cache(path=None):
    """{"at": epoch|None, "units": {유닛: 칸}} — 마지막 읽기가 실패했으면 `fail`(한 줄)·`fail_at` 이 더 실린다. `at` 은
    값을 마지막으로 읽어 낸 때다(읽기가 실패하면 앞 값과 그 때를 그대로 둔다 — 화면 결정서 T17). 없거나 깨지면 빈 꼴."""
    try:
        with open(_cache_path(path), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {"at": None, "units": {}}
    if not isinstance(d, dict) or not isinstance(d.get("units"), dict):
        return {"at": None, "units": {}}
    out = {"at": d.get("at"), "units": d["units"]}
    if isinstance(d.get("fail"), str) and d["fail"]:
        out.update(fail=d["fail"], fail_at=d.get("fail_at"))
    return out


def read_off(path=None):
    """화면에서 끈 유닛 집합. 엔진은 뺀다(기록에 있어도 무시). 없거나 깨지면 빈 집합."""
    try:
        with open(_off_path(path), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return set()
    items = d.get("off") if isinstance(d, dict) else None
    if not isinstance(items, list):
        return set()
    return {u for u in items if isinstance(u, str) and UNIT_RE.fullmatch(u)} - ENGINE


def _write_off(units, path=None):
    _write_json(_off_path(path), {"off": sorted(units)})


def refresh(*, path=None, off_path=None, run=None, now=None):
    """허용 목록 전부를 물어 캐시에 쓴다(원자적) → 캐시 사전. 끈 기록(`off_path`)은 읽지도 고치지도 않는다 — tick 이 기록을
    정리하면 화면 끄기(`act`)가 기록을 먼저 쓰고 끄는 사이에 끼어 기록을 지울 수 있고, 그러면 다음 배포가 끈 타이머를 되살린다.
    사람이 손으로 다시 켠 타이머가 기록에 남아도 해는 작다 — 배포 점검이 그 타이머의 켜짐을 묻지 않고 설치가 켜지 않을 뿐이고,
    이미 켜져 있다. 화면에서 다시 켜면 기록이 빠진다. `off_path` 는 옛 호출 꼴을 받으려 남긴다."""
    run = run or _run
    now = time.time() if now is None else now
    old = read_cache(path)
    cells, fail = _collect(list(allowlist().values()), run)
    for u, c in cells.items():
        prev = old["units"].get(u) or {}
        if fail and c["state"] == "unknown" and prev.get("state") not in (None, "unknown"):
            # 읽기가 실패했다 — 마지막으로 읽은 값을 그대로 둔다(화면 결정서 T17). 묶음 머리가 경고 한 줄로 말한다
            cells[u] = prev
        elif c["state"] == "running":
            # 도는 중이면 앞 실패를 꼬리에 남긴다(T7) — 서비스가 새로 돌면 systemd 는 앞 결과를 지운다
            was = prev.get("exit_at") if prev.get("state") == "fail" else prev.get("prev_fail_at")
            if was:
                c["prev_fail_at"] = was
    cache = {"at": old["at"] if (fail and old["at"] is not None) else now, "units": cells}
    if fail:
        cache.update(fail=fail, fail_at=now)
    _write_json(_cache_path(path), cache)
    return cache


def newly_failed(prev, new):
    """앞 캐시와 새 캐시를 견줘 이번에 실패로 바뀐 타이머 칸들(유닛 차례) — 배치 tick 의 실패 알림(화면 결정서 구현자 몫 6)이
    한 번씩 보낸다. 사용자·시스템 타이머가 켜짐에서, 또는 앞 실패 기록(`prev_fail_at`) 없이 도는 중이던 데서 실패로 바뀐 것만이다 —
    실패에 머무는 동안은 되풀이하지 않고(실패하던 것을 tick 이 도는 중으로 잡았다 다시 실패해도 `prev_fail_at` 이 든 칸이라 같은 실패다),
    「지금 실행」(`act` 가 쓴 칸엔 `prev_fail_at` 이 없다)한 뒤의 실패는 새 실패라 알리고, 엔진(관제소 점검이 따로 본다)·앞 칸이 없는 것(처음 읽음)·꺼짐에서 바로 실패(옛 실패를 켠 것)는 알리지 않는다.
    → [(유닛, 새 칸)]."""
    before = (prev or {}).get("units") or {}
    out = []
    for u, c in sorted(((new or {}).get("units") or {}).items()):
        p = before.get(u) or {}
        if c.get("kind") in ("user", "system") and c.get("state") == "fail" and (
                p.get("state") == "on" or (p.get("state") == "running" and not p.get("prev_fail_at"))):
            out.append((u, c))
    return out


def act(unit, verb, *, run=None, path=None, off_path=None):
    """화면 동작 하나. verb: on(켜고 지금 시작) · off(끄고 멈춤) · run(서비스를 지금 한 번 돌림). 허용 목록의 user 갈래만
    (`ValueError`). → (성공, 사람 글, rc). 끝에 그 유닛 하나를 다시 물어 캐시의 그 칸만 갈아 쓴다.

    off 는 끈 기록을 **먼저** 쓰고 끈다 — 끄는 도중 배포가 되살리는 틈을 없앤다. 끄기가 실패하면 기록을 되돌린다.
    run 은 `--no-block` 이라 오래 도는 서비스에서도 POST 가 묶이지 않는다."""
    if verb not in ("on", "off", "run"):
        raise ValueError(f"모르는 동작: {verb!r}")
    if not toggleable(unit):
        raise ValueError(f"화면에서 다룰 수 없는 타이머: {unit!r}")
    run = run or _run
    if verb == "on":
        argv = _sctl(False) + ["enable", "--now", _un(unit, "timer")]
    elif verb == "off":
        argv = _sctl(False) + ["disable", "--now", _un(unit, "timer")]
    else:
        argv = _sctl(False) + ["start", "--no-block", _un(unit, "service")]

    before = read_off(off_path)
    if verb == "off":
        _write_off(before | {unit}, off_path)
    rc, _out, err = run(argv, _ACT_TIMEOUT)
    ok = rc == 0
    if ok and verb == "on":
        _write_off(read_off(off_path) - {unit}, off_path)
    elif not ok and verb == "off":
        _write_off(read_off(off_path) - ({unit} - before), off_path)

    ent = allowlist()[unit]
    cells, fail = _collect([ent], run)
    cache = read_cache(path)
    prev = cache["units"].get(unit) or {}
    if not (fail and cells[unit]["state"] == "unknown" and prev.get("state") not in (None, "unknown")):
        # 다시 읽기가 실패하면 마지막으로 읽은 값을 지킨다(`refresh` 와 같은 규칙, 화면 결정서 T17)
        cache["units"][unit] = cells[unit]
    cache["at"] = cache["at"] if cache["at"] is not None else time.time()
    _write_json(_cache_path(path), cache)

    done = {"on": "켰다", "off": "껐다", "run": "지금 돌리기를 시작했다"}[verb]
    if ok:
        return True, done, 0
    why = (err or "").strip().splitlines()
    return False, f"실패: {why[0] if why else '이유를 못 읽었다'}", -1 if rc is None else rc
