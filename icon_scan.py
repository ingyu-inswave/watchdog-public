"""icon_scan — 소스가 쓰는 MSR 아이콘 이름 수집 + 폰트 보유 목록 읽기.

**왜 모듈인가**: subset 재생성(`bin/regen-msr-subset`)과 테스트 게이트
(`tests/test_icons.py`)가 *같은* 추출 규칙을 써야 한다. 둘이 갈라지면 재생성은
넣었다고 믿고 게이트는 다른 이름을 보는 조합이 생겨, 이슈 #34(`account_tree` 가
글자 그대로 노출) 가 그대로 재현된다. EdgeSquare 는 스크립트와 Groovy 게이트에
정규식을 두 벌 둬 "어긋나면 빌드 fail" 로 막았지만, 여긴 같은 언어라 아예 한
벌만 둔다.

폰트에 없는 ligature 이름은 **빈칸이 아니라 글자 그대로** 노출된다
(`font-display:block` 은 로딩 전 노출만 막을 뿐, 없는 글리프는 못 막는다).
"""
import hashlib
import os
import re

import config

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "assets", "msr.woff2")
MANIFEST = os.path.join(HERE, "assets", "msr-icons.txt")

# --- 추출 규칙 ---------------------------------------------------------
# 예시를 실제 형태(따옴표 안 소문자)로 적으면 이 파일이 스스로 잡혀 존재하지 않는
# 아이콘을 요구한다 — 자리표시자는 한글로 둔다.
# ① ui.icon("〈이름〉") / icon("〈이름〉")
RE_CALL = re.compile(r'\bicon\(\s*["\']([a-z_][a-z_0-9]*)["\']')
# ② ui.pill(..., ic="〈이름〉") / row 계열 ic 인자
RE_KWARG = re.compile(r'\bic\s*=\s*["\']([a-z_][a-z_0-9]*)["\']')
# ③ 손으로 쓴 조각: <span class="msr">〈이름〉</span> (공통 CSS 밖 인라인 HTML)
RE_MARKUP = re.compile(r'class="[^"]*\bmsr\b[^"]*"[^>]*>\s*([a-z_][a-z_0-9]*)')

# ④ 정규식이 못 보는 자리 — 상수 테이블의 아이콘 열은 문자열 튜플/딕트라
#    "이 원소가 아이콘"임을 형태로 알 수 없다. EdgeSquare 의 icons-dynamic.txt
#    와 같은 역할의 수동 목록이되, 여기선 모듈에서 직접 읽어 드리프트를 없앤다.
def nav_icons():
    """`ui.NAV`·`ui.SUBNAV` 가 그리는 아이콘(레일·서브탭·폰 하단 탭) — 갈 곳을 그리는 이동 아이콘이라
    뜻 사전(그물 ④, #20253 결정서 판단 70)의 범위 밖이다. 재생성 입력에는 `_constant_icons` 가 넣는다."""
    import console  # noqa: F401 — import 가 켠 플러그인의 메뉴를 SUBNAV 에 넣는다
    import ui
    return ({ic for _p, _l, ic in ui.NAV}
            | {ic for items in ui.SUBNAV.values() for _p, _l, ic in items})


def _constant_icons(nav=True):
    """상수 테이블의 아이콘 열. `nav=False` 면 `nav_icons()` 를 뺀 나머지 테이블만 본다(그물 ④)."""
    import around_page
    import codeview
    import customer_page
    import dash_model
    import factory_view
    import flow_view
    import console  # noqa: F401 — import 가 켠 플러그인의 메뉴를 SUBNAV 에 넣는다(아래 셋째 열)
    import issues
    import links
    import linewords
    import map_page
    import merge_queue
    import merge_rows_view
    import notifications
    import pace
    import pc_view
    import perf_view
    import plainlist
    import repos_page
    import retention_clean_page
    import river_page
    import rules_page
    import searchui
    import sessionchat
    import settings_page
    import skyline_page
    import talkpair_view
    import talkview
    import teamset_view
    import ui
    import update_page
    # `SHEET_JS`(이슈 #522)는 아이콘을 `ic('이름')` 헬퍼로 조립한다 — `RE_CALL`
    # 은 `icon(` 만 보고 `RE_MARKUP` 은 렌더된 마크업만 보므로 셋 다 못 본다.
    # 실측: `clear` 가 이 목록 밖이라 `scan_sources()` 에 안 잡혔고, 그 상태로
    # `bin/regen-msr-subset` 을 돌리면 폰트에서 떨어져 화면에 글자로 찍힌다
    # (매니페스트는 출력 폰트에서 다시 읽으므로 대조 그물도 함께 초록이 된다).
    # 목록을 손으로 베끼지 않고 소스에서 뽑는다 — 베끼면 갈린다.
    sheet_ic = set(re.findall(r"\bic\('([a-z_][a-z_0-9]*)'\)", ui.SHEET_JS))
    return ((nav_icons() if nav else set())
            | sheet_ic
            # NAV·SUBNAV(`nav_icons`)·DRAWER_EXTRA 의 셋째 열도 같은 성격이다(이슈 #522) — 튜플
            # 원소라 위 정규식 셋 중 어느 것도 못 본다. 빠뜨리면 폰트에 없는
            # 이름이 드로어·레일·시트에 글자 그대로 찍힌다.
            | {ic for items in ui.DRAWER_EXTRA.values()
               for _p, _l, ic in items}
            | set(issues.KIND_ICON.values())
            # 대화 면 도구 보기 셋(이슈 #2245) — `VIEWS` 튜플의 셋째 열을 `ui.icon(ic)` 로
            # 돌려 쓴다. 리터럴이 아니라 위 정규식이 못 본다(재생성이 떨구면 글자로 찍힌다).
            | {ic for _v, _n, ic in talkview.VIEWS}
            # 음성 대화 모드 줄의 상태·손잡이 아이콘(이슈 #20349) — `web/talkvoice.js` 가 표에서 골라 그려 정규식이 못 본다.
            | set(talkview.LOOP_ICONS)
            # 통화 줄의 상태·손잡이·오류 아이콘(이슈 #20871) — `web/talkcall.js` 가 표에서 골라 그린다.
            | set(talkview.CALL_ICONS)
            # 내 말풍선의 그림 셋과 「다른 대화로」(이슈 #20705) — `SA_ONE` 딕트의 첫 열과 상수라 정규식이 못 본다
            | {ic for ic, _f, _n in sessionchat.SA_ONE.values()} | {sessionchat.MOVE_ICON}
            # 내 글과 답의 상태 아이콘(이슈 #20883) — `WORDS` 딕트의 첫 열이라 정규식이 못 본다
            | {ic for ic, _c, _w in talkpair_view.WORDS.values()}
            # 통합검색 창의 아이콘 표(이슈 #1409, UX 10절) — 딕트 값이라 같은 성격이다.
            | set(searchui.ICONS.values())
            # 알림 갈래 아이콘(이슈 #20415 판 2) — `LANE_ICON` 딕트의 (이름, 아이콘) 둘째 열.
            | {ic for _n, ic in notifications.LANE_ICON.values()}
            # 대시보드 판정 아이콘(이슈 #2386 판 2) — `dash_model.VERDICT` 딕트 룩업으로 내보내
            # 소스 스캔이 못 본다. 로딩 아이콘도 같다.
            | {ic for ic, _w in dash_model.VERDICT.values()}
            | {dash_model.LOADING_ICON}
            # 머지 큐 행·줄 상태 아이콘(이슈 #2413) — `merge_rows_view.ICON` 딕트 룩업으로 그린다.
            | set(merge_rows_view.ICON.values())
            # 머지 큐 카드·이슈 바로가기 링크 아이콘(코드·code-server·관전) — `links.ICON` 딕트 룩업으로 그린다(#20279 독립 확인:
            # 이 표를 안 읽어 그물 ④가 `remove_red_eye` 를 레일 전용으로 잘못 뺐다).
            | set(links.ICON.values())
            # 이슈 스카이라인 「이 화면」 칸(이슈 #20328 판 2) — `page(acts=…)` 튜플의 셋째 열이라 정규식이 못 본다.
            | {skyline_page.ACT_WALL[2], skyline_page.ACT_RECOUNT[2]}
            # 저장소 화면의 상태와 되는 일(이슈 #20028) — `repos_page.STATE`·`FACT` 딕트의 (아이콘, 색) 첫 열.
            | {ic for ic, _c in (*repos_page.STATE.values(), *repos_page.FACT.values())}
            # 화면 문 `ui.page(acts=…)` 의 표(이슈 #20111 판 3) — `(열쇠, 이름, 아이콘…)` 튜플의 아이콘 열이라 정규식이 못 본다.
            # 회의록 플러그인의 `LIST_ACTS`(mic)는 코어가 플러그인을 못 실으므로(`test_layer_boundary`) 그 화면의 `ui.icon("mic")`
            # 리터럴이 대신 잡는다.
            | {ic for _k, _n, ic in codeview.FILE_ACTS}
            # 이슈 목록 「이 화면」 칸(이슈 #20111 판 4) — 보기 셋 아이콘 딕트와 「더 보기」 튜플
            | set(flow_view.VIEW_ICONS.values()) | {flow_view.MORE_ACT[2]} | {flow_view.ONELINE_ACT[2]} | {flow_view.FOLDALL_ACT[2]} | {flow_view.BLOCK_ICON}
            # 세션이 연 행의 제목 앞 표지(이슈 #20413) — `flow_view.AUTO_ICON` 상수를 `ui.icon(AUTO_ICON)` 로 그린다.
            | {flow_view.AUTO_ICON}
            # 이슈 상세 「이 화면」 칸 일곱(이슈 #20111 판 4 결정 47) — `(열쇠, 이름, 아이콘)` 튜플의 아이콘 열
            | {ic for _k, _n, ic in issues.DETAIL_ACTS}
            # 고객 하나의 화면(이슈 #20796) — 종류마다의 (이름, 아이콘)과 할 일·이름 줄. 줄 함수가 변수로 그린다
            | {ic for _n, ic in customer_page.KINDS.values()} | set(customer_page.ICONS.values())
            # 규칙 화면(이슈 #20293) — 「이 화면」 칸 표 `ACTS` 의 아이콘 열과 상태 아이콘 딕트(`ICON` 룩업으로 그린다)
            | {ic for _k, _n, ic, _t in rules_page.ACTS} | set(rules_page.ICON.values()) | {rules_page.OK_ICON}
            # 보관 현황 비우기 화면 「이 화면」 칸(이슈 #20485 6-2) — `ACTS` 튜플의 아이콘 열
            | {ic for _k, _n, ic, _t in retention_clean_page.ACTS}
            # 이슈 둘레, 최근 2주, 전체 지도(이슈 #20806)의 「이 화면」 칸 — `ACTS` 튜플의 아이콘 열
            | {ic for _k, _n, ic, _t in (*around_page.ACTS, *river_page.ACTS, *map_page.ACTS)}
            # 설정 화면 필터 메뉴 「절로 가기」와 폰 ＋ 칸(이슈 #20485 6-1) — `FMenuItem` 의 아이콘 열과 `acts` 튜플의 셋째 열이라 정규식이 못 본다.
            | {settings_page.ACT_TOC[2]}
            # 설정 화면 칸의 팀 줄(이슈 #20575) — 폰 「이 화면」 두 칸은 `acts` 튜플의 셋째 열이고, 팀 줄의 상태 아이콘은 `teamset_view.line` 이 변수로 그린다.
            | {teamset_view.ACT_TEAM[2], teamset_view.ACT_PORTAL[2], "lock", "group", "check_circle"}
            | {factory_view.ACT_ICON}           # 설정 화면 폰 「이 화면」의 「담은 공장값」 칸(이슈 #20509)
            # 처리량 단계 「이 화면」 칸(이슈 #20511 판 2) — `page(acts=…)` 튜플의 아이콘 열
            | {ic for _k, _n, ic, _t in pace.LIMIT_ACTS}
            # 수리 세션 「고치는 연장」(이슈 #20504) — 알약 표·확인 폼 인자·PC 상태 튜플이라 정규식이 못 본다(`handyman` 이 폰트에서 빠진다)
            | {merge_queue.REPAIR_ICON, pc_view.FIX_ICON}
            # 무거운 시험 줄의 상태 아이콘(이슈 #2669) — `linewords.state`·`pc_state` 가 이름을 돌려준다
            | set(linewords.ICONS)
            | {perf_view.ACT_ICON}              # 성능 탭 「이 화면」의 PC 칸(이슈 #20559)
            # 대화 목록 행의 상태 아이콘(이슈 #20544) — `plainlist.STATES` 튜플의 둘째 열. 상태 점인 줄은 이름이 없다.
            | {ic for _w, ic in plainlist.STATES.values() if ic}
            # 업데이트 화면의 상태 다섯 갈래와 「이 화면」 칸(이슈 #20310) — `update_page.STATE`·`ACT_*` 튜플의 아이콘 열.
            | {ic for ic, _c in update_page.STATE.values()}
            | {a[2] for a in (update_page.ACT_CHECK, update_page.ACT_COPY, update_page.ACT_FIND)})


# 개인 묶음 자리(`config.PERSONAL_SRC`, 이슈 #2294 판 A) — 빈 값이면 개인 묶음이 없는 체크아웃이라 건너뛴다.
PERSONAL = config.PERSONAL_SRC
# 걷기에서 빼는 디렉터리 — 화면에 안 뜨는 글(테스트·문서·증적)이다. `.claude` 는 관제소가 레포 뿌리일 때
# 생기는 워크트리 자리(`.claude/worktrees/`)고 `.worktrees` 는 손으로 만든 워크트리 자리다(이슈 #20536) — 남의 판의 사본을 걷지 않게 뺀다.
_SKIP_DIRS = ("__pycache__", "tests", "evidence", "docs", "specs", "plans", ".git", ".claude", ".worktrees")
_DEFAULT = object()


def scan_sources(root=HERE, personal_root=_DEFAULT, nav=True):
    """root 아래 .py 와 web/*.js 가 쓰는 아이콘 이름 → {name: {상대경로, ...}}.

    `web/` 은 루트 바로 아래와 플러그인 `plugins/<이름>/web/` 둘이고, 개인 플러그인
    `watchdog-personal/<이름>/` 의 .py 와 `web/*.js` 도 본다(판 B — 개인 플러그인은 관제소
    루트 밖 형제라 위 걷기에 안 든다. mangru 가 옮겨 간 뒤 그 화면의 `ui.icon(...)` 이
    시야에서 빠지면 재생성이 그 이름을 폰트에서 떨궈 화면에 글자 그대로 뜬다).
    `personal_root` 는 기본이 개인 묶음 자리(`config.PERSONAL_SRC`)이고, 임시 루트로 부르는 테스트가
    `None` 이나 임시 경로로 갈아 끼운다(디렉터리가 없어도 조용히 넘어간다).

    web/*.js 는 ui.py 에서 파일로 옮긴 셸 스크립트다(이슈 #735). .py 만 보면 그 안의
    아이콘(`frag.js` 실패 카드의 `warning`)이 재생성 입력에서 빠진다.

    tests/ 는 대상 밖이다 — 테스트가 게이트를 스스로 만족시키려고 폰트에 없는
    이름을 표본으로 쓰는 걸 막을 이유가 없고, 화면에 안 뜬다.

    `nav=False` 는 상수 테이블 가운데 `nav_icons()`(이동 아이콘)를 빼고 걷는다 — 뜻 사전 그물 ④ 몫이다.
    재생성은 기본값(`nav=True`)으로 부른다."""
    found = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        rel_dir = os.path.relpath(dirpath, root)
        in_web = _is_web_dir(rel_dir)
        for fn in filenames:
            if not (fn.endswith(".py") or (in_web and fn.endswith(".js"))):
                continue
            path = os.path.join(dirpath, fn)
            try:
                text = open(path, encoding="utf-8").read()
            except OSError:
                continue
            rel = os.path.relpath(path, root)
            for rx in (RE_CALL, RE_KWARG, RE_MARKUP):
                for name in rx.findall(text):
                    found.setdefault(name, set()).add(rel)
    if personal_root is _DEFAULT:
        personal_root = PERSONAL if os.path.abspath(root) == HERE else None
    if personal_root and os.path.isdir(personal_root):
        _scan_personal(personal_root, found)
    for name in _constant_icons(nav=nav):
        found.setdefault(name, set()).add("<상수 테이블>")
    return found



def _scan_personal(personal_root, found):
    """개인 플러그인 `<이름>/` 아래 .py(어느 깊이든, 루트와 같은 제외 목록)와 `<이름>/web/*.js`.
    상대 경로 머리는 `watchdog-personal/` 이다."""
    for plugin in sorted(os.listdir(personal_root)):
        base = os.path.join(personal_root, plugin)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
            in_web = os.path.relpath(dirpath, base) == "web"
            for fn in sorted(filenames):
                if not (fn.endswith(".py") or (in_web and fn.endswith(".js"))):
                    continue
                path = os.path.join(dirpath, fn)
                try:
                    text = open(path, encoding="utf-8").read()
                except OSError:
                    continue
                rel = os.path.join("watchdog-personal", os.path.relpath(path, personal_root))
                for rx in (RE_CALL, RE_KWARG, RE_MARKUP):
                    for name in rx.findall(text):
                        found.setdefault(name, set()).add(rel)

def _is_web_dir(rel_dir):
    """루트 상대 경로가 `web` 이거나 `plugins/<이름>/web` 이면 참."""
    if rel_dir == "web":
        return True
    parts = rel_dir.split(os.sep)
    return len(parts) == 3 and parts[0] == "plugins" and parts[2] == "web"


def font_ligature_map(path=FONT):
    """woff2 의 {ligature 이름: 출력 글리프}. fontTools 필요(재생성·드리프트 검사).

    **이 리더는 한 벌뿐이어야 한다.** 재생성 스크립트가 자기 루프를 따로 들면
    갈라진다 — 초판이 실제로 그랬고, regen 쪽만 LookupType 7 을 보게 돼 있어
    폰트가 평범한 type 4 로 나오는 순간 "이름이 틀렸다"는 틀린 진단으로 멈출
    자리였다(독립 리뷰 I3)."""
    from fontTools.ttLib import TTFont
    font = TTFont(path)
    if "GSUB" not in font:
        raise ValueError(f"GSUB 테이블이 없다 — 아이콘 폰트가 아니다: {path}")
    code2char = {name: chr(cp) for cp, name in font.getBestCmap().items()}
    names = {}
    for lookup in font["GSUB"].table.LookupList.Lookup:
        subtables = []
        if lookup.LookupType == 4:
            subtables = [st for st in lookup.SubTable]
        elif lookup.LookupType == 7:
            subtables = [st.ExtSubTable for st in lookup.SubTable
                         if getattr(st, "ExtensionLookupType", None) == 4]
        for st in subtables:
            for first, ligs in st.ligatures.items():
                for lig in ligs:
                    try:
                        nm = "".join(code2char[g] for g in
                                     [first] + list(lig.Component))
                    except KeyError:
                        continue
                    names[nm] = lig.LigGlyph
    return names


def font_ligatures(path=FONT):
    """woff2 가 실제로 가진 ligature 이름 집합."""
    return set(font_ligature_map(path))


def font_sha(path=FONT):
    """배포 폰트 바이트 해시 — 캐시 버스터·드리프트 검사의 기준."""
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def manifest_font_sha(path=MANIFEST):
    """매니페스트 헤더에 박힌 폰트 해시. 없으면 None(옛 형식).

    이름 목록만으로는 폰트 바이트 변화를 못 잡는다 — fontTools 가 없는 머신에선
    `font_ligatures` 대조가 통째로 skip 되므로, 해시를 텍스트로 함께 들고 가야
    그 머신에서도 폰트↔매니페스트↔`?v=` 삼자가 묶인다(독립 리뷰 I5)."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("# sha256:"):
                return line.split(":", 1)[1].strip()
    return None


def manifest_names(path=MANIFEST):
    """배포 폰트가 가진 이름 목록(체크인 산출물).

    폰트에서 **읽어낸** 값이라 게이트가 자기 입력으로 자기를 통과시키지 못한다
    — 재생성 입력(소스 사용처)과 게이트 기준(폰트 보유분)이 다른 축이다."""
    with open(path, encoding="utf-8") as f:
        return {ln.strip() for ln in f
                if ln.strip() and not ln.startswith("#")}
