"""보기 설정(이슈 #20317) — 글자 크기·테마를 관제소 모든 화면에, 줄 간격·글꼴을 대화 화면에(이슈 #20662) 거는 사람 설정 다섯의 정본 값과
문서 뿌리 값 굽기.

- 키 다섯(`KEYS`)은 `defaults.SPECS` 의 「보기」 그룹이고 사람 설정이다(`people.PERSON_KEYS`). 값은 `setting` 표 한 행씩.
- `state` 가 표를 읽어 화면이 쓸 값으로 접고(모르는 값은 공장값), `root_attrs` 가 그 값을 문서 뿌리 `<html>` 속성으로,
  `boot_script` 가 그리기 전에 기기 값·기기 꼴을 가려 거는 머리 인라인 한 줄을 낸다(시안 판단 24).
- 표준 라이브러리만 싣는다 — `ui`·`defaults`·`talkview` 가 이 모듈을 싣는다. `ui` 는 주소 짓기(`root_attrs`)에서만 부를 때 싣는다.
"""
import datetime
import functools
import html
import json

# 테마 — (값, 이름). 첫 값이 기본이다. 대화 면(`talkview.THEMES`)도 이 표를 가리킨다(정본 하나)
THEMES = (("default", "기본"), ("term-dark", "터미널 어두움"), ("term-light", "터미널 밝음"), ("term-teal", "바랜 청록 어두움"),
          ("term-paper", "바랜 미색 밝음"), ("term-phosphor", "녹색 인광"), ("term-amber", "호박색 단말"),
          ("term-hc", "고대비 어두움"), ("term-warm", "따뜻한 어두움"), ("term-cool", "차가운 회청"))
# 밝은 터미널 테마 — 나머지 term-* 는 어두움이다. 「기본」은 OS 질의를 따른다
LIGHT = frozenset({"term-light", "term-paper"})
# 터미널 테마의 칸 바탕(`--surface`) — 앱 창 색(`theme-color`) 한 줄 몫. 셸 CSS 팔레트와 같아야 한다(`tests/test_view.py` 가 잰다)
SURFACE = {"term-dark": "#0d1117", "term-light": "#ffffff", "term-teal": "#002b36", "term-paper": "#fdf6e3",
           "term-phosphor": "#050a05", "term-amber": "#0f0a00", "term-hc": "#000000", "term-warm": "#272822",
           "term-cool": "#2e3440"}
# 글자 크기 단계(px) — 14 가 100% 다. 대화 면 `web/talkzoom.js` 의 STEPS·DEF 와 같다
STEPS = (8, 10, 12, 14, 16, 18, 20, 22, 24)
DEF = 14
# 큰 글자 문턱(px, 판 2) — 고른 크기가 이 값 이상이면 뿌리에 `data-big` 을 단다(행 두 줄·제목 하한이 기댄다). `web/view.js` 와 같다
BIG = 18
# 대화 줄 간격(이슈 #20662) — (단계, 이름). 문단·목록·소제목 사이도 함께 바뀐다. 1 은 #20662 전 꼴이라 CSS 규칙이 없다(`web/talk.css` 「세션 글 간격」)
TALK_GAPS = ((1, "촘촘하게"), (2, "조금 넓게"), (3, "넓게"), (4, "더 넓게"), (5, "가장 넓게"))
GAP_DEF = 3
# 대화 글꼴(이슈 #20662) — (값, 이름). 첫 값이 공장값이다. 스택은 `web/talk.css` 「글꼴과 테마」. 터미널 테마는 고정폭 글꼴이 이긴다
TALK_FONTS = (("pretendard", "프리텐다드"), ("noto", "노토(기기 글꼴)"), ("notocjk", "노토 하나로"), ("plex", "IBM 플렉스"))
# 끝의 둘은 대화 화면만 읽는다 — 모든 문서가 뿌리에 싣는 까닭은 보기 설정 판이 어느 화면에서나 열려서다
KEYS = ("view.theme", "view.fz_desk", "view.fz_phone", "view.talk_gap", "view.talk_font")
# 보기 값이 아니어도 문서 뿌리가 알려야 하는 팀 잠금 칸(이슈 #20575) — 폰 하단 끝 단추 고르개(`web/phoneslot.js`)는 단추를 그린 문서가 잠긴 줄을 안다.
# 뿌리 `data-team-lock` 으로 싣는다. 값은 `state` 가 읽는다 — 지은 문서 캐시(`console.target_ctx` 의 `shell.view`)가 이 dict 를 통째로 지문에 넣어 바뀌면 다시 지어진다
TEAM_LOCK_KEYS = ("chat.phone_slot",)
# 잠긴 칸의 손잡이에 붙는 한 줄(시안 12절) — `web/view.js`·`web/phoneslot.js`·`web/navpick.js` 가 같은 글을 쓴다(tests/test_view_lock.py 가 잰다)
LOCK_SAY = "팀이 잠갔다 — 설정에서 보기"
# 폰 판정(설계 2절) — 이 질의가 참인 창은 `view.fz_phone`, 아니면 `view.fz_desk`
PHONE_MQ = "(max-width:1179px) and (pointer:coarse)"
# 기기 사본 키(판단 24) — `{theme, fz_desk, fz_phone, talk_gap, talk_font, pending, at, srv}` JSON(`boot_script` 머리말). `web/view.js` 와 같다
STORE_KEY = "wd.view"
# 보기 값이 마지막으로 바뀐 때(이슈 #20575) — `updated` 가 그때다. 행을 지우는 길(따르기·떠나기)은 남은 행의 `updated` 로는 때를
# 말할 수 없어 여기 적는다(`settle`). `state` 의 `at` 이 이 행도 센다. 값은 콘솔이 스스로 지운 내 행의 키들(빈칸으로 가른다, `keep_known`)이다
MARK_KEY = "view.at"

_THEME_SET = frozenset(v for v, _n in THEMES)
_FONT_SET = frozenset(v for v, _n in TALK_FONTS)


def pct(px):
    """글자 크기 px → 화면 표기(14 = 100%)."""
    return f"{round(int(px) / DEF * 100)}%"


def factory():
    """공장값 — 표를 못 읽었거나 아직 아무 값도 남기지 않은 사람."""
    return {"theme": THEMES[0][0], "fz_desk": DEF, "fz_phone": DEF, "talk_gap": GAP_DEF, "talk_font": TALK_FONTS[0][0],
            "at": "", "unset": KEYS, "lock": (), "team_lock": (),
            "raw": {"view.theme": THEMES[0][0], "view.fz_desk": str(DEF), "view.fz_phone": str(DEF),
                    "view.talk_gap": str(GAP_DEF), "view.talk_font": TALK_FONTS[0][0]}}


def _fz(raw):
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return DEF
    return v if v in STEPS else DEF


def _gap(raw):
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return GAP_DEF
    return v if v in dict(TALK_GAPS) else GAP_DEF


def _font(raw):
    return raw if raw in _FONT_SET else TALK_FONTS[0][0]


def lock_link(key, cls=""):
    """잠긴 칸의 손잡이 곁에 붙는 링크 — 「팀이 잠갔다 — 설정에서 보기」, 설정 화면의 그 칸으로(`/settings?at=<키>`, 시안 12절).
    `cls` 는 자리마다 더 붙일 클래스다. 터치 44px·마우스 32px 는 `a.tlock`(`web/shell.css`)이 준다."""
    import ui                       # ui 가 이 모듈을 싣는다 — 머리에서 싣으면 순환이다
    return (f'<a class="tlock{" " + html.escape(cls) if cls else ""}" data-tlock="{html.escape(key)}" '
            f'href="{html.escape(ui.url("/settings?at=" + key))}">{LOCK_SAY}</a>')


def _updated(conn):
    """보기 값의 때를 말하는 행들 `{키: updated}` — 내 행, 팀 사본, 표지(`MARK_KEY`)."""
    import defaults                 # defaults 가 이 모듈을 싣는다 — 머리에서 싣으면 순환이다
    marks = KEYS + tuple(defaults.TEAM_PREFIX + k for k in KEYS) + (MARK_KEY,)
    return {r[0]: r[1] or "" for r in conn.execute(
        f"SELECT key, updated FROM setting WHERE key IN ({','.join('?' * len(marks))})", marks)}


def shot(conn):
    """보기 값을 바꾸기 앞에 떠 두는 것 — (`at`, 화면이 보는 값과 잠금). `settle` 에 넘긴다."""
    import defaults
    seen = tuple((r.raw, r.src == "lock") for r in (defaults.resolve(conn, k) for k in KEYS))
    return max(_updated(conn).values(), default=""), seen


def _after(stamp):
    """`stamp` 바로 다음 때(1ms 뒤) — 글로도 `Date.parse` 로도 더 늦다. 못 읽는 글이면 빈 글."""
    try:
        t = datetime.datetime.fromisoformat(stamp) + datetime.timedelta(milliseconds=1)
    except ValueError:
        return ""
    return t.isoformat(timespec="milliseconds")


def settle(conn, before, moved=False):
    """보기 값 행을 고치거나 지운 뒤 같은 트랜잭션에서 부른다(커밋하지 않는다) — `at` 이 `before`(`shot`)보다 뒤로 가지 않게 한다.
    화면이 보는 값이 바뀌었거나 부르는 쪽이 그렇다고 하면(`moved`) 반드시 앞으로 간다. 브라우저가 서버 `at` 이 기기 사본의 `srv` 보다
    늦을 때만 서버 값을 쓰고 서버 시계는 초 단위라, 같은 초에 두 번 바뀌면 1ms 뒤로 적는다."""
    import tracker                  # 이 모듈은 가볍게 실린다(머리말)
    at0, seen0 = before
    at, seen = shot(conn)
    if moved or seen != seen0:
        if at > at0:
            return
        at = max(tracker._now(), _after(at0))
    elif at >= at0:
        return
    else:
        at = at0
    conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, '', ?)"
                 " ON CONFLICT(key) DO UPDATE SET updated=excluded.updated", (MARK_KEY, at))


def _known(conn):
    """표지 행에 적힌 키 — 내 행이 있었는데 콘솔이 스스로 지운 것(`keep_known`)."""
    r = conn.execute("SELECT value FROM setting WHERE key=?", (MARK_KEY,)).fetchone()
    return set((r[0] or "").split()) if r else set()


def keep_known(conn, keys, at):
    """콘솔이 스스로 지운 내 행의 키를 표지 행에 적는다(이슈 #20509, 커밋하지 않는다) — `state` 가 이 키를 「값 없음」으로 치지 않는다.
    안 적으면 보기 값이 서버로 옮겨 온 뒤로 한 번도 안 연 기기가 제 옛 값(`talk:theme`·`talk:fz`)을 사람의 값으로 올린다
    (`web/view.js` 「옛 값 옮기기」 — `at` 을 안 본다). `at` 은 지우기 앞의 때(`shot`)라, 새로 서는 표지가 보기 값의 때를 옮기지 않는다."""
    names = " ".join(sorted(_known(conn) | set(keys)))
    conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, ?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (MARK_KEY, names, at))


def state(conn, user):
    """키마다의 값 → `{"theme", "fz_desk", "fz_phone", "talk_gap", "talk_font", "raw", "at", "unset", "lock", "team_lock"}`. 모르는 값은 공장값으로 접는다.

    값은 `defaults.resolve_spec` 의 차례(잠금·내 값·팀 기본값·공장값)로 읽는다. `raw` 는 이긴 쪽의 저장 글(키 → 글),
    `at` 은 그 키들의 내 행과 팀 사본 행(풀린 자리 표지 포함)과 표지 `MARK_KEY` 의 `updated` 가운데 가장 늦은 값(없으면 `""`) — 잠금이 풀리거나
    행이 지워진 때도 `at` 이 앞으로 가야 기기 사본(`wd.view`)이 아닌 서버 값이 다시 이긴다(`settle`). `unset` 은
    내 행도 팀 값도 없는 키다(판단 25 「값 없음」 — 공장값을 저장한 것과 갈린다. 콘솔이 옛 행을 지운 키는 뺀다, `keep_known`), `lock` 은 팀이 잠근 키, `team_lock` 은 보기 값이 아니어도
    문서 뿌리가 알려야 하는 잠긴 칸(`TEAM_LOCK_KEYS`)이다. `root_attrs` 가 `lock`·`team_lock` 을 뿌리 속성으로 싣는다(`raw` 는 안 싣는다). `user` 는 받기만 한다 — 개인 콘솔의 사람
    설정은 `setting` 표 하나다. DB 오류는 그대로 올린다 — 부르는 쪽(요청 들머리)이 공장값으로 접는다."""
    del user
    import defaults                 # defaults 가 이 모듈을 싣는다 — 머리에서 싣으면 순환이다
    res = {k: defaults.resolve(conn, k) for k in KEYS}
    upd, known = _updated(conn), _known(conn)
    theme = res["view.theme"].raw
    return {"theme": theme if theme in _THEME_SET else THEMES[0][0],
            "fz_desk": _fz(res["view.fz_desk"].raw),
            "fz_phone": _fz(res["view.fz_phone"].raw),
            "talk_gap": _gap(res["view.talk_gap"].raw),
            "talk_font": _font(res["view.talk_font"].raw),
            "raw": {k: res[k].raw for k in KEYS},
            "at": max(upd.values(), default=""),
            "unset": tuple(k for k in KEYS if k not in upd and k not in known and res[k].team is None),
            "lock": tuple(k for k in KEYS if res[k].src == "lock"),
            "team_lock": tuple(k for k in TEAM_LOCK_KEYS if defaults.resolve(conn, k).src == "lock")}


def root_attrs(st):
    """문서 뿌리 `<html>` 속성(앞 공백 포함). 「기본」은 `data-scheme` 를 박지 않는다 — 머리 인라인이 OS 질의로 정한다.
    `data-view-save` 는 기기 스크립트가 값을 남기는 주소다(저장 계약 18절)."""
    import ui                       # ui 가 이 모듈을 싣는다 — 머리에서 싣으면 순환이다
    theme = st.get("theme") if st.get("theme") in _THEME_SET else THEMES[0][0]
    esc = html.escape
    out = f' data-theme="{esc(theme)}"'
    if theme != THEMES[0][0]:
        out += f' data-scheme="{"light" if theme in LIGHT else "dark"}"'
    out += (f' data-fz-desk="{_fz(st.get("fz_desk"))}" data-fz-phone="{_fz(st.get("fz_phone"))}"'
            f' data-talk-gap="{_gap(st.get("talk_gap"))}" data-talk-font="{esc(_font(st.get("talk_font")))}"'
            f' data-view-at="{esc(str(st.get("at") or ""))}" data-view-unset="{esc(" ".join(st.get("unset") or ()))}"'
            f' data-view-save="{esc(ui.url("/settings/save"))}"')
    # 팀이 잠근 키(이슈 #20575) — 아무것도 안 잠겼으면 속성이 아예 없어 문서가 종전과 글자 하나까지 같다
    lock = [k for k in st.get("lock") or () if k in KEYS]
    if lock:
        out += f' data-view-lock="{esc(" ".join(lock))}"'
    other = [k for k in st.get("team_lock") or () if k in TEAM_LOCK_KEYS]
    if other:
        out += f' data-team-lock="{esc(" ".join(other))}"'
    return out


def theme_color(st, colors):
    """앱 창 색 `<meta name="theme-color">` — 「기본」은 OS 밝음·어두움 두 줄(`colors` = (밝음, 어두움)), 터미널 테마는 그
    팔레트 `--surface` 한 줄."""
    theme = st.get("theme")
    if theme in SURFACE:
        return f'<meta name="theme-color" content="{SURFACE[theme]}">'
    light, dark = colors
    return (f'<meta name="theme-color" content="{light}" media="(prefers-color-scheme:light)">'
            f'<meta name="theme-color" content="{dark}" media="(prefers-color-scheme:dark)">')


@functools.lru_cache(maxsize=1)
def boot_script():
    """첫 그리기 전 머리 인라인(판단 24) — 뿌리 `<html>` 바로 뒤, 셸 CSS 앞에 선다.

    기기 사본 `wd.view` 는 `{theme, fz_desk, fz_phone, talk_gap, talk_font, pending, at, srv}` 다(뒤의 둘이 없는 옛 사본이면 그 키는 서버 값) — `pending` 은 그 기기에 못 남긴 키 목록(옛 꼴 참·거짓도
    받는다: 참은 처음 세 키), `at` 은 그 기기에서 마지막으로 바꾼 시각(브라우저 시계), `srv` 는 사본이 맞춘 서버 값의 `at`(서버 시계 — 옛
    꼴에 없으면 남은 키가 없을 때 `at` 으로 읽는다).
    이긴다: 문서의 서버 `at`(뿌리 `data-view-at`)이 `srv` 보다 늦으면(`fresh`) 서버가 새것을 안다 — 남은 키 밖은 서버 값이고, 남은 키는
    그 `at` 이 서버 `at` 보다 늦을 때(서버 값이 없어도)만 기기 값이다(아니면 다른 기기가 더 늦게 남긴 값이 이긴다). 그때만 `wd.view` 를
    고른 값으로 덮는다. 아니면(같다·이르다 — HTTP 캐시로 다시 선 옛 문서, 빈 `at` 은 DB 를 못 읽은 문서) 사본이 새것이다 — 모든 키가
    기기 값이고 `wd.view` 를 쓰지 않는다(쓰면 다른 창에 `storage` 가 가서 옛 값으로 되돌린다).
    남은 키가 남으면 뿌리에 `data-view-pending="1"` 을 단다. 서버 테마는 늘 `data-view-srv-theme` 에 둔다(다시 남길 키를 서버 값과
    견주는 몫 — 뿌리 `data-theme` 는 뒤의 다른 스크립트가 바꿀 수 있다). 고른 결과는 뿌리 `wdViewBoot`(`{v, P, at, srv}`)로
    `web/view.js` 에 넘긴다. 그 뒤 `data-theme`·`data-scheme`(터미널은 `LIGHT` 로, 「기본」은 OS 질의 — 그 질의가 바뀌면 다시)·
    `--fz`(기기 꼴로 고른 px — 질의를 못 쓰면 데스크톱 꼴)와 곱 토큰(판 2) `--uz`·`--uzr`(px ÷ `DEF`, 소수 여섯째 자리까지 — 14 는
    `1`)·`data-big`(px ≥ `BIG` 일 때만), 대화 면이 읽는 `data-talk-gap`·`data-talk-font` 를 건다. 곱 토큰 셈은 `web/view.js` `rootFz` 와
    같다. 저장소·질의를 못 쓰는 창도 던지지 않는다.
    팀이 잠근 키(뿌리 `data-view-lock`, 이슈 #20575)는 어느 갈래에서든 서버 값이 이긴다 — 그 키의 기기 값과 남은 키 표시는 쓰지 않는다
    (`P` 에서 뺀다). 사본에는 그 키의 기기 값(`D`)을 그대로 두어 잠금이 풀린 뒤 내 값이 돌아온다. 이 경우만 `wdViewBoot` 에 `D`·`L` 을 더한다."""
    themes = json.dumps([v for v, _n in THEMES])
    light = json.dumps(sorted(LIGHT))
    steps = json.dumps(list(STEPS))
    names = json.dumps([k.removeprefix("view.") for k in KEYS])
    gaps = json.dumps([v for v, _n in TALK_GAPS])
    fonts = json.dumps([v for v, _n in TALK_FONTS])
    return ("<script>(function(){var d=document.documentElement;"
            "function g(k){return d.getAttribute(k)}function t(s){return Date.parse(s)}"
            "function c(k,x){return typeof A[k][0]==='string'?x:+x}function o(k,x){return A[k].indexOf(x)>=0}"
            f"var T={themes},L={light},F={steps},N={names},A={{theme:T,fz_desk:F,fz_phone:F,talk_gap:{gaps},talk_font:{fonts}}},K='{STORE_KEY}',at=g('data-view-at')||'',"
            "Q=(g('data-view-lock')||'').split(' ').map(function(s){return s.replace('view.','')}).filter(function(n){return N.indexOf(n)>=0}),"
            "S={theme:T.indexOf(g('data-theme'))>=0?g('data-theme'):T[0],"
            f"fz_desk:F.indexOf(+g('data-fz-desk'))>=0?+g('data-fz-desk'):{DEF},"
            f"fz_phone:F.indexOf(+g('data-fz-phone'))>=0?+g('data-fz-phone'):{DEF},"
            f"talk_gap:o('talk_gap',+g('data-talk-gap'))?+g('data-talk-gap'):{GAP_DEF},"
            "talk_font:o('talk_font',g('data-talk-font'))?g('data-talk-font'):A.talk_font[0]},"
            "v={},D={},W={},p=null,P=[],m=null,sv,fr,pk,i,k,x,pa,ok;"
            "try{p=JSON.parse(localStorage.getItem(K)||'null')}catch(e){}"
            "if(!p||typeof p!=='object')p=null;"
            "if(p)P=p.pending===true?N.slice(0,3):[].concat(p.pending||[]).filter(function(k){return N.indexOf(k)>=0});"
            "pa=p&&p.at?String(p.at):'';sv=p?String(p.srv||(P.length?'':pa)):'';"
            "P=P.filter(function(k){return Q.indexOf(k)<0});"
            "fr=!p||!!(at&&(!sv||t(at)>t(sv)));pk=!!(P.length&&(!at||(pa&&t(pa)>t(at))));"
            "for(i=0;i<N.length;i++){k=N[i];x=p?c(k,p[k]):null;ok=!!p&&o(k,x);"
            "v[k]=Q.indexOf(k)<0&&ok&&(!fr||(pk&&P.indexOf(k)>=0))?x:S[k];D[k]=ok?x:S[k];W[k]=Q.indexOf(k)<0?v[k]:D[k]}"
            "if(fr){if(!pk)P=[];if(!pk)pa=at;sv=at;"
            "try{localStorage.setItem(K,JSON.stringify({theme:W.theme,fz_desk:W.fz_desk,fz_phone:W.fz_phone,talk_gap:W.talk_gap,talk_font:W.talk_font,pending:P,at:pa,srv:sv}))}catch(e){}}"
            "try{m={v:v,P:P,at:pa,srv:sv};if(Q.length){m.D=D;m.L=Q}d.wdViewBoot=m;d.dataset.viewSrvTheme=S.theme;if(P.length)d.dataset.viewPending='1'}catch(e){}"
            "try{m=matchMedia('(prefers-color-scheme:dark)')}catch(e){}"
            "function sc(){var t=g('data-theme');"
            "d.setAttribute('data-scheme',t===T[0]||T.indexOf(t)<0?(m&&m.matches?'dark':'light'):(L.indexOf(t)>=0?'light':'dark'))}"
            # 관제소 앱 안인가(이슈 #20651) — 첫 그림 전에 달아야 안전 여백(`--sab`)이 처음부터 0 이다. 칸 문서는 맨 위 창의 값을 본다
            "try{if(top.wdNative&&top.wdNative.v===1)d.classList.add('wd-app')}catch(e){}"
            "try{d.setAttribute('data-theme',v.theme);d.setAttribute('data-talk-gap',v.talk_gap);d.setAttribute('data-talk-font',v.talk_font)}catch(e){}sc();"
            "try{if(m){if(m.addEventListener)m.addEventListener('change',sc);else if(m.addListener)m.addListener(sc)}}catch(e){}"
            f"x=v.fz_desk;try{{if(matchMedia('{PHONE_MQ}').matches)x=v.fz_phone}}catch(e){{}}"
            f"try{{k=''+Math.round(x/{DEF}*1e6)/1e6;d.style.setProperty('--fz',x+'px');d.style.setProperty('--uz',k);"
            f"d.style.setProperty('--uzr',k);if(x>={BIG})d.setAttribute('data-big','');else d.removeAttribute('data-big')}}catch(e){{}}"
            "})()</script>")
