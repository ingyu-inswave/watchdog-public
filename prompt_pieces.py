"""프롬프트 조각 자리(⑨, 판 C) — 발사 프롬프트가 「사람에게 알려라」고 지시하는 셸 한 줄을 고른다.

핵심 기본값은 `bin/notify` 다(켠 발송처로 나간다). 플러그인은 `reg.prompt_piece("notify_cmd", fn)`
으로 그 줄을 바꿔 낄 수 있다(결정 947.23). 지금 끼우는 플러그인은 없다 — 경보 줄은 `--kind alert`(갈래 「이상」)다.
`fn(msg, url="", alert=False) -> str`. msg·url 의 쌍따옴표는 부르는 쪽이 걷는다.

정적 글(배치 카탈로그의 payload)은 표식 `{notify_cmd|alert|<글>}`·`{notify_cmd|link=<주소>|<글>}`·
`{notify_cmd||<글>}`(주소에 `:` 가 있어 `|` 로 가른다) 을 쓰고 발사 직전 `fill` 이 그 줄로 바꾼다.

위치 자리표시자(이슈 #1052, 3단계 판 C): 정적 글(배치 payload, 조정자 지시문)은 관제소 경로를 글자로
적지 않고 `{wd_bin}`(세션이 부를 CLI 디렉터리, `config.CLI_BIN`)과 `{wd_dir}`(배치 세션이 쓸 관제소 코드
자리, `config.DEPLOY_DIR or config.WD_DIR`)을 쓴다. 세션 도구 명령은 `{wd_ctx}`(컨텍스트 측정,
`config.CTX_CMD` — 5단계 판 B)다.
두 번 채운다(이슈 #1153): 발사문·대화 글은 f-string 이든 정적 글이든 `{wd_bin}`·`{wd_dir}`·`{wd_ctx}` 를
쓰고(f-string 이면 `bin_ = "{wd_bin}"` 처럼 값으로 잇는다), 콘솔 쪽 `fill` 은 알림 표식만 바꾸고 이 셋을
남긴다. 실행기(개인 모드는 `dispatch` 의 처리기)가 실행 직전 `fill_machine` 으로 채운다 — 팀 모드에서는
글을 받는 머신의 경로가 콘솔의 경로와 다르다. 사람 글(이슈 제목·본문·로그·결정·원장·대화 글)을 끼우는
자리는 `protect` 로 감싸 사람이 적은 `{wd_…}` 가 채워지지 않게 한다. 화면·CLI 출력·HTTP 응답으로만 나가는
안내문은 `config.CLI_BIN` 을 바로 잇는다.

이슈 채팅 조각 `issue_chat`(판 G): `fn(iid) -> str` 이 발사 프롬프트에 넣을 채팅 전달 묶음을 낸다.
등록이 없거나 조각이 던지면 빈 글이다. 발사 프롬프트는 콘솔 밖(배치·머지 워커)에서도 지어지고
머지 워커는 조각을 싣지 않으므로, 처음 불릴 때 조각이 없으면 프로세스당 한 번 지연 적재한다."""
import re
import sys

import config

SLOTS = ("notify_cmd", "issue_chat")
PIECES = {}     # 이름 → fn — 콘솔은 load_all, 배치는 load_headless(("pieces",)) 가 채운다
# 지연 적재 깃발 — `issue_chat` 이 조각을 못 찾았을 때 한 번만 `load_headless(("pieces",))` 를 부른다.
_LAZY_LOADED = False
_MARK = re.compile(r"\{notify_cmd\|(alert|link=[^|}]*|)\|([^}]*)\}")
# 기계 자리표시 — 콘솔은 남기고 실행기가 실행 직전에 채운다(이슈 #1153). `wd_home` 은 상태 뿌리(이슈 #20204).
MACHINE = ("wd_bin", "wd_dir", "wd_ctx", "wd_home")
_MACHINE_RE = re.compile(r"(?<!\{)\{(" + "|".join(MACHINE) + r")\}(?!\})")
_ESCAPED_RE = re.compile(r"\{\{(wd_\w+)\}\}")
_LEFT_RE = re.compile(r"(?<!\{)\{wd_\w+\}(?!\})")
# 사람 글 속 `{wd_…}`(앞뒤 중괄호 겹 수와 상관없이) — `protect` 가 한 겹씩 더 감싼다.
_HUMAN_RE = re.compile(r"\{+wd_\w+\}+")


def _default_notify(msg, url="", alert=False):
    line = f'{{wd_bin}}/notify "{msg}"'
    if url:
        line += f' --url "{url}"'
    if alert:
        line += " --kind alert"     # 갈래 없이 보내면 기록으로 떨어져 폰이 안 울린다(이슈 #20456)
    return line


def check(pairs):
    seen = set()
    for name, fn in pairs:
        if name not in SLOTS:
            raise ValueError(f"모르는 프롬프트 조각: {name!r} — {SLOTS}")
        if not callable(fn):
            raise ValueError(f"{name}: 조각 함수가 아니다: {fn!r}")
        if name in seen or (name in PIECES and PIECES[name] is not fn):
            raise ValueError(f"프롬프트 조각이 겹친다: {name}")
        seen.add(name)


def add(pairs):
    PIECES.update(pairs)


def notify_cmd(msg, url="", alert=False):
    fn = PIECES.get("notify_cmd", _default_notify)
    try:
        return fn(msg, url=url, alert=alert)
    except Exception as e:  # noqa: BLE001 — 조각 하나가 발사를 막으면 안 된다
        print(f"[pieces] notify_cmd 조각 실패 — 기본값으로: {type(e).__name__}: {e}", file=sys.stderr)
        return _default_notify(msg, url=url, alert=alert)


def _ensure_loaded(name):
    """조각이 없으면 프로세스당 한 번 켠 플러그인의 조각을 싣는다(머지 워커 — 콘솔·배치는 이미 실었다).
    실패는 삼킨다 — 조각이 없으면 핵심 기본값이 된다."""
    global _LAZY_LOADED
    if name in PIECES or _LAZY_LOADED:
        return
    _LAZY_LOADED = True
    try:
        import plugin_registry
        plugin_registry.load_headless(("pieces",))
    except Exception as e:  # noqa: BLE001
        print(f"[pieces] 조각 지연 적재 실패: {type(e).__name__}: {e}", file=sys.stderr)


def preload():
    """조각 지연 적재를 지금 한다(이슈 #2378, `notify.preload_sinks` 와 같은 까닭) — 배포를 거칠 수 있는 머지 워커가
    진입 때 부른다. 늦게 실으면 배포가 덮은 새 플러그인을 옛 `plugin_registry` 로 싣는다."""
    _ensure_loaded("issue_chat")


def issue_chat(iid):
    """발사 프롬프트의 채팅 전달 묶음 — 등록이 없거나 조각이 던지면 빈 글(옛 `issues._chat_block` 의 격리)."""
    _ensure_loaded("issue_chat")
    fn = PIECES.get("issue_chat")
    if fn is None:
        return ""
    try:
        return fn(iid) or ""
    except Exception as e:  # noqa: BLE001 — 조각 하나가 발사를 막으면 안 된다
        print(f"[pieces] issue_chat 조각 실패 — 빈 글로: {type(e).__name__}: {e}", file=sys.stderr)
        return ""


def paths():
    """위치 자리표시자의 값 — `{wd_bin}` 은 `CLI_BIN`, `{wd_dir}` 은 `DEPLOY_DIR`(없으면 `WD_DIR`),
    `{wd_ctx}` 는 `CTX_CMD`, `{wd_home}` 은 상태 뿌리(`WATCHDOG_HOME`, 이슈 #20204)."""
    return {"wd_bin": config.CLI_BIN, "wd_dir": config.DEPLOY_DIR or config.WD_DIR,
            "wd_ctx": config.CTX_CMD, "wd_home": config.wdhome.path()}


def fill(text):
    """정적 글의 알림 표식을 지금 켠 조각의 줄로 바꾼다. 기계 자리표시(`MACHINE`)는 **남긴다** — 채우기는
    실행기의 `fill_machine` 몫이다(이슈 #1153)."""
    def one(m):
        mode, msg = m.group(1), m.group(2)
        url = mode[len("link="):] if mode.startswith("link=") else ""
        return notify_cmd(msg, url=url, alert=mode == "alert")
    return _MARK.sub(one, text)


def fill_machine(text, vals=None):
    """실행 직전 채우기(이슈 #1153) — 홑중괄호 `{wd_bin}`·`{wd_dir}`·`{wd_ctx}` 를 값(`vals`, 기본은 지금
    `paths()`)으로, 겹중괄호 `{{wd_<이름>}}`(`protect` 가 감싼 사람 글)를 홑중괄호 글자로 바꾼다. 채운 뒤에도
    홑중괄호 `{wd_…}` 가 남으면 `ValueError` — 실행기는 그 일을 `refused` 로 적는다."""
    vals = paths() if vals is None else vals
    out = _MACHINE_RE.sub(lambda m: vals.get(m.group(1), m.group(0)), text)
    left = list(dict.fromkeys(_LEFT_RE.findall(out)))
    if left:
        raise ValueError(f"채우지 않은 자리표시: {', '.join(left)}")
    return _ESCAPED_RE.sub(lambda m: "{" + m.group(1) + "}", out)


def protect(text):
    """사람이 적은 글 속 `{wd_<이름>}` 를 `{{wd_<이름>}}` 로 감싼다 — `fill_machine` 을 지나도 글자 그대로
    남는다. 이미 겹중괄호인 글도 한 겹 더 감싸므로 왕복이 바이트 그대로다. 빈 값은 그대로 돌려준다."""
    if not text:
        return text
    return _HUMAN_RE.sub(lambda m: "{" + m.group(0) + "}", text)
