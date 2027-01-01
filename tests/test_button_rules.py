"""머리 줄·도구 줄 단추 규칙 그물 ①②③④⑤(이슈 #20278 판 1·#20279 판 2, 정본 #20253 결정서 2.4절·8.2절, 사전 `docs/icons.md` 「뜻 사전」).

화면 HTML 을 콘솔이 내는 대로 받아 `html.parser` 로 나무를 짓고, 결정서 2.4절 「든다」 선택자 안의 동작 단추를 모아 잰다.
글자 수를 세는 정규식이 아니라 선택자 일치로 단추를 고른다 — 라이브 하네스(`tests/live/button-rules.mjs`)와 같은 규칙이다.

- ① 보이는 글이 있는 동작 단추는 `data-keep-label`(risk·next·clash)이 있고 글이 그 갈래의 이름으로 시작한다. 글이 없으면(아이콘만)
  `aria-label` 과 툴팁(`data-tip`·`title`)을 둘 다 든다.
- ② 단추 안에 `kbd`(글쇠)를 그리지 않는다. 키는 툴팁 끝과 `?` 목록이 싣는다(2-2).
- ③ 제품 소스에 `more_vert` 가 없다(3-1) — 더 보기는 `more_horiz` 하나다.
- ④ 제품 소스(개인 플러그인 빼고)가 쓰는 아이콘 이름이 모두 사전에 있고 표에서 한 줄에만 선다 — `ui.NAV`·`ui.SUBNAV` 에서만 오는
  이동 아이콘은 뺀다(결정서 판단 70).
- ⑤ 아이콘만 단추의 `aria-label` 과 툴팁 첫머리가 사전(`iconwords.ICONS`)의 그 아이콘 글 이름 틀이다.

값 고르기(세그먼트·칩·탭·고르기 칸)·넘침(`data-more-n`)·화면 이동 메뉴·메뉴 항목은 단추 규칙 밖이다(1-1·2.4절). 화면 JS 가 그리는 줄
(Git 작업대 `.gb-*`, DB 작업대의 JS 쪽, 검색 창 `.sw-bar`, 성능 `.pf-top`)은 서버 HTML 에 없다 — 각 플러그인의 소스 시험과
라이브 하네스가 잰다. 이 파일의 자체 시험(`test_net_*`)은 일부러 깨뜨린 HTML 을 먹여 그물이 실제로 빨강을 내는지 본다.
"""
import os
import re
from html.parser import HTMLParser

import pytest

import icon_scan
import iconwords
import tracker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ── 나무와 선택자 ──────────────────────────────────────────────────────────────────────────────

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class El:
    """요소 하나. `kids` 는 요소와 글(str)이 섞인다."""

    def __init__(self, tag, attrs, up):
        self.tag, self.attrs, self.up, self.kids = tag, attrs, up, []

    @property
    def classes(self):
        return set((self.attrs.get("class") or "").split())

    def walk(self):
        for k in self.kids:
            if isinstance(k, El):
                yield k
                yield from k.walk()

    def ancestors(self):
        n = self.up
        while n is not None:
            yield n
            n = n.up


def parse(markup):
    """HTML → 요소 나무. 닫는 태그가 어긋나면 가장 가까운 같은 태그까지 올린다."""
    root = El("#root", {}, None)

    class P(HTMLParser):
        cur = root

        def _open(self, tag, attrs):
            el = El(tag, {k: (v if v is not None else "") for k, v in attrs}, self.cur)
            self.cur.kids.append(el)
            return el

        def handle_starttag(self, tag, attrs):
            el = self._open(tag, attrs)
            if tag not in _VOID:
                self.cur = el

        def handle_startendtag(self, tag, attrs):
            self._open(tag, attrs)

        def handle_endtag(self, tag):
            n = self.cur
            while n is not root and n.tag != tag:
                n = n.up
            if n is not root:
                self.cur = n.up

        def handle_data(self, data):
            self.cur.kids.append(data)

    P(convert_charrefs=True).feed(markup)
    return root


def _compound(s):
    tag = (re.match(r"[a-z][a-z0-9]*|\*", s) or [""])[0]
    cls, ids, attrs = [], [], []
    for t in re.finditer(r"\.([\w-]+)|#([\w-]+)|\[([\w-]+)(?:([\^$*]?=)([^\]]*))?\]", s[len(tag):]):
        if t.group(1):
            cls.append(t.group(1))
        elif t.group(2):
            ids.append(t.group(2))
        else:
            attrs.append((t.group(3), t.group(4), (t.group(5) or "").strip("\"'")))
    return tag, cls, ids, attrs


def _attr_ok(have, op, want):
    return (op is None or (have == want if op == "=" else have.startswith(want) if op == "^=" else
                           have.endswith(want) if op == "$=" else want in have))


def _hit(el, c):
    tag, cls, ids, attrs = c
    return ((not tag or tag == "*" or el.tag == tag) and all(x in el.classes for x in cls)
            and all(el.attrs.get("id") == x for x in ids)
            and all(k in el.attrs and _attr_ok(el.attrs[k], op, v) for k, op, v in attrs))


def selector(sel):
    """쉼표 목록 × (`A B` 자손, `A > B` 자식) 선택자 → 일치 검사 대상. 태그·`.클래스`·`#아이디`·`[속성]`·`[속성=값]`(`^=`·`$=`·`*=` 포함) 만 읽는다."""
    out = []
    for part in sel.split(","):
        chain, comb = [], " "
        for t in re.findall(r">|[^\s>]+", part.strip()):
            if t == ">":
                comb = ">"
            else:
                chain.append((comb, _compound(t)))      # comb 는 이 조각과 앞 조각 사이의 결합자다
                comb = " "
        out.append(chain)
    return out


def matches(el, parsed):
    def go(e, chain, i):
        comb, c = chain[i]
        if not _hit(e, c):
            return False
        if i == 0:
            return True
        if comb == ">":
            return e.up is not None and go(e.up, chain, i - 1)
        return any(go(a, chain, i - 1) for a in e.ancestors())
    return any(go(el, ch, len(ch) - 1) for ch in parsed)


def closest(el, parsed):
    return any(matches(n, parsed) for n in (el, *el.ancestors()))


# ── 「든다」 줄과 단추 모으기 ──────────────────────────────────────────────────────────────────

# 결정서 2.4절 「든다」 선택자 — [이름, 선택자]. 서버가 그리는 줄만이다(화면 JS 가 그리는 줄은 위 머리말).
LINES = [
    ("셸 머리", "body > .top"), ("대화 머리", ".sc.talk > header.hd"), ("셸 칸 줄", ".deskbar, #desk-strip, #desk-sec"),
    ("이슈 도구 줄", ".wf-bar"), ("이슈 칩", ".iss-list > .chips"), ("이슈 칩 접기", "details.chipfold"), ("내가 만든 거르기", ".mv-f"),
    ("이슈 상세 손잡이", ".id-hrow"), ("맡길 거리", ".dlg-head"), ("대시보드", ".db-top"),
    ("코드 받기", ".lfetch"), ("코드 찾기", ".lfindcard"), ("문서", ".dh"), ("문서 부제", ".dh-sub"), ("회의록", ".mt-bar"),
    ("세션 거르기", ".fbox-bar"), ("알림 칩", ".nchips"), ("알림 모두 읽음", '.card > form[action$="/notifications/read"]'), ("일정", ".ctool"), ("일정 칩", ".fchips"),
    ("간트", ".card-head .ztools"), ("DB 머리", ".dbb-head"), ("DB 연결 줄", ".dbb-tbar"), ("DB 탭", ".dbb-tabs"),
]
# 동작 단추로 보는 요소(결정서 8.2절 ①의 `button, a.btn, a[role=button], summary` 에 제품이 실제로 쓰는 링크 꼴을 더했다)
_Q = selector("button, a.btn, a.ob, a.ni-new, a.dh-body, a.db-rf, a.mt-up, a.topsearch, a.toppop, a.topsec, a.tk-back, a.tk-sec, "
              "a[role=button], label.btn, label[for].tip, summary")
# 범위 밖(2.4·2.6절) — 최근 칩, 문서 묶음 접기, 목록 행, 판·메뉴·대화 상자 안, 본문 안내 띠
_OUT = selector(".rchip, .dh-tgl, .dh-gh, .dh-row, .row, .tk-title, .id-mpanel *, [popover] *, .menu *, .rmenu *, "
                ".band *, dialog *, .tk-thm *")      # `.tk-thm` — 좁은 꼴 더 보기 메뉴 안의 「보기 설정」 줄(메뉴 항목)
# 값 고르기(1-2)·화면 이동·단계 뒤로 — 단추 규칙 밖. `.ztools .zv` — 일정·간트 크기 무리의 가운데 값 단추(「100%」, 누르면 기본 — 2.7절)는
# 값이다. `.fchip` 은 켜진 필터 칩(`ui.filter_box(menu=)`, 이슈 #20485 판단 90)이라 `.chip` 과 같은 값 고르기다. 그 양옆 작게·크게(`remove`·`add`)는 아이콘만 단추라 그물 ①⑤ 가 「<이름표> 작게/크게」 이름을 잰다(이슈 #20279 판 2, 어긋남 19·20)
_VALUE_SELF = selector("[role=radio], [role=tab], [role=option], [role=menuitem], [role=menuitemradio], [aria-checked], "
                       ".chip, .fchip, a.stg-back, .topmenu, .topscope, .topother, .tk-fz1, .ztools .zv")
# `.tk-fz` — 대화 글자 크기 무리(작게·100%·크게)는 크기를 고르는 값 무리다(1-2·2.7절 「지금 그대로」). `.tk-fz1` 은 좁은 꼴의 같은 무리 한 단추다
_VALUE_UP = selector("[role=radiogroup], [role=tablist], [role=listbox], nav, .seg, .faces, .sbar, .vseg, .tk-fz, .nmore-list")      # `.nmore-list` — 「종류 더」 폼: 종류 고르기 칸과 그 제출 단추(값 고르기의 끝)
_NOT_TEXT = selector(".msr, kbd, .cnt, .dot, .sr, .n")


def _hidden(el):
    """틀·스크립트 안이면 단추가 아니다. `hidden` 속성이 선 단추는 센다 — 화면 마킹처럼 JS 가 켜 보이는 단추도 규칙을 따른다."""
    return any(n.tag in ("template", "script", "style", "head") for n in (el, *el.ancestors()))


def _text(el):
    out = []

    def go(n):
        for k in n.kids:
            if isinstance(k, str):
                out.append(k)
            elif not (matches(k, _NOT_TEXT) or "hidden" in k.attrs or k.tag in ("script", "style", "template")):
                go(k)
    go(el)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _icons(el):
    return [re.sub(r"\s+", "", "".join(k for k in x.kids if isinstance(k, str))) for x in el.walk()
            if "msr" in x.classes and "hidden" not in x.attrs]


def controls(markup, lines=LINES):
    """[{줄, 단추 요소, 글, 아이콘, aria, 툴팁, 표식, 글쇠 수, 값인가, 넘침인가}] — 「든다」 줄 안의 동작 단추."""
    root = parse(markup)
    allel = list(root.walk())
    seen, rows = set(), []
    for line, sel in lines:
        sel = selector(sel)
        for box in (e for e in allel if matches(e, sel)):
            if _hidden(box):
                continue
            for el in (box, *box.walk()):
                if id(el) in seen or not matches(el, _Q) or _hidden(el) or closest(el, _OUT):
                    continue
                seen.add(id(el))
                a = el.attrs
                rows.append({"line": line, "el": el, "text": _text(el), "icons": _icons(el), "aria": a.get("aria-label", ""),
                             "tip": a.get("data-tip") or a.get("title", ""), "keep": a.get("data-keep-label", ""),
                             "kbd": sum(1 for x in el.walk() if x.tag == "kbd"),
                             "value": matches(el, _VALUE_SELF) or closest(el, _VALUE_UP), "more": "data-more-n" in a})
    return rows


def _who(r):
    el = r["el"]
    return f'[{r["line"]}] {el.tag}{"".join("." + c for c in sorted(el.classes)[:3])} 「{r["text"] or r["aria"] or r["tip"]}」'


def check(markup, lines=LINES):
    """화면 HTML 하나에서 그물 ①②⑤ 의 어긋남 목록(글). 비면 규칙대로다."""
    bad = []
    for r in controls(markup, lines):
        who = _who(r)
        if r["kbd"] and not r["more"]:
            bad.append(f"② {who} 단추 안에 글쇠 {r['kbd']}개")
        if r["value"] or r["more"]:
            continue
        if r["text"]:
            if not r["keep"]:
                bad.append(f"① {who} 글자가 남았는데 data-keep-label 이 없다")
            elif r["keep"] not in iconwords.KEEP:
                bad.append(f"① {who} 모르는 갈래 {r['keep']!r}")
            elif not iconwords.keep_ok(r["keep"], r["text"]):
                bad.append(f"① {who} {r['keep']} 목록 밖 이름 — {iconwords.KEEP[r['keep']]}")
        elif r["icons"]:
            ic = r["icons"][0]
            if not r["aria"]:
                bad.append(f"① {who} 아이콘만인데 aria-label 이 없다")
            if not r["tip"]:
                bad.append(f"① {who} 아이콘만인데 툴팁(data-tip·title)이 없다")
            if ic not in iconwords.ICONS:
                bad.append(f"⑤ {who} 사전 밖 아이콘 {ic}")
            else:
                for what, label in (("aria-label", r["aria"]), ("툴팁", r["tip"])):
                    if label and not iconwords.name_ok(ic, label):
                        bad.append(f"⑤ {who} {what} 「{label}」 ∉ {ic} 의 이름 {iconwords.ICONS[ic]}")
    return bad


# ── 화면 렌더 — 콘솔을 실제로 띄워 라우트를 지난다(`tests/test_base_path.py` 와 같은 길) ───────────

TOKEN = "button-rules-token"
_SCREENS = {}                  # {이름: HTML} — 처음 시험이 한 번 짓고 나머지가 쓴다(HTML 은 값이라 시험 사이에 새지 않는다)


# 그물이 보는 화면 — 결정서 2.4절의 목록(`/decisions`·`/merge`·`/batch` 는 지금 「든다」 줄의 단추가 없어도 단추가 서면 잡히게 남긴다).
# 열쇠는 요청 경로다(이슈 번호는 N). 뒤 둘은 라우트를 안 지나는 렌더다.
SCREENS = ["/issues", "/issues?view=made", "/issues/N", "/issues/N/talk", "/secretary", "/decisions", "/talk",
           "/merge", "/code", "/plan", "/plan?view=gantt", "/delegate", "/notifications", "/dashboard", "/batch", "/sessions", "/keys",
           "/search?q=tip", "/docs", "/meetings", "/dbbench", "/gitbench", "/infra",
           "/dashboard?chrome=0", "/issues/N/talk?chrome=0",       # 따로 창 문서 — 머리의 「다시 붙이기」(`.topdock`·`.tk-dock`)가 선다
           "셸 문서(데스크톱 칸 줄)", "코드 랜딩 찾기 카드"]


def _render_all(monkeypatch, tmp_path):
    import codeview
    import console
    import desk
    import meetings
    import notify
    import ui
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    # 「새 창으로」 단추는 켠 채로 그린다 — 앞서 돈 시험이 설정 전체 폼을 저장해 `ui._POP` 을 끈 채 두면 `.toppop` 이 안 서서
    # 차례에 따라 졌다(`test_settings_number.py` 뒤에 돌 때, 이슈 #20708 리뷰).
    monkeypatch.setattr(ui, "_POP", {**ui._POP, "btn": True})
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "meetings"))
    os.makedirs(meetings.MEETINGS_DIR, exist_ok=True)
    meetings.create_meeting("00:00\n본문", "단추 규칙 회의", "paste")             # 회의록 도구 줄의 「STT 업로드」는 회의가 있어야 선다
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "단추 규칙 이슈", body="본문", state="doing", prio="high", size="M")
    finally:
        conn.close()
    notify.emit("batch", "배치 실패", body="job x", url="/batch", now="2026-12-17T09:00:00")   # 안 읽은 알림이 있어야 「모두 읽음」 카드가 선다
    hdr = {"X-Watchdog-Token": TOKEN}
    shots = {}
    with LiveConsole() as lc:
        for name in [n for n in SCREENS if n[0] == "/"]:
            p = name.replace("/N", f"/{iid}")
            for _hop in range(3):                                  # 조수 화면(`/secretary`)은 조수 대화로 넘어간다
                st, h, body = lc.request("GET", p, hdr)
                if 300 <= st < 400 and h.get("location"):
                    p = h["location"]
                    continue
                break
            assert st == 200, (name, p, st, body[:200])
            shots[name] = body
    shots["셸 문서(데스크톱 칸 줄)"] = desk.render_shell("/issues", solo=False)       # 칸 줄 끝 조수 — 한 화면씩이 아닌 탭 꼴
    assert 'id="desk-sec"' in shots["셸 문서(데스크톱 칸 줄)"]
    shots["코드 랜딩 찾기 카드"] = codeview._landing_find("")           # `/code` 랜딩은 저장소가 걸려야 서므로 그 카드 렌더 함수를 직접 부른다
    return shots


@pytest.fixture
def screens(monkeypatch, tmp_path):
    if not _SCREENS:
        _SCREENS.update(_render_all(monkeypatch, tmp_path))
    return _SCREENS


# ── 그물: 화면마다 ①②⑤ ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", SCREENS)
def test_screen_buttons_follow_the_rules(screens, name):
    bad = check(screens[name])
    assert not bad, f"{name} 단추 규칙 어긋남 {len(bad)}건:\n" + "\n".join(bad)


def test_net_sees_the_known_lines(screens):
    """그물이 빈손이 아니다 — 서버가 그리는 줄마다 단추를 하나 이상 본 곳이 있다(선택자가 어긋나 아무것도 못 보면 위 시험은 헛참이다)."""
    seen = {}
    for name, markup in screens.items():
        for r in controls(markup):
            seen.setdefault(r["line"], set()).add(name)
    must = ["셸 머리", "대화 머리", "셸 칸 줄", "이슈 도구 줄", "이슈 상세 손잡이", "맡길 거리", "대시보드", "코드 받기", "문서",
            "일정", "간트", "알림 모두 읽음", "DB 머리", "DB 연결 줄"]
    assert [m for m in must if m not in seen] == [], {m: sorted(seen.get(m, ())) for m in must}
    assert sum(len(controls(m)) for m in screens.values()) > 100
    # 줄 이름이 아니라 단추 자체로 봐야 하는 것 — `.mt-bar` 는 `.wf-bar` 와 같은 요소라 줄 이름을 「이슈 도구 줄」이 먼저 가져간다
    for name, cls in (("/meetings", "mt-up"), ("/dashboard?chrome=0", "topdock"), ("/issues/N/talk?chrome=0", "tk-dock"),
                      ("/decisions", "toppop"), ("/issues", "topsend"), ("/issues/N/talk", "tk-win")):
        assert any(cls in r["el"].classes for r in controls(screens[name])), f"{name} 의 .{cls} 단추를 못 봤다"


# ── 그물 ⑥: 빈 목록·오류 자리의 다음 동작(1-8) ────────────────────────────────────────────────────
# `data-keep-label="next"` 단추는 「든다」 줄 밖에도 선다(빈 목록·못 읽음 자리). 화면을 빈 자료·오류 대역으로 그려 그 단추를 모두 모으고,
# 보이는 글이 있고 그 글이 `KEEP["next"]` 이름이며 아이콘이 함께 서는지(아이콘+글자) 잰다. 자리 목록은 `docs/icons.md` 「빈·오류 자리 다음 동작」.

_EMPTY = {}

# 빈 자료로 라우트를 지나는 화면(트래커에 이슈 0건, 거르기 글 「zzz」 는 아무것에도 안 맞는다)
EMPTY_PATHS = ["/issues", "/issues?q=zzz", "/issues?view=made", "/issues?asked=1", "/issues?view=made&asked=1",
               "/issues?view=made&state=hold", "/issues?view=made&asked=1&report=1",
               "/notifications?q=zzz", "/keys", "/batch", "/docs?q=zzz", "/code", "/delegate", "/dashboard", "/merge",
               "/decisions", "/plan", "/plan?view=gantt", "/sessions", "/meetings", "/dbbench", "/gitbench", "/infra"]


# 자리마다 서야 하는 단추(이슈 #20506 판단표 — 서버가 그리는 자리). 이름만 모아 재면(아래 「known_spots」) 한 자리에서 단추가 사라져도
# 다른 자리의 같은 글이 가린다. 조각 이름은 `_failed_spots` 가 만든다
SPOT_NEXT = {
    "/issues?asked=1": ("내 요청 필터 끄기", "filter_list_off"),
    "/issues?view=made&asked=1": ("내 요청 필터 끄기", "filter_list_off"),
    "/issues?view=made&state=hold": ("필터 지우기", "filter_list_off"),
    "/issues?view=made&asked=1&report=1": ("필터 지우기", "filter_list_off"),
    "/plan?view=gantt": ("새 이슈", "note_add"),
    "/delegate": ("새 이슈", "note_add"),
    "이슈 상세 — 세션 상태 못 물어봄": ("다시 읽기", "refresh"),
    "내 요청 못 읽음": ("다시 읽기", "refresh"),
    "코드 — 브랜치 목록 실패": ("다시 읽기", "refresh"),
    "일정 — 간트 조회 실패": ("다시 읽기", "refresh"),
    "일정 — 보기 하나 조회 실패": ("다시 읽기", "refresh"),
    "단축키 조회 실패": ("다시 읽기", "refresh"),
    "배치 조회 실패": ("다시 읽기", "refresh"),
    "세션 목록 만들 수 없음": ("다시 읽기", "refresh"),
}


def _failed_spots(monkeypatch):
    """못 읽은 자리와 자료가 조금 있어야 서는 빈 자리 — 화면을 그리는 함수를 대역으로 부른다(이슈 #20506)."""
    import sqlite3
    import types
    import batch
    import codeview
    import flow_view
    import gitlog
    import issues
    import keys_page
    import plan
    import remotebranch
    import sessionlist
    import tracker

    def boom(exc):
        def f(*_a, **_k):
            raise exc
        return f
    conn = tracker.connect()
    iid = tracker.create(conn, "끝난 일", size="S")
    tracker.update(conn, iid, state="done")
    conn.close()
    out = {"이슈 상세 — 세션 상태 못 물어봄": issues.render_issue_detail(TOKEN, iid, agents_error="응답 없음")[1],
           "내 요청 못 읽음": flow_view.asked_line(flow_view.Asked({}, False), "/issues"),
           "일정 — 보기 하나 조회 실패": plan.render_page(TOKEN, view_raw="week", views=(
               types.SimpleNamespace(key="week", label="주", icon="calendar_view_week", render=boom(RuntimeError("깨짐"))),))}
    with monkeypatch.context() as m:
        m.setattr(remotebranch, "all_refs", boom(gitlog.GitError("git 이 답하지 않는다")))
        out["코드 — 브랜치 목록 실패"] = codeview._landing_card({"key": "edge", "label": "가짜", "base": "develop", "path": ROOT})
    locked = sqlite3.OperationalError("database is locked")
    with monkeypatch.context() as m:
        m.setattr(plan, "render_gantt", boom(locked))
        out["일정 — 간트 조회 실패"] = plan.render_page(TOKEN)
        m.setattr(keys_page, "_current", boom(locked))
        out["단축키 조회 실패"] = keys_page.render_page(TOKEN)
        m.setattr(batch, "_load", boom(locked))
        out["배치 조회 실패"] = batch.render_page(TOKEN)
        m.setattr(sessionlist, "_assembled", boom(locked))
        out["세션 목록 만들 수 없음"] = sessionlist.render_page(TOKEN, {})
    return out


def next_marks(markup):
    """[(글, 아이콘들)] — 화면의 `data-keep-label="next"` 단추 전부(틀·스크립트 안 빼고)."""
    return [(_text(el), _icons(el)) for el in parse(markup).walk()
            if el.attrs.get("data-keep-label") == "next" and not _hidden(el)]


def check_next(markup):
    bad = []
    for text, icons in next_marks(markup):
        if not text:
            bad.append(f"⑥ 보이는 글이 없는 다음 동작 단추(아이콘 {icons})")
        elif not iconwords.keep_ok("next", text):
            bad.append(f"⑥ 「{text}」 — KEEP['next'] 밖 이름")
        if not icons:
            bad.append(f"⑥ 「{text}」 — 아이콘 없이 글자만(1-8 은 아이콘+글자)")
    return bad


def _render_empty(monkeypatch, tmp_path):
    """빈 자료 화면들 + 오류·빈 자리를 직접 그린 조각(라우트로는 대역을 세우기 어려운 자리)."""
    import console
    import dash_model
    import dashboard_page
    import decisions
    import delegate_view
    import docs_page
    import flow_view
    import meetings
    import merge_queue
    import repos
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "meetings"))
    os.makedirs(meetings.MEETINGS_DIR, exist_ok=True)
    hdr = {"X-Watchdog-Token": TOKEN}
    shots = {}
    with LiveConsole() as lc:
        for p in EMPTY_PATHS:
            st, h, body = lc.request("GET", p, hdr)
            if 300 <= st < 400 and h.get("location"):
                st, h, body = lc.request("GET", h["location"], hdr)
            assert st == 200, (p, st, body[:200])
            shots[p] = body
    # 대시보드 절 — 못 읽음(「다시 읽기」)과 빈 꼴(「머지 큐 열기」)
    bad = dash_model._sec("merge")
    bad["err"], bad["err_btn"] = "tracker 기록을 읽으려 했지만 실패했다", ("다시 읽기", "/dashboard")
    none = dash_model._sec("batch")
    none["empty"], none["err_btn"] = "이 24시간에 배치가 한 번도 돌지 않았다.", ("배치 열기", "/batch")
    shots["대시보드 절 못 읽음·빈 꼴"] = dashboard_page._section(bad, [], []) + dashboard_page._section(none, [], [])
    # 문서 — 관제소 문서를 못 읽은 자리의 「저장소의 docs 폴더 보기」
    monkeypatch.setattr(docs_page, "tree_href", lambda: "/code/x/tree/docs")
    shots["문서 못 읽음"] = docs_page._console_block([], {})
    # 맡길 거리 — 바로가 비고 정리할 것만 있는 자리의 「#N 정리하러」
    shots["맡길 거리 정리하러"] = delegate_view._ready({"tidy": [{"id": 7}], "counts": {"tidy": 1}}, TOKEN, None, ("", ""))
    # 이슈·머지·결정 — 비었을 때와 보는 저장소가 빈 자리
    shots["이슈 빈 목록·범위 빈 자리"] = (flow_view.empty_list() + flow_view.scope_empty(repos.NO_REPO, 3, TOKEN)
                                   + flow_view.scope_empty("edge", None, TOKEN))
    shots["머지·결정 범위 빈 자리"] = merge_queue.no_lane_html(repos.NO_REPO, TOKEN) + decisions.scope_empty("edge", others=2)
    shots.update(_failed_spots(monkeypatch))
    return shots


@pytest.fixture
def empty_screens(monkeypatch, tmp_path):
    if not _EMPTY:
        _EMPTY.update(_render_empty(monkeypatch, tmp_path))
    return _EMPTY


FAILED_SPOTS = [k for k in SPOT_NEXT if not k.startswith("/")]


@pytest.mark.parametrize("name", EMPTY_PATHS + FAILED_SPOTS + ["대시보드 절 못 읽음·빈 꼴", "문서 못 읽음", "맡길 거리 정리하러",
                                                "이슈 빈 목록·범위 빈 자리", "머지·결정 범위 빈 자리"])
def test_net6_next_actions_show_icon_and_name(empty_screens, name):
    bad = check_next(empty_screens[name])
    assert not bad, f"{name} 다음 동작 어긋남 {len(bad)}건:\n" + "\n".join(bad)


@pytest.mark.parametrize("name", list(SPOT_NEXT))
def test_net6_each_spot_has_its_next_action(empty_screens, name):
    """판단표가 단추를 두기로 한 자리마다 그 단추가 그 아이콘으로 선다(이슈 #20506)."""
    want, ic = SPOT_NEXT[name]
    assert [t for t, i in next_marks(empty_screens[name]) if t == want and ic in i], (name, next_marks(empty_screens[name]))


def test_net6_sees_the_known_spots(empty_screens):
    """그물이 빈손이 아니다 — 서버가 그리는 빈·오류 자리의 다음 동작을 모두 본다(`docs/icons.md` 「빈·오류 자리 다음 동작」 표)."""
    seen = {t for m in empty_screens.values() for t, _i in next_marks(m)}
    want = {"새 이슈", "통합 검색에서 「zzz」 찾기", "본문에서 「zzz」 찾기", "다시 읽기", "배치 열기", "저장소의 docs 폴더 보기(코드 화면)",
            "#7 정리하러", "안 정함 3건 보기", "머지 큐 보기", "전체 줄 보기", "저장소 고르기"}
    assert want <= seen, sorted(want - seen)


@pytest.mark.parametrize("what,markup", [
    ("글 없는 다음 동작", '<button type="button" data-keep-label="next"><span class="msr">refresh</span></button>'),
    ("목록 밖 이름", '<button type="button" data-keep-label="next"><span class="msr">refresh</span>새로 받기</button>'),
    ("아이콘 없는 글자만", '<a class="btn" data-keep-label="next" href="#">다시 읽기</a>'),
])
def test_net6_catches_a_broken_next_action(what, markup):
    assert check_next(f"<div>{markup}</div>"), what
    assert check_next('<div><button data-keep-label="next"><span class="msr">refresh</span>다시 읽기</button></div>') == []


# 화면 JS 가 그리는 빈·오류 자리 — 렌더 HTML 에 없다. 파일마다 표식 수와 글을 소스에서 잰다(플러그인 `test_gbbuttons.py` 와 같은 길).
# {파일: [(글, 표식 둘레에 설 아이콘)]} — 글이 소스 식이면(검색 창의 `esc(a.label)` 등) 글 자리에 그 식을 적고 이름은 아래 시험이 잰다.
JS_NEXT = {
    "web/madelist.js": [("다시 받기", "refresh")],
    "web/talklist.js": [("다시 읽기", "refresh")],
    "web/sessions.js": [("다시 읽기", "refresh")],
    "web/frag.js": [("다시 읽기", "refresh")],               # 글 하나(`REREAD`)를 세 자리가 쓴다 — 아래 시험이 센다
    "web/next.js": [("다시 읽기", "refresh")],
    "web/todos.js": [("다시 읽기", "refresh")],               # frag.js 「모으는 중」 포기의 쌍둥이 — 동작 뒤 다시 받기가 끝내 못 받은 자리
    "web/flow.js": [("다시 받기", "refresh"), ("다시 받기", "refresh")],
    "web/batchteam.js": [("다시 받기", "refresh")],
    "web/talkmine.js": [("다시 받기", "refresh"), ("다시 받기", "refresh"), ("필터 지우기", "filter_list_off")],      # 앞은 편 답(#20883)
    "web/talkfind.js": [("T.retry", "refresh"), ("T.toolGo", "build"), ("T.global", "search")],
    "web/talkbg.js": [("다시 받기", "refresh")],
    "web/resv.js": [("다시 받기", "refresh")],
    "web/rowpanel.js": [("다시 받기", "refresh")],
    "web/scope.js": [("다시 받기", "refresh")],
    "web/sessionchat.js": [("지금 다시 보기", "refresh"), ("다시 받기", "refresh")],
    "web/skyline.js": [("다시 세기", "refresh"), ("다시 세기", "refresh")],
    "web/screensend.js": [("다시 읽기", "refresh")],
    "web/perf.js": [("점검 탭 열기", "arrow_right_alt")],
    "web/searchwin.js": [("이어서 찾기", "nextIc"), ("다시 찾기", "nextIc"), ("다시 찾기", "nextIc"), ("alt[1]", "nextIc"), ("다시 받기", "nextIc"), ("경로 풀고 보기", "nextIc"), ("다시 찾기", "nextIc"), ("전체에서 보기", "nextIc"), ("esc(a.label)", "nextIc"),
                         ("esc(bz.act.label)", "nextIc")],
}
_JS_MARK = re.compile(r"""data-keep-label="next"|'data-keep-label',\s*'next'""")


def test_net6_script_next_actions_have_icon_and_name():
    for rel, want in JS_NEXT.items():
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            src = f.read()
        marks = [m.start() for m in _JS_MARK.finditer(src)]
        assert len(marks) == len(want), f"{rel} 의 다음 동작 표식 {len(marks)}개 ≠ 표 {len(want)}개 — 자리를 더했으면 JS_NEXT 와 docs 표에 함께 적는다"
        for at, (label, ic) in zip(marks, want):
            win = src[max(0, at - 320):at + 260]
            assert label in win, (rel, label, win[260:520])
            assert ic in win, f"{rel} 「{label}」 둘레에 아이콘 {ic} 이 없다(1-8 은 아이콘+글자)"
            if re.fullmatch(r"[^\x00-\x7f ].*", label):
                assert iconwords.keep_ok("next", label), (rel, label)


def test_net6_frag_uses_its_reread_button_in_all_three_dead_ends():
    """조각을 끝내 못 받은 세 자리(「모으는 중」 포기 · 고정 간격 멈춤 · 카드 못 불러옴)가 같은 단추를 쓰고, 글 속 링크 「새로고침」이 남지 않았다."""
    for rel, n in (("web/frag.js", 4), ("web/next.js", None), ("web/todos.js", None), ("web/talklist.js", None), ("web/sessions.js", None)):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            src = f.read()
        assert ">새로고침</a>" not in src and "textContent='새로고침'" not in src, rel
        assert n is None or src.count("REREAD") == n, rel        # 선언 하나 + 쓰는 자리 셋


def test_net6_searchwin_next_buttons_have_a_press_handler():
    """검색 창 다음 동작 단추의 `data-act` 마다 누름을 받는 갈래(`k === '…'`)가 있다 — 줄을 지우면 글과 아이콘만 남은 죽은 단추가 된다."""
    with open(os.path.join(ROOT, "web/searchwin.js"), encoding="utf-8") as f:
        src = f.read()
    acts = set(re.findall(r'data-act="([a-z0-9-]+)"[^>]*data-keep-label="next"', src))
    assert {"retry", "l0-retry", "path-clear"} <= acts
    assert [a for a in sorted(acts) if f"k === '{a}'" not in src] == []
    assert re.search(r"k === 'l0-retry'\)\{ reloadL0\(\);", src)          # 「다시 받기」는 목록을 다시 받는다


def test_net6_script_dynamic_names_are_listed():
    """글이 소스 식인 단추의 이름 — 대화 찾기 `T`, 검색 창 0건·실패 단추(`web/search.js` 의 0건 동작 글과 탭 이름)."""
    with open(os.path.join(ROOT, "web/talkfind.js"), encoding="utf-8") as f:
        tf = f.read()
    for k in ("retry", "toolGo", "global"):
        name = re.search(k + r": '([^']+)'", tf).group(1)
        assert iconwords.keep_ok("next", name), (k, name)
    with open(os.path.join(ROOT, "web/search.js"), encoding="utf-8") as f:
        sj = f.read()
    labels = dict(re.findall(r"(\w+): '([^']+)'", re.search(r"var TAB_LABEL = \{([^}]*)\}", sj).group(1)))
    names = [labels[t] + "에서 보기 (3)" for t in labels if t != "all"] + ["전체에서 보기"]
    names += re.findall(r"act: '(?:path-clear|path-fix|retry)', label: '([^']+)'", sj) + ["사본까지 찾기", "안 본 3곳에서 찾기 — 코드 화면"]
    names += ["본문에서 찾기", "코드 이름에서 찾기", "전체에서 찾기"]                          # searchwin.js errHTML 의 alt[1]
    assert "사본까지 찾기" in sj and "'안 본 '" in sj
    bad = [n for n in names if not iconwords.keep_ok("next", n)]
    assert not bad and len(names) >= 14, bad


# ── 그물 ③ 제품 소스에 more_vert 0건 ────────────────────────────────────────────────────────────

def test_product_source_has_no_more_vert():
    """더 보기는 `more_horiz` 하나다(3-1). 소스 스캔은 `icon_scan`(재생성·그물이 쓰는 한 벌)이다 — 테스트·문서·시안은 대상 밖이다."""
    where = sorted(icon_scan.scan_sources().get("more_vert", ()))
    assert where == [], f"more_vert 가 남은 곳: {where}"


# ── 사전: 상수 ↔ docs/icons.md 표 ↔ 폰트 보유 목록 ──────────────────────────────────────────────

def _dict_rows():
    """`docs/icons.md` 「뜻 사전」 표 → [(아이콘 이름들, 글 이름 칸, 폰트 칸)]. 열 순서는 표 머리가 정한다."""
    text = open(os.path.join(ROOT, "docs", "icons.md"), encoding="utf-8").read()
    sect = text[text.index("## 뜻 사전"):]
    sect = sect[:sect.index("\n## ", 5)] if "\n## " in sect[5:] else sect
    rows, head = [], None
    for ln in sect.splitlines():
        if not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if cells[0] == "아이콘":
            head = cells
            continue
        if head is None or set(cells[0]) <= set("-: "):
            continue
        rows.append((re.findall(r"`([a-z_0-9]+)`", cells[0]), cells[head.index("글 이름")], cells[head.index("폰트")]))
    return rows


def test_dictionary_table_and_constant_name_the_same_icons():
    docs = [n for names, _c, _f in _dict_rows() for n in names]
    assert len(docs) == len(set(docs)), f"표에 같은 아이콘이 두 줄이다(뜻 하나에 이름 하나, 3-1): {sorted(n for n in docs if docs.count(n) > 1)}"
    assert sorted(set(docs) ^ set(iconwords.ICONS)) == [], "표와 iconwords.ICONS 의 아이콘이 다르다 — 새 아이콘은 둘에 같은 커밋으로 올린다"


def test_net4_every_product_icon_is_in_the_dictionary():
    """④ 제품 소스가 쓰는 아이콘 이름이 모두 뜻 사전(`iconwords.ICONS`)에 있고, 표에서 한 줄에만 선다(3-1, 결정서 8.2절).
    개인 플러그인은 빼고(`personal_root=""`), 상수 테이블 가운데 `ui.NAV`·`ui.SUBNAV` 만 빼고 걷는다(`nav=False`) — 이동 아이콘은
    사전 범위 밖이지만 같은 이름을 다른 자리에서 쓰면 그 자리 때문에 사전에 든다."""
    used = icon_scan.scan_sources(personal_root="", nav=False)
    missing = {n: sorted(used[n])[:3] for n in sorted(used) if n not in iconwords.ICONS}
    assert not missing, f"뜻 사전에 없는 아이콘 — iconwords.ICONS 와 docs/icons.md 표에 한 줄씩 더한다: {missing}"
    docs = [n for names, _c, _f in _dict_rows() for n in names]
    assert sorted({n for n in docs if docs.count(n) > 1}) == [], "표에서 두 줄에 선 아이콘"


def test_net4_nav_icons_are_left_out_only_when_nothing_else_uses_them():
    """④ 가 빼는 것은 `ui.NAV`·`ui.SUBNAV` 에서만 오는 이름뿐이다 — 그 밖 자리에서도 쓰는 이동 아이콘(`forum` 등)은 남는다."""
    nav, full = icon_scan.nav_icons(), set(icon_scan.scan_sources(personal_root=""))
    left_out = full - set(icon_scan.scan_sources(personal_root="", nav=False))
    assert left_out and left_out <= nav, sorted(left_out - nav)
    assert "forum" in nav and "forum" not in left_out


# ── 한 이름 한 뜻의 자리(이슈 #20504) ────────────────────────────────────────────────────────────
# 한때 여러 뜻으로 쓰던 열여섯 이름이 지금 한 뜻만 가진다. 이름마다 그 뜻과, 그 뜻으로 쓰는 파일을 못박는다 — 다른 파일이 같은 이름을
# 쓰면 새 뜻이 끼어들었는지(3-1 어김) 사람이 한 번 보게 한다. 파일 목록은 `icon_scan.scan_sources(nav=False)` 가 보는 자리 그대로다
# (`<상수 테이블>` 은 튜플·딕트 값이라 정규식이 못 보는 자리의 가짜 항목). 개인 플러그인은 목록에 안 든다 — 개인 묶음이 없는 체크아웃에서도
# 같은 결과여야 해서 `personal_root=""` 로 잰다.
ONE_MEANING = {
    "call_split": ("결정", ["<상수 테이블>", "decision_panel.py", "next_view.py", "settled_page.py", "statusbar.py", "talkview.py", "web/keys.js"]),
    "account_tree": ("머지 큐", ["<상수 테이블>", "codestage_view.py", "flow_view.py", "merge_queue.py", "next_view.py", "sessionchat.py", "statusbar.py"]),
    "tag": ("이슈 번호(#)", ["<상수 테이블>", "customer_page.py"]),
    "sync": ("맞추기(갱신·끊김·불러오는 중)", ["<상수 테이블>", "issues.py", "line_view.py", "merge_band.py", "merge_rows_view.py", "sessionchat.py", "statusbar.py",
                                              "team_page.py", "web/sessionchat.js", "web/talkbg.js"]),
    "vertical_align_top": ("화면 맨 위로", ["ui.py"]),
    "update": ("업데이트 확인", ["<상수 테이블>", "batch.py", "update_page.py"]),
    "arrow_back": ("돌아가기", ["plugins/meetings/web/make.js", "<상수 테이블>", "console.py", "docs_page.py", "merge_gate_view.py", "repos_steps.py", "retention_clean_page.py",
                               "share_page.py", "talkview.py", "term_view.py", "web/idvals.js", "web/searchwin.js", "web/sessionchat.js"]),
    "arrow_downward": ("아래로(찾은 곳·내 글 사이 내리기)", ["stageshell.py", "web/around.js", "web/sessionchat.js", "web/talkfind.js", "web/talkmine.js"]),
    "hourglass_top": ("기다리는 중·하는 중", ["web/share.js", "plugins/meetings/join_page.py", "plugins/meetings/photo_page.py", "<상수 테이블>", "batch.py", "issue_summary.py", "next_view.py", "plugins/dbbench/web/dbbench.js",
                                            "plugins/gitbench/web/gitbench.js", "plugins/meetings/meetings.py", "plugins/meetings/memos.py", "plugins/meetings/thoughts_work.py", "plugins/meetings/ideacall_page.py",
                                            "retention_clean_page.py", "talklist.py", "update_page.py", "usage_page.py", "web/mark.js",
                                            "web/screensend.js", "web/talkbg.js", "web/issuefind.js"]),
    "flag": ("내 차례·챙길 차례", ["<상수 테이블>", "issue_report_view.py", "recheck_view.py", "statusbar.py", "talkview.py"]),
    # 아이디어의 「일 아님」(이슈 #20856)도 지우지 않고 넣어 두는 것이고 그 행에서 되돌린다
    "inventory_2": ("보관", ["codepick.py", "flow_view.py", "issues.py", "next_view.py", "now_view.py", "plainpage.py",
                             "plugins/meetings/thoughts_page.py", "plugins/meetings/thoughts_work.py",
                             "remoteview.py", "talkview.py"]),
    "lock_open": ("권한 승인", ["statusbar.py"]),
    "build": ("도구·셸 작업", ["sessionchat.py", "talkview.py", "web/talkbg.js", "web/talkfind.js"]),
    "replay": ("다시 하기(재시도·다시 보내기)", ["plugins/meetings/join_page.py", "plugins/meetings/photo_page.py", "plugins/meetings/web/photoadd.js", "flow_view.py", "merge_band.py", "next_view.py", "team_page.py", "web/herask.js",
                                          "chatstt_view.py", "web/talkrec.js"]),
    "format_list_bulleted": ("목록으로·목록 보기", ["flow_view.py", "plugins/google/chat.py", "projects.py"]),
}


def one_meaning_problems(used, table=ONE_MEANING):
    """`used`(아이콘 이름 → 쓰는 파일 집합)가 `table`(이름 → (뜻, 허용 파일 목록))과 같은지 잰다. 어긋난 줄을 글로 돌려준다.
    목록 밖 파일이 쓰면 새 뜻이 끼어들었을 수 있고, 목록 안 파일이 안 쓰면 목록이 거짓이 된다 — 둘 다 사람이 한 번 보게 한다."""
    out = []
    for name, (meaning, files) in sorted(table.items()):
        have = set(used.get(name, ()))
        for f in sorted(have - set(files)):
            out.append(
                f"{f} 가 아이콘 「{name}」 을 쓴다 — 「{name}」 은 「{meaning}」 한 뜻이다(3-1). 그 파일의 뜻이 「{meaning}」 이 맞는지 보고, 맞으면 "
                f"tests/test_button_rules.py ONE_MEANING[\"{name}\"] 목록에 「{f}」 를 더해라. 다른 뜻이면 이 이름을 쓰지 말고 "
                f"docs/icons.md 뜻 사전에서 그 뜻의 아이콘을 골라라.")
        for f in sorted(set(files) - have):
            out.append(f"ONE_MEANING[\"{name}\"] 목록의 「{f}」 가 더는 「{name}」 을 안 쓴다 — 목록에서 뺀다(목록은 지금 쓰는 파일만 든다).")
    return out


def test_net4_split_names_keep_one_meaning_in_their_files():
    """④의 뒤 시험 — 뜻을 가르고 난 열여섯 이름은 지정한 파일에서만 쓴다(이슈 #20504). 새 파일이 이 이름을 쓰면 뜻이 맞는지 사람이 본다.
    못 잡는 것: 이미 목록에 든 파일(「<상수 테이블>」 칸 포함)이 다른 뜻으로 이 이름을 더 쓰는 것은 알아채지 못한다 — 새 파일만 잡는다."""
    used = icon_scan.scan_sources(personal_root="", nav=False)
    assert one_meaning_problems(used) == [], "\n" + "\n".join(one_meaning_problems(used))


def test_net4_split_names_table_is_in_the_dictionary():
    """표의 이름은 모두 뜻 사전에 있고, 뜻은 빈 글이 아니다."""
    assert [n for n in ONE_MEANING if n not in iconwords.ICONS] == []
    assert all(m.strip() and files for m, files in ONE_MEANING.values())


def test_net4_split_names_catch_a_new_user_and_a_stale_entry():
    """그물이 빈손이 아니다 — 가짜 스캔 결과에 목록 밖 파일을 심으면 파일·이름·뜻·고치는 길을 말하고, 목록 안 파일이 빠져도 건다."""
    table = {"flag": ("내 차례·챙길 차례", ["a.py", "b.py"])}
    assert one_meaning_problems({"flag": {"a.py", "b.py"}}, table) == []
    planted = one_meaning_problems({"flag": {"a.py", "b.py", "new_screen.py"}}, table)
    assert len(planted) == 1
    for need in ("new_screen.py", "「flag」", "내 차례·챙길 차례", "ONE_MEANING", "뜻 사전"):
        assert need in planted[0], (need, planted[0])
    stale = one_meaning_problems({"flag": {"a.py"}}, table)
    assert len(stale) == 1 and "b.py" in stale[0] and "더는" in stale[0]
    assert one_meaning_problems({}, table) != []                       # 이름을 아무도 안 쓰면 목록 둘이 다 거짓이다


def test_dictionary_names_match_the_table_column():
    """표 「글 이름」 칸이 상수의 이름 틀을 그대로 든다(정규식의 `.+` 자리는 표에서 `<…>` 로 적는다). 틀이 없는 아이콘은 칸이 「—」다."""
    for names, cell, _font in _dict_rows():
        for ic in names:
            tpl = iconwords.ICONS[ic]
            if not tpl:
                assert cell == "—", f"{ic}: 이름 틀이 없는데 표 칸이 「{cell}」"
                continue
            for pat in tpl:
                for piece in re.split(r"\.\+|\(\?:[^)]*\)\?", pat):
                    assert piece.strip() in cell, f"{ic}: 틀 「{pat}」의 「{piece.strip()}」이 표 「글 이름」 칸 「{cell}」에 없다"


def test_dictionary_font_column_matches_the_manifest():
    """표 「폰트」 칸이 「밖」인 아이콘이 폰트 보유 목록 밖인 아이콘과 같다 — 재생성하면 표도 같이 고친다."""
    have = icon_scan.manifest_names()
    out_docs = {n for names, _c, font in _dict_rows() if font.startswith("밖") for n in names}
    out_real = {n for n in iconwords.ICONS if n not in have}
    assert out_docs == out_real, (sorted(out_docs ^ out_real))


def test_dictionary_shape_and_json():
    j = iconwords.as_json()
    assert set(j) == {"icons", "keep"} and set(j["keep"]) == {"risk", "next", "clash"}
    for ic, names in j["icons"].items():
        assert re.fullmatch(r"[a-z][a-z_0-9]*", ic), ic
        for n in names:
            re.compile("^" + n)                                  # 하네스가 `new RegExp('^' + n)` 으로 읽는다 — 정규식으로 컴파일돼야 한다
            assert not re.search(r"[\\\[\]{}^$]", n), (ic, n)        # JS 와 같이 읽는 꼴만
    # 이름 하나가 뜻 둘에 오르지 않는다(3-1). `add`·`unfold_*` 의 「도구 보기」처럼 한 뜻의 짝 이름은 같은 말머리로 묶인다
    owners = {}
    for ic, names in iconwords.ICONS.items():
        for n in names:
            owners.setdefault(n, []).append(ic)
    shared = {n: o for n, o in owners.items() if len(o) > 1}
    assert shared == {"도구 보기": ["unfold_less", "density_small", "unfold_more"]}, shared
    assert "more_vert" not in iconwords.ICONS


def test_every_icon_only_name_in_the_spec_is_reachable():
    """결정서 4절·6절의 아이콘만 단추 이름이 그 아이콘의 틀로 읽힌다(틀이 빠지면 새 화면이 헛빨강이거나 헛초록이다)."""
    ok = {("search", "검색"), ("search", "검색 — 화면 안·파일"), ("screenshot_monitor", "화면 보내기"), ("ads_click", "화면 마킹 — 고칠 자리를 찍는다 (m)"),
          ("chevron_left", "뒤로 — 이슈"), ("chevron_left", "앞 주"), ("chevron_right", "다음 날"), ("more_horiz", "더 보기 — 보기"),
          ("refresh", "다시 읽기"), ("open_in_new", "새 창으로 열기 — 이 대화만"), ("open_in_new", "따로 열기 — 이 화면만 따로 창으로 연다"),
          ("open_in_browser", "다시 붙이기"), ("find_in_page", "이 대화에서 찾기"), ("find_in_page", "본문에서 찾기"), ("tune", "보기 설정 — 100%"),
          ("tune", "보기 설정"), ("remove", "글자 작게 (관제소 전체)"), ("add", "연결 추가 (n)"), ("unfold_less", "도구 보기: 묶음"),
          ("keyboard", "이 화면 단축키 (?)"), ("today", "오늘"), ("note_add", "새 이슈 — 첫 말 (n)"), ("filter_list", "필터"),
          ("visibility", "미리보기"), ("mic", "STT 업로드"), ("pause", "멈춤 — 그래프와 표 (p)"), ("push_pin", "고정"), ("edit", "편집"),
          ("forum", "대화 목록"), ("my_location", "현재 브랜치로"), ("star", "즐겨찾기만 보기"), ("close", "닫기")}
    assert [(i, n) for i, n in sorted(ok) if not iconwords.name_ok(i, n)] == []
    no = {("filter_list", "필터 지우기"), ("search", "찾기"), ("refresh", "다시 세기"), ("refresh", "새로고침"), ("more_horiz", "보기 더"),
          ("tune", "보기"), ("open_in_new", "이 대화만 새 창으로 연다"), ("chevron_left", "돌아가기"), ("no_such_icon", "닫기")}
    assert [(i, n) for i, n in sorted(no) if iconwords.name_ok(i, n)] == []


# ── 자체 시험: 일부러 깨뜨린 HTML 이 그물에 걸린다 ─────────────────────────────────────────────────

def _bar(*btns, cls="wf-bar"):
    return f'<div class="{cls}">{"".join(btns)}</div>'


def _ib(icon, aria="", tip=None, extra="", inner_after=""):
    tip = aria if tip is None else tip
    a = f' aria-label="{aria}"' if aria else ""
    t = f' data-tip="{tip}" title="{tip}"' if tip else ""
    return f'<button type="button"{a}{t}{extra}><span class="msr" aria-hidden="true">{icon}</span>{inner_after}</button>'


GOOD = _bar(
    _ib("edit", "편집", "편집 — 제목·본문을 고친다"),
    _ib("search", "검색", "검색 (/)"),
    '<button type="button" data-keep-label="risk"><span class="msr">check_circle</span> 완료</button>',
    '<a class="btn" data-keep-label="clash" href="#"><span class="msr">room_service</span> 조수</a>',
    '<button type="button" role="radio" aria-checked="true">차례별</button>',                       # 값 고르기 — 글자만이어도 된다
    '<button type="button" data-more-n="3">3개 더</button>',                                     # 넘침
    '<details class="rowmenu"><summary aria-label="더 보기 — 보기" data-tip="더 보기 — 보기"><span class="msr">more_horiz</span></summary>'
    '<div class="rmenu"><a class="mi" href="#">사슬 보기</a></div></details>',
)


def test_next_labels_in_the_workbench_scripts_are_listed():
    """빈 목록·오류 자리의 다음 동작(1-8)은 「든다」 줄 밖이라 렌더 그물이 못 본다 — 두 작업대 스크립트의 글을 소스에서 잰다."""
    seen = 0
    for rel in ("plugins/dbbench/web/dbbench.js", "plugins/gitbench/web/gitbench.js"):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            src = f.read()
        names = re.findall(r"'data-keep-label': 'next'\s*\},\s*icon\('[a-z_]+'\),\s*'([^']+)'", src)    # 아이콘+글자(1-8)
        assert len(names) == src.count("'data-keep-label': 'next'"), f"{rel} 에 글을 못 읽은 단추가 있다"
        bad = [n for n in names if not iconwords.keep_ok("next", n)]
        assert not bad, f"{rel} — iconwords.KEEP['next'] 에 없는 이름 {bad}"
        seen += len(names)
        if rel.endswith("gitbench.js"):
            assert "저장소 더하기" in names                          # 고를 저장소가 없는 작업대의 하나뿐인 길(이슈 #20506 판단 13)
    assert seen >= 10
    for n in ("새 이슈", "저장소 고르기", "머지 큐 보기", "전체 줄 보기", "안 정함 3건 보기"):      # 서버가 그리는 빈 자리 단추
        assert iconwords.keep_ok("next", n), n


def test_net_passes_a_well_formed_bar():
    assert len(controls(GOOD)) >= 5
    assert check(GOOD) == []


@pytest.mark.parametrize("what,markup,rule", [
    ("① 글자인데 표식 없음", _bar('<button type="button"><span class="msr">edit</span> 편집</button>'), "①"),
    ("① 표식은 있는데 그 갈래 이름이 아니다", _bar('<button type="button" data-keep-label="risk"><span class="msr">edit</span> 편집</button>'), "①"),
    ("① 모르는 갈래", _bar('<button type="button" data-keep-label="whatever">완료</button>'), "①"),
    ("① 아이콘만인데 aria-label 없음", _bar(_ib("edit", "", "편집")), "①"),
    ("① 아이콘만인데 툴팁 없음", _bar(_ib("edit", "편집", "")), "①"),
    ("② 단추 안 글쇠", _bar('<button type="button" data-keep-label="clash" href="#"><span class="msr">room_service</span> 조수<kbd>g</kbd></button>'), "②"),
    ("② 아이콘만 단추 안 글쇠", _bar(_ib("search", "검색", "검색", inner_after="<kbd>/</kbd>")), "②"),
    ("⑤ 사전 밖 아이콘", _bar(_ib("more_vert", "더 보기", "더 보기")), "⑤"),
    ("⑤ aria-label 이 그 아이콘의 이름이 아니다", _bar(_ib("refresh", "다시 세기", "다시 읽기")), "⑤"),
    ("⑤ 툴팁 첫머리가 그 아이콘의 이름이 아니다", _bar(_ib("refresh", "다시 읽기", "목록을 다시 읽는다")), "⑤"),
    ("⑤ 이름 앞머리만 같다(「필터」≠「필터 지우기」)", _bar(_ib("filter_list", "필터 지우기", "필터 지우기")), "⑤"),
    ("⑤ 다른 뜻의 이름(검색 아이콘에 「찾기」)", _bar(_ib("search", "찾기", "찾기 (f)")), "⑤"),
])
def test_net_catches_a_broken_button(what, markup, rule):
    bad = check(markup)
    assert bad and all(b.startswith(rule) for b in bad[:1]), (what, bad)


def test_net_ignores_what_the_rules_leave_out():
    """값 고르기·넘침·메뉴 항목·판 안·최근 칩은 글자만이어도 된다. 「든다」 줄 밖의 단추도 이 그물이 안 본다."""
    markup = (_bar('<button type="button" role="radio">차례별</button>', '<a class="chip on" href="#">전체 3</a>',
                   '<button type="button" data-more-n="9">9개 더</button>',
                   '<div class="rmenu"><button type="button">사슬 보기</button></div>',
                   '<div class="id-mpanel"><button type="button"><span class="msr">edit_note</span> 요약설명</button></div>',
                   '<a class="chip rchip" href="#">#1</a>')
              + '<div class="card"><button type="button"><span class="msr">edit</span> 줄 밖 단추</button></div>')
    assert check(markup) == []


def test_net_selectors_pick_the_right_lines():
    """선택자 읽기 — 자식(`>`)과 자손, 클래스 묶음, 쉼표, 틀(`template`) 안."""
    m = ('<body><div class="top"><button type="button" data-keep-label="risk">완료</button></div>'
         '<div class="wrap"><div class="top"><button type="button">깊은 곳</button></div></div>'
         '<div class="sc talk"><header class="hd"><button type="button">머리</button></header></div>'
         '<template><div class="ctool"><button type="button">숨김</button></div></template></body>')
    got = {(r["line"], r["text"]) for r in controls(m)}
    assert ("셸 머리", "완료") in got and ("대화 머리", "머리") in got
    assert not any(t in ("깊은 곳", "숨김") for _l, t in got), got


def test_net_more_vert_scan_sees_a_planted_icon(tmp_path):
    """③ 의 소스 스캔은 심은 `more_vert` 를 잡는다(파이썬 리터럴과 화면 JS 둘 다)."""
    (tmp_path / "web").mkdir()
    (tmp_path / "x.py").write_text('def f():\n    return ui.icon("more_vert")\n', encoding="utf-8")
    (tmp_path / "web" / "y.js").write_text("b.innerHTML = '<span class=\"msr\">more_vert</span>';\n", encoding="utf-8")
    found = icon_scan.scan_sources(root=str(tmp_path), personal_root=None).get("more_vert", set())
    assert {os.path.basename(p) for p in found} >= {"x.py", "y.js"}, found


def test_net_dictionary_table_reader_sees_its_columns():
    rows = _dict_rows()
    assert len(rows) >= 50 and any(names == ["refresh"] for names, _c, _f in rows)
