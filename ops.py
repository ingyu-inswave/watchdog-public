"""동작 목록(⑧, 판 C) — 이름 → (티어·실행). 임의 명령 실행 불가 — 여기 든 것만 돈다.

핵심 동작은 relay 셋(세션 쪽이라 핵심에 남는다: `/infra` relay 요약·`POST /pending`)과 `update-now`(hard — 「지금 업데이트」,
이슈 #20311, `updaterun`)다.
플러그인은 `reg.op(name, spec)` 으로 동작을 더한다 — 콘솔은 `load_all`, 별도 프로세스는
`plugin_registry.load_headless(("ops",))` 로 `CATALOG` 를 채울 수 있다. `dispatch.resolve` 가 `get` 으로 읽는다.

argv 는 subprocess.run(shell=False)로 실행한다. 파라미터는 정수 등으로 엄격 검증.

ssh 경계 주의(C1, 2026-08-05 whole-branch review): ssh는 호스트 뒤 나머지 인자를
**공백으로 이어붙여 원격 로그인 셸**에 통째로 넘긴다 — 로컬은 shell=False라도 원격은
사실상 셸 실행이다. 그 경계를 건너는 값(트랙명·답 텍스트)은 반드시 shlex.quote로
감싼다. 리다이렉션 절(_redirect_to_log)의 `>>`·`2>&1`·`<`는 반대로 **원격 셸이 연산자로
해석해야 하므로 quote하지 않는다** — quote하면 리다이렉션이 아니라 파일명 글자 그대로가
인자로 들어간다."""
import functools
import os
import re
import shlex

# relay 가 도는 머신 — 슬롯 복구(SLOT_SSH)와는 별개 타깃. 기본값은 비어 있다(이슈 #20089): relay 는 소유자 머신의
# 도구라, 손 박은 호스트를 기본으로 두면 relay 없는 자리의 `/infra` 가 남의 호스트로 ssh 하고 빨간 경고를 띄웠다.
# 쓰는 자리는 유닛이 `WATCHDOG_RELAY_SSH`(예: localhost)를 준다 — 비면 `/infra` 가 relay 를 묻지 않는다.
RELAY_SSH_HOST = os.environ.get("WATCHDOG_RELAY_SSH", "")
RELAY_SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", RELAY_SSH_HOST]
RELAY_PY = "~/.claude/tools/relay/relay.py"
RELAY_LOG_DIR = "~/.claude/tools/relay/logs"
TRACK_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]*\Z")

# 로그 회전(등록 잔여 ② — logs/<트랙>.log 무제한 증가). 초과 시 <log>.1 로 밀어
# 세대 1개만 보존한다(트랙당 최대 ~2×임계).
RELAY_LOG_MAX_BYTES = 10 * 1024 * 1024


def _redirect_to_log(track):
    """detached 원격 프로세스의 표준출력을 트랙별 로그로 돌리고 표준입력을 끊는다(C4).

    `setsid -f`는 세션은 떼지만 표준출력은 부모(ssh가 capture_output으로 쥔 파이프)에
    그대로 물려 있다 — 그래서 캡처하는 쪽이 EOF를 못 받고 timeout까지 블로킹한다.
    track은 이미 TRACK_RE로 검증된 뒤 여기 들어오므로 셸 리다이렉션 절에 그대로
    넣어도 안전하다(공백·메타문자가 없다)."""
    log_path = f"{RELAY_LOG_DIR}/{track}.log"
    return [">>", log_path, "2>&1", "<", "/dev/null"]


def _ensure_log_dir_prefix():
    """detached 명령 앞에 붙일 `mkdir -p`(R4, 재리뷰 2026-08-05).

    `logs/.gitkeep`로 clean checkout엔 디렉토리가 있지만, `rm -rf logs`나 "거의 빈
    디렉토리는 옮기지 않는" 동기화가 지우면 그 뒤 리다이렉션(`>>`)이 `setsid`조차
    뜨기 전에 실패해 시작·답 둘 다 조용히 죽는다. `RELAY_LOG_DIR`는 사용자 입력이
    안 섞이는 고정 경로라 quote 없이 셸 연산자(`&&`)와 함께 그대로 넣어도 안전하다."""
    return ["mkdir", "-p", RELAY_LOG_DIR, "&&"]


def _rotate_log_prefix(track):
    """회전은 launcher 에서만 유효하다 — fd 는 뒤의 `_redirect_to_log`(`>>`)가 여니,
    relay.py 내부 rename 은 열린 fd 가 옛 inode(=옮겨진 .1)에 계속 쓰게 만든다.
    항상 참(`|| true`) 서브셸이라 회전 불발이 mkdir&&setsid 체인을 끊지 않는다.
    track 은 TRACK_RE 검증 뒤 들어온다(_redirect_to_log 와 같은 전제)."""
    log = f"{RELAY_LOG_DIR}/{track}.log"
    return ["(", "[", "-f", log, "]", "&&",
            "[", f"$(wc -c < {log})", "-gt", str(RELAY_LOG_MAX_BYTES), "]", "&&",
            "mv", "-f", log, f"{log}.1", "||", "true", ")", "&&"]


def _relay_start_argv(track):
    # 판 루프는 길다 — 원격에서 detached 로 띄우고 즉시 반환한다
    return (RELAY_SSH + _ensure_log_dir_prefix() + _rotate_log_prefix(track)
            + ["setsid", "-f", "python3", RELAY_PY, "start", shlex.quote(track)]
            + _redirect_to_log(track))


def _relay_stop_argv(track):
    return RELAY_SSH + ["python3", RELAY_PY, "stop", shlex.quote(track)]


def _relay_answer_argv(track, answer):
    # C1: answer는 사람이 <textarea>에 자유롭게 쓴 텍스트라 공백·괄호·따옴표·개행이
    # 근사 기본값이다. shlex.quote 없이 넘기면 ssh가 이어붙인 문자열을 원격 셸이
    # 다시 토큰화하면서 답이 깨지거나(구두점 오류) 답의 일부가 별도 명령으로 실행된다.
    return (RELAY_SSH + _ensure_log_dir_prefix() + _rotate_log_prefix(track)
            + ["setsid", "-f", "python3", RELAY_PY, "answer",
               shlex.quote(track), shlex.quote(answer)]
            + _redirect_to_log(track))


NAME_RE = re.compile(r"[a-z][a-z0-9-]*")
PARAM_TYPES = ("int", "pid", "track", "text")   # 그 밖은 검증 함수 fn(raw) -> 값(틀리면 ValueError)
CATALOG = {}    # 플러그인 동작(⑧) — 이름 → spec. 콘솔은 load_all, 별도 프로세스는 load_headless(("ops",)) 가 채운다


def _update_now():
    import updaterun  # 지연 import — ops 를 싣는 프로세스가 업데이트 모듈을 끌어오지 않게
    return updaterun.start()


def _update_precheck():
    import updaterun
    return updaterun.precheck()


def _retention_clean(fn_name):
    """`retention_clean.<fn_name>` 을 늦게 싣는 감싼 함수 — ops 를 싣는 프로세스(감시기·CLI)가 보관 대장을 끌어오지 않게."""
    def fn(*args, **kwargs):
        import retention_clean
        return getattr(retention_clean, fn_name)(*args, **kwargs)
    fn.__name__ = f"retention_clean_{fn_name}"
    return fn


def _core():
    """핵심 동작 — relay 셋(세션 쪽이라 핵심에 남는다: `/infra` relay 요약·`POST /pending`)과 `update-now`(hard, 이슈 #20311 —
    `/update` 의 확인 창이 곧 확인 폼이다. 실행 전 검사로 배포 중·도는 업데이트·고정된 설치를 409 로 돌려보내고, 띄우면 303 으로 `/update`),
    보관 현황 비우기 둘(이슈 #20485 — 재기 `retention-plan` 은 soft 로 지우지 않고, 지우기 `retention-clean` 은 hard. 둘 다
    결과 주소(목록·기록)로 303)."""
    rc_ = _retention_clean
    return {
        "update-now": {"tier": "hard", "call": _update_now, "precheck": _update_precheck,
                       "back": "/update", "go": "/update"},
        "retention-plan": {"tier": "soft", "params": {"key": rc_("valid_key")}, "call": rc_("op_plan"),
                           "precheck": rc_("precheck_plan"), "back": "/retention", "go": rc_("go")},
        "retention-clean": {"tier": "hard",
                            "params": {"key": rc_("valid_key"), "list": rc_("valid_list"), "skip": rc_("parse_skip")},
                            "call": rc_("op_apply"), "precheck": rc_("precheck_apply"), "back": "/retention",
                            "go": rc_("go")},
        "relay-start": {"tier": "soft", "argv_fn": _relay_start_argv,
                        "params": {"track": "track"}},
        "relay-stop": {"tier": "soft", "argv_fn": _relay_stop_argv,
                       "params": {"track": "track"}},
        "relay-answer": {"tier": "soft", "argv_fn": _relay_answer_argv,
                         "params": {"track": "track", "answer": "text"}},
    }


def _catalog():
    return {**CATALOG, **_core()}


def check(catalog):
    """넣지 않고 검사만. spec 키: tier(soft|hard), 실행 하나(argv 목록 | argv_fn+params | call 함수),
    선택 back(확인 화면의 돌아갈 경로), after(콘솔이 성공·실패와 무관하게 실행 뒤 부르는 함수),
    precheck(실행 전 검사 `() -> str` — 빈 글이면 돌리고, 까닭 한 문장이면 콘솔이 돌리지 않고 409),
    go(성공하면 콘솔이 「실행됨」 화면 대신 303 으로 보낼 콘솔 안 경로 — 글자, 또는 실행 출력을 받아 경로를 돌려주는 함수 `go(out) -> str`).
    call 과 params 가 함께 있으면 검증한 값을 키워드로 call·precheck 에 묶어 준다(`functools.partial`)."""
    core = _core()
    for name, spec in catalog.items():
        if not (isinstance(name, str) and NAME_RE.fullmatch(name)):
            raise ValueError(f"동작 이름은 [a-z][a-z0-9-]* 꼴이어야 한다: {name!r}")
        if name in core or (name in CATALOG and CATALOG[name] is not spec):
            raise ValueError(f"동작 이름이 겹친다: {name}")
        if spec.get("tier") not in ("soft", "hard"):
            raise ValueError(f"{name}: tier 는 soft 나 hard 다")
        runs = [k for k in ("argv", "argv_fn", "call") if k in spec]
        if len(runs) != 1:
            raise ValueError(f"{name}: argv·argv_fn·call 중 정확히 하나가 있어야 한다: {runs}")
        for k in ("argv_fn", "call", "after", "precheck"):
            if k in spec and not callable(spec[k]):
                raise ValueError(f"{name}: {k} 가 함수가 아니다")
        for pname, ptype in spec.get("params", {}).items():
            if not (ptype in PARAM_TYPES or callable(ptype)):
                raise ValueError(f"{name}: 모르는 파라미터 꼴 {pname}={ptype!r}")
        if "go" in spec and not callable(spec["go"]) and not (
                isinstance(spec["go"], str) and spec["go"].startswith("/")
                and not spec["go"].startswith(("//", "/\\"))):
            raise ValueError(f"{name}: go 는 콘솔 안 경로(/…)이거나 `go(out) -> 경로` 함수다")


def add(catalog):
    CATALOG.update(catalog)


def tier_of(name, default="soft"):
    """파라미터 검증 없이 티어만 본다.

    `get(name, 아무거나)` 로 티어를 얻으면 **파라미터 규칙이 조여질 때마다 호출자가
    깨진다.** 실제로 zombie-kill 을 pid 필수로 바꾸자 watch.main 의 티어 조회가
    ValueError 로 감시기 부팅을 통째로 막았다(2026-08-05). 티어는 카탈로그의 정적
    사실이라 파라미터와 무관해야 한다."""
    spec = _catalog().get(name)
    return spec["tier"] if spec else default


def _param(pname, ptype, raw):
    """파라미터 하나를 검증해 실행용 값으로. 틀리면 ValueError."""
    if callable(ptype):
        return ptype(raw)
    if ptype == "int":
        if not str(raw).isdecimal():
            raise ValueError(f"{pname} 정수 아님: {raw!r}")
        return int(raw)
    if ptype == "pid":
        # `kill -9 0` 은 **호출자의 프로세스 그룹 전체**를, 음수는 지정 그룹을
        # 겨눈다. isdigit() 만으로는 0 이 통과하므로 양수를 따로 요구한다.
        if not str(raw).isdecimal() or int(raw) <= 0:
            raise ValueError(f"{pname} 이 양의 정수가 아니다: {raw!r}")
        return int(raw)
    if ptype == "track":
        if not TRACK_RE.match(str(raw)):
            raise ValueError(f"{pname} 이 트랙명으로 안전하지 않다: {raw!r}")
        return str(raw)
    text = str(raw).strip()
    if not text:
        raise ValueError(f"{pname} 가 비어 있다")
    if len(text) > 2000:
        raise ValueError(f"{pname} 가 너무 길다: {len(text)}자")
    return text


def get(name, params):
    """allowlist 조회 + 파라미터 검증. 반환 dict 에 실행용 argv 또는 call 키, spec 이 주면
    back·after·precheck·go 도 싣는다(콘솔은 back 이 없을 때 기본값을 만들지 않는다 — G6-21).

    KeyError: 미등록 이름(그것 하나뿐이다). ValueError: 파라미터 형식 위반. 플러그인의 argv 함수나
    검증 함수 안에서 난 KeyError 는 RuntimeError 로 바꿔 올린다 — 호출자(콘솔 `/op`·`/confirm`)는 KeyError 를 「미등록 동작」으로 접으므로, 그대로 두면 등록된 동작의 결함이 이름 오타로
    보인다."""
    spec = _catalog().get(name)
    if spec is None:
        raise KeyError(name)
    out = {"name": name, "tier": spec["tier"]}
    for k in ("back", "after", "precheck", "go"):
        if spec.get(k):
            out[k] = spec[k]
    try:
        if "argv_fn" in spec:
            kwargs = {p: _param(p, t, params.get(p, "")) for p, t in spec.get("params", {}).items()}
            out["argv"] = spec["argv_fn"](**kwargs)
        elif "argv" in spec:
            out["argv"] = list(spec["argv"])
        else:
            if spec.get("params"):
                kwargs = {p: _param(p, t, params.get(p, "")) for p, t in spec["params"].items()}
                out["call"] = functools.partial(spec["call"], **kwargs)
                if spec.get("precheck"):
                    out["precheck"] = functools.partial(spec["precheck"], **kwargs)
            else:
                out["call"] = spec["call"]
    except KeyError as e:
        raise RuntimeError(f"{name}: 동작 함수 안에서 KeyError {e}") from e
    return out
