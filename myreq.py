"""내 글에서 고르는 공용 조각(이슈 #20161) — 글 다듬기(`clean`), 결정 답이 사람이 친 글인가(`typed_answer`), 인계 사슬(`chain_path`),
보내기 전 글(`unsent`). 이슈 목록의 「내 요청」 칩과 내 글 찾기(`widefind`), 칩의 보내기 전 묶음(`flow_view.unsent_box`)이 쓴다.
「내 요청」 화면(`/requests`)은 이슈 목록으로 합쳤다(이슈 #20558) — 옛 주소는 `console.ABSORBED` 가 보낸다.

**아무것도 쓰지 않는다** — 연결을 받아 읽기만 한다."""
import json
import re

_CLEAN = re.compile(r"^(?:```\w*\s*|[\"'「『]\s*|\d+\s*[.)]\s*|[-*]\s+)+")


def clean(text):
    """앞머리(코드 울타리·따옴표·`1)`·`-`)를 걷은 한 줄. 다 걷혀 비면 원문 한 줄."""
    one = re.sub(r"\s+", " ", text or "").strip()
    return _CLEAN.sub("", one) or one


def typed_answer(answer, options_json):
    """결정 답이 사람이 친 글인가 — 보기 글을 그대로 고른 답, `N) 라벨: ` 묶음 꼴, 보기 글과 표지를 걷고
    남은 한글·영문이 8자 미만이면 False. 그림·파일 꼬리(`decisions.split_answer_tail`)는 먼저 뗀다. 제 화면이 있는 카드(비밀값, 확인자)의 답은
    관제소가 적은 글이라 늘 False 다."""
    import decisions                                     # 늦은 import — decisions 가 ui 를 싣는다
    import tracker
    ans, _tail = decisions.split_answer_tail(answer or "")
    try:
        opts = json.loads(options_json or "[]")
    except ValueError:
        opts = []
    if isinstance(opts, list) and tracker.is_page_opts(opts):
        return False
    flat = []

    def walk(o):
        if isinstance(o, str):
            flat.append(o)
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(opts)
    joined = re.sub(r"\s+", "", " ".join(flat))
    segs = [re.sub(r"^\s*\d+\)\s*", "", g) for g in ans.split(" · ")]
    if segs and all(re.sub(r"\s+", "", g.split(" — ")[0].split(": ")[-1])[:8] in joined for g in segs):
        return False
    if all(re.match(r"^\s*\d+\)\s*[^:]{1,40}: ", g) for g in ans.split(" · ")):
        return False
    rest = ans
    for o in sorted(flat, key=len, reverse=True):
        rest = rest.replace(o, "") if o else rest
    rest = re.sub(r"\d+\)|\d+\.|[·:—\-\s()\[\]]|권장|승인|이대로", "", rest)
    return len(re.findall(r"[가-힣A-Za-z]", rest)) >= 8


def chain_path(raw, iid):
    """인계로 닫혔으면 가장 늦은 후속으로 — 살아 있는 마디까지의 번호 목록."""
    path = [iid]
    while True:
        i = raw["issues"].get(path[-1])
        kids = raw["children"].get(path[-1]) if i else None
        if not i or i["state"] != "done" or i["end_kind"] != "인계" or not kids:
            return path
        nxt = max(kids, key=lambda c: (c["created"], c["id"]))["id"]
        if nxt in path:                                  # 고리 막이 — 사슬이 되돌아오면 거기서 멈춘다
            return path
        path.append(nxt)


def unsent(conn):
    """「내 요청」 칩을 켠 이슈 목록 맨 위 「보내기 전」 묶음 자료(이슈 #20289, #20525 판 2) — 모든 이슈의 임시저장·예약 행에 이슈 제목(`title`)을
    붙인다. 예약을 보낼 시각 차례로 먼저, 임시저장을 id 차례로 뒤(`tracker.pre_chats` 와 같은 차례). 0건이면 빈 목록(화면이 안 그린다)."""
    # 일반 대화(`kind='chat'`, 이슈 #20544)의 보내기 전 글은 뺀다 — 그 대화는 이슈 목록에도 없고 이 묶음의 줄이 열 이슈 화면도 없다.
    # 대화 목록이 「계정 여유 기다림」으로 따로 보인다. 행 없음(지워진 이슈)은 그대로 둔다
    import tracker                                       # 늦은 import — `clean` 처럼 순수 함수만 쓰는 쪽이 tracker 를 안 싣게
    return [dict(r) for r in conn.execute(
        "SELECT c.*, i.title FROM issue_session_chat c LEFT JOIN issue i ON i.id=c.issue_id"
        f" WHERE c.{tracker.CHAT_DRAFT} AND COALESCE(i.kind,'')<>'chat' ORDER BY c.state='kept', c.due, c.id")]
