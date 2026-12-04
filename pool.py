"""무인 계정 풀의 계정 디렉터리(이슈 #1163) — 공용 실행기가 세션을 띄울 때 쓰는 Claude 계정마다 한 디렉터리.

    <ROOT>/<이름>/            0700
        config/               0700 — 세션의 `CLAUDE_CONFIG_DIR`. 기준(`~/.claude`)의 설정·플러그인·기록을
                              심링크(`LINKS`)로 공유하고, `.credentials.json`(실행용 사슬)·`.claude.json`·
                              `sessions`·`jobs`·데몬 상태는 계정마다 따로다.
        read/                 0700 — 읽기용 사슬(`.credentials.json`). 실행기만 갱신해 사용량을 읽는다.
        off                   있으면 풀에서 뺀 계정(`is_off`)
        usage.json            0600 — 읽기용 사슬로 마지막에 읽은 사용량(`refresh`). 맥박 `accounts` 칸의 출처(`rows`)
        last_pick             0600 — 발사 직전 고르기(`pick`)가 이 계정을 마지막으로 고른 시각(`mark_pick`)

같은 계정으로 두 번 로그인하는 까닭: refresh 가 refresh token 을 회전시키므로 한 사슬을 둘이 갱신하면 늦은 쪽이
죽는다. 세션이 쓰는 실행용 사슬은 Claude Code 가 갱신하고(실행기는 안 건드린다, 이슈 #814), 사용량을 읽는 사슬은
실행기가 갱신한다(`oauthusage`).

`.claude.json` 은 기준 것을 통째로 옮기지 않는다 — 폴더 신뢰(`projects.<경로>.hasTrustDialogAccepted`)만
사본이다(`oauthAccount` 등 신원은 그 계정이 로그인하며 쓴다). 기준은 실행기 머신의 `~/.claude.json` 이고 여기서
쓰지 않는다.

이 모듈은 ssh/`eval` 경계를 넘는 경로를 만든다 — `config_dir` 는 `claudedirs.SAFE_DIR_RE` 를 지키는 값만 돌려준다."""
import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from http.client import HTTPException

import claudedirs
import oauthusage

ROOT = os.environ.get("WATCHDOG_POOL_ROOT") or os.path.expanduser("~/.watchdog/executor/accounts")

# 기준 디렉터리(`~/.claude`)에서 계정 config 로 심링크하는 것. `projects`(세션 기록·자동 메모리)는 공유다 —
# 결정 D2(계정이 바뀐 resume 에도 기록이 갈라지지 않게). `sessions`·`jobs`·`.credentials.json`·`.claude.json`·
# `daemon*`·`history.jsonl` 은 계정마다 따로다(데몬과 등록부가 디렉터리마다 갈린다).
LINKS = ("settings.json", "plugins", "agents", "skills", "hooks", "CLAUDE.md",
         "commands", "scripts", "keybindings.json", "projects")

# 개인 `claude_usage.NAME_RE` 와 같은 글자. `$` 는 끝 줄바꿈을 받아 주므로 `\Z` 를 쓴다.
# `claudedirs.SAFE_DIR_RE` 는 `..` 을 받으니 이름 검사로 쓰지 않는다.
NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")

CREDS = ".credentials.json"
STATE = ".claude.json"
USAGE = "usage.json"
LAST_PICK = "last_pick"

# 사용량 읽기 — 데몬 고리가 `READ_EVERY_SEC` 마다, 발사 직전 값이 `FRESH_SEC` 보다 오래됐으면 다시(Task 5).
# 마지막 성공 읽기가 `STALE_SEC` 를 넘으면 그 값을 믿지 않는다(`stale` — 후보에서 빠진다).
READ_EVERY_SEC = 300
FRESH_SEC = 180
STALE_SEC = 1800


class PoolError(Exception):
    """계정 디렉터리 일을 못 했다 — 메시지가 그대로 사람에게 나간다."""


def root():
    """계정 디렉터리들의 부모. env `WATCHDOG_POOL_ROOT` 가 먼저, 아니면 `ROOT`."""
    return os.path.abspath(os.environ.get("WATCHDOG_POOL_ROOT") or ROOT)


def check_name(name):
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise ValueError(f"계정 이름은 영숫자로 시작해 영숫자·_·- 만, 64자까지다: {name!r}")
    return name


def _dir(name):
    return os.path.join(root(), check_name(name))


def names(root_dir=None):
    """풀에 있는 계정 이름(정렬). 이름 꼴이 아니거나 디렉터리가 아닌 것은 건너뛴다."""
    d = root_dir or root()
    try:
        entries = os.listdir(d)
    except OSError:
        return []
    return sorted(n for n in entries
                  if NAME_RE.match(n) and os.path.isdir(os.path.join(d, n)) and not os.path.islink(os.path.join(d, n)))


def _safe(path):
    if not claudedirs.SAFE_DIR_RE.match(path):
        raise ValueError(f"계정 디렉터리가 안전한 절대경로 꼴이 아니다: {path!r} — WATCHDOG_POOL_ROOT 를 고쳐라")
    return path


def config_dir(name):
    """세션의 `CLAUDE_CONFIG_DIR`. 안전한 절대경로 꼴(`claudedirs.SAFE_DIR_RE`)이 아니면 ValueError."""
    return _safe(os.path.join(_dir(name), "config"))


def read_dir(name):
    return _safe(os.path.join(_dir(name), "read"))


def exec_creds(name):
    return os.path.join(config_dir(name), CREDS)


def read_creds(name):
    """읽기용 사슬 자격증명 파일 경로."""
    return os.path.join(read_dir(name), CREDS)


def is_off(name):
    return os.path.exists(os.path.join(_dir(name), "off"))


def set_off(name, off):
    p = os.path.join(_dir(name), "off")
    if off:
        if not os.path.isdir(os.path.dirname(p)):
            raise PoolError(f"그런 계정이 없다: {name}")
        with open(p, "a"):
            pass
    else:
        try:
            os.remove(p)
        except FileNotFoundError:
            pass


# ── 준비 ──────────────────────────────────────────────────────────────────

def _mkdir700(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)


def _base(base):
    return os.path.expanduser(base or "~/.claude")


def _base_state(base_state):
    return os.path.expanduser(base_state or "~/.claude.json")


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _trusted_paths(state):
    projects = state.get("projects")
    if not isinstance(projects, dict):
        return []
    return [p for p, v in projects.items() if isinstance(v, dict) and v.get("hasTrustDialogAccepted") is True]


def _write_json(path, data, prefix=".claude."):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=prefix, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass
        raise


def prepare(name, *, base=None, base_state=None):
    """계정 디렉터리·심링크·`.claude.json`(폴더 신뢰만) 를 만들고 config 경로를 돌려준다.

    이미 있으면 빠진 것만 채운다 — 있던 심링크·자격증명·`.claude.json` 의 다른 필드는 건드리지 않는다.
    기준에 없는 항목은 심링크를 만들지 않는다(없는 곳을 가리키는 `projects` 는 Claude Code 가 디렉터리를
    못 만든다). 신뢰는 기준 `.claude.json` 에서 `hasTrustDialogAccepted` 가 True 인 경로를 더한다(없앨 때는
    손대지 않는다 — 계정 쪽에서 신뢰를 받은 경로를 지우지 않으려고)."""
    cfg = config_dir(name)
    read_dir(name)
    for d in (root(), _dir(name), cfg, os.path.join(_dir(name), "read")):
        _mkdir700(d)
    b = _base(base)
    for item in LINKS:
        target, link = os.path.join(b, item), os.path.join(cfg, item)
        if os.path.lexists(link) or not os.path.lexists(target):
            continue
        os.symlink(target, link)
    sp = os.path.join(cfg, STATE)
    state = _load_json(sp)
    want = _trusted_paths(_load_json(_base_state(base_state)))
    projects = state.get("projects") if isinstance(state.get("projects"), dict) else {}
    changed = not os.path.exists(sp)
    for p in want:
        entry = projects.get(p) if isinstance(projects.get(p), dict) else {}
        if entry.get("hasTrustDialogAccepted") is not True:
            projects[p] = {**entry, "hasTrustDialogAccepted": True}
            changed = True
    if changed:
        state["projects"] = projects
        _write_json(sp, state)
    return cfg


def sync(name, *, base=None, base_state=None):
    """이미 등록된 계정의 심링크·폴더 신뢰를 기준에서 다시 채운다 — 로그인 없이(`executor account sync`). 등록 뒤
    `executor repo` 로 늘린 저장소를 사람이 기준(`~/.claude.json`)에서 신뢰하면 계정 사본에는 없어서, 그 저장소의
    발사가 모든 계정에서 「Workspace not trusted」로 실패한다 — 그 틈을 메운다.

    `prepare` 그대로다: 빠진 것만 채우고, 신원·자격증명은 옮기지 않고, 실행용 사슬(`config/.credentials.json`)은
    읽지도 쓰지도 않는다(#814). 없는 계정은 만들지 않고 PoolError. 계정 `.claude.json` 이 있는데 읽히지 않으면(쓰는
    중이거나 깨짐) 덮어써서 계정이 로그인하며 쓴 신원을 지우지 않게 PoolError. → `{"links": [채운 이름], "trust":
    [더한 경로]}`."""
    d = _dir(name)
    if os.path.islink(d) or not os.path.isdir(config_dir(name)):
        raise PoolError(f"그런 계정이 없다: {name} — executor account add {name}")
    cfg = config_dir(name)
    sp = os.path.join(cfg, STATE)
    if os.path.exists(sp):
        try:
            with open(sp, encoding="utf-8") as f:
                ok = isinstance(json.load(f), dict)
        except (OSError, ValueError):
            ok = False
        if not ok:
            raise PoolError(f"{name} 의 .claude.json 을 못 읽어 건드리지 않는다 — 잠시 뒤 다시 하라")
    missing = [i for i in LINKS if not os.path.lexists(os.path.join(cfg, i))]
    before = set(_trusted_paths(_load_json(sp)))
    prepare(name, base=base, base_state=base_state)
    return {"links": [i for i in missing if os.path.lexists(os.path.join(cfg, i))],
            "trust": sorted(set(_trusted_paths(_load_json(sp))) - before)}


# ── 점검 ──────────────────────────────────────────────────────────────────

def _exec_uuid(creds_path, http):
    """실행용 사슬의 계정 uuid — 이 사슬은 실행기가 갱신하지 않는다(#814). `profile_uuid` 는 만료나 401 이면
    갱신(파일 쓰기)을 시도하고, 읽기 전용 확인 뒤에 다시 부르면 그 사이 만료 경계에서도 갱신할 수 있다 — 그래서 읽기
    전용으로 얻은 토큰으로 프로필을 직접 GET 하고, 401 은 갱신 없이 그대로 실패로 낸다."""
    token, reason = oauthusage.ensure_token(creds_path, read_only=True, http=http)
    if token is None:
        raise oauthusage.UsageError(reason)
    status, prof = http("GET", oauthusage.PROFILE_URL, oauthusage.auth_headers(token))
    return oauthusage.profile_uuid_of(status, prof)


def untrusted(name, repo_paths):
    """`repo_paths`(실행기 설정 `[repos]` — 키 → 체크아웃 경로) 가운데 이 계정이 신뢰하지 않는 `(키, 경로)` 목록(키 순).
    판정은 `executor repo` 와 같은 `repos.trusted`(git 루트까지 조상을 오른다)에 계정의 `.claude.json` 을 준다."""
    import repos   # DB 를 열지 않는 `trusted` 만 쓴다
    sp = os.path.join(config_dir(name), STATE)
    return [(k, p) for k, p in sorted((repo_paths or {}).items())
            if isinstance(p, str) and p and not repos.trusted(p, sp)]


def check(name, *, base=None, http=oauthusage.http, repo_paths=None):
    """어긋난 것의 목록(없으면 `[]`): 심링크가 기준을 안 가리킴 · 자격증명 없음 · 두 사슬 uuid 다름 ·
    폴더 신뢰 없음. `base` 는 prepare 와 같은 기본값(`~/.claude`)이다. `repo_paths`(실행기 설정 `[repos]`)를 주면
    폴더 신뢰를 저장소마다 대조해 빠진 것을 한 줄씩 낸다(`untrusted`). 없으면 신뢰가 한 건도 없을 때만 낸다."""
    cfg = config_dir(name)
    if not os.path.isdir(cfg):
        return ["계정 디렉터리가 없다 — executor account add 로 만들어라"]
    out = []
    b = _base(base)
    for item in LINKS:
        target, link = os.path.join(b, item), os.path.join(cfg, item)
        if not os.path.lexists(target):
            continue
        if not os.path.islink(link) or os.path.realpath(link) != os.path.realpath(target):
            out.append(f"{item}: 기준을 가리키는 심링크가 아니다")
    have_exec, have_read = os.path.isfile(exec_creds(name)), os.path.isfile(read_creds(name))
    if not have_exec:
        out.append("실행용 자격증명 없음")
    if not have_read:
        out.append("읽기용 자격증명 없음")
    if have_exec and have_read:
        try:
            a, r = _exec_uuid(exec_creds(name), http), oauthusage.profile_uuid(read_creds(name), http=http)
            if a != r:
                out.append(f"두 사슬의 계정이 다르다(실행 {a[:8]} · 읽기 {r[:8]})")
        except oauthusage.UsageError as e:
            out.append(f"두 사슬의 계정을 대조하지 못했다: {e.reason}")
        except (OSError, HTTPException) as e:      # 프로필 끝점에 못 닿음 — 목록 한 줄로 내고 나머지 점검은 잇는다
            out.append(f"두 사슬의 계정을 대조하지 못했다: {type(e).__name__}: {e}")
    if repo_paths:
        out += [f"폴더 신뢰 없음: {k} ({p}) — executor account sync {name}" for k, p in untrusted(name, repo_paths)]
    elif not _trusted_paths(_load_json(os.path.join(cfg, STATE))):
        out.append("폴더 신뢰 없음")
    return out


# ── 사용량과 맥박 줄 ─────────────────────────────────────────────────────

def enabled(conf):
    """이 실행기가 계정 풀을 쓰나 — 콘솔이 hello 답으로 준 `unattended`(공용 실행기)이고 계정이 하나라도 있을 때.
    팀원 실행기와 개인 모드는 늘 거짓이다(맥박 `accounts` 는 빈 목록)."""
    return bool(conf.get("unattended")) and bool(names())


def _usage_path(name):
    return os.path.join(_dir(name), USAGE)


def _iso(ts):
    return datetime.datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def _ts(iso):
    try:
        return datetime.datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return None


def _pct(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _resets(v):
    v = v if isinstance(v, dict) else {}
    return {k: v[k] for k in ("five_hour", "seven_day") if isinstance(v.get(k), str) and v[k]}


def refresh(name, *, now=None, http=None):
    """읽기용 사슬로 사용량을 읽어 `<이름>/usage.json` 에 쓰고 그 내용을 돌려준다.

    `{"five_hour", "seven_day", "resets", "read_at", "tried_at", "error"}` — 못 읽으면 앞 값과 `read_at`(마지막 성공)을
    그대로 두고 `error` 에 까닭을 적는다. `error == "relogin"` 은 읽기용 사슬이 죽었다는 뜻이고(`login`), 그 밖은
    일시 장애로 보아 `read_at` 이 `STALE_SEC` 를 넘을 때까지 앞 값을 믿는다. 실행용 사슬은 여기서 읽지도 쓰지도 않는다."""
    check_name(name)
    now = time.time() if now is None else now
    prev = _load_json(_usage_path(name))
    rec = {"five_hour": _pct(prev.get("five_hour")), "seven_day": _pct(prev.get("seven_day")),
           "resets": _resets(prev.get("resets")), "read_at": prev.get("read_at") or None,
           "tried_at": _iso(now), "error": ""}
    try:
        got = oauthusage.read_usage(read_creds(name), now=now, http=http or oauthusage.http)
    except oauthusage.UsageError as e:
        rec["error"] = e.reason
    except (OSError, HTTPException) as e:      # 끝점에 못 닿음(연결·시간 초과) — 일시 장애
        rec["error"] = f"{type(e).__name__}: {e}"
    else:
        rec.update(five_hour=got["five_hour"], seven_day=got["seven_day"], resets=_resets(got["resets"]),
                   read_at=_iso(now))
    _write_json(_usage_path(name), rec, prefix=".usage.")
    return rec


def _exec_emptied(name):
    """실행용 사슬(`config/.credentials.json`)이 없거나 accessToken 이 빈 글 — 그 계정 세션이 `invalid_grant` 를
    받아 Claude Code 가 비운 꼴이다. 파일을 읽기만 한다(이 사슬은 실행기가 갱신하지 않는다, #814). 깨진 JSON 은
    쓰는 도중일 수 있어 비운 것으로 보지 않는다."""
    try:
        data = oauthusage.load_creds(exec_creds(name))
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    o = data.get("claudeAiOauth") if isinstance(data, dict) else None
    return not (isinstance(o, dict) and o.get("accessToken"))


def _state(name, u, now, near, off):
    if is_off(name) or name in off:
        return "off"
    if u.get("error") == "relogin" or _exec_emptied(name):
        return "login"
    five, seven, read = _pct(u.get("five_hour")), _pct(u.get("seven_day")), _ts(u.get("read_at"))
    if read is None or five is None or seven is None or now - read > STALE_SEC:
        return "stale"
    if five >= near[0] or seven >= near[1]:
        return "near"
    return "ok"


def rows(*, now=None, running=None, picks=None, near=(80, 90), off=()):
    """맥박 `accounts` 칸 — 계정마다 한 줄, 칸은 `name`·`five_hour`·`seven_day`·`resets`·`read_at`·`running`·
    `last_pick_at`·`state` 여덟뿐이다(자격증명·이메일·토큰·읽기 오류 글은 싣지 않는다).

    `running` 은 이름 → 그 계정으로 도는 세션 수, `picks` 는 이름 → 마지막으로 고른 시각(없으면 계정마다
    `last_pick` 파일, `mark_pick`), `near` 는 (`five_hour` 문턱, `seven_day` 문턱), `off` 는 콘솔이 끈 이름들(맥박·hello
    답의 `pool.off`). 상태는 위에서 먼저 맞는 것: `off`(`is_off` 이거나 `off` 에 있음) → `login`(읽기용 사슬 갱신 거절이나
    실행용 사슬 비워짐) → `stale`(마지막 성공 읽기가 `STALE_SEC` 를 넘음·읽은 적 없음) → `near`(문턱 이상) → `ok`."""
    now = time.time() if now is None else now
    running, off = running or {}, frozenset(off or ())
    out = []
    for name in names():
        u = _load_json(_usage_path(name))
        last = picks.get(name) if picks is not None else _last_pick(name)
        out.append({"name": name, "five_hour": _pct(u.get("five_hour")), "seven_day": _pct(u.get("seven_day")),
                    "resets": _resets(u.get("resets")), "read_at": u.get("read_at") or None,
                    "running": int(running.get(name) or 0), "last_pick_at": last or None,
                    "state": _state(name, u, now, near, off)})
    return out


# ── 고르기 ───────────────────────────────────────────────────────────────

def due(rows, *, now, within=FRESH_SEC):
    """발사 직전 다시 읽을 계정 — 마지막 성공 읽기가 `within` 보다 오래됐거나 없는 줄. `off`·`login` 은 뺀다(다시
    읽어도 후보가 되지 않는다 — 사용량 고리가 `READ_EVERY_SEC` 마다 그대로 읽는다)."""
    out = []
    for r in rows:
        if r.get("state") in ("off", "login"):
            continue
        read = _ts(r.get("read_at"))
        if read is None or now - read > within:
            out.append(r["name"])
    return out


def pick(rows, *, five_max, seven_max, now):
    """발사 직전 고를 계정 이름 또는 None(하위 설계 2 의 11.3). 후보는 `state == "ok"` 이고 `five_hour < five_max`,
    `seven_day < seven_max` 인 줄 — 그 가운데 `(five_hour, seven_day, last_pick_at or "")` 가 가장 낮은 것. 값이 빈
    줄은 후보가 아니다. `now` 는 `earliest_reset` 과 같은 자리 맞춤이다(줄의 상태가 이미 시각을 반영한다)."""
    cands = [r for r in rows
             if r.get("state") == "ok" and _pct(r.get("five_hour")) is not None and _pct(r.get("seven_day")) is not None
             and r["five_hour"] < five_max and r["seven_day"] < seven_max]
    if not cands:
        return None
    return min(cands, key=lambda r: (r["five_hour"], r["seven_day"], r.get("last_pick_at") or ""))["name"]


def _reset_ts(iso):
    """재설정 시각 글의 epoch — 시간대가 없으면 이 머신의 지역 시각으로 본다. 꼴이 아니면 None."""
    try:
        return datetime.datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return None


def earliest_reset(rows, *, now, five_max, seven_max):
    """후보가 없을 때 「언제 다시 될까」 — 계정마다 문턱(`five_max`·`seven_max`, `pick` 과 같은 값)을 넘은 창들의
    재설정 가운데 **늦은 것**(그 계정은 그때야 풀린다), 계정끼리는 그 가운데 `now` 뒤로 **이른 것**의 원래 글.
    `off`·`login`·`stale` 은 재설정돼도 후보가 되지 않아 뺀다. 넘은 창의 재설정을 모르는 계정은 약속하지 않고 뺀다.
    문턱 아래 창의 재설정은 그 계정을 풀지 않으니 보지 않는다. 없으면 None."""
    best = None
    for r in rows:
        if r.get("state") in ("off", "login", "stale"):
            continue
        resets = r.get("resets") or {}
        over = [k for k, cap in (("five_hour", five_max), ("seven_day", seven_max))
                if _pct(r.get(k)) is not None and r[k] >= cap]
        stamps = [(_reset_ts(resets.get(k)), resets.get(k)) for k in over]
        if not stamps or any(ts is None for ts, _iso in stamps):
            continue
        latest = max(stamps)
        if latest[0] > now and (best is None or latest[0] < best[0]):
            best = latest
    return best[1] if best else None


def _last_pick_path(name):
    return os.path.join(_dir(name), LAST_PICK)


def _last_pick(name):
    try:
        with open(_last_pick_path(name), encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def mark_pick(name, *, now=None):
    """`last_pick` 에 고른 시각(지역 ISO 초)을 적는다 — 데몬 재기동 뒤에도 동점 가르기가 이어진다."""
    p = _last_pick_path(name)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), prefix=".pick.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(_iso(time.time() if now is None else now) + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass
        raise


# ── 등록·제거 ────────────────────────────────────────────────────────────

def _login(config_dir_path):
    """대화형 로그인 — 터미널을 그대로 넘긴다(브라우저 코드를 사람이 붙여 넣는다)."""
    if not shutil.which("claude"):
        raise PoolError("claude CLI 가 PATH 에 없다")
    subprocess.run(["claude", "auth", "login", "--claudeai"],
                   env={**os.environ, "CLAUDE_CONFIG_DIR": config_dir_path})


def _secure(path):
    if os.path.isfile(path):
        os.chmod(path, 0o600)
        return True
    return False


def add(name, *, base=None, base_state=None, login=None, http=oauthusage.http, say=print):
    """계정을 풀에 넣는다 — prepare → 실행용 로그인 → 읽기용 로그인 → 두 사슬 uuid 대조. 종료 코드를 돌려준다.

    이미 한 사슬이 있으면 그 단계는 건너뛴다(대조 어긋남으로 읽기용을 지운 뒤 다시 부르면 읽기용만 다시 한다).
    둘 다 있으면 거절 — 다시 로그인하려면 remove 뒤 add. 다르면 읽기용 사슬을 지우고 1."""
    login = login or _login
    check_name(name)
    if os.path.isfile(exec_creds(name)) and os.path.isfile(read_creds(name)):
        say(f"이미 등록돼 있다: {_dir(name)} — 다시 로그인하려면 remove 뒤 add, "
            f"폴더 신뢰·심링크만 다시 맞추려면 executor account sync {name}")
        return 1
    cfg = prepare(name, base=base, base_state=base_state)
    rd = read_dir(name)
    try:
        if not os.path.isfile(exec_creds(name)):
            say(f"▶ {name} 실행용: 브라우저에서 이 계정으로 로그인하고 코드를 붙여 넣어라")
            login(cfg)
            if not _secure(exec_creds(name)):
                say("로그인이 끝나지 않았다(실행용 자격증명 파일 없음)")
                return 1
        say(f"▶ {name} 읽기용: 같은 계정으로 한 번 더 로그인하고 코드를 붙여 넣어라")
        login(rd)
        if not _secure(read_creds(name)):
            say("로그인이 끝나지 않았다(읽기용 자격증명 파일 없음)")
            return 1
    except PoolError as e:
        say(str(e))
        return 1
    try:
        a, r = _exec_uuid(exec_creds(name), http), oauthusage.profile_uuid(read_creds(name), http=http)
    except (oauthusage.UsageError, OSError, HTTPException) as e:
        # 끝점에 못 닿은 것도 대조 못 함이다 — 대조 안 된 두 사슬을 풀에 남기지 않는다(읽기용만 다시 하면 된다)
        why = e.reason if isinstance(e, oauthusage.UsageError) else f"{type(e).__name__}: {e}"
        _drop_read(name)
        say(f"두 사슬의 계정을 대조하지 못해 읽기용 사슬을 지웠다({why}) — 다시 add 하면 읽기용만 다시 로그인한다")
        return 1
    if a != r:
        _drop_read(name)
        say(f"읽기용 로그인의 계정({r[:8]})이 실행용({a[:8]})과 다르다 — 브라우저에서 다른 계정으로 로그인했다. "
            "읽기용 사슬을 지웠다 — 다시 add 하면 읽기용만 다시 로그인한다")
        return 1
    say(f"✓ 등록됨: {name} ({cfg})")
    return 0


def _drop_read(name):
    for f in (CREDS, STATE):
        try:
            os.remove(os.path.join(read_dir(name), f))
        except FileNotFoundError:
            pass


def running(name, registry=None):
    """그 계정 디렉터리로 도는 세션의 등록부 행. `registry` 는 계정 문맥 안에서 부르는 행 목록 함수(시험용),
    없으면 `sessguard.registry_rows`. 등록부를 못 읽으면 `sessguard.RegistryError` 가 그대로 난다."""
    cfg = config_dir(name)
    if registry is None:
        if not os.path.isdir(os.path.join(cfg, "sessions")):
            return []
        import sessguard
        registry = sessguard.registry_rows
    with claudedirs.account(cfg):
        return registry()


def remove(name, *, registry=None):
    """계정 디렉터리를 지운다. 그 계정으로 도는 세션이 있으면 거절(PoolError). 심링크는 따라가지 않는다 —
    기준(`~/.claude`)은 그대로다."""
    d = _dir(name)
    if not os.path.isdir(d) or os.path.islink(d):
        raise PoolError(f"그런 계정이 없다: {name}")
    try:
        live = running(name, registry)
    except Exception as e:   # RegistryError — 「없다」가 아니라 「못 읽었다」면 지우지 않는다
        raise PoolError(f"{name} 의 세션 등록부를 못 읽어 지우지 않는다: {e}") from e
    if live:
        raise PoolError(f"{name} 으로 도는 세션이 {len(live)}개 있다 — 끝난 뒤에 지워라")
    shutil.rmtree(d)
