"""저장소 더하기·폴더 묶기·다시 켜기·끄기와 프로젝트 기본의 걸음 화면(이슈 #20028) — 폴더 찾기, 확인, 끄기 확인, 프로젝트의 기본 저장소
고르기와 그 길들의 몸통.

무엇이 되고 무엇이 도는지는 `repo_add` 의 사전에서 온다. 확인 화면의 「사람 없이 도는 일」과 「남는 일」은 `preview()["judged"]`,
곧 `repo_state.judge` 의 답을 옮긴 것이라 여기서 조건을 더 재지 않는다.

걸음 하나가 `section[data-repo-step]` 하나다. 제 머리(뒤로, 제목, 닫기)를 품어서 오른쪽 판, 폰 시트, 스크립트 없는 온전한 쪽에 같은
HTML 이 선다. 스크립트는 `web/repos.js` 다. 걸음을 바꾸는 폼은 `data-repo-go`, 앞 걸음으로 가는 것은 `data-repo-back`, 사람 없이 도는
일의 끝은 `data-repo-end`, 돌아갈 행의 `data-key` 는 `data-repo-row`(더하기는 빈 글)다. 라디오를 누르면 바로 보내는 폼은 `data-repo-now` 다
(스크립트가 없으면 단추로 보낸다). 확인 칸은 열린 채 나간다 — 목록 끝을 볼 때까지 잠그는 것은 스크립트이고(결정 15), 스크립트가 없어도 확인
없이는 서버가 안 받는다.

사외 길은 더하기·묶기·켜기의 모든 걸음이 403 이다(찾기와 미리 보기도 — `repo_add` 의 그 둘은 스스로 막지 않는다). 끄기와 프로젝트 기본은
된다(`OUTSIDE_OK`).
결정 번호와 8.n절은 `specs/2026-12-07-repos-screen-mockups/decisions.md`.
"""
import datetime as _dt
import time
import traceback

import config
import repo_add
import repo_pick
import repo_state
import repos
import repos_page as page
import tracker
import ui

WRITES = {"/repos/add": "add", "/repos/bind": "bind", "/repos/enable": "enable"}
DISABLE_PATH, DEFAULT_PATH = "/repos/disable", "/repos/default"
OUTSIDE_OK = (page.OFF_PATH, DISABLE_PATH, page.PROJECT_PATH, DEFAULT_PATH)      # 사외 길에서도 받는 것(결정 48)
PATHS = (page.FIND_PATH, page.PREVIEW_PATH, *WRITES, *OUTSIDE_OK)
# 동작마다의 낱말 — (제목 끝, 「…면」, 「…지 않았다」, 「…한 뒤」, 단추, 보낸 동안, 못 할 때)
_WORDS = {"add": ("더하기", "더하면", "더하지", "더한", "더하기", "더하는 중", "더할 수 없다"),
          "bind": ("폴더 묶기", "묶으면", "묶지", "묶은", "이 폴더로 묶기", "묶는 중", "묶을 수 없다"),
          "enable": ("다시 켜기", "켜면", "켜지", "켠", "다시 켜기", "켜는 중", "켤 수 없다")}


# ── 조각 ─────────────────────────────────────────────────────────────

def _row(key):
    return f"repo-{key}" if key else ""


def _step(kind, title, body, *, row="", back=""):
    """걸음 하나. `row` 는 이 걸음이 딸린 행의 `data-key`(더하기면 빈 글), `back` 은 뒤로 단추의 HTML."""
    close = (f'<a class="rs-ib sclose" href="{ui.url(page.PATH)}" aria-label="닫기" title="닫기">{ui.icon("close")}</a>')
    return (f'<section class="rs-k rs-step" data-repo-step="{kind}" data-repo-row="{ui.esc(row)}">'
            f'<div class="rs-top shead">{back}<h2 tabindex="-1">{ui.esc(title)}</h2>{close}</div>{body}</section>')


def _back_row(row):
    return (f'<a class="rs-ib" href="{ui.url(page.PATH)}#{ui.esc(row)}" data-repo-back aria-label="뒤로" title="뒤로">'
            f'{ui.icon("arrow_back")}</a>')


def _back_find(token, bind, typed):
    """확인에서 폴더 찾기로 — 경로를 적어 찾은 것이면 적은 글을 들고 돌아간다."""
    fields = {**({"bind": bind} if bind else {}), **({"path": typed} if typed else {})}
    return page.go_form(page.FIND_PATH, token, fields, '<button type="submit" class="rs-ib" data-repo-back aria-label="뒤로" '
                        f'title="뒤로">{ui.icon("arrow_back")}</button>')


def _box(kind, title, *lines, raw=""):
    return page._fix_box(repo_state._fix(kind, title, lines, raw=raw))


def _say(err):
    return page.SAY.replace("></p>", f">{ui.esc(err)}</p>")


def _points(rows):
    """아이콘 줄 — `[(아이콘, 색), HTML]`."""
    return '<ul class="rs-says">' + "".join(f"<li>{page._ic(pair)}<div>{html}</div></li>" for pair, html in rows) + "</ul>"


def _foot(button, sending, *, cls, agree="", locked="", checked=False, err=""):
    """바닥 칸 — 확인 칸(글이 있을 때)과 단추. `locked` 는 목록을 다 보기 전에 스크립트가 대신 세우는 글."""
    box = "" if not agree else (
        f'<label class="rs-agree"><input type="checkbox" name="agree" value="1" required{" checked" if checked else ""}>'
        f'<span class="rs-yes">{ui.esc(agree)}</span>' + (f'<span class="rs-lock">{ui.esc(locked)}</span>' if locked else "") + "</label>")
    return (f'<div class="rs-foot">{box}{_say(err)}<button type="submit" class="rs-btn {cls} rs-wide">'
            f"{page.waiting(ui.esc(button), sending)}</button></div>")


# ── 폴더 찾기 ────────────────────────────────────────────────────────

def _found(g, token, bind, typed=False):
    """찾은 폴더 한 줄 — 되면 누르는 단추, 안 되면 까닭(8.3절)과 선언 검사 원문. 선언이 아예 없으면 원문도 같은 말이라 안 붙인다."""
    if not g["ok"]:
        raw = (f'<details class="rs-raw"><summary>검사 결과 원문</summary><code class="rs-cmd">{ui.esc(g["raw"])}</code></details>'
               if g["raw"] and not g["raw"].startswith(g["why"]) else "")
        tail = g["why"] + (f" · {g['github']}" if g["github"] else "")
        return f'<li><div class="rs-fr"><div><b>{ui.esc(g["dir"] or "경로")}</b><span class="rs-tail">{ui.esc(tail)}</span></div></div>{raw}</li>'
    word = f'<b class="rs-c-ok">{"묶을" if bind else "더할"} 수 있음</b> · {ui.esc(g["github"])}'
    fields = {"kind": "bind" if bind else "add", "path": g["path"], **({"key": bind} if bind else {}), **({"typed": "1"} if typed else {})}
    return f'<li>{page.go_row(page.PREVIEW_PATH, token, fields, g["dir"], word, page.FETCHING)}</li>'


def find_html(token, *, name, bind, parents, found, path=None, one=None):
    """폴더 찾기 걸음. `bind` 면 그 저장소(`name`)의 폴더를 고르는 것이다. `path` 는 적은 경로(안 찾았으면 None), `one` 은 그 결과."""
    where = ", ".join(parents)
    if not parents:
        body = page._note("등록된 폴더가 없어 찾아볼 자리를 모른다. 경로를 적는다.")
    elif found:
        body = (page._note(f"등록된 폴더 옆({where})에서 찾은 폴더다.")
                + f'<ul class="rs-rows">{"".join(_found(g, token, bind) for g in found)}</ul>')
    else:
        what = "이 저장소를 내려받은 폴더가" if bind else "더할 폴더가"
        body = page._note(f"등록된 폴더 옆({where})에는 {what} 없다. 아래에 경로를 적는다.")
    body += page.go_form(page.FIND_PATH, token, {"bind": bind} if bind else {}, (
        '<div class="rs-field"><div class="rs-inl"><label class="rs-lb"><span>다른 폴더 경로</span>'
        f'<input type="text" name="path" value="{ui.esc(path or "")}" placeholder="~/work/폴더" autocapitalize="off" autocomplete="off"'
        f' spellcheck="false"></label><button type="submit" class="rs-btn">{page.waiting("찾기", "찾는 중")}</button></div>'
        '<span class="rs-tail">이 PC 에 이미 내려받은 폴더여야 한다.</span></div>'))
    if one:
        body += f'<ul class="rs-rows" role="status" tabindex="-1" data-repo-one>{_found(one, token, bind, typed=True)}</ul>'
    body += page.SAY
    if not bind:
        body += '<div class="rs-folds">' + page._fold("머지 전에 시험을 돌리려면", page._note(
            "선언 파일이 없어도 더할 수 있다. 그때는 기본 브랜치로 시험(게이트) 없이 머지한다. 시험을 돌리려면 PC 에서 아래 다섯 줄을 "
            ".watchdog/repo.toml 로 기본 브랜치에 올린다. base 는 기본 브랜치 이름, cmd 는 머지 전에 돌릴 시험 명령이다.")
            + f'<code class="rs-cmd">{ui.esc(repos.MIN_MANIFEST.strip())}</code>'
            f'<div class="rs-btns rs-last">{page.new_link("", "manifest", page.PC_LABEL)}</div>') + "</div>"
    return _step("find", f"{name} 폴더 고르기" if bind else "저장소 더하기", body, row=_row(bind), back=_back_row(_row(bind)) if bind else "")


# ── 확인 ─────────────────────────────────────────────────────────────

def _left(fixes):
    """마친 뒤 남는 일 — 판정의 손볼 것 그대로."""
    return _points([(page.STATE[page._FIX[f["kind"]]], f'<b>{ui.esc(f["title"])}</b><span class="rs-tail">{ui.esc(" ".join(f["lines"]))}</span>'
                     + (f'<code class="rs-cmd">{ui.esc(f["cmd"])}</code>' if f["cmd"] else "")) for f in fixes])


def _key_field(p, key, err):
    """키 칸 — `key` 는 사람이 적은 것(없으면 제안). 못 쓰는 까닭이 있으면 칸 아래에 붙는다."""
    why = p["key_why"] or (err if err == repo_add.KEY_TEXT else "")
    bad, mark = (f'<span class="rs-bad" role="alert">{ui.esc(why)}</span>', ' aria-invalid="true"') if why else ("", "")
    return ('<div class="rs-field"><label class="rs-lb"><span>키</span><input type="text" name="key" maxlength="64" '
            f'value="{ui.esc(key)}" autocapitalize="off" autocomplete="off" spellcheck="false"{mark}></label>'
            f'{bad}<span class="rs-tail">이슈와 머지 기록이 이 키로 남아 나중에 못 바꾼다. 영문, 숫자, 하이픈 2~32자.</span></div>'), bool(why)


def confirm_html(token, p, *, name="", typed=False, key=None, err="", moved=False, agreed=False, now=None):
    """확인 걸음. `p` 는 `repo_add.preview` 의 사전, `name` 은 그 `ok` 가 거짓일 때의 이름이다. `key` 는 사람이 적은 키(안 적었으면 None),
    `err` 는 쓰기가 거절된 까닭, `moved` 면 본 뒤 바뀌어 다시 묻는 것이다(결정 53). `agreed` 는 같은 목록을 이미 확인한 것."""
    kind, now = p["kind"], now or _dt.datetime.now()
    title, when, undone, after, button, sending, cannot = _WORDS[kind]
    own = "" if kind == "add" else p["key"]
    back = _back_row(_row(own)) if kind == "enable" else _back_find(token, own, p["path"] if typed else "")
    again = {"kind": kind, "path": p["path"], "key": (p["key"] if key is None else key), **({"typed": "1"} if typed else {})}
    if not p["ok"]:
        body = _box("bad", cannot, p["why"], raw=p["raw"]) + page.go_form(page.PREVIEW_PATH, token, again, (
            f'<div class="rs-btns"><button type="submit" class="rs-btn">{page.waiting("다시 읽기", page.FETCHING)}</button></div>{page.SAY}'))
        return _step(kind, f"{name or '폴더'} {title}", body, row=_row(own), back=back)
    j, n = p["judged"], len(p["judged"]["auto"])
    body, key_bad = "", False
    if moved:
        body += _box("fix", err, f"아무것도 {undone} 않았다. 아래는 지금 다시 읽은 목록이다. 다시 보고 확인한다.")
    if not p["net"]:
        body += page._note(page._held_text(p["held_at"], now))
    if kind == "enable":
        body += page._note("켜면 아래 일이 다시 사람 없이 돈다. 꺼진 동안 실패한 머지 요청은 머지 큐에서 다시 올려야 한다.")
    elif p["off"]:
        body += page._note("꺼져 있어 묶어도 아직 돌지 않는다. 다시 켜면 아래 일이 돈다.")
        when = "다시 켜면"
    if p["default"]:
        body += _box("fix", "전체 기본 저장소다", f"{when} 저장소를 안 고른 이슈의 세션과 관제소의 배치 세션도 이 폴더에서 사람 없이 뜬다.")
    if kind == "add":
        field, key_bad = _key_field(p, again["key"], err)
        body += field
    read = (f"{p['base']} 커밋 {p['sha'][:7]} 에 선언 파일이 없어 시험(게이트) 없이 머지한다." if p.get("absent")
            else f"{p['base']} 커밋 {p['sha'][:7]} 의 선언 파일에서 읽었다.")
    body += (f'<h3 class="rs-sub">{when} 사람 없이 도는 일 {n}</h3>{page.auto_list(j["auto"])}<span data-repo-end></span>'
             + page._note(read))
    if j["fixes"]:
        body += f'<div class="rs-line"></div><h3 class="rs-sub">{after} 뒤 남는 일 {len(j["fixes"])}</h3>{_left(j["fixes"])}'
    body += page.kv((("화면 이름", j["name"]), (repos.origin_word(p["github"]), p["github"]), ("기본 브랜치", p["base"]), ("이 PC 의 폴더", p["path"]),
                     ("소속", "팀 저장소" if j["team"] else "개인 저장소")))
    own_too = "와 안 고른 이슈, 배치 세션이" if p["default"] else "가"
    body += _foot(button, sending, cls="rs-pri", checked=agreed and not moved, err="" if moved or key_bad else err,
                  locked=f"일 {n}개를 끝까지 내려 보면 켤 수 있다",
                  agree=f"일 {n}개{own_too} 이 PC 에서 사람 없이 돌아도 된다. 앞으로 {p['base']} 에 머지되는 선언이 바뀌면 묻지 않고 따라 바뀌는 것도 안다.")
    fields = {"path": p["path"], "seal": p["seal"], **({"typed": "1"} if typed else {}), **({"key": own} if own else {})}
    return _step(kind, f"{j['name']} {title}", page.go_form(f"/repos/{kind}", token, fields, body), row=_row(own), back=back)


# ── 끄기 ─────────────────────────────────────────────────────────────

def off_html(token, f, *, err=""):
    """끄기 확인(8.4절) — `f` 는 `repo_add.off_facts`. 지금 코드가 하는 것만 말한다."""
    out, name, stop, keep, row = page.outside(), f["name"], page.STATE["off"], page.FACT["ok"], _row(f["key"])
    if not f["enabled"]:
        return _step("off", f"{name} 끄기", page._note("이미 꺼져 있다."), row=row, back=_back_row(row))
    body = ""
    if out:
        body += _box("fix", "여기서는 다시 켤 수 없다", "사외에서 연 화면이다. 끄면 사내 화면에서만 다시 켤 수 있다.")
    if f["default"]:
        body += _box("fix", "전체 기본 저장소다", "저장소를 안 고른 일이 모두 이 폴더에서 뜬다. " + (
            f"설정에 기본 저장소를 적지 않아, 끄면 {f['next']} 쪽으로 옮겨 간다." if f["next"] else "끄면 관제소가 맡은 일 대부분이 선다."))
    held = ([f"열린 이슈 {f['open']}건"] if f["open"] else []) + (
        [f"저장소를 안 고른 이슈 {f['unpicked']}건"] if f["unpicked"] and not f["next"] else [])
    stops = ["새 세션이 안 뜬다." + (f" {', '.join(held)}이 여기 걸린다." if held else "")]
    if f["next"]:
        stops.append(f"배치 세션은 {f['next']} 폴더에서 뜬다. 저장소를 안 고른 이슈도 관제소를 다시 켜면 그리로 간다.")
    elif f["default"]:
        stops.append("배치 push 처럼 기본 저장소 폴더에서 뜨는 배치 세션도 모두 안 뜬다.")
    stops.append("새 머지 요청을 받지 않는다." + (
        f" 기다리는 {f['waiting']}건은 차례가 오면 실패로 끝나고, 다시 켜도 저절로 돌아오지 않는다." if f["waiting"] else ""))
    if f["running"]:
        stops.append(f"시험 중인 {f['running']}건은 통과하면 머지까지 간다. 그 뒤의 push 와 배포는 하지 않는다.")
    stops.append(("이 저장소의 " if f["default"] else "") + "주기 작업과 머지 뒤 작업이 안 돌고, 코드 화면에서 빠진다.")
    keeps = ["이미 도는 세션과 이미 시작한 작업" + (", 배치 push 세션" if f["batch"] else ""),
             "폴더, 이슈, 머지 기록" + ("" if out else ". 다시 켤 수 있다")]
    body += (f'<h3 class="rs-sub">끄면</h3>{_points([(stop, ui.esc(x)) for x in stops])}'
             f'<h3 class="rs-sub">그대로인 것</h3>{_points([(keep, ui.esc(x)) for x in keeps])}')
    if f["team"]:
        body += page._note("팀 저장소라 팀 서버가 이 저장소 정보를 다시 보내면 서버 값으로 돌아간다. 계속 끄려면 팀 포털에서 끈다.")
    body += _foot(f"{name} 끄기", "끄는 중", cls="rs-dan", err=err,
                  agree=f"안 고른 이슈와 배치 세션이 {f['next']} 쪽으로 옮겨 가는 것을 안다" if f["next"]
                  else "안 고른 이슈와 배치 세션까지 서는 것을 안다" if f["default"] else "")
    return _step("off", f"{name} 끄기", page.go_form(DISABLE_PATH, token, {"key": f["key"]}, body), row=row, back=_back_row(row))


# ── 프로젝트 기본 ─────────────────────────────────────────────────────

def project_html(token, project, judged, default, *, err=""):
    """프로젝트의 기본 저장소 고르기(결정 23·28·37) — `project` 는 `tracker.project_get` 의 행, `default` 는 전체 기본의 키. 이 값은 이
    콘솔의 것이라 팀 프로젝트여도 팀 서버로 안 간다."""
    base = next((j for j in judged if j["key"] == default), None)
    stop = repo_pick.blocked({"key": default, "repo": base})
    picks = repo_pick.options(judged, project["default_repo"], tails={j["key"]: "팀 저장소" for j in judged if j["team"]}, none_name="정하지 않음",
                              none=page.follow(base["name"] if base else default) + (f" · {stop}" if stop else ""))
    body = page.go_form(DEFAULT_PATH, token, {"project": project["key"]}, (
        f'{_say(err)}{picks}<button type="submit" class="rk-btn rk-save">{page.waiting("이 저장소로 정하기", "저장하는 중")}</button>'),
        attrs=' class="rk-form" data-repo-now')
    return _step("project", f"{project['name']} 기본 저장소", body, row=page.UNPICKED, back=_back_row(page.UNPICKED))


# ── 길 ───────────────────────────────────────────────────────────────

def _read(fn):
    conn = tracker.connect()
    try:
        conn.execute("PRAGMA query_only=1")
        return fn(conn)
    finally:
        conn.close()


def _shown(code, html, error=""):
    return code, {"ok": code == 200, "step": html, "error": error}


def _done(row, token, say, *, show=False):
    """쓰기를 마쳤다 — 다시 그린 본문과 알림(`say` 가 새 판정 목록에서 짓는다). `row` 는 그 일이 딸린 행이고 `show` 면 화면이 그 판을 연다."""
    at = time.time_ns() // 1000
    try:
        judged, body = page.content(token)
    except Exception:  # noqa: BLE001 — 쓰기는 이미 끝났다. 「하지 못했다」고 하면 사람이 또 누른다
        traceback.print_exc()
        return 500, {"ok": False, "head": "화면을 다시 그리지 못했다", "error": "저장은 됐다. 화면만 다시 그리지 못했으니 저장소 화면을 새로 연다"}
    return 200, {"ok": True, "row": row, "at": at, "list": body, "open": show, "toast": say(judged)}


def _repo_done(kind, key, token):
    return _done(_row(key), token, lambda judged: _told(kind, next(x for x in judged if x["key"] == key)), show=kind == "add")


def _told(kind, j):
    who = repo_state.josa(j["name"], "을", "를")
    if kind == "add":
        return f"{who} 더했다" + ("" if not j["fixes"] else ". 세션을 띄우려면 폴더 신뢰가 남았다" if not j["can_launch"]
                                 else f". 남은 일 {len(j['fixes'])}")
    if kind == "bind":
        return f"{who} {j['path']} 에 묶었다" + ("" if j["enabled"] else ". 다시 켜야 일이 돈다")
    if kind == "enable":
        return f"{who} 다시 켰다"
    return f"{who} 껐다. " + ("사내 화면에서 다시 켤 수 있다" if page.outside() else "다시 켜려면 행을 누른다")


def _find(form, token):
    bind, path = repos._form(form, "bind"), repos._form(form, "path") if "path" in form else None

    def read(conn):
        return {"name": repos.names(conn).get(bind, ""), "found": repo_add.find(conn, bind), "parents": repo_add.parents(conn),
                "one": None if path is None else repo_add.look(conn, path, bind)}
    return _shown(200, find_html(token, bind=bind, path=path, **_read(read)))


def _name(p):
    return p["dir"] if p["kind"] == "add" else _read(repos.names).get(p["key"], p["key"])


def _preview(form, token):
    kind, key, typed = (repos._form(form, x) for x in ("kind", "key", "typed"))
    if kind not in _WORDS:
        raise repo_add.Refused(f"모르는 동작: {kind}")
    p = repo_add.preview(tracker.connect, kind=kind, path=repos._form(form, "path"), key=key)
    return _shown(200, confirm_html(token, p, name="" if p["ok"] else _name(p), typed=bool(typed)))


def _write(kind, form, token):
    path, key, seal, agree, typed = (repos._form(form, x) for x in ("path", "key", "seal", "agree", "typed"))
    code, got = repo_add.commit(tracker.connect, kind=kind, path=path, key=key, seal=seal, agree=agree)
    if code == 200:
        return _repo_done(kind, got["key"], token)
    p = got["preview"]
    if p is None:
        return code, {"ok": False, "error": got["why"]}
    return _shown(code, confirm_html(token, p, name="" if p["ok"] else _name(p), typed=bool(typed), key=key, err=got["why"],
                                     moved=code == 409, agreed=agree == "1"), got["why"])


def _off(path, form, token):
    key, err = repos._form(form, "key"), ""
    if path == DISABLE_PATH:
        conn = tracker.connect()
        try:
            code, got = repo_add.turn_off(conn, key, repos._form(form, "agree"))
        finally:
            conn.close()
        if code == 200:
            return _repo_done("off", key, token)
        err = got["why"]
    html = off_html(token, _read(lambda c: repo_add.off_facts(c, key)), err=err)
    return _shown(400 if err else 200, html, err)


def _chosen(project, key, judged):
    """프로젝트 기본을 정했거나 푼 알림."""
    if key:
        name = next(j["name"] for j in judged if j["key"] == key)
        return f"{project['name']} 기본을 {repo_state.josa(name, '으로', '로')} 정했다"
    return f"{project['name']} 기본을 풀었다. " + page.follow(next((j["name"] for j in judged if j["default"]), ""))


def _project(path, form, token):
    """프로젝트 기본 — 고르기 걸음(쓰지 않는다)과 쓰기. 못 고르는 저장소면 까닭을 단 같은 걸음이 다시 선다."""
    def read(conn):
        project = tracker.project_get(conn, repos._form(form, "project"))
        if project is None:
            raise repo_add.Refused(f"없는 프로젝트: {repos._form(form, 'project')}")
        return project
    project, key, code, err = _read(read), repos._form(form, "key"), 200, ""
    if path == DEFAULT_PATH and "key" not in form:          # 빈 글은 「정하지 않음」이고 칸이 없는 것은 안 고른 것이다
        code, err = 400, "저장소를 고르지 않았다. 아무것도 바꾸지 않았다"
    elif path == DEFAULT_PATH:
        conn = tracker.connect()
        try:
            changed = repos.pick_default(conn, project["key"], key)
        except repos.PickRefused as e:
            code, err = e.code, repo_pick.refusal_text(e, "아무것도 바꾸지 않았다")
        except ValueError as e:                             # 그새 지워진 프로젝트
            raise repo_add.Refused(str(e)) from None
        finally:
            conn.close()
        if not err:
            config.repos_reload()
            return _done(page.UNPICKED, token, lambda judged: _chosen(project, key, judged) if changed else "", show=True)
    project, facts = _read(lambda conn: (read(conn), repo_state.collect(conn)))
    html = project_html(token, project, [repo_state.judge(k, facts) for k in facts["repos"]], facts["default"], err=err)
    return _shown(code, html, err)


def handle(path, form, token):
    """`PATHS` 의 POST 하나 → `(HTTP 코드, 사전)`. 토큰은 부른 쪽이 쟀다.

    걸음이면 `step`(그 걸음의 HTML)이 있고 `ok` 는 그것이 사람이 청한 걸음인가(거절해 다시 보이는 것이면 거짓과 `error`)다. 쓰기가 되면
    `row`(그 일이 딸린 행의 `data-key`)·`list`(다시 그린 본문)·`at`·`toast`·`open`(그 행의 판을 연다). 그 밖의 거절은 `error` 뿐이다."""
    if path not in OUTSIDE_OK and (why := repos.outside_refusal(WRITES.get(path, "add"))):
        return 403, {"ok": False, "error": why}
    try:
        if path in (page.OFF_PATH, DISABLE_PATH):
            return _off(path, form, token)
        if path in (page.PROJECT_PATH, DEFAULT_PATH):
            return _project(path, form, token)
        if path == page.FIND_PATH:
            return _find(form, token)
        return _preview(form, token) if path == page.PREVIEW_PATH else _write(WRITES[path], form, token)
    except repo_add.Refused as e:
        return 400, {"ok": False, "error": str(e)}


def render_page(obj):
    """스크립트 없이 온 요청의 답 — 그 걸음 하나가 온전한 쪽이다."""
    body = obj.get("step") or _step("error", obj.get("head") or "하지 못했다", _box("bad", obj["error"]))
    return page.shell(f'<div class="rs-page">{body}</div>')
