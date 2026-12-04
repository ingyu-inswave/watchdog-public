"""팀 콘솔 `/setup` 「발사 준비」(이슈 #1267 T6) — 이슈를 발사하려면 갖춰야 할 다섯 가지를 한 화면에서 보고 고친다.

절은 `setup_check.ITEMS` 다섯이고 id 가 머리 띠의 `/setup#<키>` 와 같다. 판정은 `setup_check.check` 하나만 쓴다 — 띠와
화면이 따로 재면 「띠는 빠졌다는데 화면은 다 됐다」가 생긴다.

- 팀 모드 전용이다. 개인 모드는 콘솔이 이 모듈로 경로를 보내지 않아 옛 사슬의 404 다. 로그인은 팀 진입 게이트가 잰다.
- 폼 넷(`POST /setup/token|default|revoke|repo`)은 쿠키 세션 + 폼 `token`(그 세션의 CSRF)이다. 동작 단위 권한은 콘솔
  진입의 `post_perm`(`console.ADMIN_CHAIN`: 등록은 `repo.admin`, 나머지는 `executor.own`)이 재고, 대상 단위 검사(남의
  실행기)는 `people_api` 가 같은 길로 한다 — 이 화면은 그 API 를 그대로 부른다(검사가 두 벌이 되지 않게). 폐기만은 이
  화면이 한 겹 더 좁힌다 — 내 것이고 한 번도 닿지 않은(「설치 안 됨」) 실행기뿐이다(관리자도 남의 것은 여기서 못 지운다).
- 평문 실행기 토큰은 발급 응답 한 번에만 실린다(DB 에는 해시뿐). 제 칸에 따로 보이고 설치 명령에는 싣지 않는다 — 명령은
  토큰을 터미널에서 안 보이게 묻는다(셸 기록에 안 남게). 다시 열면 없다. 발급 화면을 새로 고치면 같은 POST 가 다시 가
  토큰이 하나 더 생긴다 — 쓰지 않을 것은 「폐기」로 지운다.
- 저장소 등록은 `/api/repos/add`(헤더 토큰)를 팀 사람이 못 쓰는 자리를 메운다 — 같은 `repos.handle_api("add")` 를
  부르므로 `config.repos_reload()` 도 같이 돈다."""
import json
import re

import auth
import config
import people
import people_api
import plugin_registry
import repos
import setup_check
import tracker
import ui

PATH = setup_check.PATH
POST_TOKEN = "/setup/token"
POST_DEFAULT = "/setup/default"
POST_REVOKE = "/setup/revoke"
POST_REPO = "/setup/repo"
POSTS = (POST_TOKEN, POST_DEFAULT, POST_REVOKE, POST_REPO)
# 드로어 자리 — 「현황」 묶음의 설정 뒤. 소문자는 다 찼다(`ui.HOTKEY_DEFAULTS` 주석) — 숫자 0.
MENU = plugin_registry.MenuItem("/infra", PATH, "발사 준비", "check_circle_outline", "/settings", "0")

PUBLISH = "<발행 체크아웃>"
CHECKOUT = "<저장소 체크아웃>"
PUBLISH_EG = "~/git/watchdog-public"
CHECKOUT_EG = "~/git/EdgeSquare"
BIND_CMD = f"watchdog executor repo {CHECKOUT}"
RESTART_CMD = "systemctl --user restart watchdog-executor.service"
PERM_LINE = '"skipDangerousModePermissionPrompt": true'
ALLOW_LINE = "allow_skip_perms = true"
_OWNER_NAME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

CSS = """<style>
.setup .card-head .pill{flex:none}
.setup .sum{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:13px;margin:4px 0 2px}
.setup .sum .sb{display:inline-flex;align-items:center;gap:3px;white-space:nowrap;color:var(--muted)}
.setup .sum a.sb{color:var(--text);font-weight:650}
.setup .sum .sb.ok .msr{color:var(--ok)}
.setup .sum .sb.missing .msr{color:var(--warn)}
.setup .row{flex-wrap:wrap}
.setup .row-main b{margin-right:4px}
.setup .row .pill{margin-left:2px}
.setup .cmd{display:flex;gap:6px;align-items:flex-start;margin:6px 0}
.setup .cmd pre{flex:1;min-width:0;margin:0;padding:8px 10px;border-radius:8px;background:var(--surface-2);
  white-space:pre-wrap;word-break:break-all;font-size:12.5px;line-height:1.45}
.setup .cmd .btn{flex:none}
.setup .issued{border:1px solid var(--ok);border-left-width:3px;border-radius:9px;background:var(--ok-bg);
  padding:9px 11px;margin:8px 0}
.setup .issued b{display:block}
.setup form.inline{display:flex;flex-wrap:wrap;gap:6px;align-items:flex-end;margin:8px 0 0}
.setup form.inline .field{flex:1 1 140px}
.setup form.inline .btn{flex:none}
.setup .rowform{margin:0}
.setup .rowbtns{display:flex;gap:6px;flex:none;align-items:center}
</style>"""

COPY_JS = """<script>
document.addEventListener('click',function(e){
  var b=e.target.closest&&e.target.closest('button[data-copy]');if(!b)return;
  var el=document.getElementById(b.dataset.copy);if(!el)return;
  var t=el.innerText,done=function(){b.textContent='복사됨';setTimeout(function(){b.textContent='복사'},1500)};
  if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(t).then(done,function(){})}
  else{var r=document.createRange();r.selectNodeContents(el);var s=getSelection();s.removeAllRanges();s.addRange(r)}
});
</script>"""


def owns_post(path):
    return path in POSTS


def install_line():
    """실행기 머신에서 칠 설치 한 명령(이슈 #1267 T8) — 토큰은 싣지 않는다. `install` 이 터미널에서 안 보이게 묻는다
    (`--yes` 는 확인만 건너뛴다) — 명령에 토큰을 넣으면 셸 기록에 평문이 남는다. 두 자리표시자는 사람이 바꾼다."""
    return f"{PUBLISH}/bin/executor install --console {config.OPS_SVC_BASE} --repo {CHECKOUT} --default --yes"


def _never_connected(e):
    """한 번도 닿지 않은 실행기 — hello·맥박이 없다(「설치 안 됨」)."""
    return not (e["hello"] or e["last_beat"])


def _cmd(text, cid):
    return (f'<div class="cmd"><pre id="{ui.esc(cid)}"><code>{ui.esc(text)}</code></pre>'
            f'<button type="button" class="btn sm ghost" data-copy="{ui.esc(cid)}">복사</button></div>')


def _head(n, label, item, extra=""):
    kind = {"ok": "ok", "missing": "warn", "unknown": "idle", "wait": "idle"}[item["state"]]
    text = {"ok": "됨", "missing": "빠짐", "unknown": "모름", "wait": "앞 항목 먼저"}[item["state"]]
    return (f'<div class="card-head"><span class="card-title">{n} {ui.esc(label)}</span>{extra}'
            f'{ui.pill(kind, text)}</div>'
            + (f'<p class="meta">{ui.esc(item["detail"])}</p>' if item["detail"] and item["state"] == "missing" else ""))


def _beat_pill(e, now):
    if e["revoked_at"]:
        return ui.pill("bad", "폐기됨")
    if _never_connected(e):
        return ui.pill("warn", "설치 안 됨")
    import executor_api       # 지연 import — 실행기 끝점 모듈이 무겁다(콘솔은 이미 싣고 있다)
    state = executor_api.state_of(e, now)
    return {"online": ui.pill("ok", "켜짐"), "suspect": ui.pill("warn", "응답 늦음")}.get(state, ui.pill("idle", "꺼짐"))


def _executors_card(st, token, issued):
    item = st["items"]["executor"]
    now = tracker._now()
    rows = []
    for e in st["executors"]:
        is_default = st["default"] is not None and st["default"]["id"] == e["id"]
        pills = _beat_pill(e, now) + (ui.pill("ok", "기본") if is_default else "") + (
            ui.pill("idle", "공용") if e["unattended"] else "")
        beat = f"마지막 맥박 {ui.ago(e['last_beat'])}" if e["last_beat"] else "맥박 없음"
        btns = []
        if not e["revoked_at"] and not is_default:
            btns.append(f'<form class="rowform" method="post" action="{ui.addr(POST_DEFAULT)}">{ui.hidden("token", token)}'
                        f'{ui.hidden("id", e["id"])}<button type="submit" class="btn sm ghost">{ui.icon("check")} 기본으로'
                        '</button></form>')
        if not e["revoked_at"] and _never_connected(e):     # 지우기 단추 꼴 — `btn sm danger` + 되묻기(projects._row_delete)
            js = "return confirm(" + json.dumps(f"{e['id']} 의 토큰을 폐기한다. 되돌릴 수 없다.", ensure_ascii=False) + ")"
            btns.append(f'<form class="rowform" method="post" action="{ui.addr(POST_REVOKE)}" onsubmit="{ui.esc(js)}">'
                        f'{ui.hidden("token", token)}{ui.hidden("id", e["id"])}'
                        f'<button type="submit" class="btn sm danger"{ui.tip("설치하지 않은 토큰을 지운다 — 한 번 더 묻는다")}>'
                        f'{ui.icon("delete")} 폐기</button></form>')
        btn = f'<div class="rowbtns">{"".join(btns)}</div>' if btns else ""
        rows.append(f'<div class="row"><div class="row-main"><b>{ui.esc(e["name"])}</b>{pills}'
                    f'<p class="meta"><code>{ui.esc(e["id"])}</code> · {ui.esc(beat)}</p></div>{btn}</div>')
    listing = f'<div class="rows">{"".join(rows)}</div>' if rows else ""      # 비었으면 머리 줄이 「실행기가 없다」를 말한다
    got = ""
    if issued:
        eid, tok = issued
        got = (f'<div class="issued"><b>{ui.icon("check_circle")} 토큰을 발급했다 — {ui.esc(eid)}</b>'
               '<p class="meta">토큰은 지금 한 번만 보인다. 이 화면을 떠나면 다시 볼 수 없다(잃으면 새로 발급한다).</p>'
               + _cmd(tok, "tokenval")
               + '<p class="meta">내 PC(실행기 머신)의 터미널에서 아래 명령을 치고, 토큰을 물으면 위 토큰을 붙여 넣는다'
               '(화면에 안 보인다 — 명령에 토큰을 넣지 않아 셸 기록에 남지 않는다).</p>'
               + _cmd(install_line(), "installcmd")
               + f'<p class="meta"><code>{ui.esc(PUBLISH)}</code> 는 발행 레포 클론(예 <code>{ui.esc(PUBLISH_EG)}</code>, '
               f'없으면 먼저 <code>git clone &lt;발행 레포 주소&gt; {ui.esc(PUBLISH_EG)}</code>), '
               f'<code>{ui.esc(CHECKOUT)}</code> 는 작업할 저장소 클론(예 <code>{ui.esc(CHECKOUT_EG)}</code>)으로 바꾼다. '
               '저장소가 여럿이면 <code>--repo</code> 를 그만큼 잇는다. 설치가 끝나면 경로가 묶이고, 기본 실행기가 '
               '비어 있었으면 이 실행기가 기본이 된다(이미 다른 기본이 있으면 아래 목록의 「기본으로」로 바꾼다). '
               '이 화면을 새로 고치면 토큰이 하나 더 발급된다 — 안 쓸 것은 목록의 「폐기」로 지운다.</p></div>')
    form = (f'<form class="inline" method="post" action="{ui.addr(POST_TOKEN)}">{ui.hidden("token", token)}'
            '<label class="field"><span class="flabel">새 실행기 이름</span>'
            f'<input type="text" name="name" maxlength="{people_api.NAME_MAX}" placeholder="laptop" required></label>'
            f'<button type="submit" class="btn sm">{ui.icon("add")} 토큰 발급</button></form>'
            '<p class="meta">발급하면 토큰과 설치 한 명령이 이 자리에 한 번 보인다.</p>')
    return (f'<div class="card" id="executor">{_head("①", "내 실행기", item)}{got}{listing}{form}</div>')


def _default_card(st):
    item = st["items"]["default"]
    if item["state"] == "ok":
        body = f'<p class="meta">발사는 <code>{ui.esc(st["default"]["id"])}</code> 로 간다.</p>'
    else:
        body = (f'<p class="meta">발사가 갈 내 실행기다. <a href="#executor">① 목록</a>에서 「기본으로」를 누른다'
                ' — 설치 한 명령의 <code>--default</code> 로도 정해진다.</p>')
    return f'<div class="card" id="default">{_head("②", "기본 실행기", item)}{body}</div>'


def _repos_card(conn, st, token, admin):
    item = st["items"]["repo"]
    mine = [e for e in st["executors"] if not e["revoked_at"]]
    paths = {}
    if mine:
        marks = ",".join("?" * len(mine))
        for r in conn.execute(f"SELECT executor_id, repo_key, local_path FROM executor_repo WHERE executor_id IN ({marks})",
                              [e["id"] for e in mine]):
            paths[(r["executor_id"], r["repo_key"])] = (r["local_path"] or "").strip()
    rows = []
    for r in repos.rows(conn):
        on = ui.pill("ok", "켜짐") if r["enabled"] else ui.pill("idle", "꺼짐")
        bits = [f"github {r['github'] or '—'}", f"base {r['base']}"]
        where = " · ".join(f"{e['name']} → {paths.get((e['id'], r['key'])) or '경로 없음'}" for e in mine)
        rows.append(f'<div class="row"><div class="row-main"><b>{ui.esc(r["key"])}</b>{ui.esc(r["label"] or "")}{on}'
                    f'<p class="meta">{ui.esc(" · ".join(bits))}</p>'
                    + (f'<p class="meta">내 실행기 경로: {ui.esc(where)}</p>' if where else "")
                    + '</div></div>')
    listing = f'<div class="rows">{"".join(rows)}</div>' if rows else ""      # 비었으면 머리 줄이 말한다
    if admin:
        tail = (f'<form class="inline" method="post" action="{ui.addr(POST_REPO)}">{ui.hidden("token", token)}'
                '<label class="field"><span class="flabel">키</span>'
                '<input type="text" name="key" placeholder="edge" required></label>'
                '<label class="field"><span class="flabel">github (owner/name)</span>'
                '<input type="text" name="github" placeholder="inswave/EdgeSquare" required></label>'
                '<label class="field"><span class="flabel">base 브랜치</span>'
                '<input type="text" name="base" placeholder="develop" required></label>'
                '<label class="field"><span class="flabel">이름(선택)</span>'
                '<input type="text" name="label" placeholder="EdgeSquare"></label>'
                f'<button type="submit" class="btn sm">{ui.icon("add")} 저장소 등록</button></form>'
                '<p class="meta">키는 영문·숫자·하이픈 2~32자다. 등록한 저장소는 팀 모두의 발사 자리가 된다.</p>')
    else:
        tail = ('<p class="meta">새 저장소 등록은 관리자가 한다.</p>' if rows else
                '<p class="meta">저장소는 관리자가 등록한다 — 관리자에게 등록을 부탁한다.</p>')
    return f'<div class="card" id="repo">{_head("③", "저장소 등록", item)}{listing}{tail}</div>'


def _path_card(st):
    item = st["items"]["path"]
    if st["default"] is None:
        body = '<p class="meta">② 기본 실행기를 먼저 정한다.</p>'
    elif not st["repos"]:
        body = '<p class="meta">③ 저장소가 등록되면 묶을 수 있다.</p>'
    elif not st["unbound"]:
        body = '<p class="meta">기본 실행기에 켜진 저장소가 모두 묶였다.</p>'
    else:
        gh = {r["key"]: r["github"] for r in st["repos"]}
        parts = [f'<p class="meta">기본 실행기 <code>{ui.esc(st["default"]["id"])}</code> 의 머신에서, 저장소마다 그 '
                 '체크아웃 경로로 한 번 친다.</p>']
        for i, key in enumerate(st["unbound"]):
            origin = f" — origin 이 {gh[key]} 인 체크아웃" if gh.get(key) else ""
            parts.append(f'<p class="meta"><b>{ui.esc(key)}</b>{ui.esc(origin)}</p>' + _cmd(BIND_CMD, f"bind{i}"))
        parts.append(f'<p class="meta">묶은 뒤 실행기를 다시 띄운다: <code>{ui.esc(RESTART_CMD)}</code></p>')
        body = "".join(parts)
    return f'<div class="card" id="path">{_head("④", "경로 연결", item)}{body}</div>'


def _perm_card(st):
    item = st["items"]["perm"]
    flags = st.get("perm_flags") or {}
    fixes = {
        "skip_perm_prompt_ok": (f'<p class="meta">기본 실행기 머신의 <code>~/.claude/settings.json</code> 에 '
                                f'<code>{ui.esc(PERM_LINE)}</code> 를 넣고 실행기를 다시 띄운다'
                                f'(<code>{ui.esc(RESTART_CMD)}</code>). 없으면 무인 발사가 승인 질문에 멈춘다.</p>'),
        "allow_skip_perms": (f'<p class="meta">기본 실행기 머신의 <code>~/.watchdog/executor.toml</code> 에 '
                             f'<code>{ui.esc(ALLOW_LINE)}</code> 를 넣고 실행기를 다시 띄운다'
                             f'(<code>{ui.esc(RESTART_CMD)}</code>). 꺼져 있으면 「권한 확인 생략」 발사를 실행기가 '
                             '거절한다(팀원 실행기 기본값).</p>'),
    }
    # 빠짐은 거짓인 칸의 고칠 길만, 모름은 거짓이 없으니 모르는 칸의 길을 다 보인다.
    want = [k for k in fixes if flags.get(k) is (False if item["state"] == "missing" else None)]
    fix = "".join(fixes[k] for k in (want or fixes))
    if item["state"] == "ok":
        body = '<p class="meta">기본 실행기 머신이 무인 실행을 승인해 두었고, 실행기도 무인 발사를 받는다.</p>'
    elif item["state"] == "wait":
        body = '<p class="meta">② 기본 실행기를 먼저 정한다.</p>'
    elif item["state"] == "unknown":
        body = ('<p class="meta">모름 — 이 실행기는 알리지 않는 옛 판이다. 실행기를 다시 설치하면 알린다. '
                '그 전에는 아래 설정이 있는지 직접 본다.</p>' + fix)
    else:
        body = fix
    return f'<div class="card" id="perm">{_head("⑤", "무인 실행 승인", item)}{body}</div>'


def render(conn, uid, *, token, admin, issued=None, error=""):
    st = setup_check.check(conn, uid)
    gone = setup_check.missing(st)
    nxt = setup_check.next_step(st, admin=admin)
    summary = (f'<div class="card"><div class="sum">{setup_check.chips(st, admin=admin)}</div>'
               + (f'<p class="meta">{ui.esc(nxt)}</p>' if gone else
                  '<p class="meta">다 갖췄다 — 이슈 화면에서 발사할 수 있다.</p>') + '</div>')
    err = ui.alert("처리하지 못했다", error) if error else ""
    return (CSS + '<div class="setup">' + err + summary + _executors_card(st, token, issued) + _default_card(st)
            + _repos_card(conn, st, token, admin) + _path_card(st) + _perm_card(st) + '</div>' + COPY_JS)


def page(*, issued=None, error=""):
    """`GET /setup`(팀 모드) — `(코드, HTML)`. 발급·오류 뒤의 다시 그리기도 이 함수다."""
    auth.require("view")
    p = auth.current()
    if p.user_id is None:
        raise auth.Forbidden("view")
    conn = tracker.connect()
    try:
        body = render(conn, p.user_id, token=auth.page_token(), admin=people.can(p, "repo.admin"),
                      issued=issued, error=error)
    finally:
        conn.close()
    return 200, ui.page("발사 준비", body, active=PATH)


def _first(form, key):
    return ((form.get(key) or [""])[0] or "").strip()


def _github(raw):
    """등록 칸의 github — 원격 주소를 붙여 넣어도 `owner/name` 으로 접는다. 못 읽으면 빈 값."""
    raw = (raw or "").strip()
    return repos.github_of(raw) or (raw.lower() if _OWNER_NAME.match(raw) else "")


def _revoke(form):
    """`POST /setup/revoke` — 내 것이고 한 번도 닿지 않은 실행기만(그 밖은 `people_api` 의 폐기·CLI 몫). 남의 것·없는 것은
    관리자에게도 403 이다(멤버에게 존재 여부를 안 알리는 `people_api` 와 같은 선). 닿은 실행기는 400 — 도는 실행기를 이
    화면의 단추 하나로 끊지 않는다."""
    p = auth.current()
    eid = _first(form, "id")
    conn = tracker.connect()
    try:
        row = people.executor_get(conn, eid) if eid else None
    finally:
        conn.close()
    if row is None or row["user_id"] != p.user_id:
        raise auth.Forbidden("executor.revoke.setup")
    if row["revoked_at"] or not _never_connected(row):
        return 400, page(error="이 화면에서는 설치 안 된(한 번도 닿지 않은) 내 실행기만 폐기한다")[1], ""
    code, obj = people_api.post("/api/executors/revoke", {"id": [eid]})
    if code == 200:
        return 302, "", f"{PATH}#executor"
    return code, page(error=obj.get("error", ""))[1], ""


def handle_post(path, form):
    """`POST /setup/<동작>` → `(코드, HTML, 302 자리)`. 토큰(CSRF)은 콘솔이 쟀다. 권한 밖은 `auth.Forbidden`."""
    if path == POST_TOKEN:
        code, obj = people_api.post("/api/executors/new", {"name": [_first(form, "name")]})
        if code == 200:
            code, html = page(issued=(obj["id"], obj["token"]))
            return code, html, ""
        return code, page(error=obj.get("error", ""))[1], ""
    if path == POST_DEFAULT:
        code, obj = people_api.post("/api/executors/default", {"id": [_first(form, "id")]})
        if code == 200:
            return 302, "", f"{PATH}#default"
        return code, page(error=obj.get("error", ""))[1], ""
    if path == POST_REVOKE:
        return _revoke(form)
    if path == POST_REPO:
        auth.require("repo.admin")
        gh = _github(_first(form, "github"))
        if not gh:
            return 400, page(error="github 칸은 owner/name 꼴이다(예 inswave/EdgeSquare)")[1], ""
        code, obj = repos.handle_api("add", {"key": _first(form, "key"), "github": gh,
                                             "base": _first(form, "base"), "label": _first(form, "label")})
        if code == 200:
            return 302, "", f"{PATH}#repo"
        return code, page(error=obj.get("error", ""))[1], ""
    return 404, ui.not_found_page(path), ""
