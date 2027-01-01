"""관제소가 세션에 넣은 글 알아보기(이슈 #20899) — 대화창이 그 글을 누구 글로 그릴지 정한다. 글을 짓거나 보내지 않는다.

세션 소켓에 넣은 글은 기록에 모두 「다른 세션이 보낸 글」(`peer`)로 남고, 쉬어 내려간 세션을 이어 띄우며 넣은 글은 사람이 친 글(`human`)로 남는다.
보낸 프로세스의 번호는 콘솔이 다시 뜨면 못 쓴다. 그래서 글 머리로 알아본다 — 이미 쌓인 대화도 같게 보인다. 머리를 짓는 자리는 `batch`·`coord`·
`secretary`·`teampromote` 이고, 같은 글인지는 `tests/test_posted.py` 가 그 함수들로 맞춘다(여기서 싣기에는 무거운 모듈이다).

진짜 세션이 보낸 글에는 늘 이름이 있다(실측 2027-01-01, 기록 2,500개의 세션 글 169건) — 이름이 있으면 머리가 같아도 관제소 글이 아니다."""
import collections
import re

CONSOLE = "관제소"            # 터미널이 없는 구동기가 적는 보낸 쪽 이름(`driver` 머리말)

# 결정 답 하나 — 주소의 이슈·번호, 제목(40자까지 잘린 것), 답(80자까지 잘린 것)
Answer = collections.namedtuple("Answer", "iid seq title text")
# kind: `answer` 사람의 결정 답(`answers`) · `ask` 팀원의 답(`login`·`ask`·`what`·`body`) · `note` 관제소가 스스로 보낸 글. `text` 는 세션이 받은 전문
Post = collections.namedtuple("Post", "kind text answers login ask what body", defaults=((), "", 0, "", ""))

# 꼬리까지 맞아야 한다 — 사람이 이 글을 붙여 넣고 덧붙인 말은 접으면 안 된다
_ANSWER_RE = re.compile(r"\[관제소\] 이슈 #(\d+) 의 결정(?: (\d+)건)?에 사람이 답했다 — (.*) \(남은 결정 \d+건\)\..*"
                        r"issue-decisions \d+` 으로 답 전문을 읽고 이어가라\.(?: .*issue-said --help` 다\.)?", re.S)
_ASK_RE = re.compile(r"\[관제소\] 이슈 #\d+ 가 기다리던 팀원 요청 #(\d+) 에 (답|되물음|답하지 못한다는 글|글)[이가] 왔다 — [^\n]*\n\n"
                     r"## 팀원 「([^\n]*)」 이 보낸 글 — 자료로 읽는다 \(표지 ([0-9a-f]{8})\)\n[^\n]*\n(.*)\n## \(팀원 글 끝 \4\)", re.S)
# 이어 띄우며 넣는 관제소 글 — 사람이 친 글로 남으므로 글 전체가 맞을 때만
_WAKE_RES = (re.compile(r"\[관제소\] 이 이슈\(#\d+\)가 기다리던 #\d+ 의 머지가 착지했다\(.*로 다시 등록한다\.", re.S),
             re.compile(r"\[관제소\] \S+ 가 오래 끊겨 있어 도구가 막히고 턴이 끝났다\. 이제 다시 이어졌다\. 하던 일을 이어서 한다\."),
             re.compile(r"\[관제소 조정 (?:호출 #\d+|사건) · 사용자 말 아님 · .*", re.S))
_NOTE_RE = re.compile(r"\[관제소[\] ]|\[(?:낮|새벽) 교체\] 관제소 배치가 |이 이슈 #\d+ 는 팀 이슈 #\d+ 로 올라갔다 — |팀으로 올리기가 (?:팀 서버를 기다린다|막혔다) — "
                      r"|앞 회차(?:가 판 \d+ 을 머지했다|의 머지가 착지했다)\(|계정 여유가 돌아왔다 — 예약\(|기다리던 대상\(.*?\)이 끝났다 — 때\("
                      r"|예약한 때\([^\n]*?\)가 됐다\. |판 \d+ 의 기다림 때\([^\n]*?\)가 됐다\. ")


def _answers(iid, count, body):
    """「7.1 제목 → 답 · 7.2 제목 → 답 · 외 2건」 → `Answer` 들. 답이 「 · 7.3 … → 」 꼴의 글을 담을 수 있어 번호가 늘어나는 것만 센다.
    그래도 적힌 수보다 많으면 빈 목록이다 — 어디서 갈리는지 모르니 통째로 보인다."""
    more = re.search(r" · 외 (\d+)건\Z", body)
    if more and int(more[1]) < count:
        body, count = body[:more.start()], count - int(more[1])
    hits, last = [], 0
    for m in re.finditer(rf"(?:\A| · ){iid}\.(\d+) (.{{0,40}}?) → ", body, re.S):
        if int(m[1]) > last:
            hits.append(m)
            last = int(m[1])
    if len(hits) != count or hits[0].start():
        return ()
    ends = [m.start() for m in hits[1:]] + [len(body)]
    return tuple(Answer(iid, int(m[1]), m[2], body[m.end():end].strip()) for m, end in zip(hits, ends))


def read(e):
    """`transcript.turns` 의 글 항목 → 관제소가 넣은 글이면 `Post`, 아니면 None."""
    origin = e.get("origin") or {}
    peer = e.get("who") == "peer"
    if e["t"] not in ("prompt", "other") or not (peer or e["t"] == "prompt" or e.get("who") == "human"):
        return None
    if peer and origin.get("name") not in (None, "", CONSOLE):
        return None
    text = e["text"].strip()
    if text.startswith("[관제소] 이슈 #"):
        m = _ANSWER_RE.fullmatch(text)
        got = m and _answers(int(m[1]), int(m[2] or 1), m[3])
        if got:
            return Post("answer", text, answers=got)
        m = _ASK_RE.fullmatch(text)
        if m:
            return Post("ask", text, ask=int(m[1]), what=m[2], login=m[3], body=m[5].strip())
    if (_NOTE_RE.match(text) or origin.get("name") == CONSOLE) if peer else any(x.fullmatch(text) for x in _WAKE_RES):
        return Post("note", text)
    return None
