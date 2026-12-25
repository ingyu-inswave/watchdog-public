"""「규칙」 화면 `/rules` — 보는 저장소에서 뜬 세션에 무엇이 실리고 어디가 고장 났는지(이슈 #20293 판 1·2).

읽기만 한다. 재기는 `rules.measure` 하나가 하고(`rules.cached` 로 캐시를 거친다) 이 모듈은 그 결과 사전을 HTML 로 옮기기만
한다 — 파일을 바꾸지 않고 DB 에 쓰지 않는다. 문제 줄·파일 줄의 판(`rowpanel`)은 증거(문제 줄), 「맡김」 줄, 파일 정보,
「보기」·「code-server 에서 열기」 줄과 주 동작 칸의 맡기기 폼(세션에게 고치라고 맡기는 글 칸과 단추, 판 2)을 싣는다. 폼은
`POST /rules/fix`(`rules_fix.handle_post`)로 가고, 10초 유예·빈 글 끄기·보낸 뒤 카드는 `web/rules.js` 몫이다. 폼의 표지 경로와
「맡김」 짝 열쇠, 이슈 저장소·제목 귀띔은 서버와 같은 `rules_fix` 함수(`fixpath`·`row_fixpath`·`find`·`owner_for`·
`fix_title`·`audit_target`)로 짓는다 — 둘이 갈리면 맡긴 이슈가 화면에 안 붙는다.

본문 차례: 맨 위 잰 시각 줄 → 문제(보는 저장소 몫, 접힌 공통 몫) → 실리는 규칙(실리는 차례대로 겹). 「전체」 범위는 저장소마다
한 줄이고, 「저장소 없음」·「안 정함」은 공통 몫과 스킬만이다. 조각 `/rules/list` 와 화면이 같은 본문(`render_body`)을 쓴다 —
뿌리는 `<div class="ru" data-ru-list>` 하나이고 다시 재는 중이면 뿌리가 조각을 다시 받는다(`data-refetch`, SWR).

행 열쇠(`data-key`): 문제 `p-<문제 id>`, 파일 `f-<겹 id>-<실린 자리>`(묶음 안은 `n-<실린 자리>`), 묶음 머리 `near-…`·
`orphan-…`, 공통 몫 접이 `common`, 숨은 입구 줄 `entry-add`·`entry-audit`·`entry-orphan-<폴더 해시>`(도구 줄·묶음의 `data-ru-open` 이 연다). 같은 줄에 같은 끊긴 대상이 두 번이면 문제 id 가 겹치므로 열쇠는 한 화면에서 늘 새로 짓는다
(`_Keys`). 판단 번호와 글은 `specs/2026-12-11-rules-view-20293-mockups/decisions.md` 가 정본이고 꼴은 같은 폴더 `proto.html`·
`work/app.css` 를 옮겼다.
"""
import hashlib
import os
import re
import urllib.parse

import codeopen
import defaults
import rowpanel
import rules
import rules_fix
import scope
import ui

PATH = "/rules"
LIST_PATH = "/rules/list"
TITLE = "규칙"

ICON = {"fix": "report_problem", "look": "warning"}
OK_ICON = "check_circle_outline"
# 저장소 몫 오류 세 갈래의 다음 동작(판단 29) — 등록 경로가 없으면 저장소 화면, 권한·git 은 다시 재기
_NEXT = {"nopath": ("source", "저장소 화면에서 경로 보기"), "perm": ("refresh", "다시 읽기"), "git": ("refresh", "다시 읽기")}
_UNIT_NOTE = "Claude Code 가 읽기 한도를 세는 방식(UTF-16)으로 센 글자 수"
_GROUPED = ("near", "orphan")         # 펼침 묶음으로 서는 문제(살필 것을 종류마다 한 줄로, 판단 7)
_FOLDED = ("sub", "linked")           # 문제 있는 줄만 펴고 나머지를 한 줄로 접는 겹(판단 11)
# 폰 ＋ 판 「이 화면」(`ui.page(acts=…)`, 판단 49) — 다섯 칸. 대상은 도구 줄의 다시 읽기 링크, 숨은 「파일 거르기」 단추, 도구 줄의
# 「규칙 추가」·「점검 맡기기」 단추(뿌리 밖이라 범위가 바뀌어도 늘 하나다), 폰 머리 보는 저장소 이름표다. 아이콘 열은
# `icon_scan._constant_icons` 가 이 표에서 읽는다.
ACTS = (("refresh", "다시 읽기", "refresh", "refresh"), ("filter", "파일 필터", "filter_list", "filter"),
        ("add", "규칙 추가", "add", "add"), ("audit", "점검 맡기기", "fact_check", "audit"), ui.SCOPE_ACT)


class _Fix:
    """한 화면의 맡기기 재료 — 재기 결과, 토큰, 범위 낱말(폼의 `repo`), 「맡김」 표지(`rules_fix.marks`), 설정 「띄운다」,
    재기 기준(미리 채우는 글의 메모리 목차 목표 %)."""

    def __init__(self, got, token, marks, launch, lim):
        self.got, self.token, self.launch = got, token or "", bool(launch)
        self.marks = marks or {"open": {}, "done": {}}
        self.lim = lim or {"target": defaults.factory("rules")["rules.memory_index_target"]}
        self.word = scope.word_of(got.get("scope")) or ""


class _Keys:
    """한 화면의 행 열쇠 — 겹치면 뒤에 `~2`·`~3` 을 단다(같은 문제 id 가 둘 나와도 조각이 행을 다시 찾을 수 있게).
    `fx` 는 같은 화면의 맡기기 재료(`_Fix`)다 — 행을 그리는 함수가 모두 이 열쇠 묶음을 받으므로 함께 싣는다."""

    def __init__(self, fx=None):
        self.seen = {}
        self.fx = fx

    def nth(self, key):
        self.seen[key] = self.seen.get(key, 0) + 1
        return self.seen[key]

    def take(self, key):
        n = self.nth(key)
        return key if n == 1 else f"{key}~{n}"


def _stamp(at):
    """`"2026-12-11T13:44"` → `"12-11 13:44"`."""
    at = at or ""
    return f"{at[5:10]} {at[11:16]}".strip()


def _ic(st):
    return f'<span class="ru-{st}">{ui.icon(ICON[st])}</span>'


def _home_path(path):
    """`~/…` 를 재기 홈(`rules.paths()["home"]`, 시험이 env 로 돌린다)으로 편다."""
    home = rules.paths()["home"]
    return home + path[1:] if path == "~" or path.startswith("~/") else path


def _sec(title, tail_html, *, tail_phone=None):
    """구획 머리(32px) — 오른쪽 꼬리. `tail_phone` 을 주면 두 글을 싣고 CSS 가 폭에 따라 하나를 보인다(판단 50)."""
    if tail_phone is not None:
        tail_html = f'<span class="ru-rd">{tail_html}</span><span class="ru-rp">{tail_phone}</span>'
    return f'<div class="ru-sec"><h2>{ui.esc(title)}</h2><span class="ru-rt">{tail_html}</span></div>'


def _counts(fix, look):
    return f"고칠 것 {int(fix)} · 살필 것 {int(look)}"


# ── 맡기기 폼(판 2) ──────────────────────────────────────────────────

def _to_line(to_name, title_hint, launch):
    """「맡기기」 위 한 줄(판단 19) — 이슈가 생길 저장소와 제목, 설정이 「띄운다」면 세션이 뜬다는 말까지. 저장소 이름은
    `data-ru-toname` 칸이라 자리 고르개가 바뀌면 `web/rules.js` 가 그 칸만 바꾼다."""
    if not to_name:
        return '<p class="ru-to" data-ru-to>이슈를 둘 저장소를 몰라 맡길 수 없다</p>'
    return (f'<p class="ru-to" data-ru-to><span data-ru-toname>{ui.esc(to_name)}</span> 에 이슈 「{ui.esc(title_hint)}」가 생긴다'
            f'{" — 세션이 뜬다" if launch else ""}</p>')


def _short(text):
    """긴 이름을 줄인 해시 — 경로와 문제로 짓는 열쇠가 저장소와 속성에 길게 서지 않게."""
    return hashlib.sha1(text.encode("utf-8", "surrogateescape")).hexdigest()[:12]


def _draft_name(word, row_key, kind, path, problem, target, nth=1):
    """맡기기 폼의 초안 이름(이슈 #20683) — 맡길 대상(경로와 문제, 끊긴 링크면 그 대상)으로 짓는다. 줄 열쇠에는 순번과 행 번호가 들어 앞 문제가
    풀리면 다른 문제가 그 이름을 물려받는다. 한 파일이 같은 대상을 두 번 가리키면 그 안의 차례(`nth`)를 붙인다. 경로가 없는 입구
    줄(`entry-add`·`entry-audit`)은 범위마다 하나라 줄 열쇠를 쓴다. 다른 저장소로 옮겼을 때 글이 따라가지 않게 범위를 앞에 둔다."""
    what = f"{problem or kind}:{path}" + (f":{target}" if target else "") + (f"~{nth}" if nth > 1 else "") if path else row_key
    return f"rule:{word}:" + (what if len(what) <= 120 else f"{problem or kind}:{_short(what)}")


def _fix_form(token, word, *, kind, to_name, title_hint, launch=True, path="", problem="", text="", row_key="", extra="",
              target="", nth=1, label="세션에게 보낼 글"):
    """맡기기 폼 하나(주 동작 칸) — 글이 비면 단추가 꺼진다(판단 56). 이슈를 둘 저장소를 모르면 늘 꺼진다(눌러서 거절받는
    단추는 사람을 속인다, 설계 빈 곳 17). 보내기는 web/rules.js 가 10초 유예로(판단 20)."""
    draft = _draft_name(word, row_key, kind, path, problem, target, nth)
    off = "" if text.strip() and to_name else " disabled"
    hint = "" if off and to_name and not text.strip() else " hidden"
    hid = "".join(f'<input type="hidden" name="{n}" value="{ui.esc(v)}">'
                  for n, v in (("token", token), ("kind", kind), ("repo", word), ("path", path), ("problem", problem)))
    return (f'<form class="ru-form" method="post" action="{ui.esc(ui.addr(rules_fix.PATH))}" data-ru-fix'
            f' data-row-key="{ui.esc(row_key)}" data-draft="{ui.esc(draft)}">{hid}{extra}{_to_line(to_name, title_hint, launch)}'
            f'<label class="ru-lab">{ui.esc(label)}<textarea name="text" rows="4" data-wd-compose>{ui.esc(text)}</textarea></label>'
            f'<div class="ru-go"><button type="submit" class="btn sm" data-ru-go{off}>{ui.icon("tools_wrench")}맡기기</button>'
            f'<span class="ru-m" data-ru-empty{hint}>글을 적으면 켜진다</span>'
            f'<kbd class="ru-kbd">Ctrl+Enter</kbd></div></form>')


def _issue_loc(iid):
    import issues
    return issues.detail_loc(int(iid), PATH)


def _mark_html(fx, key):
    """「맡김」(판단 21, 설계 빈 곳 8·9) — `(꼬리 끝 알약, 판 줄)`. `key` 는 `(표지 경로, 종류)` — 문제 줄은
    `(fixpath(p), p["kind"])`, 파일 줄은 `(row_fixpath(row), "" | "near")` 로 서버 표지와 같은 짝을 쓴다. 열린 표지는
    「#N 에 맡겨 두었다」, 닫힌 표지는 「같은 문제를 고친 이슈」 최근 셋(번호 큰 차례)."""
    iid = fx.marks["open"].get(key)
    done = sorted(fx.marks["done"].get(key) or (), reverse=True)[:3]
    said = ""
    if iid:
        said += f'<p class="ru-ml"><a href="{ui.esc(ui.addr(_issue_loc(iid)))}">#{int(iid)} 에 맡겨 두었다</a></p>'
    if done:
        said += ('<p class="ru-ml">같은 문제를 고친 이슈 — '
                 + " · ".join(f'<a href="{ui.esc(ui.addr(_issue_loc(n)))}">#{int(n)}</a>' for n in done) + "</p>")
    return ('<span class="ru-mark">맡김</span>' if iid else ""), said


def _owned(fx, path, problem):
    """서버와 같은 길로 맡길 대상을 찾는다 — `(몫, 문제, 줄, 주인)`, 재기에서 못 찾거나 주인을 모르면 None(폼 없음)."""
    hit = rules_fix.find(fx.got, path, problem) if path else None
    if not hit:
        return None
    part, p, row = hit
    owner = rules_fix.owner_for(fx.got, part, p, row)
    return None if owner is None else (part, p, row, owner)


def _problem_fix(fx, p, row_key, nth=1):
    """문제 줄(과 목차 밖 메모리 묶음)의 맡기기 폼 — 표지 경로 `fixpath(p)`, 종류 `p["kind"]`, 글은 `rules_fix.prefill`.
    글은 이 줄의 문제 `p` 로 짓는다 — `find` 는 같은 (경로, 종류)의 첫 문제를 내므로(한 파일에 끊긴 링크 둘이면 첫째) 그 `q` 로
    지으면 둘째 줄 글 칸이 첫째 링크를 말한다. 몫·줄·주인은 경로가 같아 `q` 의 것과 같다."""
    path = rules_fix.fixpath(p)
    got = _owned(fx, path, p["kind"])
    if not got:
        return ""
    part, q, row, owner = got
    return _fix_form(fx.token, fx.word, kind="fix", to_name=rules_fix.repo_name(owner),
                     title_hint=rules_fix.fix_title(q, row, path), launch=fx.launch, path=path, problem=p["kind"],
                     text=rules_fix.prefill(p, row, part, fx.lim), row_key=row_key, target=p.get("target") or "", nth=nth)


def _file_fix(fx, r, row_key, problem):
    """파일 줄의 맡기기 폼 — 글은 비운다. 「글로벌과 같은 파일」 줄과 등록 밖 줄은 없다(공통 몫 줄이 맡는다)."""
    if r.get("same"):
        return ""
    path = rules_fix.row_fixpath(r)
    got = _owned(fx, path, problem)
    if not got:
        return ""
    _part, q, row, owner = got
    return _fix_form(fx.token, fx.word, kind="fix", to_name=rules_fix.repo_name(owner),
                     title_hint=rules_fix.fix_title(q, row, rules_fix.row_fixpath(row)), launch=fx.launch, path=path,
                     problem=problem, row_key=row_key)


def _add_form(fx):
    """「규칙 추가」(판단 36) — 자리 고르개(저장소 밖 범위는 둘, 빈 곳 6) + 하위 폴더 칸. 자리마다 이슈 저장소 이름을
    `data-to` 에 싣고, 주인을 모르는 자리는 끈다(빈 곳 17). 처음 고른 자리는 주인이 있는 첫 자리(보통 「세션이 정한다」)."""
    got = fx.got
    places = rules_fix.PLACES if got.get("repo") else rules_fix.PLACES_OUTSIDE
    opts, first = "", None
    for pl in places:
        try:
            owner = rules_fix.add_owner(got, pl)
        except rules_fix.Refuse:
            owner = None
        name = rules_fix.repo_name(owner) if owner else ""
        on = owner is not None and first is None
        if on:
            first = name
        flag = " checked" if on else ("" if owner else " disabled")
        why = "" if owner else '<span class="ru-m"> — 주인 저장소를 모른다</span>'
        opts += (f'<label class="ru-opt"><input type="radio" name="place" value="{pl}" data-to="{ui.esc(name)}"{flag}>'
                 f'{ui.esc(rules_fix.PLACE_LABEL[pl])}{why}</label>')
    if "sub" in places:
        opts += ('<label class="ru-lab" data-ru-folder hidden>폴더<input type="text" name="folder" '
                 'placeholder="저장소 뿌리에서의 폴더 — 예: web/ui" autocomplete="off"></label>')
    if got.get("repo"):
        opts += '<p class="ru-m">자리가 다른 저장소 몫이면 세션이 그 저장소 이슈로 넘긴다</p>'
    extra = f'<fieldset class="ru-where"><legend class="ru-lbl">어디에 둘지</legend>{opts}</fieldset>'
    return _fix_form(fx.token, fx.word, kind="add", to_name=first, title_hint="규칙 추가: …", launch=fx.launch,
                     row_key="entry-add", extra=extra, label="무엇을 규칙으로 둘지")


def _audit_form(fx):
    """「점검 맡기기」(판단 35) — 그 몫의 규칙 파일 목록을 담은 이슈, 세션은 리포트만 낸다. 글은 `rules_fix.audit_prefill`."""
    owner, title = rules_fix.audit_target(fx.got)
    return _fix_form(fx.token, fx.word, kind="audit", to_name=rules_fix.repo_name(owner) if owner else None,
                     title_hint=title, launch=fx.launch, text=rules_fix.audit_prefill(fx.got), row_key="entry-audit")


def _entries(keys):
    """숨은 입구 줄 둘 — 도구 줄·＋ 판의 「규칙 추가」·「점검 맡기기」가 연다(`data-ru-open`). 범위마다(전체·저장소 없음·안 정함
    포함) 늘 선다. `hidden` 이라 j·k 차례에 들지 않고(`web/kbdbase.js` `rowEntry` 의 `shown`), `data-title` 이 없어 거르기가
    숨김을 풀지 않는다. 판이 행을 받으려면 여는 쪽이 숨김을 먼저 푼다(`web/rowpanel.js` `busy` 가 숨은 행을 거절한다)."""
    fx = keys.fx
    out = ""
    for key, icon, title, form in (("entry-add", "add", "규칙 추가", _add_form(fx)),
                                   ("entry-audit", "fact_check", "점검 맡기기", _audit_form(fx))):
        out += rowpanel.row(key=keys.take(key), icon=icon, title_html=title, tail_html="",
                            acts_html=rowpanel.acts("", form), cls="ru-r ru-entry", attrs=" hidden" + rowpanel.FULL)
    return out


# ── 파일 줄과 판 ─────────────────────────────────────────────────────

def _row_state(r):
    """줄 표지 — 못 읽었거나 끊긴 링크가 있으면 고칠 것, 아니면 재기의 `st`."""
    if r.get("error") or r.get("broken"):
        return "fix"
    return r["st"]


def _size(r):
    return f"{r['chars']:,} / {r['limit']:,}자" if r.get("limit") else f"{r['chars']:,}자"


def _chip(r):
    st = _row_state(r)
    if st == "ok":
        return ""
    if r.get("broken") and r["st"] != "fix":            # 끊긴 링크가 붉은 까닭이면 % 대신 그 말(가까움 % 는 상한 넘음으로 읽힌다)
        word = f"끊긴 링크 {len(r['broken'])}"
    elif r.get("pct") is not None:
        word = f"{r['pct']}%"
    else:
        word = "고칠 것" if st == "fix" else "살필 것"
    return f'<span class="ru-st ru-{st}">{ui.icon(ICON[st])}{ui.esc(word)}</span> · '


def _where(r, scope_key):
    """데스크톱 꼬리의 폴더와 주인(판단 53) — 주인은 보는 저장소와 다를 때만."""
    bits = [os.path.dirname(r["path"]) or r["path"]]
    if not r.get("owner"):
        bits.append("등록 밖 저장소")
    elif r["owner"] != scope_key:
        bits.append(f"주인 {r['owner_name']}")
    return f'<span class="ru-path"><span class="ru-sep"> · </span>{ui.esc(" · ".join(bits))}</span>'


def _tail(r, scope_key):
    """폰 순서 그대로(판단 47) — 상태 칩 · 글자 수 · 바뀐 날, 그 뒤에 데스크톱만 보이는 폴더·주인."""
    if r.get("error"):
        fig = f'<span class="ru-st ru-fix">{ui.icon(ICON["fix"])}읽지 못했다 — {ui.esc(r["error"])}</span>'
    else:
        when = ""
        if r.get("changed"):
            when = f" · {r['changed'][5:10]} 바뀜" + (" · 커밋 안 됨" if r.get("dirty") else "")
        elif r.get("dirty"):
            when = " · 커밋 안 됨"
        fig = f'{_chip(r)}<span class="ru-num">{_size(r)}</span>{ui.esc(when)}'
    return f'<span class="ru-fig">{fig}</span>{_where(r, scope_key)}'


_LIST_MARK = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")      # 목차 줄 머리의 목록 표지 — 증거 글에는 뺀다(자료는 원문 그대로)


def _lost_html(lost):
    """메모리 목차의 안 실리는 줄 — 줄마다 「<n>행(일부) · <글>」."""
    if not lost:
        return ""
    items = "".join(f'<li>{int(x["line"])}행{"(일부)" if x.get("partial") else ""} · {ui.esc(_LIST_MARK.sub("", x.get("text", ""), count=1))}</li>'
                    for x in lost)
    return (f'<div class="ru-ev"><p class="ru-lbl">세션에 안 실리는 줄 {len(lost)}개</p>'
            f'<p class="ru-m">{_UNIT_NOTE}</p><ul class="ru-lost">{items}</ul></div>')


def _file_info(r):
    """판의 파일 정보 — 주인, 실린 자리, 실제 파일, 글자, 바뀐 때, 끊긴 링크, 안 실리는 줄."""
    if r.get("owner"):
        who = f'주인 <b>{ui.esc(r["owner_name"])}</b> — 고치면 {ui.esc(r["owner_name"])} 에 커밋한다'
    else:
        who = "등록 밖 저장소 — 보기만 한다"
    kv = [("실린 자리", ui.esc(r["path"]))]
    if r.get("real"):
        kv.append(("실제 파일", ui.esc(r["real"])))
    if r.get("error"):
        kv.append(("글자", f"읽지 못했다 — {ui.esc(r['error'])}"))
    else:
        size = _size(r) + (f" · {r['pct']}%" if r.get("pct") is not None else "") + ("" if r.get("limit") else " · 상한 없음")
        if r.get("unit") == "u16":
            size += f'<span class="ru-m ru-blk">{_UNIT_NOTE}</span>'
        kv.append(("글자", size))
        if r.get("lines") is not None:
            kv.append(("줄", f"{int(r['lines']):,} / {rules.MEMORY_LINES:,}줄"))
    if r.get("changed"):
        kv.append(("바뀐 때", ui.esc(r["changed"].replace("T", " ")) + (" · 커밋 안 됨" if r.get("dirty") else "")))
    elif r.get("dirty"):
        kv.append(("바뀐 때", "커밋 안 됨"))
    if r.get("broken"):
        kv.append(("끊긴 링크", "<br>".join(f'{int(b["line"])}행 {ui.esc(b["target"])}' for b in r["broken"])))
    tag = f'<p><span class="ru-tag">{ui.esc(r["tag"])}</span></p>' if r.get("tag") else ""
    dl = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in kv)
    return f'<div class="ru-file"><p>{who}</p>{tag}<dl class="ru-kv">{dl}</dl>{_lost_html(r.get("lost"))}</div>'


def _lines(r, *, go):
    """판의 줄 — 「보기」(/code)와 「code-server 에서 열기」. `go` 면 「보기」가 폰 누름의 도착지다(판단 16)."""
    out = ""
    if r.get("code"):
        out += (f'<a class="mi" href="{ui.esc(ui.addr(r["code"]))}"{rowpanel.GO if go else ""}>'
                f'{ui.icon("description")}보기</a>')
    cs = codeopen.url_for(os.path.dirname(_home_path(r.get("real") or r["path"])))
    if cs:
        out += (f'<a class="mi" href="{ui.esc(ui.addr(cs))}" target="_blank" rel="noopener">'
                f'{ui.icon("open_in_new")}code-server 에서 열기</a>')
    return out


def _file_row(r, key, scope_key, fx, *, problem=""):
    """파일 줄 하나 — 아이콘은 문제일 때만, 제목 = 이름 + 표지 알약, 누르면(폰) 보기로 간다. 판에는 「맡김」 줄 → 파일 정보,
    주 동작 칸에 맡기기 폼(길게 누른 시트·데스크톱 판). near 묶음 안 줄은 `problem="near"` 로 맡긴다(설계 빈 곳 18)."""
    st = _row_state(r)
    title = ui.esc(r["name"]) + (f'<span class="ru-tag">{ui.esc(r["tag"])}</span>' if r.get("tag") else "")
    lines = _lines(r, go=True)
    pill, said = _mark_html(fx, (rules_fix.row_fixpath(r), problem))
    form = _file_fix(fx, r, key, problem)
    return rowpanel.row(key=key, icon="", icon_html="" if st == "ok" else _ic(st), title_html=title,
                        tail_html=pill + _tail(r, scope_key), acts_html=rowpanel.acts(lines, form) if lines or form else "",
                        info_html=said + _file_info(r), cls="ru-r ru-f",
                        attrs=f' data-title="{ui.esc(r["name"])} {ui.esc(r["path"])}"')


# ── 문제 줄 ─────────────────────────────────────────────────────────

def _evidence(p, part_rows):
    """문제 판 첫 칸 — 그 문제의 증거."""
    kind = p["kind"]
    if kind == "link":
        return (f'<div class="ru-ev"><p>{int(p["line"])}행 링크 <code>{ui.esc(p["target"])}</code> 이 없다</p>'
                '<p class="ru-m">링크를 쓴 파일 자리에서 글자 그대로 풀었다</p></div>')
    if kind == "memidx":
        return _lost_html(p.get("lost"))
    if kind == "missing" and p["id"].startswith("unread:"):
        return ('<div class="ru-ev"><p>실리는 자리에 파일이 있지만 읽지 못해 세션에 안 실린다</p>'
                '<p class="ru-m">끊긴 심링크·권한을 본다</p></div>')
    if kind == "missing":
        n = len(part_rows.get("sub", ()))
        more = f'<p class="ru-m">하위 폴더 규칙 {n}개는 그 폴더 파일을 다룰 때만 실린다</p>' if n else ""
        return f'<div class="ru-ev"><p>이 저장소에는 최상위 저장소 규칙이 없다</p>{more}</div>'
    if kind == "drift":
        return '<div class="ru-ev"><p>배포 자리의 팀 규칙이 관제소 저장소 원문과 글자가 다르다</p></div>'
    return ""


def _problem_row(p, rows, part_rows, keys):
    """고칠 것·한 줄 살필 것 — 누르면(폰) 92% 시트. 판은 증거 → 「맡김」 줄 → 접힌 파일 정보, 그 아래 「보기」 줄과 주 동작
    칸의 맡기기 폼(판단 37 — 행 판 부품이 덧정보를 줄·주 동작보다 위에 그려 파일 정보 접이가 폼 위에 선다, 설계 빈 곳 19).
    표지 경로가 없거나 주인을 모르면 폼 대신 「등록 밖 저장소 — 보기만 한다」 한 줄."""
    fx = keys.fx
    key = keys.take(f"p-{p['id']}")
    r = rows.get(p.get("path")) if p.get("path") else None
    pill, said = _mark_html(fx, (rules_fix.fixpath(p), p["kind"]))
    nth = keys.nth(("target", p.get("path"), p["target"])) if p.get("target") else 1
    form = _problem_fix(fx, p, key, nth)
    info = _evidence(p, part_rows) + said
    if not form:
        info += '<p class="ru-m">등록 밖 저장소 — 보기만 한다</p>'
    if r:
        info += ('<details class="ru-fi"><summary>파일 정보</summary>'
                 f'{_file_info(dict(r, lost=[]) if p["kind"] == "memidx" else r)}</details>')
    lines = _lines(r, go=False) if r else ""
    find = f'{p["title"]} {p.get("path") or ""}'.strip()
    tail = f'{pill}<span class="ru-sub">{ui.esc(p["sub"])}</span>' if pill else ui.esc(p["sub"])
    return rowpanel.row(key=key, icon="", icon_html=_ic(p["st"]), title_html=ui.esc(p["title"]),
                        tail_html=tail, acts_html=rowpanel.acts(lines, form) if lines or form else "",
                        info_html=info, cls="ru-r", attrs=rowpanel.FULL + f' data-title="{ui.esc(find)}"')


def _fold_marks():
    return (f'<span class="ru-more" aria-hidden="true">{ui.icon("expand_more")}</span>'
            f'<span class="ru-less" aria-hidden="true">{ui.icon("expand_less")}</span>')


def _group(p, rows, scope_key, keys):
    """살필 것 묶음(판단 7) — 「상한 n% 이상」은 그 파일 줄들, 「목차에 없는 메모리」는 폴더와 이름 목록을 그 자리에 편다."""
    fx = keys.fx
    key = keys.take(p["id"].replace(":", "-", 1))
    pill, said = _mark_html(fx, (rules_fix.fixpath(p), p["kind"]))
    head = (f'<summary data-nav-item data-key="{ui.esc(key)}">{_ic(p["st"])}'
            f'<span class="ru-sumt"><span class="ru-t">{ui.esc(p["title"])}</span>'
            f'<span class="ru-m">{ui.esc(p["sub"])}</span></span>{pill}{_fold_marks()}</summary>')
    if p["kind"] == "near":
        pct = f"{p['ratio']}% " if p.get("ratio") else ""
        body = f'<p class="ru-crit">기준 — 상한의 {pct}이상(설정 「상한 가까움 경고」). 아직 다 실린다</p>'
        for path in p.get("paths") or ():
            if path in rows:
                body += _file_row(rows[path], keys.take(f"n-{path}"), scope_key, fx, problem="near")
    else:
        where = p.get("dir") or ""
        names = "".join(f"<li>{ui.esc(n)}</li>" for n in p.get("orphans") or ())
        body = (f'<p class="ru-crit">{ui.esc(where)}</p>'
                f'<ul class="ru-names">{names}</ul>'
                '<p class="ru-crit">세션은 목차로 메모리를 찾는다 — 목차에 없으면 찾을 길이 없다</p>')
        body += _orphan_entry(p, said, keys)
    return f'<details class="ru-grp">{head}<div class="ru-in">{body}</div></details>'


def _orphan_entry(p, said, keys):
    """목차 밖 메모리 묶음의 맡기기(설계 빈 곳 5) — 펼친 몸통 끝 단추 + 그 단추가 여는 숨은 입구 줄. 주인을 모르면 없다."""
    fx = keys.fx
    # 순번으로 지으면 앞 묶음이 풀렸을 때 web/rules.js 가 고친 글을 다음 폴더의 폼에 얹는다
    ekey = f"entry-orphan-{_short(rules_fix.fixpath(p) or '')}"
    form = _problem_fix(fx, p, ekey)
    if not form:
        return ""
    btn = (f'<p class="ru-crit"><button type="button" class="btn sm" data-ru-open="{ekey}">'
           f'{ui.icon("tools_wrench")}맡기기</button></p>')
    row = rowpanel.row(key=keys.take(ekey), icon="", icon_html=_ic(p["st"]), title_html=ui.esc(p["title"]),
                       tail_html=ui.esc(p["sub"]), acts_html=rowpanel.acts("", form), info_html=said,
                       cls="ru-r ru-entry", attrs=" hidden" + rowpanel.FULL)
    return btn + row


def _problems(problems, rows, part_rows, scope_key, keys):
    out = ""
    for p in problems:
        out += _group(p, rows, scope_key, keys) if p["kind"] in _GROUPED else _problem_row(p, rows, part_rows, keys)
    return out


def _ok_line(name):
    return (f'<p class="ru-okl"><span class="ru-okc">{ui.icon(OK_ICON)}</span>'
            f'<span>{ui.esc(name)} 몫은 잰 여섯 가지가 모두 기준 안이다</span></p>')


def _rows_of(*parts):
    """실린 자리 → 줄(먼저 선 것), 겹 id → 줄 목록."""
    by_path, by_layer = {}, {}
    for part in parts:
        for L in part.get("layers") or ():
            by_layer.setdefault(L["id"], []).extend(L["rows"])
            for r in L["rows"]:
                by_path.setdefault(r["path"], r)
    return by_path, by_layer


def _share(part, rows, scope_key, keys):
    """한 몫의 문제 구획 — 머리 「문제 · <이름> 몫」 + 문제 줄 수, 0 이면 회색 체크(판단 41·42)."""
    _p, part_rows = _rows_of(part)
    head = _sec(f"문제 · {part['name']} 몫", f"{_counts(part['fix'], part['look'])} (문제 줄 수)")
    body = _problems(part["problems"], rows, part_rows, scope_key, keys) if part["problems"] else _ok_line(part["name"])
    return head + body


def _common_fold(common, rows, scope_key, keys):
    """저장소 보기의 공통 몫 — 접힌 한 줄(판단 43), 누르면 그 자리에서 문제 줄이 펴진다."""
    tail = (_counts(common["fix"], common["look"]) if common["fix"] else f"살필 것 {int(common['look'])}")
    _p, part_rows = _rows_of(common)
    body = (_problems(common["problems"], rows, part_rows, scope_key, keys) if common["problems"]
            else _ok_line(common["name"]))
    return (f'<details class="ru-common"><summary data-nav-item data-key="{keys.take("common")}">'
            f'<span class="ru-sumt"><span class="ru-t">공통 몫 — 모든 저장소에 같다</span>'
            f'<span class="ru-m">{tail}</span></span>{_fold_marks()}</summary><div class="ru-in">{body}</div></details>')


# ── 실리는 규칙 ─────────────────────────────────────────────────────

def _layer_head(L, *, shared):
    bits = [L["when"]] + (["모든 저장소"] if shared else []) + ([f"{len(L['rows'])}개"] if L["rows"] else [])
    return f'<h3 class="ru-lh"><b>{ui.esc(L["title"])}</b> · {ui.esc(" · ".join(bits))}</h3>'


def _skills_row(L, keys):
    """스킬·에이전트 — 한 줄 수, 판에 출처별(판단 39)."""
    sk, ag = L.get("skills") or {}, L.get("agents") or {}

    def total(d):
        return int(d.get("user", 0)) + int(d.get("project", 0)) + sum(int(v) for v in (d.get("plugin") or {}).values())

    def by_src(d):
        bits = [(name, int(d.get(k, 0))) for k, name in (("user", "사용자"), ("project", "저장소"))]
        bits += [(name, int(n)) for name, n in (d.get("plugin") or {}).items()]
        return " · ".join(f"{name} {n}" for name, n in bits if n) or "없다"

    info = (f'<dl class="ru-kv"><dt>스킬</dt><dd>{ui.esc(by_src(sk))}</dd><dt>에이전트</dt><dd>{ui.esc(by_src(ag))}</dd></dl>'
            '<p class="ru-m">이름과 설명은 매 세션 실리고 본문은 부를 때 읽는다</p>')
    return rowpanel.row1(key=keys.take("skills"), icon_html=ui.icon("description"),
                         title_html=f"스킬 {total(sk)} · 에이전트 {total(ag)}", info_html=info, cls="ru-r")


def _layer(L, *, shared, scope_key, keys, sub_n=0):
    """겹 하나 — 머리 + 줄. 빈 겹은 저장소 규칙(빠졌다고 말한다)과 사람 말(`note`)이 있는 겹만 선다."""
    if L["id"] == "skills":
        return _layer_head(L, shared=shared) + _skills_row(L, keys)
    if not L["rows"]:
        if L["id"] == "repo":
            more = f'<p class="ru-m">하위 폴더 규칙 {int(sub_n)}개는 그 폴더 파일을 다룰 때만 실린다</p>' if sub_n else ""
            return (_layer_head(L, shared=shared) + '<div class="ru-empty"><p>이 저장소에는 최상위 저장소 규칙이 없다</p>'
                    f'{more}</div>')
        if L.get("note"):
            return _layer_head(L, shared=shared) + f'<div class="ru-empty"><p>{ui.esc(L["note"])}</p></div>'
        return ""
    out = _layer_head(L, shared=shared)
    shown, rest = L["rows"], []
    if L["id"] in _FOLDED:
        shown = [r for r in L["rows"] if _row_state(r) != "ok"]
        rest = [r for r in L["rows"] if _row_state(r) == "ok"]
    out += "".join(_file_row(r, keys.take(f"f-{L['id']}-{r['path']}"), scope_key, keys.fx) for r in shown)
    if rest:
        out += (f'<details class="ru-rest"><summary data-nav-item data-key="{ui.esc(keys.take("rest-" + L["id"]))}">'
                f'<span class="ru-t">나머지 {len(rest)}개 — 기준 안</span>{_fold_marks()}</summary>'
                + "".join(_file_row(r, keys.take(f"f-{L['id']}-{r['path']}"), scope_key, keys.fx) for r in rest)
                + "</details>")
    return out


def _loaded(common, part, skills, scope_key, at, keys):
    """구획 「실리는 규칙」 — 실리는 차례(판단 10): 글로벌 → 팀 → 저장소 → 메모리 → 하위 → 연결 문서 → 스킬 → 게이트."""
    cl = {L["id"]: L for L in common.get("layers") or ()}
    rl = {L["id"]: L for L in (part or {}).get("layers") or ()}
    linked = None
    if "linked" in cl or "linked" in rl:
        rows, seen = [], set()
        for L in (cl.get("linked"), rl.get("linked")):
            for r in (L or {}).get("rows") or ():
                if r["path"] not in seen:
                    seen.add(r["path"])
                    rows.append(r)
        base = cl.get("linked") or rl.get("linked")
        linked = dict(base, rows=rows)
    order = [(cl.get("global"), True), (cl.get("team"), True), (rl.get("repo"), False), (rl.get("mem"), False),
             (rl.get("sub"), False), (linked, part is None), (rl.get("skills") or skills, False), (rl.get("gate"), False)]
    sub_n = len((rl.get("sub") or {}).get("rows") or ())
    body = "".join(_layer(L, shared=shared, scope_key=scope_key, keys=keys, sub_n=sub_n) for L, shared in order if L)
    return _sec("실리는 규칙", "실리는 차례대로", tail_phone=f"{ui.esc(_stamp(at))} 에 잰 값") + body


# ── 범위 셋 ─────────────────────────────────────────────────────────

def _repo_error(part):
    """저장소 몫 오류 — 빨간 띠 하나 + 다음 동작 하나(판단 29). 공통 몫은 그 아래 그대로 선다."""
    e = part["error"]
    ic, label = _NEXT.get(e.get("kind"), _NEXT["git"])
    href = f"/repos#repo-{part['key']}" if e.get("kind") == "nopath" else ui.with_peek("/rules?fresh=1")
    return (f'<div class="ru-band ru-dg" role="alert">{_ic("fix")}<div><p><b>{ui.esc(part["name"])}</b> — {ui.esc(e["text"])}</p>'
            '<p class="ru-m">이 저장소 몫은 재지 못했고 공통 몫만 보인다</p>'
            f'<p><a class="btn sm" href="{ui.esc(ui.addr(href))}">{ui.icon(ic)}{label}</a></p></div></div>')


def _repo_view(got, keys):
    part, common = got["repo"], got["common"]
    rows, _l = _rows_of(part, common)
    out = _repo_error(part) if part.get("error") else _share(part, rows, part["key"], keys)
    out += _common_fold(common, rows, part["key"], keys)
    return out + _loaded(common, None if part.get("error") else part, None, part["key"], got["at"], keys)


def _all_view(got, keys):
    """「전체」 — 저장소마다 한 줄(판단 26·40·54), 그 아래 공통 몫 문제와 공통 겹."""
    common = got["common"]
    rows, _l = _rows_of(common)

    def state_icon(fix, look):
        if fix:
            return _ic("fix")
        return _ic("look") if look else f'<span class="ru-okc">{ui.icon(OK_ICON)}</span>'

    out = _sec("저장소마다", "문제 줄 수 · 저장소 줄은 공통 몫을 빼고 센다")
    out += rowpanel.row1(key=keys.take("all-common"), icon_html=state_icon(common["fix"], common["look"]),
                         title_html="공통 — 글로벌·팀 규칙",
                         side_html=f'<span class="ru-num">{_counts(common["fix"], common["look"])}</span>',
                         info_html='<p>글로벌 규칙, 전역 메모리 목차, 관제소 팀 규칙은 어느 저장소에서 뜬 세션에나 실린다. '
                                   '저장소 줄의 수는 이것을 빼고 센다.</p>', cls="ru-r")
    for s in got["repos"]:
        word = scope.word_of(s["key"])
        if s.get("error"):
            icon, side = _ic("fix"), f'<span class="ru-fix">재지 못함 — {ui.esc(s["error"]["text"])}</span>'
        else:
            when = f" · {s['changed'][5:10]} 바뀜" if s.get("changed") else ""
            icon = state_icon(s["fix"], s["look"])
            side = f'<span class="ru-num">{_counts(s["fix"], s["look"])}{ui.esc(when)}</span>'
        out += rowpanel.row1(key=keys.take(f"repo-{s['key']}"), icon_html=icon, title_html=ui.esc(s["name"]),
                             side_html=side, cls="ru-r",
                             href=f"/rules?repo={word}" if word is not None else "")
    return out + _share(common, rows, None, keys) + _loaded(common, None, None, None, got["at"], keys)


def _outside_view(got, keys):
    """「저장소 없음」·「안 정함」 — 공통 몫과 스킬만 실린다(판단 27)."""
    common = got["common"]
    rows, _l = _rows_of(common)
    band = (f'<div class="ru-band" role="note"><span class="ru-okc">{ui.icon("info")}</span>'
            '<p>저장소 밖에서 뜬 세션에는 글로벌과 팀 규칙만 실린다</p></div>')
    return band + _share(common, rows, got.get("scope"), keys) + _loaded(common, None, got.get("skills"), got.get("scope"),
                                                                          got["at"], keys)


def _top(got, refreshing, err):
    """맨 위 한 줄 — 잰 시각(판단 50), 다시 재는 중(판단 28), 다시 재지 못했다(낡은 값)."""
    raw = _stamp(got.get("at"))
    at = ui.esc(raw)
    if err:
        chip = ui.stale_chip(f"다시 재지 못했다 — 아래는 {raw} 에 잰 값이다", err)
        return f'<div class="ru-at ru-stale">{chip}</div>'
    if refreshing:
        return (f'<p class="ru-at ru-busy" role="status">{ui.icon("progress_activity")}'
                f'<span>다시 재는 중 · 아래는 {at} 에 잰 값이다</span></p>')
    return f'<p class="ru-at">{at} 에 잰 값</p>'


def render_body(got, *, token="", marks=None, launch=True, lim=None, refreshing=False, err=None):
    """본문 뿌리 `<div class="ru" data-ru-list>` 하나 — 조각 응답의 첫 요소다(앞에 `<style>` 없음). 다시 재는 중이면 뿌리가
    같은 조각을 다시 받는다(`data-refetch` — `fresh` 는 싣지 않는다, 재조회는 SWR 을 탄다).

    `marks` 는 `rules_fix.marks` 꼴(없으면 「맡김」 없이), `launch` 는 설정 `rules.fix_launch` 가 「띄운다」인가, `lim` 은 재기
    기준(`rules.limits`, 없으면 공장값). 입구 줄 둘(규칙 추가·점검 맡기기)은 범위와 상관없이 늘 뿌리 끝에 선다."""
    keys = _Keys(_Fix(got, token, marks, launch, lim))
    attrs = ""
    if refreshing:
        src = ui.esc(ui.addr(ui.with_peek(LIST_PATH)))
        attrs = f' data-frag="{src}" data-refetch="{src}"'
    if got.get("repo") is not None:
        body = _repo_view(got, keys)
    elif got.get("repos") is not None:
        body = _all_view(got, keys)
    else:
        body = _outside_view(got, keys)
    return (f'<div class="ru" data-ru-list{attrs}>{_top(got, refreshing, err)}{body}{_entries(keys)}'
            f'{ui.filter_zero("규칙 파일이")}</div>')


def _fix_setting():
    """`(설정 「띄운다」인가, 재기 기준)` — 조각마다 한 번 읽는다. 서버(`rules_fix.handle_post`)와 같은 판정."""
    import tracker
    conn = tracker.connect()
    try:
        return defaults.load(conn, "rules")["rules.fix_launch"] == "launch", rules.limits(conn)
    finally:
        conn.close()


def render_list_fragment(token, *, fresh=False):
    """`GET /rules/list` 몸통 — 보는 저장소(잠시 보기가 이긴다)의 결과를 캐시를 거쳐 받아 그린다. 못 재면 같은 뿌리 안 경고 상자.
    「맡김」 표지는 `rules_fix.marks_safe`(DB 를 못 읽으면 빈 표지 — 「맡김」만 빠진다)."""
    try:
        got, _age, err, refreshing = rules.cached(ui.shown_scope(), fresh=fresh)
        launch, lim = _fix_setting()
        return render_body(got, token=token, marks=rules_fix.marks_safe(), launch=launch, lim=lim,
                           refreshing=refreshing, err=err)
    except Exception as e:  # noqa: BLE001 — 실패를 실패로 보인다(「규칙이 없다」와 헷갈리지 않게)
        return (f'<div class="ru" data-ru-list>'
                f'{ui.alert("규칙을 재지 못했다", f"{type(e).__name__}: {e}", "잠시 뒤 다시 읽으면 대개 풀린다")}</div>')


def _again(q=""):
    """다시 읽기 주소(접두 없이) — 도구 줄 링크와 당겨서 새로고침이 같은 하나를 쓴다. 친 거르기 글(`q`)과 보는 저장소의 잠시 보기를
    잇는다. 치는 동안은 링크의 `q` 를 web/filterbox.js(`data-keepq`)가, 당기기 주소는 web/rules.js 가 고친다."""
    href = PATH + "?fresh=1" + ("&q=" + urllib.parse.quote(q, safe="") if q else "")
    return ui.with_peek(href)


def _bar(q=""):
    """도구 줄(판단 22·24·46) — 뿌리 밖이라 조각을 다시 끼워도 남는다. 거르기 칸(`f`) · 다시 읽기 · 「규칙 추가」·「점검 맡기기」
    (아이콘+글자, 뿌리 끝 숨은 입구 줄을 연다 — 폰 ＋ 판 칸의 대상) · 이 화면 단축키, 폰에서만 서는 닫기.
    폰에서는 줄이 숨고 ＋ 판 「파일 거르기」(숨은 단추 `data-pact="filter"`)를 누르면 잠시 선다(`web/rules.js`). 칸은 주소의 `q` 로
    채워 그리고(새로 고침·뒤로 가기에도 거른 채다), 0건 줄은 뿌리 끝의 `ui.filter_zero` 다(`render_body`)."""
    return ('<div class="ru-bar">'
            f'{ui.filter_box("파일 이름으로", "파일", q=q, lst="[data-ru-list]")}'
            f'<a class="btn ghost icon" href="{ui.esc(ui.addr(_again(q)))}" data-keepq data-pact="refresh" aria-label="다시 읽기"{ui.tip("다시 읽기")}>'
            f'{ui.icon("refresh")}</a>'
            f'<button type="button" class="btn sm ghost" data-ru-open="entry-add" data-pact="add">{ui.icon("add")}규칙 추가</button>'
            f'<button type="button" class="btn sm ghost" data-ru-open="entry-audit" data-pact="audit">'
            f'{ui.icon("fact_check")}점검 맡기기</button>'
            f'<a class="btn ghost icon" href="{ui.esc(ui.url("/keys"))}" data-wd-help aria-label="이 화면 단축키"'
            f'{ui.tip("이 화면 단축키")}>{ui.icon("keyboard")}</a>'
            f'<button type="button" class="btn ghost icon ru-bar-x" data-ru-close aria-label="필터 닫기"'
            f'{ui.tip("필터 닫기")}>{ui.icon("close")}</button>'
            '</div>'
            '<button type="button" data-pact="filter" hidden>파일 필터</button>')


def render_page(token, *, fresh=False, q=""):
    """`GET /rules` — 첫 그림에 빈 자리가 없게 본문을 바로 싣는다. 도구 줄과 당겨서 새로고침 자리는 뿌리 밖 골격이고, 스크립트는
    밀기 엔진 → 판 → 거르기 칸 → 이 화면 차례다(`repos_page.render_page` 관용). `q` 는 주소의 거르기 글이다(거르기는 화면에서 한다)."""
    q = (q or "").strip()[:200]
    body = (f"<style>{ui.RULES_CSS}</style>{_bar(q)}{render_list_fragment(token, fresh=fresh)}"
            f'<div data-ptr-go="{ui.esc(ui.addr(_again(q)))}" hidden></div>'
            f"<script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script>"
            f"<script>{ui.FILTERBOX_JS}</script><script>{ui.RULES_JS}</script>")
    return ui.page(TITLE, body, active=PATH, acts=ACTS)
