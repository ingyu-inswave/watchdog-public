"""talkdrawer — 대화 면 ＋ 서랍 칸 차례(사람 설정 `talk.drawer`, 이슈 #20071 결정 29·36·37·38, 12절 22·23).

칸 열쇠 표 `TILES` 의 차례가 곧 기본 차례다. 붙박이 끝 칸 「순서 바꾸기」(`EDIT`)는 표 밖이고 저장값에 넣지 않는다 — 그리는
쪽(`talkview._drawer_html`)이 늘 끝에 붙인다. 값은 칸 열쇠 배열 JSON 한 행이고 `people.pref_get`/`pref_set`(내 메뉴 `menu.mine` 과
같은 길)으로 읽고 쓴다.

읽기(`load`)는 관대하다 — 행 없음·깨진 JSON·배열 아님은 빈 목록, 문자열이 아닌 칸은 버리고 겹치면 앞 것만, 모르는 열쇠(걷힌 칸·꺼진
플러그인)는 남긴다. 그리기 차례(`order`)는 저장값의 아는 열쇠를 그 차례로, 저장값에 없는 칸은 기본 차례대로 뒤에 둔다. 모르는
열쇠는 그리지 않지만 저장값에는 남아 되살아나면 제자리다. 쓰기(`save`)는 엄격하다 — 하나라도 걸리면 한 행도 안 쓴다."""
import json

import people

KEY = "talk.drawer"
TILES = ("pic", "cam", "file", "sid", "fz", "info", "menu", "find", "list", "last", "wake", "screen", "when", "ask", "to")
EDIT = "edit"
GONE = ("voice", "vtalk")  # 걷은 칸(#20870 음성 메시지, #20871 음성 대화) — 배포 전에 열어 둔 화면은 아직 이 열쇠를 실어 저장한다


def load(conn):
    """저장값 → 열쇠 목록(관대). 모르는 열쇠도 남긴다 — 페이지가 `data-order` 로 실어 JS 가 저장할 때 보존한다."""
    try:
        got = json.loads(people.pref_get(conn, KEY, None, "") or "null")
    except ValueError:
        return []
    if not isinstance(got, list):
        return []
    out = []
    for x in got:
        if isinstance(x, str) and x not in out:
            out.append(x)
    return out


def order(saved, present_keys):
    """그리기 차례(결정 37) — `saved` 가운데 `present_keys` 에 든 것을 그 차례로, `present_keys` 가운데 `saved` 에 없는 것은
    `TILES` 차례로 뒤에. 모르는 열쇠와 `EDIT` 는 결과에 없다. `present_keys` 는 한 번만 도는 반복자여도 된다."""
    shown = set(present_keys)
    here = [k for k in TILES if k in shown]
    head = [k for k in saved if k in here]
    return head + [k for k in here if k not in head]


def _reason(arr, known):
    """`save` 거절 이유 한 줄 — 통과면 빈 글."""
    if not isinstance(arr, list):
        return "칸 목록은 배열이어야 한다"
    seen = set()
    for x in arr:
        if not isinstance(x, str):
            return "칸 열쇠는 글자여야 한다"
        if not x:
            return "빈 칸이 있다"
        if x == EDIT:
            return "붙박이 칸은 차례에 넣지 않는다"
        if x in seen:
            return f"겹친 칸이 있다 — {x}"
        if x not in TILES and x not in known and x not in GONE:
            return f"모르는 칸이다 — {x}"
        seen.add(x)
    return ""


def save(conn, raw):
    """차례 저장(엄격) → `(상태, 글)`. `raw` 는 JSON 배열 글이다. 원소는 모두 비지 않은 글자이고 겹치지 않고 `EDIT` 가 아니며 `TILES`
    에 있거나 지금 저장값에 든 모르는 열쇠여야 한다. 하나라도 걸리면 `(400, 이유)` 이고 쓰지 않는다."""
    try:
        arr = json.loads(raw or "")
    except ValueError:
        return 400, "칸 목록이 JSON 이 아니다"
    why = _reason(arr, set(load(conn)) - set(TILES))
    if why:
        return 400, why
    people.pref_set(conn, KEY, None, json.dumps(arr, ensure_ascii=False))
    return 200, "ok"
