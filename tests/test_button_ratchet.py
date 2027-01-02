"""단추 꼴 그물(이슈 #1180) — 큰 채운 단추가 다시 늘지 못하게 한다.

규칙 SOT 는 `docs/console-screens.md` 「단추 꼴」 이다. 카드 안 동작은 `btn sm`,
부수 동작은 `ghost`, 위험은 `danger`, 이동은 글 링크다. 그래서 `btn` 이 있고
`ghost`·`sm`·`stop`·`danger`·`icon` 이 하나도 없는 class(=큰 파란 채운 단추)와
`btn wide`(전폭) 는 폰 폼 제출 같은 몇 자리에만 남는다.

**내려가기만 하는 래칫이다.** 파일마다 기준값(BASELINE)을 두고 늘면 실패한다.
줄었는데 기준값을 그대로 두면 그 몫만큼 나중에 다시 늘 틈이 생기므로 그때도
실패시켜 기준값을 같이 내리게 한다. 새 큰 단추가 꼭 필요하면 기준값을 올리는
커밋에 이유를 적는다."""
import pathlib
import re

from helpers import tree_py

ROOT = pathlib.Path(__file__).resolve().parent.parent

# class="..." 값. f-string 의 {…} 조각은 건너뛰고 나머지 글자만 토큰으로 본다
# (`btn sm{"" if pinned else " ghost"}` 는 sm 이 있어 큰 단추가 아니다).
_CLS = re.compile(r'''class=\\?["']([^"'\\{}]*(?:\{[^}]*\}[^"'\\{}]*)*)''')
_SMALL = {"ghost", "sm", "stop", "danger", "icon"}

# 파일 → (큰 채운 단추 수, btn wide 수). 2026-10-16 정리 뒤 값(main 87fdc80ae 정리 전 합 122 · 92 → 58 · 34, 프로젝트 플러그인 제외).
# 남은 큰 단추는 툴바 조작(코드 찾기 띠, 페이저 — 달력 월·주·일은 이슈 #2308 판 3 에서 나눔 단추로 바꿨다)과 확인 화면의 단독 주 동작이고,
# 남은 wide 는 실제로 채우는 폼의 제출 단추다.
BASELINE = {
    "batch.py": (4, 4),                 # 이슈 #20223 판 3 결정 P1·P4 — 팀 작업 「스케줄 편집」의 저장(배치 잡 편집과 같은 꼴)
    "codeview.py": (7, 0),               # 이슈 #20007 판 3 — /code 첫 화면 「열기」를 공용 거르기 칸으로 갈며 뗐다
    "console.py": (2, 2),
    # 이슈 #1326 결정 6·8 — 결정 대기 카드의 「제안대로 n건 보내기」. 시안 r1b 가 정한 화면의 유일한 채운 단추(이슈에 하나)다.
    "decisions.py": (1, 0),
    "inbox.py": (3, 4),
    "issue_file_view.py": (1, 1),   # 이슈 #2294 판 B — issue_file.py 의 화면 몫을 옮겼다(같은 단추)
    "issues.py": (4, 4),     # 이슈 #20619 — 상태별 목록의 병합 발사 단추를 걷었다 · 이슈 #1487 — 세션 카드의 옛 발사 폼(「발사」 btn wide)을 걷었다 · #1779 D10 — 「분할 실행」 단추를 걷었다 · #20235 — 빠른등록(`quick_form`)의 「담기」를 걷었다
    "keys_page.py": (1, 0),
    "merge_gate_view.py": (1, 0),   # 이슈 #1328 결정 23 — 떠 있는 「맨 아래로」(게이트 로그 화면의 유일한 채운 단추)
    "notifications.py": (0, 2),
    "plugins/google/assist.py": (2, 2),
    "plugins/google/calendar_page.py": (0, 0),   # 이슈 #2308 판 3 판단 10 — 달력 조작 줄 채운 단추 0
    "plugins/google/chat.py": (5, 0),
    "plugins/meetings/join_page.py": (1, 0),      # 확인 화면에 하나뿐인 채운 단추 「이대로 합치기」(이슈 #20811 시안 판단 9)
    "plugins/meetings/join_pick.py": (1, 0),      # 목록에서 고르는 동안만 서는 고른 것 줄의 「N건 합치기」(이슈 #20811 시안 판단 14)
    "plugins/meetings/make_page.py": (1, 0),      # 살펴보고 만들기 아래 줄의 단추를 내는 함수 하나(이슈 #20897) — 채운 것은 상태마다 하나뿐이다
    "plugins/meetings/meetings.py": (1, 1),
    "plugins/meetings/memos.py": (1, 1),
    "plugins/meetings/share.py": (1, 1),
    "plugins/meetings/ideacall_page.py": (1, 0),   # 이슈 #20896 시안 판단 18 — 끝난 통화 쪽의 폰 바닥 「이슈로」. 그 화면의 하나뿐인 채운 단추다
    "plugins/meetings/ideacall_live.py": (2, 0),   # 이슈 #20896 시안 5.2·4.3절 — 걸기 전의 쪽에 하나뿐인 「걸기」와, 통화 도구가 없는 관제소의 「아이디어로」. 둘은 함께 안 선다
    # 이슈 #20544 — 새 대화 칸(`/talk`) 바닥의 「보내기」(.pri). 승인 시안이 그 칸의 유일한 채운 단추로 그린 주 동작이고, 대화 면 바닥 칸의
    # 「보내기」(talkview.py)와 같은 꼴이다. 파일·다시 받기·모든 저장소 보기는 ghost
    "plaindiff.py": (1, 0),              # 이슈 #20544 판단 17 — 「이슈로 바꾸기」 확인 판의 하나뿐인 채운 단추
    "plainpage.py": (1, 0),
    "project_file.py": (1, 1),
    "proof_page.py": (1, 0),    # 이슈 #20731 — 확인자 띄우기 화면의 유일한 채운 단추 「확인자 띄우기」(발사문을 다 본 뒤의 주 동작, 비밀값 화면과 같은 꼴)
    "projects.py": (6, 6),
    "retention_clean_page.py": (1, 0),   # 결정 20485.14 — 목록 화면의 유일한 채운 단추 「지우기 확인으로」
    "search.py": (1, 0),
    "secret_page.py": (1, 0),   # 이슈 #20726 — 비밀값 넣는 화면의 유일한 채운 단추 「넣기」(승인 시안 2·4)
    # 이슈 #2112 판 2 — 질문 카드의 「답 보내기」(.pri). 승인 시안(specs/…-2112-mockups `cardAct`)이 카드의 유일한 채운 단추로
    # 그린 주 동작이다. 멈춤·다시 보내기·거두기는 ghost, 끄기는 danger 로 셌다
    "sessionchat.py": (1, 0),
    "settings_page.py": (1, 0),       # 이슈 #2310 판 2 — 저장은 바닥 저장 줄의 유일한 채운 단추, 전폭 wide 는 걷었다
    # 이슈 #2245 — 대화 면 바닥 칸의 「보내기」(.pri)와 잠긴 입력칸의 「세션 띄우기」·「새 회차 띄우기」 링크(.pri). 한 화면에
    # 둘 중 하나만 선다 — 바닥 칸의 유일한 주 동작이다(설계 판단 26, 계획 Task 8 Interfaces). 클립·도구 보기는 ghost
    # 이슈 #20111 판 3 — 닫힌 임시 조수 대화의 글 칸 자리 「조수 대화로」(a.btn.pri). 승인 시안(specs/2026-12-09-secretary-20111-mockups
    # 결정 35, proto.html `.lock`)이 그 자리의 유일한 채운 단추로 그린 주 동작이고, 닫혔으니 보내기와 함께 서지 않는다.
    # 같은 줄의 돌아가기와 끝줄의 「부탁 접기」는 시안이 테두리 단추로 그려 ghost 다
    # 이슈 #20349 — 음성 대화를 처음 켤 때 한 번 서는 규칙 칸의 「시작」. 칸이 선 동안 작성 줄이 접혀 화면의 유일한 채운 단추다(시안이 그렇게 그렸다)
    # 이슈 #20914 — 꺼진 조수 대화의 「조수 시작」. 잠긴 동안 숨는 「보내기」의 자리에 서는 그 줄의 유일한 채운 단추다
    "talkview.py": (5, 0),
    "ui.py": (1, 0),
    "verdict.py": (1, 1),
    # 이슈 #20572 — 포털 설치 화면의 「내 연결 토큰에서 폐기하기」(상한)와 「이 PC 의 관제소 열기」(이어짐). 시안이 정한 그 상태의 유일한 채운 단추다
    "server/install_portal.py": (2, 0),
}


def _sources():
    # 프로젝트 플러그인은 발행본에서 빠지는 디렉터리라 핵심 시험이 경로로 가리키지 않는다
    # (test_layer_boundary) — 그 화면의 단추는 이 그물 밖이다.
    # specs/·plans/ 는 시안·설계 자료라 배포되지 않는다(이슈 #1378 — 시안 build.py 의 btn 이 세어져 머지 게이트가 섰다).
    from pubgate import PROJECT_PLUGINS
    skip = tuple(f"plugins/{n}/" for n in PROJECT_PLUGINS)
    for p in tree_py(ROOT):
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith(("tests/", "evidence/", "specs/", "plans/") + skip) or "/tests/" in rel:
            continue
        yield rel, p.read_text(encoding="utf-8", errors="ignore")


def count_buttons(text):
    big = wide = 0
    for m in _CLS.finditer(text):
        toks = re.sub(r"\{[^}]*\}", " ", m.group(1)).split()
        if "btn" not in toks:
            continue
        if "wide" in toks:
            wide += 1
        if not set(toks) & _SMALL:
            big += 1
    return big, wide


def _counts():
    out = {}
    for rel, text in _sources():
        big, wide = count_buttons(text)
        if big or wide:
            out[rel] = (big, wide)
    return out


def test_count_buttons_reads_class_tokens():
    assert count_buttons('<button class="btn">a</button>') == (1, 0)
    assert count_buttons('<a class="btn wide" href="/">') == (1, 1)
    assert count_buttons("f'<button class=\\\"btn sm ghost\\\">'") == (0, 0)
    assert count_buttons('class="btn sm{"" if p else " ghost"}"') == (0, 0)
    assert count_buttons('class="btn stop wide"') == (0, 1)
    assert count_buttons('class="btns"') == (0, 0)


def test_big_buttons_do_not_grow():
    now = _counts()
    grew = {f: (now[f], BASELINE.get(f, (0, 0))) for f in now
            if now[f][0] > BASELINE.get(f, (0, 0))[0]
            or now[f][1] > BASELINE.get(f, (0, 0))[1]}
    assert not grew, (
        "큰 채운 단추(btn)나 전폭(btn wide)이 늘었다 — 「단추 꼴」 규칙대로 sm·ghost·danger·글 링크로 "
        f"바꾸거나, 꼭 필요하면 BASELINE 을 올리고 이유를 적어라: {grew}")


def test_no_new_red_fill_button():
    """`btn stop`(빨강 바탕)은 정리로 0곳이 됐다 — 지우기·위험은 `btn sm danger` 다(「단추 꼴」 4).
    `_SMALL` 에 stop 이 있어 위 래칫이 못 잡는 몫을 여기서 막는다."""
    hits = [rel for rel, text in _sources() for m in _CLS.finditer(text)
            if {"btn", "stop"} <= set(re.sub(r"\{[^}]*\}", " ", m.group(1)).split())]
    assert not hits, f"btn stop 이 다시 생겼다 — btn sm danger 로: {hits}"


def test_baseline_is_tight():
    now = _counts()
    loose = {f: (now.get(f, (0, 0)), b) for f, b in BASELINE.items()
             if now.get(f, (0, 0)) != b}
    assert not loose, f"단추가 줄었다 — BASELINE 을 지금 값으로 내려라(래칫): {loose}"


def _top_level_css(css):
    """@media 등 블록 밖(깊이 0)의 규칙 선택자들."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    depth, sel, out = 0, "", []
    for ch in css:
        if ch == "{":
            if depth == 0:
                out.append(sel.strip())
            depth += 1
            sel = ""
        elif ch == "}":
            depth -= 1
            sel = ""
        elif depth == 0:
            sel += ch
    return out


def test_button_form_classes_exist_at_every_width():
    """`.btn.sm` 이 마우스 1180px 블록 안에만 있으면 폰에선 큰 단추와 같다(#1139 실측)."""
    sels = _top_level_css((ROOT / "web" / "shell.css").read_text(encoding="utf-8"))
    flat = [s for group in sels for s in (x.strip() for x in group.split(","))]
    for need in (".btn.sm", ".btn.danger", ".btns.end", ".card-acts"):
        assert need in flat, f"{need} 가 모든 폭(미디어 블록 밖)에 없다"
