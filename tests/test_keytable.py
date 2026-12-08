"""키 표 하나(이슈 #2345 Task 1, 판단 18) — `keytable` 이 `/keys` 고정 키와 키 자산(겹침·툴팁)의 정본이다."""
import ast
import datetime as dt
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import keys_page  # noqa: E402
import keytable   # noqa: E402
import ui         # noqa: E402

# 고치기 전 `keys_page.FIXED` 47줄(2026-12-04, 1285301) — (키 칸의 글쇠 이름, 글). 결손은 기대 목록과 대조한다.
# 계획은 키 칸 HTML 을 그대로 대조하라 했으나 키 표의 키 칸은 시안 꼴(글쇠 상자를 잇대고 「또는」)이라 옛 「 / 」·「+」 꼴과
# 글자가 같을 수 없다 — 글쇠 이름과 글로 잰다(계획 「결정 이력」 Task 1).
OLD_FIXED = (
    (('g',), '화면 이동 — 1.5초 안에 다음 글자. 그동안 레일 항목 옆에 글자 배지'),
    (('j', 'k'), '다음·이전 행으로 포커스(목록이 있는 모든 화면)'),
    (('Enter',), '행 열기'),
    (('x',), '그 행 완료·되돌리기(이슈 목록의 완료 버튼)'),
    (('.',), '그 행의 행 메뉴 열기(상태 전환·다음으로·고정)'),
    (('n',), '새 이슈 — 제목 입력으로, 없으면 이슈 화면으로'),
    (('/',), '검색 입력으로, 없으면 검색 화면으로'),
    (('t',), '코드 화면의 트리 필터로(레일이 보이는 폭에서만)'),
    (('f',), '코드 화면의 「파일 안 찾기」 칸으로 — 칸 안에서 ↓/↑ 는 걸린 줄 사이 이동, Esc 는 필터를 풀고 그 줄에 커서를 남긴다'),
    (('c',), '코드 화면에서 고른 줄(없으면 커서 줄)을 코멘트 바구니에 담기 — 바구니에서 메모를 달아 세션에 보낸다'),
    (('↓', '↑'), '코드 화면에서 커서 줄이 있으면 한 줄씩 이동(끝에서 멈춤, 줄 blame이 연 diff 안의 행도 걷는다) — PgDn/PgUp 은 한 화면씩, Shift 를 더하면 범위 선택'),
    (('←', '→'), '코드 화면에서 캐럿을 한 글자(Ctrl 은 한 낱말) 옮김 — Home/End 는 줄 처음·끝, Shift 를 더하면 범위 선택, Esc 는 선택을 접음'),
    (('Ctrl', 'C'), '코드 화면에서 선택이 없으면 커서 줄을 복사'),
    (('e',), '코드 화면에서 커서 줄로 code-server 열기(그 브랜치의 워크트리가 하나일 때)'),
    (('b',), '코드 화면에서 줄 blame 띠 켜기·끄기(띠를 누르면 그 줄 둘레 diff가 제자리에 — 위·아래로 더 넓힌다)'),
    (('Enter',), '코드 화면에서 줄 blame이 켜져 있으면 커서 줄의 diff 열기·접기(그 줄 띠를 누른 것과 같다 — diff 안의 행에서는 그 diff 접기)'),
    (('[', ']'), '코드 화면에서 줄 blame이 켜져 있으면 커서 줄에 열린 diff를 위·아래로 더 넓힘(누른 줄은 화면 제자리)'),
    (('Esc',), '코드 화면에서 줄 blame이 켜져 있으면 커서 줄에 열린 diff 닫기(선택이 있으면 선택 접기가 먼저, 커서는 그 줄로)'),
    (('o',), '코드 화면에서 커서 줄의 커밋 전체를 새 탭에(줄 blame이 켜져 있으면 찾기 띠 오른쪽 끝의 커밋 정보, 꺼져 있으면 커서 줄 오른쪽에 흐리게 뜬 커밋)'),
    (('.', ','), '코드 화면에서 줄 blame이 켜져 있으면 다음·이전 커밋 경계 줄로(띠에 날짜·작성자가 적힌 줄)'),
    (('w', 'Shift', 'W'), '코드 화면에서 선택 확장·축소(낱말→따옴표→괄호→줄→블록→파일; Alt+Shift+→/← 도 같다) — Ctrl+W 는 브라우저가 탭 닫기로 쓴다'),
    (('d',), '코드 화면에서 커서 낱말의 정의로 — 하나면 바로 가고, 여럿이면 커서 아래 목록(↓↑ 고르기 · Enter 열기 · Esc 닫기)'),
    (('r',), '코드 화면에서 커서 낱말의 사용처 목록(스냅샷 전체 글자 일치 100줄까지, 넘치면 끝에 검색 화면 링크)'),
    (('i',), '코드 화면에서 커서 낱말의 구현 — Java 타입이면 그 타입을 잇는 타입, 메서드면 그 타입들의 같은 이름 메서드'),
    (('u',), '코드 화면에서 커서 낱말의 상위 — Java 타입이면 부모 타입, 메서드면 부모 타입들의 같은 이름 메서드'),
    (('Ctrl',), '코드 화면에서 누른 낱말로 커서를 옮기고 정의로(맥은 Cmd+클릭) — 낱말 위 우클릭은 네 동작 메뉴, Shift+우클릭은 브라우저 메뉴'),
    (('e',), '편집 펴기(이슈 상세)'),
    (('Ctrl', 'K'), '명령 팔레트 — 화면·이슈·이 화면 버튼(포커스한 행의 동작 포함)을 이름으로 찾아 실행. # 로 시작하면 이슈만, > 는 이 화면만, ? 는 도움말. 입력칸 안에서도 된다(맥은 Cmd+K). 단축키를 켰을 때만 된다'),
    (('Alt', '↑', '↓'), '포커스한 행을 구획 안에서 한 칸 위·아래로(이슈 목록·계획) — Shift 를 더하면 구획 맨 위·맨 아래. 행 메뉴의 옮기기 버튼도 같다. 이 키는 단축키를 켰을 때만 되고, 옮기기 버튼은 단축키를 꺼도 된다'),
    (('↑', '↓'), '행 메뉴 안에서 항목 사이 이동(끝에서 돈다) — Home/End 는 처음·끝, Esc 는 닫고 ⋯ 로, Tab 은 닫고 다음으로(보관 기간 칸은 예외). 단축키를 꺼도 된다'),
    (('Space',), '코드 검색 결과 행에서 그 줄 둘레 문맥 펼치기·접기(Enter 는 지금처럼 파일 열기). 단축키를 꺼도 된다'),
    (('Space', 'Enter'), '접기(▶) 열고 닫기 — 커밋·코드 화면의 접힌 파일, 결과 리포트는 Space. 단축키를 꺼도 된다'),
    (('↑', '↓'), 'j / k 와 같다 — 다음·이전 항목(포커스가 본문이나 항목 안일 때. 화면 밖 행으로 점프하지 않는다. 작업 흐름처럼 고른 행이 있으면 그 행 다음부터). 단축키를 켰을 때만'),
    (('←', '→'), '타일 격자에서 옆 칸, 위 하위 탭 줄에 포커스가 있으면 옆 탭'),
    (('←', '→'), '보기 전환 — 포커스가 본문이면 보기 칩(차례별·상태별, 간트·진단, 최근 활동 기간 등) 앞·뒤 화면으로 바로 간다. 끝에서 감지 않는다. 간트·DB 결과·diff 처럼 가로로 굴리는 상자 안에서는 가로 스크롤이 먼저, 2단 화면의 목록·상세 안에서는 위의 목록과 상세 오가기가 먼저. 단축키를 켰을 때만'),
    (('b',), '메뉴 접기·펴기(1180px 이상 — 왼쪽 손잡이와 같고 접힘은 기억된다). 코드 화면에서는 위의 줄 blame 띠가 먼저. 단축키를 켰을 때만'),
    (('z',), '집중 보기 켜기·끄기 — 메뉴를 접고 머리 줄·하위 탭을 숨기고 본문을 넓힌다(1180px 이상. 기억하지 않는다 — 다른 화면으로 가거나 새로 열면 풀린다). Esc 로도 푼다. 단축키를 켰을 때만'),
    (('o',), '대화 면의 도구 보기를 묶음 → 줄마다 → 전부 펼침 순으로 바꾼다. 기기마다 기억한다. 단축키를 켰을 때만'),
    (('Enter', 'Space'), '스스로 포커스를 받는 항목(타일)은 Enter 로 열기, 항목 안 접이는 Space 로 열고 닫기'),
    (('[', ']'), '하위 탭 이전·다음(코드 화면에서는 위의 diff 넓히기가 먼저)'),
    (('?',), '이 화면에서 먹는 키만 겹쳐 보기 — 여기(전체 목록)는 그 안의 링크'),
    (('m',), '화면 마킹 켜기·끄기 — 결과 리포트·문서 창에서도 된다. Esc 로도 끈다. 단축키를 켰을 때만'),
    (('Esc',), '입력 벗어나기 · 열린 메뉴 닫기 · 대기 중인 g 취소'),
    (('Ctrl', 'Enter'), '글상자 안에서 그 폼 제출'),
    (('1', '9'), '결정 행의 그 번호 선택지로 답(결정 대기함 · 이슈 상세의 결정 카드)'),
    (('d',), '결정 행의 기본값으로 확정'),
    (('u',), '자동 확정된 결정 되돌림(되돌릴 수 있음 구역)'),
)

# 옛 글이 그대로 옮겨지지 않은 줄 — 옛 글의 머리 → 새 줄에 있어야 할 글.
_REWORDED = {
    # 어긋남 9·#1409 — 명령 팔레트 창은 걷혔고 「# 로 시작하면 이슈만, > 는 이 화면만」은 없는 동작이다.
    "명령 팔레트 — ": "검색 창의 「동작」",
    # 시안 d 「편집 펴기」 + 자리 「이슈 상세」 — 같은 말을 `more` 로 되풀이하지 않는다.
    "편집 펴기(이슈 상세)": "편집 펴기",
    # 판단 2~6·30 — 레일 글자는 늘 보이고 g 뒤 머뭇거리면 글자 표가 뜬다(옛 「1.5초·그동안 배지」는 낡았다).
    "화면 이동 — 1.5초 안에": "0.4초 머뭇거리면 글자 표",
    # 12항 1(글 속 화살표·삼각형 글리프 금지 — 글쇠 상자 안만 된다) — 글 속 기호를 말로 바꿨다. 뜻은 같다.
    "코드 화면의 「파일 안 찾기」 칸으로": "칸 안에서 아래·위 화살표는 걸린 줄 사이 이동",
    "코드 화면에서 선택 확장·축소": "(낱말, 따옴표, 괄호, 줄, 블록, 파일 차례; Alt+Shift+오른쪽·왼쪽 화살표도 같다)",
    "코드 화면에서 커서 낱말의 정의로": "목록(아래·위 화살표로 고르기 · Enter 열기 · Esc 닫기)",
    "접기(▶) 열고 닫기": "접기(삼각형 표시) 열고 닫기 — 커밋·코드 화면의 접힌 파일",
    "대화 면의 도구 보기를": "묶음, 줄마다, 전부 펼침 순으로 바꾼다",
    # #20056 — 기본값이 없고 권장만 있는 결정에도 「제안대로 답」이 서서 d 가 걸린다.
    "결정 행의 기본값으로 확정": "결정 행의 제안대로 답",
}


def _names(key_html):
    return (set(re.findall(r"<kbd>(.*?)</kbd>", key_html))
            | set(re.findall(r'<span class="or">(.*?)</span>', key_html)))


def test_old_fixed_is_the_47_lines():
    assert len(OLD_FIXED) == 47


def test_every_old_fixed_key_survives():
    now = keys_page.FIXED
    have = set().union(*(_names(k) for k, _d in now))
    for keys, _d in OLD_FIXED:
        assert set(keys) <= have, keys
    text = [d for _k, d in now]
    for _keys, d in OLD_FIXED:
        swap = next((v for p, v in _REWORDED.items() if d.startswith(p)), None)
        if swap:
            assert any(swap in t for t in text), d
            continue
        assert any(d in t for t in text), d


def test_new_and_changed_rows():
    by = {r.keys: r for r in keytable.ROWS}
    for k in ((";",), ("Home", "End"), ("r",)):
        assert by[k].since == keytable.SINCE and not by[k].chg
    assert by[("↓",)].alt == ("Enter",)
    assert by[("Esc",)].chg == "지금은 화면 맨 위로 빠진다"
    assert by[("1", "–", "9")].chg == "지금은 바로 보낸다" and "10초 뒤 보낸다" in by[("1", "–", "9")].d
    assert by[("r",)].when == "[data-wd-compose]"
    assert by[("f",)].when == by[("↓",)].when == "[data-wd-filter], #codef, [data-wd-find]"
    assert by[("1", "–", "9")].when == "button[name=opt]"
    assert {r.grp for r in keytable.ROWS} <= set(keytable.GROUPS)
    # 새·바뀜이 아닌 줄은 since 가 없다 — 30일 「새」 표시가 옛 키에 붙지 않게
    assert {r.keys for r in keytable.all_rows() if r.since} == {
        (";",), ("Home", "End"), ("↓",), ("r",), ("Esc",), ("f",), ("1", "–", "9"), ("s",)}
    assert (by[("s",)].when, by[("s",)].since, by[("s",)].chg) == ("bar", "2026-12-09", "")


def test_fresh_window():
    r = next(x for x in keytable.ROWS if x.keys == (";",))
    s = dt.date.fromisoformat(keytable.SINCE)
    assert keytable.fresh(r, s) == "새" and keytable.fresh(r, s + dt.timedelta(29)) == "새"
    assert keytable.fresh(r, s + dt.timedelta(30)) == "" and keytable.fresh(r, s - dt.timedelta(1)) == ""
    esc = next(x for x in keytable.ROWS if x.keys == ("Esc",))
    assert keytable.fresh(esc, s) == "바뀜"
    j = next(x for x in keytable.ROWS if x.keys == ("j", "k"))
    assert keytable.fresh(j, s) == ""


def test_json_is_overlay_only():
    raw = keytable.as_json()
    j = json.loads(raw)
    assert "more" not in raw and "since" not in raw
    assert j["groups"] == list(keytable.GROUPS)
    assert [f["t"] for f in j["folds"]] == ["코드 화면에서만", "검색 창 안에서만"]
    assert ["button.sq[name=opt]", "", "숫자 키 없음"] in j["acts"]
    assert set(j["rows"][0]) == {"k", "or", "g", "d", "w", "at"}
    # `more` 글이 겹침에 새지 않는다(판단 17 — 200자 줄로 다시 밀리지 않게)
    assert "레일 항목 옆에 글자 배지" not in raw


def test_acts_cover_ruling_45():
    sels = [a[0] for a in keytable.ACTS]
    for s in ("a.ditem[data-hk]", ".dfold", ".topsearch:has(kbd)", ".topmark", ".topsend", "form.quickdone button",
              "details.rowmenu>summary", "form.def button[type=submit]", "form.rev button[type=submit]",
              "button[name=opt]:not(.sq)", "[data-tabs] a.chip", "[data-wd-help]"):
        assert any(s in x for x in sels), s
    # 안 단다 — 거르기 칸·z·새 이슈 선택자(판단 45)
    assert not any("data-wd-filter" in x or "#new" in x for x in sels)
    assert "z" not in {a[1] for a in keytable.ACTS}


def test_key_html():
    assert keytable.key_html(("Ctrl", "K")) == "<kbd>Ctrl</kbd><kbd>K</kbd>"
    assert keytable.key_html(("1", "–", "9")) == '<kbd>1</kbd><span class="or">–</span><kbd>9</kbd>'
    assert keytable.key_html(("j", "k"), ("↑", "↓")) == \
        '<kbd>j</kbd><kbd>k</kbd><span class="or">또는</span><kbd>↑</kbd><kbd>↓</kbd>'
    assert keytable.key_html(("<",)) == "<kbd>&lt;</kbd>"


def test_fixed_is_the_table():
    assert keys_page.FIXED == keytable.fixed_rows()
    assert len(keys_page.FIXED) == len(keytable.all_rows())


def test_keytable_is_data_only():        # ui 를 import 하면 ui → keytable → ui 순환
    tree = ast.parse(pathlib.Path(keytable.__file__).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not names & {"ui", "hotkeys", "keys_page", "tracker"}


def test_keys_asset_carries_the_table():
    body = ui.shell_asset(ui.KEYS_JS_URL[len("/assets/"):])[0].decode()
    assert body.startswith("window._WDKEYS=" + keytable.as_json() + ";")
    assert body.index("window._WDKEYS=") < body.index("window._hk")
