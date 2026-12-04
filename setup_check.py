"""발사 준비 점검(이슈 #1267 T5) — 팀 모드 사람 하나가 이슈를 발사할 수 있게 갖췄는지 다섯 항목으로 잰다.

항목(키는 `/setup` 화면의 절 id 와 같다):
① `executor` 내 실행기 — 폐기 안 된 실행기가 있고 그중 하나라도 콘솔에 닿은 적이 있다(hello·맥박). 토큰만 발급하고 안
   깐 실행기는 빠짐이다. 지금 꺼져 있는 것은 빠짐이 아니다(밤에 꺼 둔 노트북).
② `default` 기본 실행기 — 사람의 `default_executor` 가 폐기 안 된 실행기를 가리킨다.
③ `repo` 저장소 등록 — 켜진 `repo` 행이 하나 이상(팀 층 등록부).
④ `path` 경로 연결 — 기본 실행기에 기본 저장소 키(`repos.repo_key_for(conn, None)`, 그 키가 켜진 등록에 없으면 켜진
   첫 등록 키)의 경로가 묶였다.
⑤ `perm` 무인 실행 승인 — 기본 실행기의 hello 가 알린 두 칸이 다 참이다: `skip_perm_prompt_ok`(Claude 설정의 승인 질문
   생략, 이슈 #1267 T7)와 `allow_skip_perms`(실행기 설정의 무인 발사 허용, 이슈 #1315 — 꺼져 있으면 권한 확인 생략 발사를
   실행기가 `unattended-off` 로 거절한다). 하나라도 거짓이면 빠짐이고, 거짓 없이 칸이 없는 옛 실행기는 「모름」이라 빠짐으로
   세지 않는다.

상태는 `ok`·`missing`·`unknown`(⑤ 의 모름)·`wait`(앞 항목이 빠져 잴 수 없다) 넷이다. 띠(`band`)는 `ui.page` 가 화면마다
부르니 질의 몇 개로 끝나고, 어떤 실패도 삼켜 빈 값을 낸다 — 띠 때문에 화면이 깨지면 안 된다."""
import json
import sys

import auth
import config
import people
import repos
import tracker
import ui

PATH = "/setup"
ITEMS = (("executor", "내 실행기"), ("default", "기본 실행기"), ("repo", "저장소 등록"),
         ("path", "경로 연결"), ("perm", "무인 실행 승인"))
NUMS = "①②③④⑤"


def _item(state, detail=""):
    return {"state": state, "detail": detail}


def _hello_flag(raw, key="skip_perm_prompt_ok"):
    """hello JSON 의 `key` 칸 — True·False, 칸이 없거나 못 읽으면 None(모름)."""
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return None
    v = data.get(key) if isinstance(data, dict) else None
    return v if isinstance(v, bool) else None


# ⑤ 의 두 칸 — (hello 칸, 빠졌을 때 상세 글). 순서가 상세 글 순서다.
PERM_FLAGS = (("skip_perm_prompt_ok", "Claude 설정이 승인 질문을 생략하지 않는다"),
              ("allow_skip_perms", "실행기 설정이 무인 발사를 끈다(allow_skip_perms = false)"))


def check(conn, uid):
    """사람 `uid` 의 발사 준비 — `{"items": {키: {state, detail}}, "executors": [내 실행기 행 사전(폐기 포함)],
    "default": 기본 실행기 행 사전 또는 None, "repos": [켜진 등록 행], "repo_key": ④ 가 본 키, "unbound": [기본 실행기에
    경로가 없는 켜진 키], "bound": {키: 경로}, "perm": True·False·None, "perm_flags": {hello 칸: True·False·None}}`."""
    exs = [dict(r) for r in conn.execute(
        "SELECT id, name, created, revoked_at, last_beat, hello, bye_at, unattended FROM executor"
        " WHERE user_id=? ORDER BY id", (uid,))]
    live = [e for e in exs if not e["revoked_at"]]
    items = {}
    if not live:
        items["executor"] = _item("missing", "폐기한 실행기만 있다" if exs else "실행기가 없다")
    elif not any(e["hello"] or e["last_beat"] for e in live):
        items["executor"] = _item("missing", "토큰만 발급했고 아직 설치·연결이 안 됐다")
    else:
        items["executor"] = _item("ok", f"{len(live)}대")

    row = conn.execute("SELECT default_executor FROM user WHERE id=?", (uid,)).fetchone()
    want = (row["default_executor"] if row else "") or ""
    default = next((e for e in live if e["id"] == want), None)
    if default is not None:
        items["default"] = _item("ok", default["id"])
    elif want:
        items["default"] = _item("missing", f"기본 실행기 {want} 가 폐기됐다")
    else:
        items["default"] = _item("missing", "정하지 않았다")

    enabled = repos.rows(conn, enabled_only=True)
    keys = [r["key"] for r in enabled]
    items["repo"] = _item("ok", ", ".join(keys)) if keys else _item("missing", "등록된 저장소가 없다")

    key = repos.repo_key_for(conn, None)
    if keys and key not in keys:
        key = keys[0]
    bound, unbound = {}, []
    if default is not None:
        paths = {r["repo_key"]: (r["local_path"] or "").strip() for r in conn.execute(
            "SELECT repo_key, local_path FROM executor_repo WHERE executor_id=?", (default["id"],))}
        bound = {k: paths[k] for k in keys if paths.get(k)}
        unbound = [k for k in keys if k not in bound]
    if default is None or not keys:
        items["path"] = _item("wait")
    elif key in bound:
        items["path"] = _item("ok", f"{key} → {bound[key]}")
    else:
        items["path"] = _item("missing", f"{default['id']} 에 {key} 경로가 없다")

    flags = {k: _hello_flag(default["hello"], k) if default is not None else None for k, _w in PERM_FLAGS}
    off = [why for k, why in PERM_FLAGS if flags[k] is False]
    perm = False if off else (None if None in flags.values() else True)
    if default is None:
        items["perm"] = _item("wait")
    elif off:
        items["perm"] = _item("missing", " · ".join(off))
    elif perm is None:
        items["perm"] = _item("unknown", "실행기가 알리지 않았다")
    else:
        items["perm"] = _item("ok", "승인됨")
    return {"items": items, "executors": exs, "default": default, "repos": enabled, "repo_key": key,
            "unbound": unbound, "bound": bound, "perm": perm, "perm_flags": flags}


def missing(st):
    """빠진 항목 키 — `ITEMS` 순서. 모름·기다림은 세지 않는다."""
    return [k for k, _l in ITEMS if st["items"][k]["state"] == "missing"]


# 빠진 항목의 다음 할 일 한 줄 — 띠 끝에 첫 빠짐 하나만 싣는다(폰에서 한 줄이 넘치지 않게).
_NEXT = {
    "executor": "토큰을 발급해 내 머신에 실행기를 설치한다",
    "default": "내 실행기 하나를 기본으로 고른다",
    "path": "기본 실행기 머신에서 저장소 경로를 묶는다",
    "perm": "실행기 머신에서 무인 실행을 켠다(Claude 설정 승인·executor.toml 의 allow_skip_perms)",
}

_ICON = {"ok": "check_circle", "missing": "report_problem", "unknown": "more_horiz", "wait": "more_horiz"}

BAND_CSS = """<style>
.setupband{display:flex;flex-wrap:wrap;align-items:center;gap:4px 10px;margin:0 0 8px;padding:8px 11px;
  border:1px solid var(--warn);border-left-width:3px;border-radius:9px;background:var(--warn-bg);color:var(--text);
  font-size:13px;line-height:1.35}
.setupband b{font-weight:650}
.setupband .sb{display:inline-flex;align-items:center;gap:3px;white-space:nowrap;color:var(--muted)}
.setupband a.sb{color:var(--text);font-weight:650;text-decoration:underline;text-underline-offset:2px}
.setupband .sb.missing .msr{color:var(--warn)}
.setupband .sb.ok .msr{color:var(--ok)}
.setupband .next{flex-basis:100%;color:var(--text)}
@media (max-width:640px){.setupband .sb:not(.missing){display:none}}
@media (pointer:coarse){.setupband a.sb{padding:6px 0}}
</style>"""


def chips(st, *, admin=False, links=True):
    """다섯 항목 알약 줄(띠와 `/setup` 머리가 함께 쓴다). 빠진 항목은 `/setup#<키>` 링크다."""
    out = []
    for n, (key, label) in zip(NUMS, ITEMS):
        state = st["items"][key]["state"]
        text = f"{n} {label}"
        body = f'{ui.icon(_ICON[state])}{ui.esc(text)}'
        tip = ui.tip(st["items"][key]["detail"] or {"wait": "앞 항목을 먼저 갖춘다", "unknown": "모름"}.get(state, ""))
        if state == "missing" and links:
            out.append(f'<a class="sb missing" href="{ui.base()}{PATH}#{key}"{tip}>{body}</a>')
        else:
            out.append(f'<span class="sb {state}"{tip}>{body}</span>')
    return "".join(out)


def next_step(st, *, admin=False):
    """빠진 것의 다음 할 일 한 줄 — 내 몫의 첫 빠짐 하나, 그리고 저장소가 비었으면 그 몫(팀원은 관리자 몫이라고,
    관리자는 고칠 자리를). 빠진 것이 없으면 빈 값."""
    gone = missing(st)
    parts = [f"다음: {_NEXT[k]}" for k in gone if k != "repo"][:1]
    if "repo" in gone:
        parts.append("저장소: /setup 에서 등록" if admin else "저장소: 관리자가 저장소를 등록해야 한다")
    return " · ".join(parts)


def band(active=""):
    """`ui.page` 머리 띠 — 팀 모드에서 쿠키로 로그인한 사람에게, 빠진 항목이 있을 때만. `/setup` 안과 실패는 빈 값."""
    try:
        if not config.is_team() or active == PATH:
            return ""
        p = auth.current()
        if p.via != "cookie" or p.user_id is None:
            return ""
        conn = tracker.connect()
        try:
            st = check(conn, p.user_id)
        finally:
            conn.close()
        if not missing(st):
            return ""
        admin = people.can(p, "repo.admin")
        return (f'{BAND_CSS}<div class="setupband" role="status"><b>발사 준비</b>{chips(st, admin=admin)}'
                f'<span class="next">{ui.esc(next_step(st, admin=admin))}</span></div>')
    except Exception as e:  # noqa: BLE001 — 띠는 화면을 깨지 않는다
        print(f"[setup_check] 띠를 못 그렸다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return ""
