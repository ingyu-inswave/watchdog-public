"""`showModal()` 로 뜨는 창은 폰의 뒤로 한 번에 저만 닫힌다(이슈 #20682, 정본 `docs/dev-standards.md` 2절). 창마다 기록 칸을 누가 맡는지
표로 두고, 표에 없는 새 자리가 생기면 진다 — 새 창은 `showModal()` 바로 뒤에 `window.wdBack.modal(창)` 을 부르고 `BACK` 에 적는다."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent

# {파일: `showModal()` 부르는 수} — 창마다 `wdBack.modal(` 을 부른다
BACK = {
    "web/calldial.js": 1,
    "web/keys.js": 1,
    "web/launch.js": 1,
    "web/livewatch.js": 1,
    "web/secretgate.js": 1,
    "web/sessionchat.js": 1,
    "plugins/dbbench/web/dbbench.js": 1,          # 창 넷이 한 함수 `showModal(d)` 로 뜬다
    "plugins/meetings/web/make.js": 1,            # 저장소 판 하나를 건마다 쓴다
    "plugins/meetings/web/photos.js": 1,          # 창 둘이 한 함수 `show(d)` 로 뜬다
}
# {파일: (부르는 수, 까닭)}
OTHER = {
    "web/resv.js": (1, "제 기록 칸을 쌓는다(`{rsv:1}`)"),
    "web/talkmedia.js": (1, "제 기록 칸을 쌓는다(`{tm:1}`)"),
    "web/desk.js": (1, "데스크톱 셸 문서에만 선다"),
    "web/update.js": (2, "데스크톱에서 쓰는 업데이트 화면의 창이다"),
    "web/talkbody.js": (1, "폰은 셸 시트(`esqSheet`)로 뜬다"),
    "web/noteover.js": (1, "제 기록 칸을 쌓고, 폰 껍데기에서는 껍데기가 받는다"),
}
_CALL = re.compile(r"\.showModal\s*\(")


def _code(p):
    """주석을 뺀 글 — `/* … */` 와 줄머리 `//` 만 뺀다(글자열 속 주소의 `//` 는 둔다)."""
    s = re.sub(r"/\*.*?\*/", "", p.read_text(encoding="utf-8"), flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", s)


def _files():
    return sorted([*ROOT.glob("web/*.js"), *ROOT.glob("plugins/*/web/*.js")])


def test_every_modal_says_who_keeps_its_entry():
    got = {}
    for p in _files():
        n = len(_CALL.findall(_code(p)))
        if n:
            got[p.relative_to(ROOT).as_posix()] = n
    want = {**BACK, **{k: v[0] for k, v in OTHER.items()}}
    assert got == want, "showModal() 자리가 표와 다르다 — 새 창이면 바로 뒤에 `window.wdBack.modal(창)` 을 부르고 BACK 에, 아니면 까닭과 함께 OTHER 에 적는다"


def test_back_files_call_the_shared_part():
    for f, n in BACK.items():
        assert len(re.findall(r"wdBack\.modal\(", _code(ROOT / f))) == n, f"{f} — 창마다 `wdBack.modal(` 을 부르지 않는다"


def test_notification_more_panel_folds_with_back():
    assert "wdBack.fold(" in (ROOT / "notifications.py").read_text(encoding="utf-8")


def test_row_menu_folds_with_back():
    """⋯ 메뉴(`details.rowmenu`)는 펴질 때 칸을 쌓는다 — 앞 메뉴를 닫은 뒤에 불러야 그 칸을 물려받는다."""
    body = _code(ROOT / "web/rowmenu.js").split("document.addEventListener('toggle'", 1)[1].split("document.addEventListener('keydown'", 1)[0]
    assert body.index("removeAttribute('open')") < body.index("wdBack.fold(t)")


def test_talk_panels_keep_an_entry():
    """대화 면의 ＋ 서랍, ⋮ 메뉴, 보내기 길게 누르기 메뉴 — 여닫는 함수마다 칸을 맡긴다."""
    s = _code(ROOT / "web/sessionchat.js")
    for name, el in (("menuSet", "bar.menu"), ("drawerSet", "bar.drawer"), ("lpSet", "bar.lp")):
        body = s.split(f"function {name}(", 1)[1].split("\n  function ", 1)[0]
        assert f"wdBack.panel({el}," in body, name


def test_leaving_right_after_a_close_waits_for_the_entry():
    """닫자마자 제출하는 띄우기 확인, 닫고 설정으로 가는 지켜보기 까닭 창, 한 층 물러서는 DB 지우기는 `after` 로 간다 — 바로 가면 창의 되감기가 새 이동을 되돌린다."""
    for f in ("web/launch.js", "web/livewatch.js", "plugins/dbbench/web/dbbench.js"):
        assert "wdBack.after(" in _code(ROOT / f), f


def test_menu_sheet_keeps_an_entry_like_the_detail_sheet():
    """하단 「메뉴」 시트도 열릴 때 기록 한 칸을 쌓는다 — 안 쌓으면 뒤로 한 번이 시트를 둔 채 아래 화면을 옮기거나 관제소를 떠난다.
    여는 길 셋(누름·끌어 올리기·상세)이 모두 `claim()` 을 지나고, 껍데기는 상세가 아닌 시트도 겹침으로 본다. 동작은 `tests/live/stage.mjs` 의 `menusheet`."""
    s = _code(ROOT / "web/sheet.js")
    for name in ("openSheet", "land", "openDetail"):
        body = s.split(f"function {name}(", 1)[1].split("\n  function ", 1)[0]
        assert "claim();" in body, name
    assert s.count("history.pushState(") == 2                     # claim 하나와 걸음(stepIn) 하나
    assert "esqSheet:'.sheet.on'" in _code(ROOT / "web/stageback.js")


def test_sheet_swaps_the_conversation_after_its_layers_left():
    """조수 시트가 창 속 대화를 바꿀 때는 그 문서에 뜬 것(옮길 대화 고르기, 메뉴)의 칸부터 걷는다(이슈 #20705) — 바로 갈면 뒤로 한 번이 헛돈다."""
    body = _code(ROOT / "web/secwin.js").split("function load(url){", 1)[1].split("\n  function ", 1)[0]
    assert "contentWindow.wdBack" in body and body.index("b.leave(") < body.index("else goFrame(to)")
