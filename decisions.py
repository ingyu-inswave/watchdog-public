"""결정 대기함(이슈 #404) — `[결정 필요]` 를 개체로 다루는 화면과 API.

`issue_log` 는 그대로 두고 `issue_decision` 표를 읽는다. 답이 들어오면 결정
행을 닫고 **로그도 한 줄 남긴다** — 사람이 이슈 로그만 훑어도 무슨 일이
있었는지 읽혀야 한다(기존 `[기본값 적용]` 관례의 연장).
"""
import datetime
import json
import re
import sqlite3
import sys
import time
import urllib.parse

import askcard
import askcopy
import claude_run
import projects   # 본문 표시 걷기(_plain) 재사용 — projects 는 decisions 를 안 쓴다
import textlinks
import tracker
import ui
import config
import issuesec
from config import OPS_SVC_BASE

ANSWER_SOURCES = {"": "user", "session": "user-via-session",
                  "session-default": "session-default",
                  "session-decided": "session-decided"}
# `answered_by` → 사람이 읽을 말(#760 G2-9). 전체 보기는 식별자(`user-via-
# session`)를 그대로 냈고 되돌림 행은 따로 「세션/자동」이라 적어, 같은 사실을
# 화면마다 다르게 말했다 — 표기는 이 한 벌만 쓴다. 뒤의 셋은 답 로그 글
# (`handle_answer`·`handle_decided`)의 괄호 속 문구와 **글자까지 같다** —
# 로그는 저장값이라 여기 문구를 고치면 새 로그부터 달라진다.
ANSWERED_BY_LABEL = {"user": "직접", "default-auto": "자동 기본값",
                     "backfill": "옛 로그",
                     "user-via-session": "대화, 세션 대리기록",
                     "session-default": "세션이 기본값으로 진행",
                     "session-decided": "세션이 스스로 정했다"}
# 자동 확정분이 되돌림 구역에 머무는 기간(스펙 §8.2).
REVERT_DAYS = 7
PARKED_INLINE = 3      # 열림 보기에서 밀어 둔 결정을 접지 않고 행으로 세우는 수까지(이슈 #2309 판단 6)

# 경계 결정(이슈 #1474) — 합격선·원칙·규칙 예외처럼 판의 범위나 규칙을 정하는 결정. 숫자 기본값이 있어도 기한 뒤
# 자동 확정·세션 기본값 진행을 안 받고 사람 답을 기다린다 — 무응답 기본값이 세부에선 판을 안 멈추게 하지만, 경계에선
# 승인을 사후 확인 꼬리로 민다(주간 회고 「엇갈린 판정」). 라이브 1549건 실측(2026-11-05): 제목에 합격선 72·규칙 12·
# 원칙 4·예외 1건이고 표본은 대부분 경계 성격이었다. 「판정」은 뺐다 — 31건 중 대부분이 측정 판정 같은 세부였다.
# 낱말을 더하면 세부 결정이 발사를 막게 되니 늘리기 전에 같은 실측을 다시 하라.
BOUNDARY_WORDS = ("합격선", "원칙", "규칙", "예외")


def _ask_head(row):
    """원문(`body`)에서 세션이 제목으로 쓴 첫 마디 — 접두·이월 표지 뒤부터 첫 `—`·보기 표지·「기본값」 앞까지, 80자.

    저장된 제목은 첫 `·` 에서도 잘려(`tracker._decision_title`) 「이번 판 범위·합격선」이 「이번 판 범위」가 되므로
    제목만 보면 놓친다(독립 리뷰 재현). 첫 `—` 뒤 설명까지 보면 「…영구 규칙을 만들었다」 같은 세부가 걸린다 — 라이브
    기본값 결정 543건 실측(2026-11-05)에서 이 머리는 제목과 같은 53건이고, 물음 전체를 보면 21건이 더 걸렸다."""
    t = (row["body"] if "body" in row.keys() else "") or ""   # CLI 가 받은 행·시험 대역엔 body 칸이 없을 수 있다
    if t.startswith(tracker.DECISION_PREFIX):
        t = t[len(tracker.DECISION_PREFIX):]
    t = t.strip()
    while (m := tracker._CARRY_RE.match(t)):
        t = t[m.end():]
    marks = tracker._option_marks(t)
    cut = marks[0].start() if marks else len(t)
    for stop in ("—", "기본값"):
        k = t.find(stop)
        if 0 <= k < cut:
            cut = k
    return t[:min(cut, 80)]


def is_boundary(row):
    """제목이나 원문의 물음 부분에 경계 낱말(`BOUNDARY_WORDS`)이 든 결정인가."""
    head = (row["title"] or "") + " " + _ask_head(row)
    return any(w in head for w in BOUNDARY_WORDS)


def auto_confirmable(row):
    """기한 뒤 기본값으로 저절로 닫힐 수 있는 결정인가 — 숫자 기본값이 있고 경계 결정이 아니다. 자동 확정·확정 예고·
    발사 차단(`batch`)이 이 한 술어를 본다(확정 규칙은 한 자리, R20)."""
    return bool(row["default_opt"]) and not is_boundary(row)
# 「제안대로 n건 보내기」의 되돌리기 유예(이슈 #1326 결정 8, 구현 계약) — 화면(`web/decide.js`)은 카드의
# `data-grace` 로 이 값을 읽는다. 손맛 값이라 바꿀 때는 `docs/ux-profile.md` 6절과 맞춘다.
BULK_GRACE_SECONDS = 10


def _f(form, key, default=""):
    v = form.get(key)
    return v[0] if isinstance(v, list) and v else (v or default)


def _loc(did=None):
    return f"/decisions?d={did}" if did else "/decisions"


def parse_decision_path(path):
    """/decisions/<id>/<action> → (id, action). 형식 밖은 (None, '').

    `batch.parse_batch_path`·`merge_queue.parse_merge_path` 와 같은 자리·같은
    방어다(두 함수의 docstring 이 같은 교훈을 남긴다) — `isdecimal()` 은
    앞단 거름망일 뿐이고 실제 방어선은 `try/except ValueError` 다. 5000
    자리 숫자는 `isdecimal()` 을 통과시키고 `int()` 가 던진다(파이썬 4300
    자리 상한); 그 예외를 안 받으면 404 여야 할 요청이 500 이 된다. 액션
    허용 목록은 이 라우트가 실제로 받는 answer·reopen·defer·flip 뿐이다."""
    parts = path.strip("/").split("/")
    if len(parts) != 3 or parts[0] != "decisions" or not parts[1].isdecimal():
        return None, ""
    try:
        did = int(parts[1])
    except ValueError:
        return None, ""
    if parts[2] not in ("answer", "reopen", "defer", "flip"):
        return None, ""
    return did, parts[2]


def is_answer_path(path):
    """POST /decisions/<id>/answer 인가 — 답 라우트(`console._post_decision_answer`)의 술어. 답만 파일(multipart)을
    받으니(이슈 #2394) 되돌림·밀어두기는 종전 폼 사슬에 남는다."""
    return parse_decision_path(path or "")[1] == "answer"


# 답 그림(이슈 #2394)과 답 파일(이슈 #20600) — 결정 답에 붙인 것은 그 이슈의 첨부로 저장하고, 답 글 끝에 이 머리로 저장 경로를 붙인다.
# 그림 꼬리가 앞, 그림이 아닌 파일의 꼬리가 뒤다(한쪽만 있으면 그 꼬리만). 그림 꼬리의 꼴은 파일이 생기기 전 그대로라 옛 답도 같이 읽힌다.
# 답 글은 세 곳으로 흘러 간다 — `issue-decisions`(새 회차가 읽는다), `[결정]` 로그 줄(새 회차 발사문의 로그 창),
# 산 세션에 넣는 글(`batch._decision_answer_text`, 답 앞부분만 자르니 꼬리는 따로 싣는다). 경로를 글에 싣는 것은
# 세션 대화(`sessionchat.chat_body`)와 같은 꼴이다 — 받는 세션이 바로 연다. 파일은 저장 경로에 확장자가 없어 형식부터 보라고 적는다.
ANSWER_IMG_MARK = " — 답 그림 "
ANSWER_FILE_MARK = " — 답 파일 "
_IMG_NOTE = "장(Read 도구로 열어 봐라"        # 큰 그림을 줄인 사본으로 바꿨으면 이 뒤에 원본 자리를 잇는다(이슈 #20568 판 3)
_FILE_NOTE = "개(형식을 확인하고 읽어라 — 압축이면 임시 폴더에 풀어라): "
# 꼬리 머리는 「 — 답 그림 N장(Read 도구로 열어 봐라): 」 전체로 찾는다 — 사람이 글에 「— 답 그림 보고 정함」 이라고 써도
# 거기서 자르지 않게. 여러 번 나오면 마지막 것이 꼬리다(꼬리는 늘 끝에 붙는다).
_ANSWER_IMG_HEAD_RE = re.compile(re.escape(ANSWER_IMG_MARK) + r"\d+" + re.escape(_IMG_NOTE) + r"(?: — [^)\n]*)?\): ")
_ANSWER_FILE_HEAD_RE = re.compile(re.escape(ANSWER_FILE_MARK) + r"\d+" + re.escape(_FILE_NOTE))
_ANSWER_ITEM_RE = re.compile(r"(\S.*?)\(#(\d+)\) → (\S+)(?: · )?")     # 이름에 가운뎃점이 있어도 통째로 읽는다
_ANSWER_ITEMS_RE = re.compile(rf"(?:{_ANSWER_ITEM_RE.pattern})+")


def answer_files_suffix(imgs, files=()):
    """그림·파일 [(저장 이름, fid, 절대 경로)] → 답 글 끝에 붙일 꼬리. 둘 다 비면 ''. 큰 그림은 줄인 사본의 경로로 바꾸고 원본 자리를
    머리에 적는다(`imgcap.swap`)."""
    def one(mark, note, items):
        return (f"{mark}{len(items)}{note}" + " · ".join(f"{n}(#{fid}) → {path}" for n, fid, path in items)) if items else ""
    small = ""
    if imgs:
        import imgcap  # 지연 import — 답 대부분은 붙은 것이 없다
        paths, small = imgcap.swap([p for _n, _f, p in imgs])
        imgs = [(n, fid, p) for (n, fid, _p), p in zip(imgs, paths)]
    return one(ANSWER_IMG_MARK, _IMG_NOTE + (f" — {small}" if small else "") + "): ", imgs) + one(ANSWER_FILE_MARK, _FILE_NOTE, files)


def _cut_tail(text):
    """글 → (사람 글, 그림 몫, 파일 몫) — 몫은 머리를 뗀 항목 글, 없으면 ''. 파일 꼬리 뒤에 그림 꼬리가 또 나오면 그 파일 꼬리는 사람이
    옮겨 적은 옛 답이라 꼬리로 읽지 않는다(그림이 늘 앞이다)."""
    t, files = text or "", ""
    fm, im = list(_ANSWER_FILE_HEAD_RE.finditer(t)), list(_ANSWER_IMG_HEAD_RE.finditer(t))
    if fm and not (im and im[-1].start() > fm[-1].start()):
        t, files = t[:fm[-1].start()], t[fm[-1].end():]
        # 파일 꼬리가 있으면 그림 꼬리는 바로 그 앞까지 이어진다 — 사이에 딴 글이 있으면 사람이 옮겨 적은 옛 꼬리다
        if im and not _ANSWER_ITEMS_RE.fullmatch(t[im[-1].end():]):
            im = []
    if im:
        return t[:im[-1].start()], t[im[-1].end():], files
    return t, "", files


def split_answer_tail(answer):
    """답 글 → (글, 그림·파일 꼬리). 꼬리가 없으면 (글, '')."""
    a = answer or ""
    text, _i, _f = _cut_tail(a)
    return text, a[len(text) + len(" — "):] if len(text) < len(a) else ""


def _items(part):
    return [(n.strip(), int(fid)) for n, fid, _p in _ANSWER_ITEM_RE.findall(part)] if part else []


def answer_attached(answer):
    """답 글 꼬리에 붙은 것 → (그림 [(저장 이름, fid)], 파일 [(저장 이름, fid)]). 없거나 못 읽으면 빈 목록."""
    _text, imgs, files = _cut_tail(answer)
    return _items(imgs), _items(files)


def count_label(n_img, n_file):
    """「그림 2장 · 파일 1개」 — 없는 쪽은 뺀다. 스크립트의 같은 글은 `web/decsend.js` `gotText`."""
    return " · ".join(([f"그림 {n_img}장"] if n_img else []) + ([f"파일 {n_file}개"] if n_file else []))


def answer_parts(answer, esc=textlinks.esc):
    """답 표시 조각 — 글은 `esc` 로, 꼬리는 경로 대신 「· 그림 n장 · 파일 m개」 글 하나로. 붙은 것은 곁의 줄(`answer_got_html`)이 보이고 누르는
    자리도 그 줄이다 — 그림은 크게 뜨고 파일은 내려받는다(이슈 #2403 판단 24·25, 답 글 안에 첨부 링크를 두지 않는다 #20647).
    꼬리를 못 읽으면 원문 전체를 그대로 낸다. 결정 화면·이슈 기록·대화 흐름·대화 결정 카드가 쓴다."""
    text, imgs, files = _cut_tail(answer)
    imgs, files = _items(imgs), _items(files)
    if not imgs and not files:
        return esc(answer or "")
    return f"{esc(text)} · {count_label(len(imgs), len(files))}"


GOT_SHOWN = 5   # 답한 그림 줄에 다 보이는 칸 수 — 여섯 장부터 다섯째 칸에 「+N」(#2403 2회차 판단 22)


GOT_GONE = "지워진 그림 {n}장 — 이슈 첨부에서 지웠다"   # 지워진 첨부의 점선 칸 아래 줄(#2403 판단 25)
GOT_FILE_GONE = "이슈 첨부에서 지웠다"                    # 지워진 파일의 이름 뒤(이슈 #20600)


def _got_files(iid, files, gone):
    """답에 붙은 파일의 이름 있는 링크 줄(이슈 #20600) — 누르면 내려받는다(대화에 붙인 파일과 같다). 지워진 파일은 링크 없이 이름과 까닭."""
    if not files:
        return ""
    return '<div class="dgot-fs">' + "".join(
        f'<span class="dgot-f off">{ui.icon("attach_file")}<span>{ui.esc(n)}</span> <span class="sub">{GOT_FILE_GONE}</span></span>' if fid in gone
        else f'<a class="dgot-f" href="{ui.base()}/issues/{int(iid)}/file/{int(fid)}" download="{ui.esc(n)}">{ui.icon("attach_file")}<span>{ui.esc(n)}</span></a>'
        for n, fid in files) + "</div>"


def answer_got_html(iid, answer, gone=()):
    """답에 붙은 것 — 그림 48px 줄(이슈 #2403 판단 24·25)과 그 아래 파일 이름 링크 줄(`_got_files`). 그림 줄은 답마다 `[data-flow]` 로 묶어 대화 면 덮개(`web/talkmedia.js`, 누른 칸의 가장
    가까운 `[data-flow]` 안 `a.tm-shot[data-shot]` 을 모은다)가 그 답의 그림만 넘긴다. 다섯 장까지 다 보이고, 여섯 장부터 다섯째
    칸에 「+N」(나머지 칸은 숨은 채 덮개 목록에 든다, 덮음은 사진 바탕 72%). 붙은 것이 없으면 ''.
    `gone`: 이슈 첨부에서 지운 첨부 번호(fid) 모음 — 부르는 쪽이 DB 로 잰다(`gone_map`, 화면 하나에 한 번). 그 칸은 링크
    대신 점선 칸이고(덮개 목록에 들지 않는다), 줄 아래 「지워진 그림 n장 — 이슈 첨부에서 지웠다」."""
    imgs, files = answer_attached(answer)
    gone = set(gone or ())
    rest = _got_files(iid, files, gone)
    if not imgs:
        return rest
    n, more = len(imgs), len(imgs) > GOT_SHOWN
    tiles, lost = [], 0
    for i, (name, fid) in enumerate(imgs):
        path = f"/issues/{int(iid)}/file/{fid}/img"
        last = more and i == GOT_SHOWN - 1
        hid = " hidden" if more and i >= GOT_SHOWN else ""
        plus = f'<span class="n">+{n - GOT_SHOWN + 1}</span>' if last else ""
        if fid in gone:
            lost += 1
            tiles.append(f'<span class="dgot-x" role="img"{hid} aria-label="{ui.esc(f"지워진 답 그림 {i + 1} / {n}: {name}")}">'
                         f'{plus}</span>')
            continue
        lab = (f"나머지 {n - GOT_SHOWN + 1}장 포함 " if last else "") + f"답 그림 {i + 1} / {n} 크게 보기: {name}"
        tiles.append(f'<a class="tm-shot" href="{ui.esc(ui.url(path))}" data-shot="{ui.esc(ui.url(path))}" target="_blank"'
                     f' rel="noopener"{hid} aria-label="{ui.esc(lab)}"><img loading="lazy" decoding="async" alt=""'
                     f' src="{ui.esc(ui.url(path))}">' + plus + '</a>')
    tail = f'<p class="dgot-gone">{GOT_GONE.format(n=lost)}</p>' if lost else ""
    return f'<div class="dgot" data-flow>{"".join(tiles)}</div>{tail}{rest}'


def gone_map(conn, rows):
    """답한 결정 행들 → {행 id: 답 꼬리의 첨부(그림·파일) 중 이슈 첨부에서 지워진 fid 모음}(이슈 #2403 판단 25) — `answer_got_html` 의
    `gone`. 화면 하나의 모든 답 첨부를 `tracker.files_present` 한 번으로 잰다(판 3 — 하나마다 따로 묻지 않는다). 답하지 않았거나
    답 글이 없는 행은 빠진다."""
    want = {}
    for r in rows:
        if r["state"] == "answered" and r["answer"]:
            want[r["id"]] = (int(r["issue_id"]), [fid for part in answer_attached(r["answer"]) for _n, fid in part])
    pairs = {(i, f) for i, fs in want.values() for f in fs}
    have = tracker.files_present(conn, pairs) if pairs else set()
    return {rid: frozenset(f for f in fs if (i, f) not in have) for rid, (i, fs) in want.items()}


def gone_fids(conn, iid, answer):
    """답 하나의 `gone` — `gone_map` 의 한 행 꼴."""
    return gone_map(conn, [{"id": 0, "issue_id": iid, "state": "answered", "answer": answer}]).get(0, frozenset())


TYPED_BY = "user"           # 사람이 화면에서 답한 행만 — 세션이 옮겨 적은 답·자동 확정·세션이 정한 것은 사람이 쓴 글이 아니다
_BUNDLE_SEL_MAX = 4096      # 묶음 답 조합을 견줄 때 상한 — 물음 다섯·보기 넷이면 1024 조합이다


def _bundle_matches(b, text):
    """묶음 결정의 답 글에 맞는 것을 모두 — (고른 조합 `sel`, 「이 조합으로 답」이 엮은 글(`bundle_text`)을 뗀 나머지 — 「 — 」 뒤 덧붙일
    글, 없으면 ''). 조합을 다 견주되 `_BUNDLE_SEL_MAX` 를 넘으면 견주지 않는다."""
    import itertools
    sizes = [len(s["opts"]) for s in b["subs"]]
    n = 1
    for k in sizes:
        n *= max(k, 1)
    if not sizes or n > _BUNDLE_SEL_MAX:
        return
    for sel in itertools.product(*(range(k) for k in sizes)):
        made = bundle_text(b, sel)
        if text == made:
            yield sel, ""
        elif text.startswith(made + " — "):
            yield sel, text[len(made) + 3:].strip()


def _bundle_match(b, text):
    """`_bundle_matches` 의 첫 것 — 엮은 꼴이 아니면 None."""
    return next(_bundle_matches(b, text), None)


def _bundle_rest(b, text):
    """`_bundle_match` 의 나머지 글만 — 엮은 꼴이 아니면 None."""
    m = _bundle_match(b, text)
    return None if m is None else m[1]


IMAGE_ONLY_TEXT = "(그림으로 답했다)"   # 글 없이 그림·파일만 보낸 답에 서버가 넣는 글 — 사람이 쓴 글이 아니다
FILE_ONLY_TEXT = "(파일로 답했다)"
BOTH_ONLY_TEXT = "(그림과 파일로 답했다)"
ONLY_TEXTS = (IMAGE_ONLY_TEXT, FILE_ONLY_TEXT, BOTH_ONLY_TEXT)


def mine_login(conn):
    """결정 답의 `answered_login` 과 견줄 이 콘솔의 사람(`tracker.console_login`, 합류하지 않았으면 '') — `typed_text` 의 `me`."""
    return tracker.console_login(conn) or ""


def typed_text(row, me=""):
    """답한 결정 행 → 사람이 결정 카드에 직접 쓴 글(이슈 #20260), 없으면 ''.

    사람이 화면에서 답한 행(`answered_by == TYPED_BY`)만 본다. 답 글(그림·파일 꼬리를 뗀 것)이 고른 보기 글 그대로(`N) 보기`)이거나
    묶음의 「이 조합으로 답」이 엮은 글뿐이면 사람이 쓴 글이 없다. 보기를 고르고 덧붙인 글은 답 글이 그 글 자체이고(`_save_answer`
    는 글이 있으면 글을 저장한다), 묶음에 덧붙인 글은 엮은 글 뒤 「 — 」 다음이다. 보기 없이 자유 글로 답한 것은 그 글 전부다."""
    if (row["answered_by"] or "") != TYPED_BY or row["state"] != "answered":
        return ""
    # 팀 서버에서 받은 남의 답도 `answered_by='user'` 다 — 누가 답했는지는 `answered_login` 에만 있다. 빈 값은 이 콘솔에서 답한 것
    login = ((row["answered_login"] if "answered_login" in row.keys() else "") or "").strip()
    if login and login.casefold() != (me or "").strip().casefold():
        return ""
    text = split_answer_tail(row["answer"] or "")[0].strip()
    if not text or text in ONLY_TEXTS:
        return ""
    opts = tracker.decision_options(row)
    # 옛 답은 번호 없이 보기 글만 적혔다(「문서를 실측에 맞춘다 — …」) — 그것도 고른 보기다
    if any(text in (f"{i}) {o}".strip(), o.strip()) for i, o in enumerate(opts, 1)):
        return ""
    b = parse_bundle(row)
    if b:
        rest = _bundle_rest(b, text)
        if rest is not None:
            return rest
    return text


DEC_LOG_WINDOW = 5          # 답 로그 ↔ 결정 짝의 시각 허용(초) — 대화 흐름 짝 2(`talkflow.PAIR_WINDOW`)와 같은 값


def _iso_sec(at):
    try:
        return datetime.datetime.fromisoformat(str(at or "")[:19]).timestamp()
    except ValueError:
        return None


def typed_log_id(text, at, rows, me=""):
    """`[결정] <제목> → <답>` 로그 한 줄 → 그 답이 사람이 결정 카드에 쓴 글(`typed_text`)인 결정 id, 아니면 None(이슈 #20260 —
    검색 창의 결정 로그 결과가 대화의 내 말풍선 `#m-dec-<id>` 로 간다). `rows` 는 그 이슈의 답한 결정 행들이다. 짝은 대화 흐름
    짝 2 와 같은 잣대다 — 제목 머리가 맞고 `answered_at` 이 로그 시각 ±`DEC_LOG_WINDOW` 초."""
    text = text or ""
    if not text.startswith("[결정] "):
        return None
    when = _iso_sec(at)
    if when is None:
        return None
    for d in rows:
        got = _iso_sec(d["answered_at"])
        if (got is not None and abs(got - when) <= DEC_LOG_WINDOW
                and text.startswith(f"[결정] {d['title'] or ''} → ") and typed_text(d, me)):
            return int(d["id"])
    return None


def picked_label(row):
    """답한 결정 행이 고른 보기의 머리(「1) 보기 머리」), 고른 보기가 없으면 ''. 말풍선 머리 아래 작은 줄(이슈 #20260)."""
    opt, opts = row["answer_opt"], tracker.decision_options(row)
    if not opt:
        # 묶음 답은 보기 번호 없이 엮은 글로 저장된다 — 고른 조합의 한 줄 요약(「고칠 곳을 적는다 · 아래」)
        b = parse_bundle(row)
        m = b and _bundle_match(b, split_answer_tail(row["answer"] or "")[0].strip())
        return bundle_short(b, m[0]) if m else ""
    if not (1 <= int(opt) <= len(opts)):
        return ""
    return f"{int(opt)}) {split_label(opts[int(opt) - 1])['head']}"


# ── 답 고치기(이슈 #20683) ── 답한 지 `REVERT_DAYS` 안의 답을 앞 보기와 글을 들고 다시 연다. 단추는 결정 「전체」의 행, 대화 기록의 답
# 줄(「결정 답함」 줄과 내 말풍선), 이슈 정보의 기록이 같은 `fix_form` 을 쓰고, 누르면 `web/decsend.js` 가 앞 답을 초안에 넣은 뒤 연다.

FIX_LABEL = "답 고치기"
FIX_NOTE = "세션이 앞 답대로 한 일은 되돌리지 않는다."
FIX_NOTE_OK = "이 승인으로 머지를 기다리던 요청이 있으면 내려간다."
FIX_NOTE_THOUGHTS = "녹음을 지우는 승인도 거둔다."
FIX_NOTE_FILES = "붙였던 그림·파일은 다시 오지 않는다."


def fixables(conn, rows):
    """`rows` 가운데 「답 고치기」를 둘 결정 → {결정 id: 누르기 전에 확인받는 글}. 답한 지 `REVERT_DAYS` 안이고, 이슈가 열려 있고(닫힌
    이슈에 열린 결정이 붙지 않게), 팀 서버에 가지 않았고(서버에 되돌리기가 없다), 팀 번호로 옮겨 가지 않았고, 팀원 요청(답은 요청
    카드 하나다)이 아닌 것이다. 제 화면이 있는 카드도 뺀다 — 바꾸는 일은 그 화면 몫이다. 이슈마다 한 번만 묻는다."""
    cutoff = _cutoff_iso(REVERT_DAYS)
    picks = [r for r in rows if r["state"] == "answered" and (r["answered_at"] or "") >= cutoff
             and not tracker.is_page_opts(tracker.decision_options(r))]
    shut = {}
    for iid in {r["issue_id"] for r in picks}:
        issue = tracker.get(conn, iid)
        if not (issue is None or issue["state"] == "done" or tracker.is_ask(conn, iid) or _moved_issue(conn, iid) is not None):
            shut[iid] = tracker.team_lock_check(conn, iid)
    picks = [r for r in picks if r["issue_id"] in shut and not shut[r["issue_id"]]("issue_decision", r["id"])]
    if not picks:
        return {}
    marks = ",".join("?" * len(picks))
    ok = {r["did"]: FIX_NOTE_THOUGHTS if r["kind"] == "thoughts" else FIX_NOTE_OK
          for r in conn.execute(f"SELECT did, kind FROM launch_ok WHERE did IN ({marks})", [r["id"] for r in picks])}
    return {r["id"]: " ".join([FIX_NOTE] + ([ok[r["id"]]] if r["id"] in ok else [])
                              + ([FIX_NOTE_FILES] if any(answer_attached(r["answer"])) else []))
            for r in picks}


def prev_pick(row):
    """답한 결정의 저장 글 → {"sel": 초안의 고른 것(`{"opt"}`·`{"sq"}`·`{"b0", …}`) 또는 None, "text": 사람 글}. `_save_answer` 가 적은
    꼴을 되읽는다 — 보기만 고른 답은 `N) 보기`, 덧붙인 글이 있으면 그 글, 묶음은 `bundle_text` 와 「 — 덧붙일 글」, 파일만이면 서버가
    넣은 글(`ONLY_TEXTS`). 보기를 못 읽거나 맞는 조합이 둘 이상이면 sel 없이 글 전부를 둔다(답을 잃지 않고, 안 고른 보기를 세우지 않는다)."""
    whole = split_answer_tail(row["answer"] or "")[0].strip()
    if whole in ONLY_TEXTS:
        whole = ""
    opts = tracker.decision_options(row)
    sq = next((i for i, o in enumerate(opts, 1) if o.startswith(tracker.STATUS_QUO_PREFIX)), None)
    unread = {"sel": None, "text": whole}

    def pick(n, text):
        return {"sel": {("sq" if n == sq else "opt"): str(n)}, "text": text}

    b = parse_bundle(row)
    n = row["answer_opt"]
    if n:
        n = int(n)
        if not 1 <= n <= len(opts) or (b and n != sq):      # 묶음 화면에는 물음별 보기뿐이라 번호를 걸 자리가 없다
            return unread
        return pick(n, "" if whole in (f"{n}) {opts[n - 1]}".strip(), opts[n - 1].strip()) else whole)
    if b:
        m = list(_bundle_matches(b, whole))
        return {"sel": {f"b{i}": str(k) for i, k in enumerate(m[0][0])}, "text": m[0][1]} if len(m) == 1 else unread
    for i, o in enumerate(opts, 1):         # 옛 답은 번호 없이 보기 글만 적혔다
        if whole in (f"{i}) {o}".strip(), o.strip()):
            return pick(i, "")
    return unread


def fix_form(token, row, note, *, keep=()):
    """「답 고치기」 폼. 스크립트는 `data-pick`(앞 답)을 초안에 넣고 이 POST 를 보낸 뒤, 답할 자리(`data-land`)로 간다. `data-pick` 은 사람이
    한 답(`sessionsteps.PERSON`)일 때만 싣는다 — 세션이 정한 답과 기본값 적용은 사람이 고른 적이 없어 빈 카드로 연다. `fix` 칸(답한 시각)이
    `handle_reopen` 에 「답 고치기」임을 알리고, 화면을 연 뒤 바뀐 답을 가리게 한다. `data-at` 은 같은 시각의 밀리초로, 스크립트가 그보다 새
    초안을 덮지 않는 데 쓴다. 이슈 정보에서 눌렀으면 그 상세의 결정 카드(`#d<id>`), 그 밖은 대화 결정 카드(`#dec-<id>`). `token` 이 빈 값이면 칸을 안 싣는다(대화 흐름 줄은
    창끼리 나눠 쓰는 캐시에 담겨 토큰을 넣지 않고, 스크립트가 작성 줄의 것을 싣는다). `onsubmit` 확인은 스크립트가 안 돌 때의 그물이다."""
    import sessionsteps  # 지연 import — sessionsteps 가 화면 모듈을 여럿 싣는다
    did, pick = int(row["id"]), None
    if row["answered_by"] in sessionsteps.PERSON:
        p = prev_pick(row)
        pick = dict(p, mode="free" if p["sel"] is None and p["text"] else "attach" if p["text"] else "")
    land = ("d" if dict(keep).get("back") == "issue" else "dec-") + str(did)
    return (f'<form class="redo" action="{ui.base()}/decisions/{did}/reopen" method="post" data-redo="{did}"'
            f' data-iid="{int(row["issue_id"])}" data-land="{land}" data-pick="{ui.esc(json.dumps(pick, ensure_ascii=False))}"'
            f' data-at="{int((_iso_sec(row["answered_at"]) or 0) * 1000)}"'
            f' data-note="{ui.esc(note)}" onsubmit="return confirm(this.dataset.note)">'
            + ui.hidden("fix", row["answered_at"] or "") + (ui.hidden("token", token) if token else "") + "".join(ui.hidden(k, v) for k, v in keep)
            + f'<button type="submit" class="btn ghost sm">{FIX_LABEL}</button></form>')


def answer_html(row):
    """답한 결정 행의 답 글 — 꼬리는 「· 그림 n장 · 파일 m개」 글 하나로(붙은 것은 곁의 `answer_strip` 줄이 보인다, 이슈 #2403 판단 25)."""
    return answer_parts(row["answer"])


def answer_strip(row, gone=()):
    """답한 결정 행의 그림·파일 줄(`answer_got_html`) — 결정 화면 기록 보기와 저녁 한 장이 답 글 줄 아래에 둔다."""
    return answer_got_html(row["issue_id"], row["answer"], gone)


def log_line_text(text):
    """`[결정]`·`[기본값 적용]` 로그 줄의 보이는 글 — 끝의 경로 꼬리를 「— 답 그림 n장」·「— 답 파일 m개」로 줄인다(이슈 #2403 판단 25).
    꼬리는 새 회차 발사문의 로그 창이 읽으니 저장 글은 그대로 두고 화면에서만 줄인다. 꼬리가 없거나 못 읽으면 글 그대로."""
    t = text or ""
    if not (t.startswith("[결정]") or t.startswith("[기본값 적용]")):
        return t
    body = split_answer_tail(t)[0]
    imgs, files = answer_attached(t)
    return f"{body} — 답 {count_label(len(imgs), len(files))}" if imgs or files else t


def _answer_files(conn, row, files):
    """답에 붙은 그림·파일 검사와 저장 — (오류 글 | None, 그림 [(이름, fid, 경로)], 파일 [같은 꼴]). 상한과 검사는 세션 대화의 첨부와
    같다(`issue_file.MAX_*`·`prepare_files` — 앞 바이트로 그림을 가리고 HEIC 는 JPEG 로 바꾼다, 그 밖은 파일로 받는다). 못 받는 것이
    하나라도 있으면 하나도 저장하지 않는다(반쪽 답 금지)."""
    files = [f for f in (files or ()) if f.get("data") or f.get("filename")]
    if not files:
        return None, [], []
    import issue_file, sessionchat  # 지연 import — 두 모듈이 무겁고 답 대부분은 붙은 것이 없다
    if len(files) > issue_file.MAX_UPLOAD_FILES:
        return f"파일은 한 번에 {issue_file.MAX_UPLOAD_FILES}개까지다", [], []
    if sum(len(f.get("data") or b"") for f in files) > issue_file.MAX_UPLOAD_BYTES:
        return f"파일 합계가 {issue_file.MAX_UPLOAD_BYTES // (1024 * 1024)}MB 를 넘는다", [], []
    imgs, others, bad = sessionchat.prepare_files(files)
    if bad:
        # 이름은 사람이 고른 파일 이름이다 — 이 글은 text/html 로 나가니 이스케이프한다
        return "파일을 못 받았다 — " + ", ".join(f"{ui.esc(n or '(이름 없음)')}: {ui.esc(why)}" for n, why in bad), [], []
    out = []
    for what, items in (("그림", imgs), ("파일", others)):
        saved = []
        for name, data in items:
            # 이름 없는 붙여넣기는 `prepare_files` 가 세션 대화 이름(`chat-<시각>-<순번>`)을 붙인다 — 결정 답에선 `answer-` 로
            name = re.sub(r"^chat-(?=\d{8}-\d{6}-\d+\.)", "answer-", name)
            fid = issue_file.save(conn, row["issue_id"], name, data, f"결정 {row['issue_id']}.{row['seq']} 답 {what}")
            if fid is None:
                return "이슈가 없어 파일을 저장하지 못했다", [], []
            saved.append((name, fid, issue_file.path_for(row["issue_id"], fid)))
        out.append(saved)
    return None, out[0], out[1]


def _clear_soon():
    """답한 결정의 폰 알림을 지금 거둔다(이슈 #2411, `retract.clear_decisions_soon`). 답은 이미 저장됐다 — 거두기를 못
    띄워도 답 요청은 그대로 가고, 거두기는 다음 tick 쓸기가 맡는다."""
    try:
        import retract  # 지연 import — retract 가 notify·state 를 싣는다
        retract.clear_decisions_soon()
    except Exception as e:  # noqa: BLE001
        print(f"[decisions] 답 직후 거두기 못 띄움: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def parse_addr(s):
    """'404.2' → (404, 2) · '404' → (404, None). `#` 접두는 허용한다 —
    사람이 이슈 번호를 `#404` 로 적는 습관이 있다.

    `bin/issue-decisions` 가 내는 `addr` 필드와 사람이 손으로 치는 CLI 인자
    양쪽을 같은 함수로 받는다 — `parse_decision_path`(URL 경로 `/decisions/
    <id>/<action>` 파서, 행 id 를 받는다)와는 다른 자리다: 이건 `<이슈>.<번호>`
    라는 **주소**를 받아 행 id 가 아니다."""
    t = str(s or "").strip().lstrip("#")
    if "." in t:
        a, b = t.split(".", 1)
        if a.isdigit() and b.isdigit():
            return int(a), int(b)
        raise ValueError(f"주소 형식이 아니다: {s!r}")
    if t.isdigit():
        return int(t), None
    raise ValueError(f"주소 형식이 아니다: {s!r}")


def _answer_label(row, opt, text):
    opts = tracker.decision_options(row)
    if opt and 1 <= opt <= len(opts):
        return f"{opt}) {opts[opt - 1]}"
    return text


# 최종 리뷰 finding 2 — `answered`/`carried`/`expired`/`dropped` 는 결과가
# 이미 확정된 상태라 사람이 읽을 한글 단어가 필요하다(`answered`·`carried`
# 는 각자 전용 문구가 있어 여기 안 든다).
_DECISION_STATE_KO = {"expired": "만료", "dropped": "폐기"}


def _carried_to_ref(conn, to_id):
    """이월 대상 결정의 사람이 읽을 주소('이슈.번호') — 대상 행이 이미
    지워졌으면(도달 드묾) id 로 물러선다. 409 메시지·읽기 전용 알약 둘 다
    이 자리 하나로 모은다."""
    if not to_id:
        return "알 수 없음"
    target = tracker.get_decision(conn, to_id)
    if target is None:
        return f"#{to_id}"
    return f"{target['issue_id']}.{target['seq']}"


def _moved(conn, did):
    """팀으로 올라간 이슈의 옛 결정이면 팀 이슈 쪽 결정 행, 아니면 None(이슈 #20431). 이미 나간 알림과 열어 둔 화면은 옛 번호를
    든다 — 답·밀어두기·링크가 여기로 새 행을 찾는다. 판정이 깨지면 종전 길로 간다."""
    try:
        import teampromote  # 지연 import — teampromote 가 이 모듈을 부른다
        return teampromote.moved_decision(conn, did)
    except Exception as e:  # noqa: BLE001
        print(f"[decisions] 옮겨 간 결정 판정 실패 {did}: {e}", file=sys.stderr, flush=True)
        return None


def _moved_issue(conn, iid):
    """팀으로 올라간 옛 번호면 새 번호, 아니면 None — 여러 건 답이 쓴다(`_moved` 와 같은 까닭)."""
    try:
        import teampromote  # 지연 import — `_moved` 와 같다
        return teampromote.promoted_to(conn, iid)
    except Exception as e:  # noqa: BLE001
        print(f"[decisions] 올라간 이슈 판정 실패 #{iid}: {e}", file=sys.stderr, flush=True)
        return None


def _moved_closed(row):
    return (f"이 결정은 팀 이슈 {row['issue_id']}.{row['seq']} 로 옮겨 갔고 그쪽은 이미 답했거나 닫혔다 — 이 답은 저장하지 "
            f"않았다. {row['issue_id']}.{row['seq']} 를 열어 확인한다")


def _read_answer(row, form, *, has_file=False):
    """답 칸(`opt`·`sq`·`b0`…·`note`·`text`) → (거절 글 또는 None, 보기 번호 또는 None, 글). 한 건 답(`handle_answer`)과
    여러 건 답(`handle_answers`)이 이 검사 하나를 쓴다. `has_file` 면 글도 번호도 없는 답(파일만)을 받는다."""
    raw_opt = (_f(form, "opt") or "").strip()
    text = (_f(form, "text") or "").strip()
    opt = None
    if raw_opt:
        # isdigit() 은 '①'·'²' 같은 유사숫자도 True 라 int() 가 그 자리에서
        # ValueError 를 던진다(콘솔 공용 핸들러까지 새면 400 이 아니라
        # 500) — parse_decision_path 가 이미 쓰는 isdecimal() 로 맞춘다.
        if not raw_opt.isdecimal():
            return "선택지 번호가 숫자가 아니다", None, ""
        try:
            opt = int(raw_opt)
        except ValueError:
            # 파이썬 3.11+ 는 4300자리 넘는 정수 문자열 변환을 거절한다.
            # `isdecimal()` 은 길이를 안 보므로 여기서 400 으로 접는다 —
            # 안 접으면 500 이 되고, do_POST 의 blanket 핸들러는
            # traceback 조차 안 남겨 흔적이 없다.
            return "선택지 번호가 너무 길다", None, ""
        opts = tracker.decision_options(row)
        if not opts or not (1 <= opt <= len(opts)):
            return f"선택지 범위 밖: {opt}", None, ""
        if (len(opts) == 1 and opts[0].startswith(tracker.STATUS_QUO_PREFIX)
                and _f(form, "sq") != "1" and opt != row["default_opt"]):
            # 선택지가 자동으로 붙은 「현 상태 유지」 하나뿐이다(파서가 구조를 못 만든 결정, 이슈 #1326).
            # 사람이 본문의 「1)」을 보고 말한 번호가 여기로 오면 「아무것도 안 함」으로 조용히
            # 기록된다(1326.2 실측). 화면의 「현 상태 유지」 단추(모든 화면이 `sq=1` 을 싣는다)와, 그 번호가
            # 명시된 기본값인 결정(#659 이관 — `--all-default`·「제안대로 답」)만 통과한다.
            return ("이 결정은 선택지가 「현 상태 유지」 하나뿐이다 — 번호 "
                    f"{opt} 은 「아무것도 안 함」이 된다. 글로 답하라"), None, ""
    if opt is None and not text and _f(form, "b0"):
        # 「이 조합으로 답」(이슈 #1326 결정 3·17) — 묶음 결정의 물음별 라디오를 화면과 같은 모델로
        # 글 답 「1) 이름: 값 · 2) …」으로 엮는다. JS 없이 도는 폼이라 서버가 엮는다.
        b = parse_bundle(row)
        sel = bundle_selection(b, form) if b else None
        if sel is None:
            return "묶음 답의 고른 값이 물음 수와 맞지 않는다", None, ""
        text = bundle_text(b, sel)
        # 「덧붙일 글」(이슈 #1498 §5.4) — 「고칠 곳을 적는다」를 고르고 고칠 곳을 쓰는 칸이다.
        extra = (_f(form, "note") or "").strip()
        if extra:
            text = f"{text} — {extra}"
    if opt is None and not text and not has_file:
        return "빈 답은 저장하지 않는다", None, ""
    return None, opt, text


def _answer_log(conn, iid, text):
    """답을 저장한 뒤의 로그 한 줄 — 실패해도 던지지 않는다. 답은 이미 커밋됐다: 여기서 던지면 그 답이 「못 받은 것」이 되어 세션 재개가 안
    불리고, 다시 보내면 「이미 답했다」라 세션이 그 답을 영영 못 듣는다(이슈 #20056 리뷰).

    세션이 화면 길(`bin/console post`)로 넣은 답은 출처를 `session` 으로 적는다 — 그대로 두면 사람이 화면에서 한 답과 출처가 같아
    `launch_answer.by_person` 이 못 가른다(이슈 #20724).

    못 남긴 줄은 stderr 에 글째 적되, 폰 알림에서 누른 답(이슈 #20790)은 이슈 번호와 예외 종류만 적는다."""
    import auth  # 지연 import — 답할 때만 쓴다
    import launch_answer
    src = ("session", tracker.src_planted()[1]) if auth.session_caller() else None
    try:
        tracker.add_log(conn, iid, text, src=src)
    except sqlite3.Error as e:
        if conn.in_transaction:
            conn.rollback()
        phone = launch_answer.PHONE_RE.fullmatch(tracker.src_planted()[1])
        print(f"[decisions] 답은 저장했고 로그를 못 남겼다 #{iid}: " + (type(e).__name__ if phone else f"{e} — {text[:200]}"),
              file=sys.stderr, flush=True)


def _save_answer(conn, row, opt, text, *, by, tail="", expect_state=None):
    """답 저장과 `[결정]` 로그 한 줄 — 저장했으면 True. `expect_state` 를 주면 그 상태일 때만 쓰고, 아니면 로그도 없이 False.
    `tail` 은 답에 붙은 그림·파일 꼬리(`answer_files_suffix`)다."""
    answer = (text or _answer_label(row, opt, text)) + tail
    if not tracker.answer_decision(conn, row["id"], answer=answer, answer_opt=opt, by=by, expect_state=expect_state):
        return False
    tag = "[기본값 적용]" if by == "session-default" else "[결정]"
    # 직접 답은 꼬리표가 없다 — 기본값이라 달면 모든 로그가 그 말로 덮인다.
    src = "" if by == "user" else f" ({ANSWERED_BY_LABEL[by]})"
    label = _answer_label(row, opt, text or answer)
    # 사용자가 실제로 한 말은 로그에 남는다. `_answer_label` 은 opt 가 있으면
    # 선택지 레이블만 내므로, 대화 답을 세션이 옮겨 적은 경우(opt+text)에
    # 그 말이 사라진다 — 로그만 읽는 사람에게는 그게 가장 중요한 한 조각이다.
    if text and opt and text != label:
        label = f'{label} — "{text}"'
    # 꼬리는 로그 줄에도 싣는다 — 새 회차 발사문의 로그 창이 이 줄을 싣는다(이슈 #2394).
    _answer_log(conn, row["issue_id"], f'{tag} {row["title"]} → {label}{src}{tail}')
    return True


def _answer_picks(row, opt, form):
    """답 칸 → `settle.note_answer` 의 `{물음 번호: 보기 번호(0=글)}`. 보통 결정은 물음 0 하나, 묶음은 물음마다다."""
    b = parse_bundle(row)
    if b is None:
        return {0: opt or 0}
    sel = bundle_selection(b, form) if opt is None and not (_f(form, "text") or "").strip() else None
    return {s["n"]: sel[i] + 1 if sel else 0 for i, s in enumerate(b["subs"])}


def _note_picks(conn, row, by, opt, form):
    """사람의 답을 「묻지 않고 정하기」 기록에 적는다(이슈 #20794) — 「권한 대로 고른」 비율이 여기서 쌓인다. 사람의 답은 화면에서
    고른 것(`tracker.by_hand_now`)과 세션이 사람 말을 옮겼다고 밝힌 것(`--via-session`)뿐이다. `answered_by` 만 보면 플래그 없는
    `issue-answer`(`--all-default` 포함)가 `user` 로 남아 비율에 든다. 승인 카드에 접혔던 갈림길은 답하는 것이 곧 본 것이라 여기서
    브레이크도 재야 한다(설계 7) — 접힌 것이 있었으면 True 를 주고, 부른 쪽이 그 요청의 답을 모두 적은 뒤 `_brake_forks` 를 부른다.
    답은 이미 저장됐다: 깨지면 stderr 한 줄로 삼킨다."""
    if not (by == "user-via-session" or (by == "user" and tracker.by_hand_now())):
        return False
    try:
        import settle  # 지연 import — settle 이 이 모듈을 함수 안에서 부른다
        folded = decision_model(row, conn)["folded"]      # 화면이 보낸 말이 아니라 그릴 때와 같은 판정으로 안다
        picks, b = _answer_picks(row, opt, form), parse_bundle(row)
        back = bool(folded) and settle.sent_back(b, [picks[s["n"]] - 1 for s in b["subs"]])
        settle.note_answer(conn, row["id"], picks, folded=folded, back=back)
        return bool(folded)
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[decisions] 고른 보기 기록 실패 {row['id']}: {e}", file=sys.stderr, flush=True)
        return False


def _brake_forks(conn, folded):
    """접힌 갈림길이 든 카드에 답한 요청의 끝에 한 번 — 여러 장에 함께 답할 때 가운데서 종류를 끄면 뒤 카드의 접힌 것이 물은 것으로 적힌다.
    깨지면 stderr 한 줄로 삼킨다."""
    if not folded:
        return
    try:
        import settle  # 지연 import — settle 이 이 모듈을 함수 안에서 부른다
        settle.brake(conn, "fork")
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[decisions] 다시 묻는 비율 재기 실패: {e}", file=sys.stderr, flush=True)


ASK_ANSWER_HERE = "팀원 요청의 물음은 요청 카드에서 답한다"


def ask_refusal(iid):
    """팀원 요청(`tracker.is_ask`)의 물음에 일반 결정 답 길로 온 답의 거절 글 — 카드 주소를 함께 낸다(이슈 #20494 판 2 Task 6).
    요청의 답은 팀 서버의 공 넘기기 하나로만 나가고(답 한 벌·받은 사람만), 사본 결정에 답을 적으면 서버가 409 `use_ask` 로 막는다."""
    return f"{ASK_ANSWER_HERE} — {askcard.card_loc(iid)}"


SECRET_HEAD = "비밀값은 값 넣는 화면에서만 받는다"
PROOF_HEAD = "확인자는 발사문 화면에서만 띄운다"


def page_refusal(row):
    """제 화면이 있는 카드(비밀값 이슈 #20726, 확인자 이슈 #20731)에 다른 길로 온 답과 되돌리기의 거절 글, 그 카드가 아니면 ''. 온 글은 값일
    수 있어 어디에도 적지 않는다."""
    opts = tracker.decision_options(row)
    if not tracker.is_page_opts(opts):
        return ""
    return f"{SECRET_HEAD if tracker.is_secret_opts(opts) else PROOF_HEAD} — {tracker.decision_path(row)}"


ALREADY = "이미 답했거나 닫힌 결정이라 이 답은 저장하지 않았다"


def handle_answer(did, form, files=(), *, only_open=False):
    """결정 한 건에 답한다. 빈 답·범위 밖 번호는 400 으로 거절한다 —
    오타 제출이 결정을 닫는 자리를 만들면 판정이 다시 못 믿을 것이 된다.

    `files` 는 multipart 답의 파일 파트 [{'filename', 'data'}] 다(이슈 #2394 그림, #20600 아무 파일). 파일만 있는 답도 받는다.
    다른 검사를 다 지난 뒤에 이슈 첨부로 저장하고 답 글 끝에 경로 꼬리(`answer_files_suffix`)를 붙인다.

    팀으로 올라간 이슈의 옛 결정이면 팀 이슈 쪽 결정에 답한다(이슈 #20431). 그쪽이 이미 닫혔으면 덮지 않고 409 로 알린다 —
    같은 답을 다시 보낸 것(올리기가 오래 걸려 다시 누른 답)이면 받은 것으로 친다.

    `only_open` 이면 열려 있을 때만 저장하고 아니면 409 다(이슈 #20790, 폰 알림에서 눌러 들고 있던 답이 그사이 온 답을 덮지 않게).
    판정은 저장하는 문장이 한다."""
    conn = tracker.connect()
    try:
        row = tracker.get_decision(conn, did)
        if row is None:
            return 404, "그런 결정이 없다", None
        moved = _moved(conn, did)
        if paged := page_refusal(moved or row):
            return 409, paged, None
        if moved is not None:
            did, row = moved["id"], moved
            if row["state"] != "open":
                err, opt, text = _read_answer(row, form)
                same = not err and not files and row["answer"] == (text or _answer_label(row, opt, text))
                if same and row["state"] == "answered" and not only_open:
                    return 200, "", _back(form, did, row["issue_id"])
                return 409, _moved_closed(row), None
        if tracker.is_ask(conn, row["issue_id"]):
            return 409, ask_refusal(row["issue_id"]), None
        if row["state"] == "carried":
            # 최종 리뷰 finding 2 — 이월된 행에 답하면 부모 결정은 답이
            # 찍히는데 자식 이슈에 넘어간 사본은 여전히 open 이라, 같은
            # 질문이 두 상태로 동시에 산다. 답은 이월된 자리에서 받는다.
            return 409, (
                f"이 결정은 {_carried_to_ref(conn, row['carried_to'])} 로 "
                "이월됐다 — 그쪽에서 답하라"), None
        if only_open and row["state"] != "open":
            return 409, ALREADY, None
        has_file = any(f.get("data") or f.get("filename") for f in (files or ()))
        err, opt, text = _read_answer(row, form, has_file=has_file)
        if err:
            return 400, err, None
        by = ANSWER_SOURCES.get(_f(form, "via"), "user")
        if by == "session-default" and is_boundary(row):
            # 이슈 #1474 — 10/26~11/1 합격선 무응답 처리 4건이 모두 이 길이었다. 타이머만 막으면 실제 경로가 남는다.
            import auth, issues  # 지연 import — issues 가 decisions 를 쓴다
            # 안내를 앞에 둔다 — CLI 가 거절 본문을 300자에서 자른다.
            return 409, (
                "경계 결정(합격선·원칙·규칙·예외)이라 기본값으로 진행할 수 없다 — 사람 답을 기다려라. 멈출 때는 "
                f"`{issues.cli_bin_for(auth.current())}/issue-wait-decision {row['issue_id']}` 로 표식을 달아라: "
                f"{row['issue_id']}.{row['seq']}"), None
        file_err, imgs, others = _answer_files(conn, row, files)
        if file_err:
            return 400, file_err, None
        tail = answer_files_suffix(imgs, others)
        if opt is None and not text:
            text = BOTH_ONLY_TEXT if imgs and others else FILE_ONLY_TEXT if others else IMAGE_ONLY_TEXT
        saved = _save_answer(conn, row, opt, text, by=by, tail=tail, expect_state="open" if only_open or moved is not None else None)
        if not saved and (only_open or moved is not None):
            return 409, _moved_closed(row) if moved is not None else ALREADY, None
        if saved:
            _brake_forks(conn, _note_picks(conn, row, by, opt, form))     # 올리기보다 먼저 — 줄은 결정 번호를 따라 옮겨진다
        new, new_dids = after_answer(conn, row, opt, by, saved=saved)
        if new:                                    # 올렸다 — 카드 길처럼 새 이슈로 돌아간다
            return 200, "", _back(form, (new_dids or [did])[0], new)
        return 200, "", _back(form, did, row["issue_id"])
    finally:
        conn.close()


def after_answer(conn, row, opt, by, *, saved=True):
    """결정 `row` 에 답을 저장한 뒤의 일 — 알림과 목록 캐시 비우기, 승인 적기, 팀으로 올리기, 세션 재개 → (올린 새 번호 또는 None, 새
    번호의 결정 번호들). 한 건 답(`handle_answer`)과 비밀값 넣기(`secretask`)가 함께 쓴다."""
    did = row["id"]
    _clear_soon()
    import sessionlist  # 지연 import — 순환 회피(이슈 #20004 설계 2.4, 쓰기 뒤 세션 목록 캐시 비우기)
    sessionlist.drop_list_cache()
    if saved:
        _approve_on_answer(conn, did, opt, by)       # 올리기보다 먼저 — 승인을 이 번호에 적어야 새 번호로 함께 옮겨진다
    # 올리기 결정(이슈 #20080) — 사람이 화면에서 「올린다」를 골랐으면 재개보다 먼저 올린다. 산 세션이 답보다 새 번호
    # 알림을 먼저 받고, 재개는 새 번호로 간다.
    new = _promote_on_answer(conn, did, opt, by) if saved else None
    new_dids = _new_dids(conn, [did]) if new else []
    # 결정 재개(이슈 #580) — 답은 이미 저장됐다. 재개가 무슨 이유로 실패해도
    # 답 요청은 302 여야 한다(`merge_worker._resume_waiters` 가 "재개 실패는
    # 머지 실패가 아니다" 로 둔 것과 같은 판단). 사유는 stderr 로 남긴다.
    try:
        import batch as bmod  # 지연 import — 두 모듈은 서로 함수 안에서만 부른다
        # 안 올렸으면 재개 인자는 #20056 단건 길 그대로(`dids` 없음) — 올렸을 때만 새 번호 결정을 싣는다.
        bmod.resume_on_decision(conn, new or row["issue_id"], by=by, source="answer",
                                **({"dids": new_dids} if new else {}))
    except Exception as e:  # noqa: BLE001
        print(f"[decisions] 결정 재개 실패 #{row['issue_id']}: {e}",
              file=sys.stderr, flush=True)
    return new, new_dids


def _approve_on_answer(conn, did, opt, by):
    """답을 저장한 바로 뒤, 승인 카드(`APPROVE_CARDS`)면 승인을 적는다(이슈 #20611, `launchmode.approve_on_answer`). 답은 이미 저장됐다:
    깨지면 stderr 한 줄로 삼킨다 — 승인이 안 적힌 것이라 머지 등록이 다시 묻는다."""
    try:
        import launchmode  # 지연 import — 결정 화면은 이 모듈 없이 선다
        launchmode.approve_on_answer(conn, did, opt, by)
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[decisions] 승인 기록 실패 {did}: {e}", file=sys.stderr, flush=True)
        _approve_lost(conn, did, opt, by, e)


def _approve_lost(conn, did, opt, by, exc):
    """사람의 답을 승인 표에 옮기다 깨졌다 — 승인 카드면 이슈 로그에 한 줄. 이것도 깨지면 삼킨다."""
    try:
        d = tracker.get_decision(conn, did)
        tag = next((h for h, _t, _o in APPROVE_CARDS.values() if d and d["title"].startswith(h)), "")
        if not tag or by != "user" or not tracker.by_hand_now():
            return
        why = (f"승인으로 적지 못했다({exc.__class__.__name__}) — 카드에서 다시 답한다" if opt == 1 else
               f"먼저 받은 승인을 거두지 못했을 수 있다({exc.__class__.__name__}) — "
               + ("카드에서 다시 답한다" if tag in (APPROVE_CARDS["launch"][0], APPROVE_CARDS["thoughts"][0]) else "머지 큐를 확인한다"))
        _answer_log(conn, d["issue_id"], f"{tag} 결정 {d['issue_id']}.{d['seq']} 의 답을 저장했지만 {why}")
    except Exception as e:  # noqa: BLE001
        print(f"[decisions] 승인 실패 기록도 못 남겼다 {did}: {e}", file=sys.stderr, flush=True)


def _promote_on_answer(conn, did, opt, by, src=None):
    """답을 저장한 뒤 올리기 결정 판정 한 번(이슈 #20080) → 올린 새 번호 또는 None. 합류한 콘솔에서만 본다. 사람인가는
    요청 출처(`tracker._src_now()`)가 가른다 — `answered_by` 가 아니다. `src` 를 주면 그 출처로 판정한다(제안대로 보내기가
    사람 아닌 갈래를 태울 때). 답은 이미 저장됐다: 무엇으로 깨져도 stderr 한 줄로 삼키고 None(재개는 옛 번호로 간다)."""
    try:
        import teamrange  # 지연 import — 팀 모듈은 합류한 콘솔에서만 쓴다
        if not teamrange.joined(conn):
            return None
        import teampromote
        return teampromote.promote_on_answer(conn, did, opt, by, tracker._src_now() if src is None else src)
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[decisions] 올리기 결정 판정 실패 {did}: {e}", file=sys.stderr, flush=True)
        return None


def _new_dids(conn, dids):
    """올린 뒤 옛 결정 id 들 → 새 번호의 결정 id 들(`teampromote.new_decision_ids`). 산 세션이 새 번호에서 이번 답들을 읽게
    재개에 넘긴다. 못 읽으면 [](재개가 새 번호의 마지막 답 하나를 싣는다)."""
    try:
        import teampromote  # 지연 import — `_promote_on_answer` 와 같다
        return teampromote.new_decision_ids(conn, dids)
    except Exception as e:  # noqa: BLE001
        print(f"[decisions] 새 번호 결정 대응을 못 읽었다 {list(dids)}: {e}", file=sys.stderr, flush=True)
        return []


def _back(form, did, iid=None):
    """답한 뒤 갈 곳 — 세션 목록에서 답했으면 그 행·그 단계로(이슈 #1024). 값은 고정 갈래만 받는다
    (`s` 는 bg id 꼴, `step` 은 숫자) — 오픈 리다이렉트가 없다. 작업 흐름(`back=flow`, 이슈 #1082)이면 `/issues`.
    이슈 상세(`back=issue`, 이슈 #1219)면 그 결정의 이슈 상세로 — 상세의 `back` 은 `iback` 에 실려 오고
    `issues.safe_back` 을 지난다. 상세 주소가 같아야 `scroll_keep.js` 가 답하기 전 자리로 돌려놓는다."""
    import flow     # 함수 안 — flow → merge_queue → batch → issues 사슬이 이 모듈을 import 시점에 끌지 않게
    loc = flow.back_loc(form)
    if loc:
        return loc
    if _f(form, "back") == "issue" and iid:
        import issues   # 함수 안 — issues 가 이 모듈을 함수 안에서 부른다
        return issues.detail_loc(int(iid), issues.safe_back(_f(form, "iback") or "/issues"))
    if _f(form, "back") != "sessions":
        return _loc(did)
    s, step = _f(form, "s"), _f(form, "step")
    if not claude_run.is_bg_id(s):
        return "/sessions?view=rounds"
    return f"/sessions?s={s}" + (f"&step={step}" if step.isdecimal() and len(step) < 4 else "")


def _promote_ask(conn, did):
    """결정 `did` 가 팀으로 올리기 결정인가(DB 표 `promote_ask`, 이슈 #20080) — 표·모듈이 없거나 깨지면 거짓."""
    try:
        import teampromote  # 지연 import — teampromote 가 이 모듈을 부른다
        return teampromote.is_ask(conn, did)
    except Exception as e:  # noqa: BLE001 — 판정 실패는 올리기 결정이 아닌 것으로(종전 길)
        print(f"[decisions] 올리기 결정 판정 실패 {did}: {e}", file=sys.stderr, flush=True)
        return False


def _bulk_row(conn, iid, did, *, moved=False):
    """여러 건 답의 결정 한 행 — (행 또는 None, 거절 글). 이 이슈의 열린 결정만 받는다. `moved` 면 화면이 옛 번호의 것이라
    `did` 를 팀 이슈 `iid` 쪽 결정으로 바꿔 읽는다 — 돌려주는 행의 id 가 `did` 와 다르다."""
    row = (_moved(conn, did) if moved else None) or tracker.get_decision(conn, did)
    if row is None or row["issue_id"] != iid:
        return None, "이 이슈의 결정이 아니다"
    if paged := page_refusal(row):
        return None, paged
    if row["state"] != "open":
        return None, "이미 답했다"
    return row, ""


def _bulk_store(conn, did, save):
    """여러 건 답의 저장 하나 — 저장했으면 빈 글, 아니면 거절 글. save() 는 저장했으면 참, 열린 결정이 아니었으면 거짓이다. 저장이 던져도
    여기서 접는다: 던지면 앞에서 이미 받은 답들의 재개가 안 불려 세션이 그 답을 못 듣는다."""
    try:
        return "" if save() else "이미 답했다"
    except sqlite3.Error as e:
        if conn.in_transaction:
            conn.rollback()
        print(f"[decisions] 답 저장 실패 {did}: {e}", file=sys.stderr, flush=True)
        return "저장하다 오류가 났다 — 다시 열어 확인한다"


def _bulk_after(conn, iid, ok, dids=None):
    """여러 건 답의 뒤처리 — 폰 알림 거두기·세션 목록 캐시·재개 한 번. 재개 상태 글을 돌려준다. 이번에 답한 번호들을
    넘겨 산 세션이 글 한 통으로 듣는다(이슈 #20056 — 답마다 부르면 세션이 그 수만큼 깨어 첫 답만 보고 움직인다).
    `dids` 는 재개에 넘길 번호다 — 팀으로 올린 뒤라면 새 번호의 결정 id 들(이슈 #20080), 안 주면 `ok`."""
    if not ok:
        return ""
    _clear_soon()
    import sessionlist  # 지연 import — handle_answer 와 같은 이유
    sessionlist.drop_list_cache()
    try:
        import batch as bmod  # 지연 import — handle_answer 와 같은 이유
        resume, _line = bmod.resume_on_decision(conn, iid, by="user", source="answer",
                                                dids=ok if dids is None else dids)
        return resume or ""
    except Exception as e:  # noqa: BLE001 — 답은 이미 저장됐다(handle_answer 와 같은 판단)
        print(f"[decisions] 결정 재개 실패 #{iid}: {e}", file=sys.stderr, flush=True)
        return ""


def _bulk_loc(form, iid, fail):
    """여러 건 답 뒤 갈 곳(JSON 을 안 받는 요청). 옛 「지금」 화면(`back=now`)·이슈 화면은 못 받은 결정이 있으면 거절 표식을 단다."""
    import flow     # 함수 안 — `_back` 과 같은 이유(import 사슬)
    import issues
    loc = flow.back_loc(form) or issues.detail_loc(int(iid), issues.safe_back(_f(form, "iback") or "/issues"))
    if _f(form, "back") == "decisions":
        loc = "/decisions"              # `/decisions` 묶음 카드의 일괄 줄(이슈 #2389) — JS 없이 POST 된 때 그 화면으로
    if fail and _f(form, "back") == flow.NOW_BACK:
        loc = flow.NOW_REFUSED_LOC      # 옛 「지금」 화면 — 받지 않은 결정이 있다는 표식(리뷰 I2, web/swipe.js 가 거절로 센다)
    elif fail and _f(form, "back") == flow.BACK:
        loc = flow.FLOW_REFUSED_LOC     # 이슈 화면 패널의 결정 판(이슈 #2344 판 4) — 같은 표식
    return loc


def handle_accept_proposals(iid, form):
    """POST /issues/<id>/decisions/accept-proposals — 「제안대로 n건 보내기」(이슈 #1326 결정 8, 구현 계약).

    본문은 화면이 「일괄에 든다」고 보인 결정마다 `d=<결정id>:<opt번호>`, 묶음은 `d=<결정id>:b` 다(결정 7·19·27
    — 제안 없는 결정·실패한 결정·고친 묶음은 화면이 안 싣는다). 서버는 결정마다 `decision_model` 로 제안(`suggest`,
    이슈 #20056 판단 2)을 **다시 계산해** 보낸 값과 맞을 때만 `state='open'` 조건부로 답한다 — 그 사이 사람이
    답했거나(경합), 결정이 되돌려져 기본값이 바뀌었거나, 남의 이슈 결정이면 건너뛰고 그 이유를 돌려준다. 화면이 본
    제안과 다른 답을 보내지 않는다.

    로그는 한 줄 `[모두 제안대로] N건 — 이슈.번호 · …`, `answered_by` 는 `user`. 세션 재개는 끝에
    `batch.resume_on_decision` 한 번 — 그 함수가 「마지막 열린 결정이 답해졌나」를 본다.
    돌려주는 것: (code, obj, loc). obj 는 JSON 응답 몸 {ok:[id], fail:[{id, why}], open_left, resume}."""
    items = form.get("d") or []
    if isinstance(items, str):
        items = [items]
    if not items:
        return 400, {"error": "보낼 결정이 없다"}, None
    conn = tracker.connect()
    try:
        if tracker.get(conn, iid) is None:
            return 404, {"error": f"없는 이슈다: #{iid}"}, None
        if tracker.is_ask(conn, iid):        # 팀원 요청의 물음은 요청 카드에서 답한다(이슈 #20494 판 2 Task 6)
            return 409, {"error": ask_refusal(iid), "card": askcard.card_loc(iid)}, None
        to = _moved_issue(conn, iid)          # 열어 둔 옛 화면 — 팀 이슈 쪽 결정에 답한다(이슈 #20431)
        at = to or iid
        ok, saved, fail, addrs, opts, folded = [], [], [], [], [], False
        for it in items:
            did_s, _, val = str(it).partition(":")
            if not did_s.isdecimal() or len(did_s) > 12:
                continue                      # 형식 밖 — 결정 id 가 없으니 돌려줄 자리도 없다
            did = int(did_s)
            row, why = _bulk_row(conn, at, did, moved=to is not None)
            if row is None:
                fail.append({"id": did, "why": why})
                continue
            if _promote_ask(conn, did):
                # 올리기는 사람이 카드에서 한 건씩 고른 답만 확인으로 친다(teampromote.promote_on_answer) — 일괄이 답으로
                # 소비하면 결정은 닫히고 올라가지는 않아 머지 등록이 막힌 채 다시 묻는다(이슈 #20302). 열린 채 둔다.
                fail.append({"id": did, "why": PROMOTE_ASK_BULK_WHY})
                continue
            p = decision_model(row)["suggest"]
            if p is None:
                fail.append({"id": did, "why": "제안이 없는 결정이다 — 직접 답한다"})
                continue
            if p["kind"] == "bundle":
                match, answer, opt = val == "b", p["text"], None
            else:
                match, answer, opt = val == str(p["opt"]), _answer_label(row, p["opt"], ""), p["opt"]
            if not match:
                fail.append({"id": did, "why": "화면이 본 제안과 지금 제안이 다르다 — 다시 열어 확인한다"})
                continue
            why = _bulk_store(conn, did, lambda: tracker.answer_decision(conn, row["id"], answer=answer, answer_opt=opt,
                                                                         by="user", expect_state="open"))
            if why:
                fail.append({"id": did, "why": why})
                continue
            ok.append(did)
            saved.append(row["id"])
            folded |= _note_picks(conn, row, "user", opt, {f"b{i}": [str(k)] for i, k in enumerate(p.get("picks") or ())})
            opts.append(opt)
            addrs.append(f'{row["issue_id"]}.{row["seq"]}')
        _brake_forks(conn, folded)
        if ok:
            _answer_log(conn, at, f'[모두 제안대로] {len(ok)}건 — {" · ".join(addrs)}')
        resume = _bulk_after(conn, at, saved)
        left = len(tracker.unanswered_decisions(conn, at))
    finally:
        conn.close()
    return 200, {"ok": ok, "fail": fail, "open_left": left, "resume": resume}, _bulk_loc(form, at, fail)


def handle_answers(iid, form):
    """POST /issues/<id>/decisions/answers — 한 이슈의 결정 여럿에 고른 답을 한 번에 보낸다(이슈 #20056 판단 26).

    본문은 결정마다 `d=<결정id>` 와 그 결정의 칸 `d<id>_opt`·`d<id>_sq`·`d<id>_b0…`·`d<id>_text`·`d<id>_note` 다. 칸의 뜻과
    검사는 한 건 답과 같고(`_read_answer`) 파일은 싣지 않는다. 결정마다 따로 검사하고 열린 것에만 답한다 — 하나가 틀려도
    나머지는 받고, 먼저 온 답을 덮지 않는다(떠나는 화면의 beacon 이 늦게 닿아도 같다). 로그는 결정마다 `[결정]` 한 줄,
    세션 재개는 끝에 한 번이다.

    돌려주는 것: (code, obj, loc) — `handle_accept_proposals` 와 같은 꼴이고, 모두 실패해도 200 이다. 못 받은 결정이 있으면
    loc 에 `nx=refused` 가 붙는다."""
    items = form.get("d") or []
    if isinstance(items, str):
        items = [items]
    ids = list(dict.fromkeys(int(s) for s in map(str, items) if s.isdecimal() and len(s) <= 12))
    if not ids:
        return 400, {"error": "보낼 결정이 없다"}, None
    conn = tracker.connect()
    try:
        if tracker.get(conn, iid) is None:
            return 404, {"error": f"없는 이슈다: #{iid}"}, None
        if tracker.is_ask(conn, iid):        # 팀원 요청의 물음은 요청 카드에서 답한다(이슈 #20494 판 2 Task 6)
            return 409, {"error": ask_refusal(iid), "card": askcard.card_loc(iid)}, None
        to = _moved_issue(conn, iid)          # 열어 둔 옛 화면 — 팀 이슈 쪽 결정에 답한다(이슈 #20431)
        at = to or iid
        ok, fail, picked, new = [], [], [], None
        paged, folded = 0, False
        for did in ids:
            row, why = _bulk_row(conn, at, did, moved=to is not None)
            if row is None:
                paged += why.startswith((SECRET_HEAD, PROOF_HEAD))
            else:
                head = f"d{did}_"
                own = {k[len(head):]: v for k, v in form.items() if k.startswith(head)}
                why, opt, text = _read_answer(row, own)
                if not why:
                    why = _bulk_store(conn, did, lambda: _save_answer(conn, row, opt, text, by="user", expect_state="open"))
            if why:
                fail.append({"id": did, "why": why})
            else:
                ok.append(did)
                picked.append((row["id"], opt))
                folded |= _note_picks(conn, row, "user", opt, own)
        _brake_forks(conn, folded)
        if paged == len(ids):               # 받을 수 있는 것이 하나도 없다 — 한 건 답과 같이 거절한다
            return 409, {"error": fail[0]["why"], "ok": [], "fail": fail}, None
        # 올리기 결정(이슈 #20080) — 한 건 답과 같은 판정(요청 출처). 답을 **모두 저장한 뒤** 판정한다: 고리 안에서 올리면
        # 옛 번호가 봉해진 뒤 저장한 답은 옛 행에만 남고 새 팀 사본에 가지 않는다(대응표에 오른 행은 다시 보내지 않는다).
        # 올리기 결정이 아닌 것은 `promote_on_answer` 가 그대로 지나간다 — 실제로 오르는 것은 그 하나다.
        for did, opt in picked:
            _approve_on_answer(conn, did, opt, "user")   # 모두 적은 뒤 올린다 — 한 건 답과 같은 차례
        for did, opt in picked:
            new = _promote_on_answer(conn, did, opt, "user") or new
        saved = [d for d, _opt in picked]
        resume = _bulk_after(conn, new or at, saved, dids=_new_dids(conn, saved) if new else None)
        left = len(tracker.unanswered_decisions(conn, new or at))
    finally:
        conn.close()
    loc = _bulk_loc(form, new or at, fail)
    if fail and "nx=refused" not in loc:
        loc += ("&" if "?" in loc else "?") + "nx=refused"
    return 200, {"ok": ok, "fail": fail, "open_left": left, "resume": resume}, loc


def _undo_decision(conn, did):
    """보상 삭제 — `record_self_decision` 이 방금 만든 결정 행을 되무른다.

    `add_decision` 의 내부 commit 과 `idx_decision_addr` 재시도 루프는
    (issue_id, seq) 유일성을 **DB 가** 강제하게 하는 장치라 안 건드린다 —
    그쪽을 트랜잭션으로 묶으면 겹친 seq 가 에러가 아니라 조용한 오답이 된다
    (`tracker.add_decision` 주석). 실패 경로가 자기가 만든 것만 지우는 편이
    훨씬 작은 변경이고 그 계약을 안 흔든다.

    보상이 또 실패하면 삼킨다 — 호출자에게 가야 하는 건 원래 예외다. 팀 서버에 이미 만든 결정은 트리거가 지우기를
    거절하고 행은 남는다(이슈 #2294 판 C 3.3) — 실패한 DELETE 가 연 트랜잭션(쓰기 잠금)은 되돌려 닫는다."""
    try:
        conn.execute("DELETE FROM issue_decision WHERE id=?", (did,))
        conn.commit()
    except sqlite3.Error:
        if conn.in_transaction:
            conn.rollback()


def record_self_decision(conn, iid, *, title, chose, over=(), why="", step="", body="", opt=1):
    """세션이 스스로 정하고 지나간 갈림길 한 건 — `(결정 id, seq)`. 물음 없이 답만 있는 결정이다.

    만들기(`add_decision`) → 닫기(`answer_decision(by="session-decided")`, 보기 `opt`) → `[결정] <제목> → <고른 것>
    (세션이 스스로 정했다)` 로그. 닫기·로그가 실패하면 만든 행을 되무르고(`_undo_decision`) 예외를 그대로 올린다.
    `opt` 는 `chose` 가 설 보기 번호(1부터)이고 `over` 는 나머지 보기를 차례대로다. `body` 를 주면 `why` 대신 본문이 된다 —
    묻지 않고 정하기(이슈 #20794)는 카드의 보기 차례와 카드 글을 그대로 남긴다.

    `/decided`(`handle_decided`)와 위임 처분(`disposition.act`, 이슈 #1963)이 이 한 벌을 쓴다. 입력 검증은
    부르는 쪽 몫이다(`step` 이 `tracker.STEPS` 밖이면 `add_decision` 이 ValueError)."""
    options = list(over)
    options.insert(opt - 1, chose)
    did = tracker.add_decision(conn, iid, title=title, body=body or why, options=options, step=step)
    # `add_decision` 은 **스스로 commit 한다**(tracker.py). 뒤가 실패하면
    # `state='open'` 고아 행이 살아남고, `tracker.unanswered_decisions`
    # 가 그걸 집어 자기 docstring 이 든 소비자 넷(닫기 게이트·완료 드래그
    # 게이트·이월·**재알림**)에 그대로 흘린다 — 이슈가 안 닫히고, 후속으로
    # 이월되고, '답해달라' 폰 알림이 간다. `handle_decided` 가 로그 경로를 안 타는
    # 이유가 바로 그 거짓 알림인데 여기서 만들면 스스로를
    # 뒤집는다. 그래서 만들기와 닫기를 **부르는 쪽 눈에** 원자로 만든다.
    try:
        if not tracker.answer_decision(conn, did, answer=chose,
                                       answer_opt=opt,
                                       by="session-decided"):
            raise sqlite3.Error(f"결정 #{did} 를 닫지 못했다")
        src = f" ({ANSWERED_BY_LABEL['session-decided']})"
        tracker.add_log(conn, iid, f"[결정] {title} → {chose}{src}")
    except BaseException:
        # BaseException 인 이유는 되돌림이 언제나 안전하고 예외는 늘
        # 다시 나가기 때문이다 — 중간에 끊긴 세션도 고아를 안 남긴다.
        _undo_decision(conn, did)
        raise
    row = tracker.get_decision(conn, did)
    return did, row["seq"]


def handle_decided(iid, form):
    """POST /issues/<id>/decided — 세션이 스스로 정하고 지나간 갈림길(이슈 #457).

    관제소 결정 로그는 *사용자에게 물은 것*만이다. 실제 작업의 갈림길은 그보다
    많다 — 리뷰 finding 으로 방향을 틀거나, 실측으로 전제가 깨져 다른 길로 가거나.
    그걸 리포트 전용 인자로 받지 않고 여기 남기는 이유는 이슈 화면·통합검색에도
    남아 리포트 밖에서 추적되기 때문이다(spec §3.4).

    **만들기와 닫기가 한 함수인 이유**: 로그 경로(`[결정 필요]` 접두)로 행을 만들면
    `issues.handle_log` 가 결정 카드 폰 알림을 쏜다 — '답해달라'가 사용자에게 갔다가
    곧바로 닫히는 거짓 알림이 된다.

    기존 CLI 와 갈린다. `issue-log`/`issue-decisions` 는 *물을 것*을 남기고
    `issue-answer` 는 *있는 질문에 답*한다. 이건 *물음 없이 답만 있는* 유일한 경우다.

    `step`(이슈 #1024)은 세션 목록이 이 결정을 놓을 큰 단계다 — 비면 회차 끝 「세션이 정한 것 N」."""
    title = _f(form, "title").strip()
    chose = _f(form, "chose").strip()
    over = [s.strip() for s in (form.get("over") or []) if s and s.strip()]
    why = _f(form, "why").strip()
    step = _f(form, "step").strip()
    if step and step not in tracker.STEPS:
        return 400, f"모르는 단계다: {step!r} — {'·'.join(tracker.STEPS)} 중 하나", None
    if not title:
        return 400, "갈림길 제목이 비었다", None
    if not chose:
        return 400, "고른 길이 비었다 — --chose 를 줘라", None
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return 404, f"없는 이슈다: #{iid}", None
            did, _seq = record_self_decision(conn, iid, title=title, chose=chose, over=over, why=why, step=step)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"DB 오류: {e}", None
    return 200, "", _loc(did)


def all_default_warning(conn, iid, rows=None):
    """열린 결정이 **전부** 기한 뒤 저절로 닫히는 결정이면 그 경고 한 줄, 아니면 빈 문자열(이슈 #2006 판 2).

    결정 재개 표식(`wait:decision`)은 **사람 답**에만 세션을 다시 띄운다. 마지막 결정이 60분 자동 확정으로 닫히면
    관제소는 `[결정 재개 안 함] …` 만 남기고 아무도 깨우지 않아, 기본값이 괜찮던 결정들 앞에서 멈춘 세션은 이슈를
    `doing` 인 채 재운다(실측 6일). 그래서 표식을 다는 자리에서 그 사실을 알린다 — 거절이 아니라 경고다.
    「저절로 닫힌다」의 판정은 타이머와 같은 술어 `auto_confirmable` 하나다(R20) — 경계 결정은 숫자 기본값이 있어도
    타이머가 못 닫으니 사람이 답하게 되고, 그때는 재개가 돈다. 그런 결정이 하나라도 섞이면 경고하지 않는다."""
    rows = tracker.unanswered_decisions(conn, iid) if rows is None else rows
    if not rows or not all(auto_confirmable(r) for r in rows):
        return ""
    import auth, batch, issues  # 지연 import — batch·issues 가 decisions 를 쓴다
    bin_ = issues.cli_bin_for(auth.current())
    refs = ", ".join(f'{iid}.{r["seq"]} → {r["default_opt"]}' for r in rows[:5])
    if len(rows) > 5:
        refs += f" 외 {len(rows) - 5}건"
    return (f"warn: 열린 결정 {len(rows)}건이 모두 숫자 기본값이다({refs}) — 답이 없으면 "
            f"{batch.DECISION_AUTO_MINUTES}분 뒤 기본값으로 자동 확정되고, 그때 관제소는 세션을 다시 띄우지 않는다"
            "(표식은 사람 답에만 세션을 띄운다). 기본값대로 가도 이 판 산출물이 안 바뀌면 멈추지 말고 지금 "
            f"`{bin_}/issue-answer {iid}.<번호> --session-default` 로 확정하고([기본값 적용] 로그가 남는다) 이어가라 "
            "— 표식은 답이 방향을 바꾸는 결정에만 남기고, 그런 결정이 없으면 "
            f"`{bin_}/issue-wait-decision {iid} --off` 로 떼라")


def _wait_reply(conn, iid, rows=None):
    """표식을 켠 응답 본문 — 경고 한 줄(`all_default_warning`)과 부른 세션의 구동기 줄(`driver.reply_line`) 가운데 있는 것."""
    import driver
    return "\n".join(x for x in (all_default_warning(conn, iid, rows), driver.reply_line(conn, tracker.src_planted()[2])) if x)


def handle_wait_decision(iid, form):
    """POST /issues/<id>/wait-decision — 결정 재개 표식 켜기·끄기(이슈 #580).

    필드는 셋이다. `on` 은 "1"(켬)·"0"(끔)이고 그 밖은 400. `back` 이
    "detail" 이면 처리 뒤 이슈 상세로, 그 밖은 `/decisions` 로 302 — 두 값
    중 하나로만 해석하므로 오픈 리다이렉트가 없다. `by` 가 "session" 이면
    로그에 세션이 했다고 적는다. CLI(`bin/issue-wait-decision`)와 두 화면의
    토글(`_wait_toggle`)이 이 한 벌을 쓴다.

    켤 때 열린 결정이 0건이면 409 다 — 깨울 방아쇠가 영영 오지 않는 표식이다.
    달고 나서 한 번 더 세는 이유는 경합이다(설계서 8.2). 표식을 다는 사이
    사람이 마지막 결정에 답했으면 그 답 요청은 표식을 못 봤을 수 있다 — 그때는
    표식을 도로 떼고 409 로 "멈추지 말고 이어가라" 를 돌려준다."""
    on = _f(form, "on")
    if on not in ("1", "0"):
        return 400, "on 은 1(켬) 또는 0(끔)이다", None
    import flow     # 함수 안 — `_back` 과 같은 이유(import 사슬)
    back = (flow.back_loc(form)                       # 작업 흐름 패널의 결정 카드(이슈 #1082) — 고정 값 `/issues` 만
            or (f"/issues/{iid}" if _f(form, "back") == "detail" else "/decisions"))
    who = "세션이 " if _f(form, "by") == "session" else ""
    tag = tracker.WAIT_DECISION_TAG
    closed = f"닫힌 이슈다: #{iid} — 표식을 달지 않았다"
    conn = tracker.connect()
    try:
        row = tracker.get(conn, iid)
        if row is None:
            return 404, f"없는 이슈다: #{iid}", None
        if on == "0":
            if tracker.claim_issue_tag(conn, iid, tag):
                tracker.add_log(conn, iid, f"[결정 재개 표식] {who}껐다")
            return 200, "", back
        if row["state"] == "done":
            return 409, closed, None
        if not tracker.unanswered_decisions(conn, iid):
            return 409, ("열린 결정이 없다 — 답이 이미 왔을 수 있다. "
                         f"{config.CLI_BIN}/issue-decisions {iid} 로 답을 읽고 이어가라"
                         "(--pending 은 답한 결정을 숨긴다). 방금 올린 [결정 필요] 가 거절됐으면(issue-log 종료코드 1) "
                         "결정이 아예 안 올라간 것이다 — 거절 문구대로 고쳐 다시 올린 뒤 표식을 달아라"), None
        # 켬이 성공한 세 갈래는 본문에 경고 한 줄을 싣는다(`_wait_reply`, 이슈 #2006 판 2) — 콘솔이 302 본문으로
        # 내고 CLI 가 찍는다. 화면 토글은 302 를 따라가 본문을 안 본다.
        if tag in (row["tags"] or "").split(","):
            return 200, _wait_reply(conn, iid), back   # 이미 달려 있다 — 로그를 안 늘린다
        if not tracker.add_issue_tag(conn, iid, tag):
            now = tracker.get(conn, iid)
            if now is None or now["state"] == "done":
                return 409, closed, None
            return 200, _wait_reply(conn, iid), back   # 다른 요청이 먼저 달았다
        left = tracker.unanswered_decisions(conn, iid)
        if not left:
            tracker.claim_issue_tag(conn, iid, tag)
            return 409, ("방금 마지막 결정에 답이 왔다 — 멈추지 말고 답을 "
                         "읽고 이어가라"), None
        tracker.add_log(conn, iid, f"[결정 재개 표식] {who}켰다 — 사람이 마지막 "
                                   "결정에 답하면 이 이슈 세션을 이어 발사한다")
        return 200, _wait_reply(conn, iid, left), back
    finally:
        conn.close()


def handle_defer(did, form):
    """POST /decisions/<id>/defer — 열린 결정 밀어두기·되올리기(이슈 #1936).

    `on` 은 "1"(밀어두기)·"0"(되올리기)이고 그 밖은 400. 밀어 둔 결정은 `/decisions` 열림 보기 맨 아래
    구역으로 가고 메뉴 배지·첫 화면 합계·재알림에서 빠진다(`tracker.defer_decision`). 사람이 되올릴 때까지 머문다 —
    날짜로 저절로 올라오지 않는다(사용자 결정). 자동 확정 타이머는 손대지 않았다(합의한 범위 밖) — 알림이 이미 간
    결정은 밀어 둬도 `batch` 의 예고·기본값 확정·발사 차단이 그대로 돈다. 알림 전에 밀어 두면 `wake_quiet_decisions` 가
    건너뛰어 `notified_at` 이 비므로 기한이 시작되지 않는다. 처리 뒤 그 결정 자리(`?d=`)로 돌아온다 — 결정은 아직 열려
    있으니 `focus_redirect` 가 그 결정의 대화 결정 카드로 넘긴다(이슈 #2403 판단 7·19)."""
    on = _f(form, "on")
    if on not in ("1", "0"):
        return 400, "on 은 1(밀어두기) 또는 0(되올리기)이다", None
    conn = tracker.connect()
    try:
        row = _moved(conn, did) or tracker.get_decision(conn, did)     # 옛 카드면 팀 이슈 쪽 결정(이슈 #20431)
        if row is None:
            return 404, "그런 결정이 없다", None
        did = row["id"]
        was = bool(row["deferred_at"])
        if not tracker.defer_decision(conn, did, on == "1"):
            return 409, "이미 답했거나 닫힌 결정이다 — 밀어 둘 것이 없다", None
        if was != (on == "1"):          # 되누름은 로그를 늘리지 않는다
            tracker.add_log(conn, row["issue_id"],
                            f'[결정 밀어둠] {row["title"]} — 결정 화면 맨 아래로, 재알림 안 함' if on == "1"
                            else f'[결정 되올림] {row["title"]}')
        import sessionlist  # 지연 import — handle_answer 와 같은 이유
        sessionlist.drop_list_cache()
        import flow     # 함수 안 — `_back` 과 같은 이유(flow → … → issues 사슬)
        return 200, "", flow.back_loc(form) or _loc(did)   # 지금 판의 밀어 두기·되올리기는 `/` 로(#2349)
    finally:
        conn.close()


def _fix_refusal(conn, row, seen):
    """「답 고치기」를 거절할 까닭, 없으면 ''. 화면이 단추를 두는 조건(`fixables`)을 누른 순간에 다시 잰다 — `seen` 은 화면이 본 답한 시각이다.
    그 뒤로 답이 바뀌었으면 화면이 든 앞 답은 옛것이라, 그것을 채워 열면 새 답을 덮는다."""
    if (row["answered_at"] or "") != seen:
        return "화면을 연 뒤 이 결정의 답이 바뀌었다"
    issue = tracker.get(conn, row["issue_id"])
    if issue is None or issue["state"] == "done":
        return "이슈가 닫혀 있어 답을 고칠 수 없다 — 먼저 이슈를 다시 열어라"
    if seen < _cutoff_iso(REVERT_DAYS):
        return f"답한 지 {REVERT_DAYS}일이 지나 고칠 수 없다"
    return ""


def handle_reopen(did, form):
    """되돌림. 자동 확정을 사람이 뒤집는 자리 — 7일 구역의 존재 이유다. 「답 고치기」(이슈 #20683)도 이 길로 온다.

    최종 리뷰 finding 2 — 상태를 안 가리면 두 사고가 난다: ① `carried` 를
    되돌리면 부모 자리엔 열린 결정이 되살아나는데 자식 이슈엔 이월된
    사본이 그대로 있어 같은 질문이 두 벌이 된다(carried 는 이월 쪽에서
    되돌려야 한다) ② `expired`/`dropped` 인데 이슈가 이미 `done` 이면
    되돌려도 답할 자리(그 이슈 화면)가 닫혀 있어 열린 결정이 닫힌 이슈에
    붙는다 — 이슈가 아직 열려 있을 때만 허용한다. `answered` → `open` 은
    이슈 상태와 무관하다(자동 확정을 사람이 뒤집는 정상 경로이고, 자동
    확정은 대부분 닫힌 이슈에 남는다).

    `fix` 칸(`fix_form` 이 싣는 답한 시각)이 있는 「답 고치기」 요청만 더
    가린다(`_fix_refusal`)."""
    conn = tracker.connect()
    try:
        row = tracker.get_decision(conn, did)
        if row is None:
            return 404, "그런 결정이 없다", None
        if paged := page_refusal(row):
            return 409, paged, None
        if row["state"] == "carried":
            return 409, (
                f"이 결정은 {_carried_to_ref(conn, row['carried_to'])} 로 "
                "이월됐다 — 그쪽에서 되돌려라"), None
        to = _moved_issue(conn, row["issue_id"])
        if to is not None:
            # 옛 번호에서 되살리면 같은 물음이 또 두 장이 된다(이슈 #20431) — 결정은 팀 이슈가 든다.
            return 409, f"이 이슈는 팀 이슈 #{to} 로 올라가 옛 결정을 되돌릴 수 없다 — #{to} 에서 새로 묻는다", None
        if row["state"] in ("expired", "dropped"):
            issue = tracker.get(conn, row["issue_id"])
            if issue is None or issue["state"] == "done":
                return 409, (
                    "이슈가 닫혀 있어 되돌릴 수 없다 — 먼저 이슈를 다시 "
                    "열어라"), None
        seen = _f(form, "fix")
        # 팀 서버에 간 것은 아래 `reopen_decision` 이 제 까닭(400)으로 거절한다 — 그보다 앞서 다른 까닭을 말하지 않는다
        if seen and not tracker.team_locked(conn, "issue_decision", row["issue_id"], did):
            if row["state"] == "open":
                # 묵은 화면에서 온 요청 — 리다이렉트 없는 200 을 스크립트가 「이미 열렸다」로 읽고 초안을 그대로 둔 채 카드로 간다
                return 200, "이 결정은 이미 열려 있다", None
            why = _fix_refusal(conn, row, seen)
            if why:
                return 409, why, None
        import settleflip     # 지연 import — settleflip 이 이 모듈을 함수 안에서 부른다
        try:
            # 겹친 뒤집기와, 그 결정이 만든 이슈를 띄우는 아침 발사가 끝난 뒤에 연다
            with settleflip.lock(row["issue_id"]), settleflip.hold(settleflip.made_id(conn, did)) as mine:
                if not mine:
                    return 409, settleflip.BUSY, None
                line = conn.execute("SELECT * FROM settled WHERE did=? AND q=0", (did,)).fetchone()
                if line is not None and (why := settleflip.replaced_why(conn, line)):
                    return 409, why, None
                if settleflip.kept_from_session(conn, did):
                    return 409, "사람이 뒤집은 결정이다 — 다시 여는 것도 사람이 한다. 새로 물을 것이 있으면 새 결정을 올린다", None
                tracker.reopen_decision(conn, did)
                _note_reopen(conn, did)
        except tracker.TeamRecordLocked as e:
            # 팀 이슈의 서버에 간 결정(이슈 #2294 판 C 3.3) — 서버에 되돌리기가 없다. 쓰기 전 거절이라 바뀐 것이 없다.
            return 400, str(e), None
        tracker.add_log(conn, row["issue_id"],
                        f'[결정 되돌림] {row["title"]} — 다시 열림')
        import sessionlist  # 지연 import — handle_answer 와 같은 이유
        sessionlist.drop_list_cache()
        # 이슈 상세 타임라인의 「답 고치기」(이슈 #1326 결정 25)는 `back=issue` 를 실어 그 상세로 돌아온다 — 답과 같은 복귀
        return 200, "", _back(form, did, row["issue_id"])
    finally:
        conn.close()


def _note_reopen(conn, did):
    """다시 연 것을 「묻지 않고 정하기」 기록에 적는다(`settleflip.reopened`). 다시 열기는 이미 됐다: 깨지면 stderr 한 줄로 삼킨다."""
    import settleflip
    try:
        settleflip.reopened(conn, did)
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[decisions] 다시 연 것 기록 실패 {did}: {e}", file=sys.stderr, flush=True)


def _num(form, key):
    """숫자 칸 — 빈 칸은 0, 숫자가 아니거나 자릿수 상한(파이썬 4300)을 넘으면 None."""
    raw = (_f(form, key) or "").strip()
    try:
        return int(raw) if raw.isdecimal() else None if raw else 0
    except ValueError:
        return None


def handle_flip(did, form):
    """POST /decisions/<did>/flip — 세션이 정한 것을 사람이 뒤집는다(이슈 #20794). 칸은 `opt`(보기 번호)나 `text`, 묶음 속 물음이면 `q`.
    (코드, dict) — 200 은 `settle.flip` 의 답이고 `href` 는 화면 주소다. 거절은 `{"error"}` 다: 빈 값 400, 세션이 부르면 403, 없는
    결정 404, 정한 것이 아니면 409. DB 에 못 적은 것은 200 의 `failed` 다."""
    import disposition
    import settle
    if disposition.from_session():
        return 403, {"error": "정한 것을 뒤집는 것은 사람이 한다"}
    opt, q = _num(form, "opt"), _num(form, "q")
    if opt is None or q is None:
        return 400, {"error": "번호가 숫자가 아니다"}
    conn = tracker.connect()
    try:
        got = settle.flip(conn, did, opt=opt, text=_f(form, "text") or "", q=q)
    except settle.Refused as e:
        return e.code, {"error": str(e)}
    except sqlite3.Error as e:              # 새 결정을 만들기 앞이다 — 그 뒤의 실패는 `settle.flip` 이 스스로 답으로 바꾼다
        print(f"[decisions] 뒤집지 못했다 {did}: {e}", file=sys.stderr, flush=True)
        return 200, {"state": "failed", "text": "지금은 적지 못했다 — 잠시 뒤 다시 누른다", "href": "", "did": None}
    finally:
        conn.close()
    return 200, {**got, "href": ui.url(got["href"])}


def handle_seen(dids):
    """POST /decisions/seen — 저녁 한 장에서 사람 눈에 든 결정(`dids`, 쉼표로 이은 번호)을 적는다(이슈 #20794). 다시 묻는 비율은 사람이 본
    것만 세므로 세션이 부르면 403 이고 아무것도 안 적는다. 번호가 아닌 것은 지나간다. (코드, dict)."""
    import disposition
    import settle
    if disposition.from_session():
        return 403, {"error": "본 것은 사람이 볼 때만 적는다"}
    conn = tracker.connect()
    try:
        settle.mark_seen(conn, [int(d) for d in dids.split(",") if re.fullmatch(r"[0-9]{1,15}", d)])
    except sqlite3.Error as e:
        print(f"[decisions] 본 것을 적지 못했다: {e}", file=sys.stderr, flush=True)
        return 500, {"error": "적지 못했다"}
    finally:
        conn.close()
    return 200, {"ok": True}


def confirm_default(conn, row, *, by, at=None):
    """결정 한 건을 **번호로 명시된 기본값**으로 확정한다. 확정했으면 True.

    이슈 #404 Ruling R20 — 예전엔 이 가드가 두 군데(`apply_all_defaults`
    HTTP 일괄과 `batch.apply_decision_defaults` 1h 자동 확정)에 따로
    있었는데, 실제로 배송되는 CLI(`bin/issue-answer --all-default`)는
    Task 6 에서 HTTP 루프로 다시 짜여 `apply_all_defaults` 를 부르지 않게
    됐다 — 즉 그 사본은 **죽은 코드였고, 그걸 지키는 테스트만 초록**이었다.
    확정 규칙은 이제 이 함수 하나뿐이라, 부르는 자리(HTTP 든 타이머든)가
    갈려도 판정은 갈리지 않는다.

    범위 밖 기본값(`default_opt` 가 `1..len(options)` 밖)은 건너뛴다 —
    `_answer_label` 이 빈 문자열을 내는데 그대로 확정하면 **답이 빈 결정**이
    남고, 같은 입력을 HTTP 경로(`handle_answer`)는 400 으로 거절한다(리뷰
    파인딩 1, 2026-09-08) — 어느 문으로 들어왔느냐가 결과를 바꾸면 안 된다.
    서술형 기본값('없음(…)' 류)은 `default_opt` 가 아예 없어 이 가드에
    걸러진다 — 되돌리기 어려운 행동이 몰려 있어 자동 확정 영구 제외다.

    `expect_state="open"` 조건부 UPDATE 로 사람 답과의 경합도 여기서
    막는다 — 호출자의 SELECT 와 이 UPDATE 사이에 사람이 먼저 답하면
    rowcount 0 으로 False 를 낸다(R19). 로그는 **성공했을 때만** 남긴다 —
    실패분까지 남기면 "[기본값 적용]"이 실제로 안 벌어진 일을 알린다."""
    opt = row["default_opt"]
    if not opt:
        return False
    if by == "default-auto" and not auto_confirmable(row):
        return False              # 경계 결정은 타이머가 못 닫는다(이슈 #1474) — 사람 일괄 확정은 그대로
    opts = tracker.decision_options(row)
    if not (1 <= opt <= len(opts)):
        return False
    label = _answer_label(row, opt, "")
    ok = tracker.answer_decision(conn, row["id"], answer=label,
                                 answer_opt=opt, by=by, at=at,
                                 expect_state="open")
    if not ok:
        return False
    # 자동 확정만 "되돌릴 수 있다"를 덧붙인다 — 사람이 CLI 로 직접 일괄
    # 확정한 경우(by="user")는 스스로 한 선택이라 되돌림 안내가 불필요하다.
    suffix = " (자동, 되돌릴 수 있다)" if by == "default-auto" else ""
    tracker.add_log(conn, row["issue_id"],
                    f'[기본값 적용] {row["title"]} → {label}{suffix}')
    _clear_soon()
    return True


# ------------------------------------------------------------ 대기함 화면(Task 7)

# 필터 칩. ""(기본)은 열린 결정 목록 아래에 사람이 안 고른 답을 **한 줄 링크로만**
# 낸다(이슈 #570) — 처리가 끝난 결정이 카드로 서면 아직 답할 것처럼 읽혔다.
# "revert" 는 그 답을 하루씩 모아 보고 뒤집는 저녁 한 장(`settled_page`, 이슈 #20794)이다 — 열린 결정은 안 선다.
_FILTERS = (("", "열림"), ("revert", "세션이 정한 것"),
            ("expired", "만료"), ("all", "전체"))
# 하단 「결정」 칸의 보기(이슈 #20564) — 칩 줄과 같은 차례·이름·주소
ui.set_nav_views("/decisions", tuple(("/decisions" + ("?f=" + v if v else ""), label) for v, label in _FILTERS))


def _cutoff_iso(days):
    """지금부터 `days`일 전 — `answered_at` 문자열과 그대로 비교할 수 있게
    `tracker._now()` 와 같은 포맷(로컬시각·초 단위·타임존 없음)으로 낸다."""
    return (datetime.datetime.now()
            - datetime.timedelta(days=days)).isoformat(timespec="seconds")


def _body_text(row):
    """결정 본문의 **화면용** 글(#760 G2-10) — 저장값(`body`)은 그대로 둔다.

    `parse_decision` 이 원문 한 줄을 통째로 저장하므로 본문이 72%에서
    「[결정 필요] 제목 — …」로 시작해, 바로 위 굵은 제목을 한 번 더 읽혔다.
    접두를 떼고, 앞머리가 **제목 + 경계(— ·)** 일 때만 그 머리를 뗀다 — 제목이
    60자에서 잘려 경계가 안 맞으면 문장 중간을 자르지 않고 둔다. 본문이 제목과
    같으면 빈 글(호출부가 줄을 안 낸다). 굵게·코드 표시는 목록 요약과 같은
    규칙(`projects._plain`)으로 걷는다."""
    t = (row["body"] or "").strip()
    if t.startswith(tracker.DECISION_PREFIX):
        t = t[len(tracker.DECISION_PREFIX):].strip()
    title = (row["title"] or "").strip()
    if title and t.startswith(title):
        rest = t[len(title):].lstrip()
        if not rest:
            return ""
        if rest[0] in "—·":
            t = rest[1:].strip()
    return projects._plain(t)


# ------------------------------------------------------------ 결정 모델(이슈 #1326)
#
# 선택지 카드·제안 한 줄·「제안대로 n건 보내기」가 같은 함수 하나(`decision_model`)로 제안을 계산한다 — 화면과
# 일괄 끝점(`handle_accept_proposals`)이 갈리면 화면이 보인 제안과 서버가 보낸 답이 어긋난다. 규칙 문장은
# `specs/2026-10-27-decide-inline-mockups/decisions.md` 결정 32 「쪼개기 규칙」이 정본이고, 여기는 그
# 문장을 옮긴 것이다. 원칙은 파서와 같다 — 확실할 때만 쪼개고, 못 쪼개면 지금 모양(통째 머리)으로 떨어진다.

# 권장 표시 — 글 어디든 `(권장)`·`(권고)`·`(Recommended)`, 쉼표 뒤는 권하는 이유. 첫 하나만 본다.
_REC_RE = re.compile(r"\s*\((권장|권고|Recommended)(?:[,，]\s*([^)]*))?\)")
# 머리·근거 나누기 — 40자 넘는 글만, 구분자는 문자 위치 4~60 사이에서만 찾는다.
SPLIT_MIN = 40
_SEP_LO, _SEP_HI = 4, 60
_SEPS = (": ", " · ", " — ")
# 묶음 결정 — 「맨 앞이거나 ` · ` 바로 뒤」의 `N) ` 에서 나눈다. 조각은 `N) 이름: 선택지 / 선택지…`.
_BUNDLE_SPLIT_RE = re.compile(r"(?:^|\s·\s)(?=\d{1,2}\)\s)")
_BUNDLE_PART_RE = re.compile(r"^(\d{1,2})\)\s+([^:]{1,40}):\s+(.+)$", re.S)
_BUNDLE_KEY_RE = re.compile(r"^([A-Z])\s+(.*)$", re.S)
_BUNDLE_NOTE_RE = re.compile(r"(\d{1,2})\)\s*(.+?)(?=\s+\d{1,2}\)|$)")
# 숫자 기본값 메모 — 메모 앞의 번호와 그 뒤 `·`·`—` 를 뗀 나머지(「3 · M 아홉은 …」 → 「M 아홉은 …」).
_NOTE_NUM_RE = re.compile(r"^\d+\s*(?:[·—]\s*)?")


def _paren_close(t, i):
    """`t[i] == "("` 의 짝 `)` 위치 — 안쪽 괄호를 센다. 짝이 없으면 None."""
    depth = 0
    for j in range(i, len(t)):
        if t[j] == "(":
            depth += 1
        elif t[j] == ")":
            depth -= 1
            if depth == 0:
                return j
    return None


def _sep_at(t):
    """첫 구분자 (위치, 길이, 괄호인가). 「」·『』 안은 건너뛴다 — 낫표 안의 「—」를 구분자로 오인하지 않는다.

    `(` 는 짝 `)` 가 글 끝일 때만 구분자다(이슈 #1498 §5.1). 짝이 글 중간에서 닫히면 그 괄호 안을 통째로
    건너뛴다 — 「사람 완료 길(state·set·update)을 불러 …」의 머리가 「사람 완료 길」이 되지 않게(선택지 9%)."""
    depth, i = 0, 0
    while i < len(t):
        c = t[i]
        if c in "「『":
            depth += 1
        elif c in "」』" and depth > 0:
            depth -= 1
        if depth:
            i += 1
            continue
        if i > _SEP_HI:
            break
        if c == "(":
            j = _paren_close(t, i)
            if j == len(t) - 1:
                if i >= _SEP_LO:
                    return i, 1, True
            elif j is not None:
                i = j + 1
                continue
            i += 1
            continue
        if i >= _SEP_LO:
            for s in _SEPS:
                if t.startswith(s, i):
                    return i, len(s), False
        i += 1
    return None


def split_label(raw):
    """선택지 글 한 줄 → {head, detail, rec, rec_note}(결정 32 선택지 규칙 1~4). 자르거나 말줄임하지 않는다."""
    t = str(raw or "").strip()
    rec, rec_note = False, ""
    m = _REC_RE.search(t)
    if m:
        rec, rec_note = True, (m.group(2) or "").strip()
        t = (t[:m.start()] + t[m.end():]).strip()
    head, detail = t, ""
    if len(t) > SPLIT_MIN:
        s = _sep_at(t)
        if s:
            i, n, paren = s
            head, detail = t[:i].strip(), t[i + n:].strip()
            if paren:   # 괄호 구분자는 짝이 글 끝이라 마지막 `)` 가 늘 그 짝이다
                detail = detail[:-1].strip()
    return {"head": head, "detail": detail, "rec": rec, "rec_note": rec_note}


def _strip_head(row):
    """본문에서 `[결정 필요]`·제목·그 뒤 경계를 뗀 글(쪼개기 원문 — 화면 걷기 `projects._plain` 은 안 탄다)."""
    t = (row["body"] or "").strip()
    if t.startswith(tracker.DECISION_PREFIX):
        t = t[len(tracker.DECISION_PREFIX):].strip()
    title = (row["title"] or "").strip()
    if title and t.startswith(title):
        # 제목이 60자에서 잘려 경계가 안 맞으면 문장 중간을 자르지 않고 둔다(`_body_text` 와 같은 규칙, #760 G2-10)
        rest = t[len(title):].strip()
        if not rest:
            return ""
        if rest[0] in "—·":
            t = rest[1:].strip()
    return t


def _cut_default(t):
    """기본값 절 앞에서 자른 글과 그 절의 메모 — 절이 없으면 (글, '')."""
    m = tracker.default_clause(t)
    if not m:
        return t, ""
    return t[:m.start()].strip().rstrip(" ·—").strip(), (m.group(1) or m.group(2) or "").strip()


def _preamble(row, body):
    """앞머리 설명(배경) — 첫 선택지 표지 앞 글. 선택지가 없는 결정은 본문 전체가 배경이다."""
    marks = tracker._option_marks(body)
    if not marks:
        return body
    return body[:marks[0].start()].strip().rstrip(" —·").strip()


# ------------------------------------------------------------ 판 밖 등록 수치 칸 · 배경 줄 나눔(이슈 #2373)
#
# 판 밖 등록 결정은 「등록할까」를 묻는데, 사람이 판단할 크기·고칠 자리 수·안 하면 생기는 일이 글 속에 섞여 있거나
# 없었다(12-04 24건 중 크기를 적은 것 5건). 꼴은 배경 안의 한 칸 `수치: 크기 <S|M|L> · 고칠 자리 <N>곳 · 안 하면
# <빈도와 영향>(실측|추정[, 근거])` 이다 — 저장 꼴(한 줄 로그)은 그대로 두고 화면이 이 칸을 떼어 카드 머리에 한 줄로
# 낸다. 꼴 정본은 watchdog:session-report ⑤ 이고, 검사기(`lint_decision`)·발사문(`issues.py`)이 같은 꼴을 쓴다.

REG_TAG_RE = re.compile(r"\[판\s*밖\s*등록\]")
_METRIC_RE = re.compile(
    r"(?:\s*[—·]\s*)?수치\s*[:：]\s*크기\s*([SML])\s*·\s*고칠\s*자리\s*(\d{1,3})\s*곳?\s*·\s*안\s*하면\s*"
    r"(.+?)\s*\((실측|추정)(?:\s*[,，]\s*([^)]*))?\)")
METRIC_FORM = "수치: 크기 <S|M|L> · 고칠 자리 <N>곳 · 안 하면 <빈도와 영향>(실측|추정, <근거>)"


def reg_metrics(text):
    """배경 글 → (수치 dict 또는 None, 수치 칸을 뗀 글). dict 칸: size·spots(int)·impact·basis(실측|추정)·why."""
    m = _METRIC_RE.search(text or "")
    if not m:
        return None, text or ""
    rest = (text[:m.start()].rstrip(" —·") + " " + text[m.end():].lstrip(" —·")).strip()
    return ({"size": m.group(1), "spots": int(m.group(2)), "impact": m.group(3).strip(" .·—"),
             "basis": m.group(4), "why": (m.group(5) or "").strip()}, rest)


def metric_text(mt):
    """수치 칸 dict → 글 한 줄(「크기 S · 고칠 자리 2곳 · 안 하면 …(실측, 근거)」) — 카드 밖 화면(결정 패널)이 쓴다."""
    why = f', {mt["why"]}' if mt["why"] else ""
    return f'크기 {mt["size"]} · 고칠 자리 {mt["spots"]}곳 · 안 하면 {mt["impact"]}({mt["basis"]}{why})'


def _metric_line(mt):
    """카드 머리 바로 아래 한 줄 — 「크기 S · 고칠 자리 2곳 · 안 하면 … [실측]」."""
    why = f' <span class="rmwhy">({textlinks.esc(mt["why"])})</span>' if mt["why"] else ""
    # 실측·추정 표지는 「제안」(파랑)과 색을 가른다 — 같은 색이면 「제안」 옆에서 같은 뜻으로 읽힌다
    return (f'<p class="regm"><span class="dtag rsz">크기 {mt["size"]}</span>'
            f'<span>고칠 자리 {mt["spots"]}곳</span><span><b class="lbl2">안 하면</b> {textlinks.esc(mt["impact"])} '
            f'{_dtag("meas" if mt["basis"] == "실측" else "est", mt["basis"])}{why}</span></p>')


# 배경 줄 나눔 — 괄호·낫표 밖의 ` — ` 와 문장 끝(`다.`·`요.`·`)` 뒤 마침표 + 공백)에서만 나눈다. 안에서 나누면 짝이
# 깨진 반쪽 괄호가 두 줄에 걸린다. 낱말 속 마침표(`web/flow.js`, `1.5`)는 뒤가 공백이 아니라 안 걸린다.
_OPEN_BR, _CLOSE_BR = "(（「『[", ")）」』]"


def bg_lines(text):
    """배경 글 → 읽는 단위 줄 목록(빈 줄 없음). 나눌 자리가 없으면 한 줄."""
    t = (text or "").strip()
    out, cur, depth, i = [], [], 0, 0
    while i < len(t):
        c = t[i]
        if c in _OPEN_BR:
            depth += 1
        elif c in _CLOSE_BR and depth > 0:
            depth -= 1
        if depth == 0 and t.startswith(" — ", i):
            out.append("".join(cur))
            cur, i = [], i + 3
            continue
        cur.append(c)
        if (depth == 0 and c == "." and i + 1 < len(t) and t[i + 1] == " " and i > 0
                and t[i - 1] in "다요)함음됨임"):
            out.append("".join(cur))
            cur, i = [], i + 2
            continue
        i += 1
    out.append("".join(cur))
    return [s.strip(" —·") for s in out if s.strip(" —·")]


def _bg_html(pre, *, label):
    """배경 전문 — 한 줄이면 종전 `<p class="bgfull">`, 여럿이면 줄마다 목록 한 칸."""
    lab = '<span class="lbl2">배경</span> ' if label else ""
    lines = bg_lines_nl(pre)
    if len(lines) <= 1:
        return f'<p class="bgfull">{lab}{textlinks.esc(pre)}</p>'
    items = "".join(f"<li>{textlinks.esc(s)}</li>" for s in lines)
    return f'<div class="bgfull">{lab}<ul class="bgl">{items}</ul></div>'


# ------------------------------------------------------------ 이슈 목적 칸 · 볼 것 칸(이슈 #2416)
#
# 사람은 결정 하나만 보고 고른다 — 그 이슈 과정을 외우지 않는다. 그래서 배경 안에 머리말 칸 둘을 둔다(수치 칸과 같은
# 방식, 저장 꼴은 그대로): `목적: <이 이슈가 하려는 것>` 과 줄마다 `볼 것: <라벨> <주소>`. 화면이 두 칸을 떼어 결정 머리에
# 「이 이슈가 하려는 것」 한 줄과 새 탭 링크로 낸다. 옛 결정(두 칸 없음)은 배경을 그대로 둔다.
# 묶음 결정은 `볼 것 <N>: <라벨> <주소>` 로 물음마다 링크를 단다(이슈 #20571) — 화면이 그 물음 이름 곁에 세운다.

GOAL_HEAD, SEE_HEAD = "목적:", "볼 것:"
GOAL_LABEL = "이 이슈가 하려는 것"
_GOAL_LINE_RE = re.compile(r"^목적\s*[:：]\s*(\S.*)$", re.S)
GOAL_PREFIX_RE = re.compile(r"^목적\s*[:：]\s*")
# 주소는 줄 끝 낱말 — http(s) 또는 `/` 한 칸으로 시작하는 관제소 경로(`//`·`/\` 는 바깥 주소라 안 받는다)
_SEE_URL = r"(?:https?://\S+|/(?![/\\])\S+)"
_SEE_LINE_RE = re.compile(r"^볼\s*것\s*(\d{1,2})?\s*[:：]\s*(\S.*?)\s+(" + _SEE_URL + r")$", re.S)
SEE_URL_RE = re.compile(r"^" + _SEE_URL + r"$")
# 한 줄에 「라벨 주소」 가 여럿일 때 가르는 낱말(이슈 #20252) — 줄 가운데서는 http(s) 주소와 `/` 가 둘 이상 든 관제소 경로만 주소로
# 본다(「/batch 화면」 같은 라벨 첫 낱말을 주소로 떼지 않게). 줄 끝 낱말은 지금처럼 `_SEE_URL` 이다
_SEE_MID_URL_RE = re.compile(r"^(?:https?://\S+|/(?![/\\])\S*/\S*)$")


def _see_pairs(label, url):
    """`_SEE_LINE_RE` 가 뗀 (라벨, 끝 주소) → [(라벨, 주소)…]. 라벨 안에 주소가 또 있으면(「볼 것: 계획서 <주소> 시안 <주소>」 —
    세션이 한 줄에 몰아 적은 것) 주소마다 한 링크로 가른다. 지금까지는 앞 주소들이 라벨 글이 되어 끝 주소 하나로 가는 링크
    하나로 뭉쳤다(이슈 #20252). 라벨 없는 주소는 주소 글이 라벨이다."""
    toks = label.split()
    if not any(_SEE_MID_URL_RE.match(t) for t in toks):
        return [(label, url)]
    out, words = [], []
    for i, t in enumerate(toks + [url]):
        if i == len(toks) or _SEE_MID_URL_RE.match(t):
            t = t if i == len(toks) else t.rstrip(",;.")     # 「주소, 시안 주소」·「주소. 시안 주소」 의 문장 부호는 주소가 아니다
            out.append((" ".join(words) or t, t))
            words = []
        else:
            words.append(t)
    return out


def bg_lines_nl(text):
    """`bg_lines` 앞에 진짜 줄바꿈으로 먼저 나눈다 — 옛 결정 배경에 줄바꿈이 든 것도 줄마다 한 칸으로 선다."""
    return [x for part in (text or "").split("\n") for x in bg_lines(part)]


def _ctx_split(text):
    """배경 글 → (목적 글 또는 '', [(물음 번호 또는 None, 라벨, 주소)…](적은 차례), 두 칸을 뗀 배경)."""
    goal, see, rest, hit = "", [], [], False
    for k, ln in enumerate(bg_lines(text)):
        g = _GOAL_LINE_RE.match(ln) if k == 0 else None      # 목적은 배경 첫 칸만 — 뒤의 「목적:」 은 배경 글이다
        if g:
            goal, hit = g.group(1).strip(), True
            continue
        s = _SEE_LINE_RE.match(ln)
        if s:
            n = int(s.group(1)) if s.group(1) else None
            see.extend((n, lb, u) for lb, u in _see_pairs(s.group(2).strip(), s.group(3)))
            hit = True
            continue
        rest.append(ln)
    if not hit:
        return "", [], text or ""
    return goal, see, " — ".join(rest)


def ctx_fields(text):
    """배경 글 → (목적 글 또는 '', [(라벨, 주소)…], 두 칸을 뗀 배경). 두 칸이 없으면 배경은 받은 글 그대로(옛 결정).
    번호 붙은 볼 것도 적은 차례대로 든다 — 번호를 살리려면 `ctx_fields_q`."""
    goal, see, rest = _ctx_split(text)
    return goal, [(lb, u) for _n, lb, u in see], rest


def ctx_fields_q(text, qs=()):
    """`ctx_fields` 와 같되 물음 번호 `qs` 의 볼 것을 가른다 → (목적, 머리에 설 [(라벨, 주소)…], {물음 번호: [(라벨, 주소)…]},
    남은 배경). `qs` 에 없는 번호의 링크는 머리에 둔다 — 화면에서 사라지지 않게. 묶음이 아니면(`qs` 빈 값) 전부 머리다."""
    goal, ents, rest = _ctx_split(text)
    see, by_q = [], {}
    for n, lb, u in ents:
        (by_q.setdefault(n, []) if n in qs else see).append((lb, u))
    return goal, see, by_q, rest


def see_of(text):
    """`[결정 필요]` 한 줄 → 배경의 볼 것 [(라벨, 주소)…]. 올리기 전 검사가 쓴다."""
    body, _clause = _cut_default(_lint_head(text))
    return [(lb, u) for _n, lb, u in _ctx_split(_lint_title_bg(body, tracker._option_marks(body))[1])[1]]


def _see_section(label, url):
    """볼 것이 이슈 본문의 절이면 그 자리에서 펼쳐 읽는 접이, 아니면 ''(이슈 #20839). 새 탭으로 보내지 않는 까닭은 읽고 곧 답하러 돌아와야 해서다.
    글은 펼칠 때 web/seesec.js 가 받아 `.dsx-in` 에 넣는다. 스크립트가 없으면 안의 링크로 이슈 화면의 그 절에 간다."""
    got = issuesec.ref(url)
    if got is None or not got[1].startswith(issuesec.PREFIX):
        return ""
    iid, at = got
    src = f"/issues/{iid}/{issuesec.ACTION}?at={urllib.parse.quote(at, safe='')}"
    return (f'<li class="dsx"><details data-dsx="{ui.addr(ui.esc(src))}"><summary>{ui.icon("expand_more")}<span>{ui.esc(label)}</span></summary>'
            f'<div class="dsx-b"><div class="dsx-in" aria-live="polite"></div><div class="dsx-f">'
            f'<button type="button" class="dsx-shut" data-dsx-shut hidden>{ui.icon("expand_less")}<span>접기</span></button>'
            f'<a class="dsx-go" href="{ui.addr(ui.esc(f"/issues/{iid}#{at}"))}" target="_blank" rel="noopener">{ui.icon("open_in_new")}'
            f'<span>이슈 #{iid} 에서 보기</span></a></div></div></details></li>')


def see_html(pairs, *, aria="볼 것"):
    """볼 것 [(라벨, 주소)…] → 새 탭 링크 목록(이슈 본문의 절은 제자리에서 펼치는 접이). 쓸 링크가 없으면 ''. 결정 머리(`ctx_html`)와 묶음 물음
    이름 곁이 같이 쓴다."""
    links = ""
    for label, url in pairs or ():
        try:
            if (at := textlinks.url_at(url)) is None:       # 누가 쓴 `localhost` 인지 모른다
                links += f'<li><span>{ui.esc(label)}</span> {ui.as_written(ui.esc(url))}</li>'
                continue
            if not ui.addr(at):           # 빈 값과 못 쓰는 값(제어 문자 든 `/` 경로 — ValueError)은 링크를 안 만든다
                continue
        except ValueError:
            continue
        if sec := _see_section(label, at):
            links += sec
            continue
        # 접두는 칸 자리에서 `ui.addr` 로 붙인다 — 그물(`test_base_path`)이 f-string 식 안의 호출만 접두로 인정한다
        links += (f'<li><a href="{ui.esc(ui.addr(at))}" target="_blank" rel="noopener">{ui.icon("open_in_new")}'
                      f'<span>{ui.esc(label)}</span></a></li>')   # 링크 안 — 라벨 속 주소로 <a> 를 겹쳐 만들지 않는다
    return f'<ul class="dsee" aria-label="{ui.esc(aria)}">{links}</ul>' if links else ""


def ctx_html(m):
    """결정 머리 아래 두 줄 — 「이 이슈가 하려는 것」 한 줄(목적이 있을 때)과 볼 것 링크 목록(새 탭). 둘 다 없으면 ''.
    이슈 화면 카드·지금 시트·대화 결정 카드가 이 한 벌을 쓴다."""
    out = ""
    if m.get("goal"):
        out += (f'<p class="dgoal"><span class="dgl">{GOAL_LABEL}</span> '
                f'{textlinks.esc(projects._plain(m["goal"]))}</p>')
    return out + see_html(m.get("see"))


def latest_goal(rows):
    """결정 행들(API `/api/decisions` 꼴 dict 또는 저장 행) → 가장 최근(seq 큰) 결정의 목적 글, 없으면 ''."""
    return latest_goal_from(rows)[0]


def latest_goal_from(rows):
    """`latest_goal` 과 같되 (목적 글, 그 결정 주소 `<이슈>.<seq>`) — 없으면 ('', ''). `issue-ask` 가 `--goal` 없이 불렸을 때
    그 이슈 앞 결정에서 물려받고, 거절문에 어느 결정에서 왔는지 적는다."""
    def _seq(r):
        try:
            return int(r["seq"] or 0)
        except (KeyError, TypeError, ValueError):
            return 0
    for r in sorted(rows or (), key=_seq, reverse=True):
        try:
            opts = r["options"]
            row = {"body": r["body"] or "", "title": r["title"] or "",
                   "options": opts if isinstance(opts, str) else json.dumps(opts or [], ensure_ascii=False),
                   "default_opt": r["default_opt"], "default_note": r["default_note"] or ""}
            g = decision_model(row)["goal"]
        except Exception:  # noqa: BLE001 — 못 읽는 옛 행 하나가 물려받기를 막지 않는다
            continue
        if g:
            try:
                addr = r["addr"]
            except (KeyError, IndexError):
                addr = ""
            if not addr:
                try:
                    addr = f'{r["issue_id"]}.{r["seq"]}'
                except (KeyError, IndexError):
                    addr = ""
            return g, addr
    return "", ""


def _bundle_subs(body):
    """`N) 이름: 선택지 / 선택지 · N) …` 글 → 물음 목록 또는 None(하나라도 어긋나면 묶음이 아니다)."""
    parts = [p for p in _BUNDLE_SPLIT_RE.split(body) if p]
    if len(parts) < 2:
        return None
    subs = []
    for p in parts:
        m = _BUNDLE_PART_RE.match(p.strip())
        if not m:
            return None
        raw_opts = re.split(r"\s/\s", m.group(3).strip())
        if len(raw_opts) < 2:
            return None
        opts = []
        for o in raw_opts:
            km = _BUNDLE_KEY_RE.match(o.strip())
            s = split_label(km.group(2) if km else o)
            head, _sep, more = s["head"].partition(" — ")          # 짧은 보기는 `split_label` 이 안 가른다
            opts.append({"key": km.group(1) if km else "",
                         "text": s["head"] + (" " + s["detail"] if s["detail"] else ""),
                         "rec": s["rec"], "note": s["rec_note"], "head": head.strip(), "detail": (more or s["detail"]).strip()})
        subs.append({"n": int(m.group(1)), "label": m.group(2).strip(), "opts": opts})
    return subs


def parse_bundle(row):
    """물음 여럿을 한 줄에 묶은 결정(결정 3·17·32) → {subs, picks, memo, pre} 또는 None.

    subs 는 물음마다 {n, label, opts:[{key, text, rec, note, head, detail}]}(text 는 머리와 고르면 생기는 일을 이은 글이다), picks 는 제안 조합(물음마다 선택지 번호, 0부터) 또는
    None 이다. 기본값 메모는 저장된 `default_note` 가 비면(옛 파서가 묶음 기본값을 버린 행) 본문의 절에서 읽는다.
    pre 는 첫 보기 표지 앞의 배경이다(spec·plan 승인 묶음, 이슈 #1498 §2.2·§5.4). 배경 없는 옛 묶음은 본문 맨 앞부터
    먼저 읽어 지금과 같고(pre 는 빈 글), 그렇게 안 읽힐 때만 배경을 떼고 다시 읽는다."""
    body, clause = _cut_default(_strip_head(row))
    pre, subs = "", _bundle_subs(body)
    if subs is None:
        marks = tracker._option_marks(body)
        if not marks or marks[0].start() == 0:
            return None
        pre = body[:marks[0].start()].strip().rstrip(" —·").strip()
        subs = _bundle_subs(body[marks[0].start():])
        if subs is None:
            return None
    note = (row["default_note"] or "").strip() or clause
    bits = note.split(" — ")
    memo = " — ".join(bits[1:]).strip()
    toks = _BUNDLE_NOTE_RE.findall(bits[0])
    picks = None
    if toks and len(toks) == len(subs):
        picks = []
        for s, (_n, v) in zip(subs, toks):
            v = v.strip()
            k = next((i for i, o in enumerate(s["opts"]) if o["key"] and o["key"] == v), -1)
            if k < 0:
                k = next((i for i, o in enumerate(s["opts"])
                          if o["text"].startswith(v) or v.startswith(o["text"])), -1)
            picks.append(k)
        if any(k < 0 for k in picks):
            picks = None
    return {"subs": subs, "picks": picks, "memo": memo if picks else "", "pre": pre}


def bundle_text(b, sel):
    """묶음 답의 저장 글(결정 17) — 「1) 접근: A 에이전트+프로필 · 2) 자리: … · 3) …」."""
    return " · ".join(f'{s["n"]}) {s["label"]}: {(o["key"] + " ") if o["key"] else ""}{o["text"]}'
                      for s, o in ((s, s["opts"][k]) for s, k in zip(b["subs"], sel)))


def bundle_short(b, sel):
    """묶음 제안 한 줄 요약 — 열쇠가 있으면 열쇠 + 머리(「A 에이전트+프로필 · 개인 ~/.claude/agents · ux 만」)."""
    return " · ".join(((o["key"] + " ") if o["key"] else "") + split_label(o["text"])["head"]
                      for o in (s["opts"][k] for s, k in zip(b["subs"], sel)))


def bundle_selection(b, form):
    """폼의 `b0`·`b1`… 라디오 값 → 물음마다 선택지 번호. 하나라도 비거나 범위 밖이면 None."""
    sel = []
    for i, s in enumerate(b["subs"]):
        v = _f(form, f"b{i}")
        if not v.isdecimal() or len(v) > 3 or not (0 <= int(v) < len(s["opts"])):
            return None
        sel.append(int(v))
    return sel


def _rec_picks(b):
    """묶음의 물음마다 세션 권장 보기 번호(0부터) — 권장이 딱 하나인 물음만이고 없거나 둘 이상이면 -1(사람이 고른다)."""
    out = []
    for s in b["subs"]:
        hit = [i for i, o in enumerate(s["opts"]) if o["rec"]]
        out.append(hit[0] if len(hit) == 1 else -1)
    return out


def _opt_choice(opts, n):
    return {"kind": "opt", "opt": n, "text": f"{n}) {opts[n - 1]}", "short": f"{n}) {split_label(opts[n - 1])['head']}"}


def _bundle_choice(b, picks):
    return {"kind": "bundle", "picks": picks, "text": bundle_text(b, picks), "short": bundle_short(b, picks)}


def suggestion(opts, b, proposal):
    """사람이 「제안대로」를 누르면 고르는 답(이슈 #20056 판단 2) — None 또는 `proposal` 꼴에 `src` 를 더한 dict.

    숫자 기본값·묶음 기본값(`proposal`)이 있으면 그것(`src='default'`), 없으면 물음마다 권장 보기가 딱 하나일 때 그것
    (`src='rec'`)이다. 묶음은 모든 물음에 있어야 한다. 애매하면 비워 두고 사람이 고른다. 세 화면과 일괄 끝점이 이 함수
    하나를 본다. 시간이 지나 저절로 답하는 쪽(`auto_confirmable`)은 이것을 보지 않는다 — 권장은 사람이 눌러야 나간다."""
    if proposal:
        return dict(proposal, src="default")
    if b:
        picks = _rec_picks(b)
        return dict(_bundle_choice(b, picks), src="rec") if min(picks) >= 0 else None
    hit = [i + 1 for i, o in enumerate(opts) if _REC_RE.search(o)]
    return dict(_opt_choice(opts, hit[0]), src="rec") if len(hit) == 1 else None


# 팀으로 올리기 결정(이슈 #20080)의 제목 — `teampromote.ASK_TITLE` 과 같은 글이다(그물 tests/test_bulk_promote_20302.py).
# teampromote 가 이 모듈을 부르므로 여기서 그쪽을 import 하지 않고 글을 한 벌 둔다.
PROMOTE_ASK_TITLE = "팀으로 올리기"
PROMOTE_ASK_BULK_WHY = "팀으로 올리기는 카드에서 직접 고른다"


def is_promote_ask(row):
    """화면이 보는 올리기 결정 표 — 제목으로 가른다(행만 받는 화면 함수라 DB 를 못 본다). 일괄 끝점은 이것 말고
    `teampromote.is_ask`(DB 표)로 거절한다 — 화면이 놓쳐도 서버가 답으로 소비하지 않는다(이슈 #20302)."""
    try:
        return str(row["title"] or "").strip() == PROMOTE_ASK_TITLE
    except (KeyError, IndexError, TypeError):
        return False


def decision_model(row, conn=None):
    """결정 한 건의 답 모델 — 화면(`_decision_row`)과 일괄 끝점이 같은 이 함수로 제안을 계산한다.

    돌려주는 칸: opts(저장 선택지) · sq(「현 상태 유지」 번호, 1부터, 없으면 None) · bundle(`parse_bundle`) ·
    rec(글의 「세션 권장」 번호 또는 None) · proposal(None 또는 {kind:'opt', opt, text, short} /
    {kind:'bundle', picks, text, short} — 기본값만 본다) · suggest(사람이 누르는 「제안」, 권장까지 본다 — `suggestion`) ·
    memo(제안 메모) · pre(배경, 수치 칸을 뗀 글) · note(저장된 기본값 메모 원문) ·
    metrics(판 밖 등록 수치 칸 — `reg_metrics` 의 dict 또는 None, 이슈 #2373) · goal(목적 칸 글 또는 '') ·
    see(볼 것 칸 [(라벨, 주소)…]) — 두 칸은 `ctx_fields` 가 배경에서 뗀다(이슈 #2416) ·
    see_q(묶음의 물음별 볼 것 {물음 번호: [(라벨, 주소)…]}, 이슈 #20571 — 묶음이 아니면 {} 이고 번호 붙은 것도 see 에 든다) ·
    bulk(「제안대로」 일괄에 드는가 — 제안이 있고 팀으로 올리기 결정이 아니다, `is_promote_ask`, 이슈 #20302) ·
    paged(제 화면이 있는 카드인가, `tracker.is_page_opts` — 참이면 opts 는 빈 목록이고 글 답도 없다: 화면은 `page_go` 링크 하나만 낸다) ·
    folded(승인 카드에 「세션이 정한 것」으로 접을 물음 번호들, 이슈 #20794 `settle.foldable` — 열린 결정만이고 `conn` 은 그 설정을 읽는 데만
    쓴다)."""
    opts = tracker.decision_options(row)
    paged = tracker.is_page_opts(opts)
    if paged:
        opts = []
    sq = next((i + 1 for i, o in enumerate(opts) if o.startswith(tracker.STATUS_QUO_PREFIX)), None)
    rec = next((i + 1 for i, o in enumerate(opts) if _REC_RE.search(o)), None)
    body, _clause = _cut_default(_strip_head(row))
    b = None if paged else parse_bundle(row)
    dflt = row["default_opt"]
    dflt = dflt if dflt and 1 <= dflt <= len(opts) else None
    note = (row["default_note"] or "").strip()
    proposal, memo = None, ""
    if b and b["picks"]:
        proposal = _bundle_choice(b, b["picks"])
        memo = b["memo"]
    elif dflt:
        proposal = _opt_choice(opts, dflt)
        memo = _NOTE_NUM_RE.sub("", note, count=1).strip()
    metrics, pre = reg_metrics(b["pre"] if b and b["pre"] else _preamble(row, body))
    goal, see, see_q, pre = ctx_fields_q(pre, {s["n"] for s in b["subs"]} if b else ())
    sug = suggestion(opts, b, proposal)
    folded = []
    if b and ("state" not in row.keys() or row["state"] == "open"):
        import settle  # 지연 import — settle 이 이 모듈을 함수 안에서 부른다
        folded = settle.foldable(conn, row, {"bundle": b})
    return {"opts": opts, "sq": sq, "folded": folded, "bundle": b, "rec": rec, "proposal": proposal,
            "suggest": sug, "bulk": sug is not None and not is_promote_ask(row),
            "memo": memo, "pre": pre, "note": note, "metrics": metrics, "goal": goal, "see": see, "see_q": see_q,
            "paged": paged}


# 제 화면이 있는 카드(비밀값 이슈 #20726, 확인자 이슈 #20731) — 네 자리(이슈 상세·결정 판·대화 카드·세션 단계)가 같은 링크와 안내 줄을 쓴다
SECRET_GO = "값 넣기"
SECRET_NOTE = "글로 답하는 칸은 없다. 값은 다음 화면에서만 받는다."
PROOF_GO = "발사문 보기"
PROOF_NOTE = "글로 답하는 칸은 없다. 다음 화면에서 발사문을 읽고 정한다."


def page_why(row):
    """제 화면이 있는 카드의 까닭 — 본문에서 제목과 보기를 뗀 글."""
    return _preamble(row, _cut_default(_strip_head(row))[0])


def _is_proof(row):
    return tracker.is_proof_opts(tracker.decision_options(row))


def page_note(row):
    return PROOF_NOTE if _is_proof(row) else SECRET_NOTE


def page_go(row, cls, attrs=""):
    """그 카드의 화면으로 가는 링크 단추. 답이 아니라 이동이라 폼도 초안도 없다."""
    return f'<a class="{cls}" href="{ui.base()}{tracker.decision_path(row)}"{attrs}>{PROOF_GO if _is_proof(row) else SECRET_GO}</a>'


# ------------------------------------------------------------ 결정과 함께 남긴 글(이슈 #1498 §5.3)
#
# 세션은 요약·만들 것·안 할 것을 결정 바로 앞에 보통 로그 줄로 남긴다(#1389.9 는 갈림길까지 보통 줄이라 화면에
# 0개였다). 결정 저장 표에 칸을 더하지 않고 로그 표에서 그 줄들을 읽는다.

CTX_MAX = 12            # 담는 줄 상한
# 함께 남긴 글로 담는 CLI — `issue-ask --note` 가 결정 바로 앞에 남기는 줄도 같은 자리에 선다(이슈 #2373)
CTX_SOURCES = ("issue-log", "issue-ask")
CTX_GAP_SECONDS = 600   # 바로 뒤에 담은 줄과 이보다 벌어지면 멈춘다
_CTX_SCAN = 60          # 결정마다 거슬러 읽는 줄 수 — 건너뛰는 표식 줄 몫까지


def _log_at(s):
    try:
        return datetime.datetime.fromisoformat(s or "")
    except ValueError:
        return None


def context_lines(conn, rows):
    """결정 행들 → {결정 id: [로그 글, …]}(오래된 줄이 앞). 줄이 없는 결정은 키가 없다.

    결정의 `log_id` 줄에서 그 이슈 로그를 id 역순으로 거슬러 간다. 담는 줄은 결정 줄과 같은 세션(빈 값 아님)의
    `bin/issue-log`·`bin/issue-ask` 줄(`src_kind='cli'`·`src_detail` 이 `CTX_SOURCES`)이고 `[결정 필요]` 가 아니다. 같은 세션의 다른 CLI
    줄(`issue-wait-decision` 표식 등)은 건너뛴다. 다른 세션·사람·배치 줄, 다른 `[결정 필요]` 줄, 바로 뒤에 담은
    줄(처음엔 결정 줄)과 10분 넘게 벌어진 줄, 12줄째에서 멈춘다. 결정 줄에 세션 id 가 없으면 빈 목록이다."""
    out = {}
    for r in rows:
        lid = r["log_id"]
        if not lid:
            continue
        logs = conn.execute(
            "SELECT id, at, text, src_kind, src_detail, src_session FROM issue_log"
            " WHERE issue_id=? AND id<=? ORDER BY id DESC LIMIT ?",
            (r["issue_id"], lid, _CTX_SCAN + 1)).fetchall()
        if not logs or logs[0]["id"] != lid or not logs[0]["src_session"]:
            continue
        sess, last = logs[0]["src_session"], _log_at(logs[0]["at"])
        got = []
        for ln in logs[1:]:
            if len(got) >= CTX_MAX or last is None:
                break
            text = (ln["text"] or "").strip()
            if ln["src_session"] != sess or ln["src_kind"] != "cli" or text.startswith(tracker.DECISION_PREFIX):
                break
            at = _log_at(ln["at"])
            if at is None or (last - at).total_seconds() > CTX_GAP_SECONDS:
                break
            if ln["src_detail"] not in CTX_SOURCES:
                continue
            got.append(text)
            last = at
        if got:
            out[r["id"]] = got[::-1]
    return out


def _ctx_block(lines, *, open_):
    """「세션이 함께 남긴 글 N줄」 접이 — 0줄이면 안 그린다. 줄마다 주소는 링크(§5.2)."""
    if not lines:
        return ""
    items = "".join(f"<li>{textlinks.esc(t)}</li>" for t in lines)
    return (f'<details class="ctx"{" open" if open_ else ""}><summary>세션이 함께 남긴 글 {len(lines)}줄</summary>'
            f'<ul>{items}</ul></details>')


# ------------------------------------------------------------ 결정 행 부품(이슈 #1326)
#
# 한 결정은 두 꼴 중 하나다(시안 r1b, decisions.md 결정 22·4·7). 제안이 있는 결정은 「[제안] 요약 + 제안대로 답」
# 한 줄로 접히고 선택지는 「다르게 고르기 · 근거 보기」 접이에 든다. 제안이 없는 결정은 「직접 답할 결정」 알약과
# 이유 한 줄을 달고 배경·선택지가 펴진 채 선다. 답 폼은 모두 종전 `/decisions/<id>/answer` 전체 POST 다 — 단건엔
# 유예·진동·접힘이 없다(구현 계약). 카드의 「제안대로 n건 보내기」만 `web/decide.js` 가 유예를 둔다.
#
# 제안은 `suggest` 다(이슈 #20056) — 기본값이 없고 글 권장만 있는 결정도 제안이 있는 결정이다. 다만 세션이 기다리라고 한
# 결정이라 배경과 함께 남긴 글은 접지 않고 편 채 둔다(읽고 나서 누르게).


def _dtag(kind, text):
    """글 표시 「제안」(kind=prop)·「세션 권장」(kind=rec) — 결정 4. 전역 `.chip`(필터 칩)과 이름을 가른다."""
    return f'<span class="dtag {kind}">{ui.esc(text)}</span>'


def _is_suggested(m, n):
    """보기 `n` 이 이 결정의 제안인가. 제안이 되지 못한 권장(기본값과 다름·한 물음에 둘·일부 물음에만)은 「세션 권장」 표다."""
    p = m["suggest"]
    return bool(p and p["kind"] == "opt" and p["opt"] == n)


# 승인 카드(이슈 #20611)의 둘째 보기 「고칠 곳을 적는다」는 답 단추가 아니라 글 칸으로 가는 길이다 — 글 없이 나가면 세션이 무엇을
# 고칠지 모른다. 서버는 글 없는 `opt=2` 도 받는다: 승인이 아니고 먼저 받은 승인을 거두는 안전한 쪽이라, 옛 화면에서 온 답을 물리치면
# 승인이 남는다.
FIX_PLACEHOLDER = "고칠 곳"
FIX_GO = "고칠 곳 적기"


def fix_link(field_id, cls):
    """글 칸 `field_id` 로 가는 「고칠 곳 적기」 — 아무것도 보내지 않는다. 누르기·Enter 로 칸에 초점이 간다(스크립트가 없으면 앵커가
    칸으로 굴린다). `data-dfix="2"` 는 숫자 키 2 의 자리다(`web/keys.js`)."""
    js = f"var t=document.getElementById('{field_id}');if(t){{t.focus();return false}}"
    return (f'<a class="{cls}" data-dfix="2" href="#{field_id}" onclick="{ui.esc(js)}"'
            f' aria-label="2번: 고칠 곳을 적는 칸으로">{FIX_GO}</a>')


def _choice_card(token, did, n, label, m, kept):
    """선택지 카드 한 장(결정 1·11·31) — 번호 원, 머리, 「제안」/「세션 권장」, 「근거 보기」 접이, 「이걸로 답」.
    `<button>` 안에 접이를 못 넣으므로(HTML 규칙) 답 단추는 따로 선다. 전문은 머리 + 근거 접이로 늘 닿는다."""
    s = split_label(label)
    approve = tracker.is_approve_opts(m["opts"])       # 승인 카드는 고르면 생기는 일을 접지 않는다(이슈 #20611)
    if approve:                                        # 글이 짧아도 이름과 생기는 일을 가른다
        s["head"], _, s["detail"] = str(label).partition(" — ")
    is_prop = _is_suggested(m, n)
    tags = (_dtag("prop", "제안") if is_prop else "") + (_dtag("rec", "세션 권장") if s["rec"] and not is_prop else "")
    why = " · ".join(x for x in (s["detail"], f'권하는 이유: {s["rec_note"]}' if s["rec_note"] else "") if x)
    why_html = ("" if not why else f'<p class="why">{textlinks.esc(why)}</p>' if approve else
                f'<details class="why"><summary>근거 보기</summary><p>{textlinks.esc(why)}</p></details>')
    sq = str(label).startswith(tracker.STATUS_QUO_PREFIX)
    head = (f'<div class="ch{" is-prop" if is_prop else ""}"><span class="num">{n}</span>'
            f'<div class="txt"><div class="head">{textlinks.esc(s["head"])}{tags}</div>{why_html}</div>')
    if approve and n == 2:
        return head + fix_link(f"dtext{did}", "btn ghost") + '</div>'
    return (head + f'<form action="{ui.base()}/decisions/{did}/answer" method="post" data-stay>' + ui.hidden("token", token) + kept
            + (ui.hidden("sq", "1") if sq else "")
            + f'<button type="submit" class="btn ghost{" sq" if sq else ""}" name="opt" value="{n}"'
            + f' aria-label="{n}번으로 답: {ui.esc(s["head"])}">이걸로 답</button></form></div>')


# 접힌 승인 카드(이슈 #20794 설계 4.2, 시안 2절 B) — 이슈 상세(`_bundle_block`)·결정 판·대화 카드(`decision_panel`)가 같은 물음을 같은 꼴로
# 접는다. 펴지 않아도 물음 이름과 고른 보기가 보이고, 접힌 라디오도 폼 값으로 함께 나간다. 고치면 `web/decsend.js` `foldPaint` 가 「바꿈」을
# 세운다 — 같은 글이 그쪽에도 있다.
FOLD_NAME = "세션이 정한 것"
FOLD_TAG = "세션이 정함"
FOLD_CHANGED = "바꿈"
FOLD_KEEP = "나머지는 세션이 정한 대로 간다"
APPROVE_SEND = "승인 보내기"
FIX_SEND = "고칠 곳 보내기"
FIX_WAIT = "고칠 곳을 적는다"          # 「고칠 곳」을 골랐는데 글도 파일도 없다 — 스크립트가 잠근다(이슈 #20611 과 같은 이름)
OTHER_SEND = "고른 답 보내기"
APPROVE_WAIT = "승인이나 고칠 곳을 고른다"


def fold_picks(m):
    """묶음의 물음마다 세션이 권한 보기(0부터) — 접은 물음은 늘 있다."""
    return m["bundle"]["picks"] or _rec_picks(m["bundle"])


def fold_asks(m):
    """접힌 카드의 표식 ` data-asks="b0:0:1"`(승인 물음의 칸, 승인 보기, 고칠 곳 보기) — 보내기 이름을 이것으로 고른다. 안 접은 카드는 ''."""
    if not m["folded"]:
        return ""
    import settle  # 지연 import — settle 이 이 모듈을 함수 안에서 부른다
    asks = " ".join(f"b{i}:{yes}:{fix}" for i, (yes, fix) in settle.approvals(m["bundle"]).items())
    return f' data-asks="{asks}"'


def fold_send(m, sel):
    """접힌 카드의 보내기 이름(시안 B5) — `sel` 은 물음마다 고른 보기(없으면 음수나 None). 고칠 곳이 하나라도 있으면 그 이름이다."""
    import settle
    asks = settle.approvals(m["bundle"])
    got = {i: sel[i] if sel else None for i in asks}
    if any(v is None or v < 0 for v in got.values()):
        return APPROVE_WAIT
    if any(got[i] == fix for i, (_yes, fix) in asks.items()):
        return FIX_SEND
    return APPROVE_SEND if all(got[i] == yes for i, (yes, _fix) in asks.items()) else OTHER_SEND


def fold_html(did, m, qs):
    """「세션이 정한 것 N」 한 줄 — `qs` 는 접은 물음마다 그 자리가 그린 물음(차례대로)이다. 접힌 채 이름과 고른 보기 머리가 보이고(B2) 펴면
    물음이 그대로 선다. `data-wf-fold` 는 판이 새로 그려져도 펴 둔 것을 지킨다(`web/flow.js`)."""
    picks, sums, ins = fold_picks(m), "", ""
    at = [i for i, s in enumerate(m["bundle"]["subs"]) if s["n"] in m["folded"]]
    for i, q in zip(at, qs):
        s = m["bundle"]["subs"][i]
        heads = [o["head"] for o in s["opts"]]
        sums += f'<span class="sf-l" data-sf="b{i}">{ui.esc(s["label"])} — <span class="sf-p">{ui.esc(heads[picks[i]])}</span></span>'
        ins += f'<div class="sf-q" data-sf-q="b{i}" data-sf-h="{ui.esc(json.dumps(heads, ensure_ascii=False))}">{q}</div>'
    return (f'<details class="forkfold" data-sfold data-wf-fold="sf-{int(did)}"><summary><span class="sf-t"><b>{FOLD_NAME} <span class="sf-n">{len(at)}</span></b>'
            f'<span class="sf-c" hidden>{FOLD_CHANGED} <span class="sf-n">0</span></span><span class="sf-s">{sums}</span></span>'
            f'{ui.icon("expand_more")}</summary><div class="sf-in">{ins}</div></details>')


def _bundle_block(token, did, m, kept):
    """묶음 결정(결정 3·17) — 물음마다 라디오, 제안 조합(없으면 권장이 하나뿐인 물음만)을 미리 골라 둔다. 「이 조합으로 답」은
    `b0`·`b1`… 를 단건 POST 로 보내고 `handle_answer` 가 같은 모델로 글 답을 엮는다(JS 없이 돈다). 승인 카드의 갈림길은 접는다(`fold_html`)."""
    b = m["bundle"]
    p = m["suggest"]
    picks = p["picks"] if p and p["kind"] == "bundle" else None
    sel = picks or _rec_picks(b)
    subs, shut = [], []
    for si, (s, k) in enumerate(zip(b["subs"], sel)):
        rads, fold = [], s["n"] in m["folded"]
        for oi, o in enumerate(s["opts"]):
            is_p = bool(picks) and picks[si] == oi
            tags = (_dtag("prop", "제안") if is_p else "") + (_dtag("rec", "세션 권장") if o["rec"] and not is_p else "")
            if fold:
                tags = _dtag("prop", FOLD_TAG) if oi == k else ""
            note = f'<span class="note">권하는 이유: {textlinks.esc(o["note"])}</span>' if o["note"] else ""
            key = (o["key"] + " ") if o["key"] else ""
            short = key + split_label(o["text"])["head"]
            body = textlinks.esc(key + o["text"])
            if m["folded"]:         # 승인 카드는 이름과 고르면 생기는 일을 두 줄로 가른다(시안)
                short, body = key + o["head"], textlinks.esc(key + o["head"]) + tags
                body += f'<span class="sf-d">{textlinks.esc(o["detail"])}</span>' if o["detail"] else ""
                tags = ""
            rads.append(f'<label class="rad" data-short="{ui.esc(short)}">'
                        f'<input type="radio" name="b{si}" value="{oi}"{" checked" if k == oi else ""} required>'
                        f'<span>{body}</span>{tags}{note}</label>')
        see = see_html(m["see_q"].get(s["n"]), aria=f'물음 {s["n"]} 볼 것')
        group = f'<div class="rads" role="radiogroup" aria-label="{ui.esc(s["label"])}">{"".join(rads)}</div>'
        # 링크는 이름 곁(오른쪽 칸 첫 줄, 폰은 이름 아래)이다 — 이름 칸은 120px 이라 라벨이 잘린다
        (shut if fold else subs).append(f'<div class="sub"><div class="sub-l">{s["n"]}) {ui.esc(s["label"])}</div>'
                                        + (f'<div class="rads">{see}{group}</div>' if see else group) + '</div>')
    note = '<input type="text" name="note" placeholder="덧붙일 글" autocomplete="off" aria-label="덧붙일 글">'
    if shut:
        src = ' data-src="rec"' if p and p["src"] == "rec" else ""        # `d` 키의 10초 기다림(`_def_form` 과 같다)
        name = fold_send(m, sel)
        return (f'<form class="bund{" def" if p else ""}" action="{ui.base()}/decisions/{did}/answer" method="post" data-stay{src}{fold_asks(m)}>'
                + ui.hidden("token", token) + kept + f'<div class="subs">{"".join(subs)}</div>{fold_html(did, m, shut)}'
                + f'<div class="bfoot">{note}<p class="sf-say" data-sf-say>{FOLD_KEEP}</p>'
                f'<button type="submit" class="btn sm" data-sf-go>{OTHER_SEND if name == APPROVE_WAIT else name}</button></div></form>')
    return (f'<form class="bund" action="{ui.base()}/decisions/{did}/answer" method="post" data-stay>' + ui.hidden("token", token) + kept
            + f'<div class="subs">{"".join(subs)}</div>'
            + f'<div class="bfoot">{note}<button type="submit" class="btn ghost">이 조합으로 답</button></div></form>')


def _choices(token, row, m, kept):
    """선택지 묶음 — 묶음 결정이면 라디오, 아니면 선택지 카드(「현 상태 유지」는 제안일 때만 카드로 선다)."""
    if m["bundle"]:
        return _bundle_block(token, row["id"], m, kept)
    cards = [_choice_card(token, row["id"], i + 1, o, m, kept) for i, o in enumerate(m["opts"])
             if i + 1 != m["sq"] or _is_suggested(m, m["sq"])]
    return f'<div class="chs">{"".join(cards)}</div>' if cards else ""


def _tail(token, row, m, kept):
    """꼬리 줄(결정 2·12·26) — 「현 상태 유지」(번호 없음, `sq=1`) · 선택지 밖 답 + 「이 글로 답」 · 「세션이 남긴 원문」."""
    did = row["id"]
    sq = ""
    if m["sq"] and not _is_suggested(m, m["sq"]):
        sq = (f'<form action="{ui.base()}/decisions/{did}/answer" method="post" data-stay>' + ui.hidden("token", token) + kept
              + ui.hidden("sq", "1")
              + f'<button type="submit" class="btn ghost sq" name="opt" value="{m["sq"]}"'
              + ui.tip(m["opts"][m["sq"] - 1]) + '>현 상태 유지</button></form>')
    # 이 폼만 multipart 다(이슈 #2394) — 그림 고르기 칸은 걷었지만(#2403 판단 26, 사진 답은 대화 결정 카드로) 서버는 이
    # 폼으로 오는 `img` 파트를 그대로 받는다(`console._post_decision_answer`).
    # 승인 카드의 글 칸은 「고칠 곳 적기」가 오는 자리다 — 빈 채로 누르면 브라우저가 그 칸을 짚는다(보내면 거절 한 줄뿐인 흰 화면이다)
    ph, mark = ((FIX_PLACEHOLDER, f' id="dtext{did}" required') if tracker.is_approve_opts(m["opts"]) else ("선택지 밖 답", ""))
    free = (f'<form class="dfree" id="dfree{did}" action="{ui.base()}/decisions/{did}/answer" method="post"'
            ' enctype="multipart/form-data">' + ui.hidden("token", token) + kept
            + f'<input type="text"{mark} name="text" placeholder="{ph}" autocomplete="off" aria-label="{ph}">'
            + '<button type="submit" class="btn ghost"' + ui.tip("적은 글을 그대로 답으로 남긴다") + '>이 글로 답</button></form>')
    src = (f'<details class="srcd"><summary>세션이 남긴 원문</summary><p>{textlinks.esc(row["body"] or "")}</p></details>'
           if (row["body"] or "").strip() else "")
    return f'<div class="dtail">{sq}{free}{src}</div>'


TALK_ANSWER = "글·파일로 답하기 — 대화에서"


def _talk_answer(row):
    """「글·파일로 답하기 — 대화에서」 한 줄(이슈 #2403 판단 26) — #2394 「그림 붙이기」 칸 자리. 그 결정에서 대화 화면 결정
    카드를 펴는 주소(`#dec-<id>`)로 간다. 답 단추·「제안대로 n건 보내기」·숫자 키는 정보 면에 그대로다."""
    return (f'<a class="totalk" href="{ui.base()}/issues/{int(row["issue_id"])}/talk#dec-{int(row["id"])}">'
            f'{ui.icon("image")}{TALK_ANSWER}{ui.icon("chevron_right")}</a>')


def _reason_line(m, title=""):
    """제안 없는 결정이 왜 일괄에서 빠지는지(결정 7, H5). 일부 물음에만 권장이 있는 묶음은 골라 둔 물음 수를 말한다 —
    나머지를 골라야 「이 조합으로 답」이 나간다."""
    if tracker.is_approve_opts(m["opts"]):
        # 세션이 제안을 안 남긴 것이 아니라 사람만 답하는 카드다. 설계 승인은 만들기 전, 머지 승인은 합치기 전에 선다(`title` 머리표)
        verb = next((v for k, v in (("design", "만들지"), ("launch", "세션이 띄우지"), ("thoughts", "지우지"))
                     if title.startswith(APPROVE_CARDS[k][0])), "합치지")
        return f'<p class="why-out">사람이 답할 때까지 {verb} 않는다</p>'
    b = m["bundle"]
    k = sum(1 for x in _rec_picks(b) if x >= 0) if b else 0
    if k:
        return (f'<p class="why-out">물음 {len(b["subs"])}개 중 {k}개에만 세션 권장이 있다 — 나머지를 골라 답한다.</p>')
    if is_short_note(m["note"]):
        pick = "하나를 고르거나 " if len(m["opts"]) > 1 else ""
        return f'<p class="why-out">세션의 짧은 물음이다 — {pick}글로 답한다.</p>'
    note = f' (「{textlinks.esc(m["note"])}」)' if m["note"] else ""
    return f'<p class="why-out">세션이 제안을 남기지 않았다{note} — 하나를 골라 답한다.</p>'


def _diff_line(m):
    """결정 31 — 기본값과 다른 선택지에 글 권장이 붙은 옛 결정."""
    p = m["suggest"]
    if not p or p["kind"] != "opt" or not m["rec"] or m["rec"] == p["opt"]:
        return ""
    return (f'<p class="why-out">세션 권장({m["rec"]}번)과 제안({p["opt"]}번)이 다르다 — 제안대로 보내면'
            f' {p["opt"]}번이 나간다.</p>')


def _result_line(m):
    """「[제안] 답」 아래 그 답의 결과 전문(이슈 #20056 판단 31) — 나갈 답을 접이를 열지 않고 끝까지 읽게. 물음이 여럿이거나
    현 상태 유지이거나 결과 글이 없으면 안 단다(문항 20)."""
    p = m["suggest"]
    if p["kind"] != "opt" or p["opt"] == m["sq"]:
        return ""
    detail = split_label(m["opts"][p["opt"] - 1])["detail"]
    return f'<p class="qres">{textlinks.esc(detail)}</p>' if detail else ""


def _proposal_value(m):
    """일괄 폼 값 `<id>:<opt>` 의 뒷부분 — 묶음은 `b`(서버가 같은 모델로 글 답을 엮는다)."""
    p = m["suggest"]
    return "b" if p["kind"] == "bundle" else str(p["opt"])


def _def_form(token, row, m, kept):
    """「제안대로 답」(결정 22) — 종전 `form.def`(단축키 `d`) 자리. 숫자 제안은 `opt`, 묶음 제안은 `b0`… 를 싣는다.
    글 권장만 있는 결정의 폼은 `data-src="rec"` 다 — `d` 키가 바로 보내지 않고 10초를 기다린다(이슈 #20056 판단 33, `web/keys.js`)."""
    p = m["suggest"]
    src = ' data-src="rec"' if p["src"] == "rec" else ""
    vals = (ui.hidden("opt", str(p["opt"])) + (ui.hidden("sq", "1") if p["opt"] == m["sq"] else "")
            if p["kind"] == "opt" else "".join(ui.hidden(f"b{i}", str(k)) for i, k in enumerate(p["picks"])))
    return (f'<form class="def" action="{ui.base()}/decisions/{row["id"]}/answer" method="post" data-stay{src}>' + ui.hidden("token", token)
            + kept + vals + '<button type="submit" class="btn ghost"' + ui.tip(f'제안 「{p["short"]}」 으로 답한다')
            + '>제안대로 답</button></form>')


def _folded_see(m):
    """물음을 접어 둔 결정(제안이 있는 묶음)의 머리 모델 — 물음별 볼 것도 「2) 라벨」 로 머리에 세운다. 접이 안에만 있으면
    「제안대로 답」 앞에서 근거 자리를 못 연다(이슈 #20571)."""
    more = [(f"{n}) {lb}", u) for n in sorted(m["see_q"]) for lb, u in m["see_q"][n]]
    return {**m, "see": [*m["see"], *more]} if more else m


@textlinks.drawn_by(textlinks.by_decision, 1)
def _open_row(token, row, m, *, af, dk, kept, ctx=()):
    """열린 결정 한 건. `ctx` 는 `context_lines` 가 고른 그 결정의 줄 목록(§5.3) — 호출부가 화면마다 한 번 읽어 넘긴다.
    (`/decisions` 열림 보기의 밀어두기 단추는 그 보기가 목록만이 되며 대화 결정 카드 아래 줄로 갔다 — 이슈 #2403 판단 19.)"""
    did = row["id"]
    head = f'<span class="addr">{row["seq"]}.</span>{textlinks.esc(row["title"])}'
    p = m["suggest"]
    pre = projects._plain(m["pre"]) if m["pre"] else ""
    # 목적 줄·볼 것 링크는 수치 줄 앞 — 머리 바로 아래에서 이 결정이 무엇을 위한 것인지와 볼 것을 먼저 읽는다(이슈 #2416)
    nums = _metric_line(m["metrics"]) if m["metrics"] else ""
    picks =(f' data-picks="{",".join(str(k) for k in p["picks"])}"' if p and p["kind"] == "bundle" else "")
    attrs = (f'class="row drow" id="d{did}" tabindex="-1"{dk}{af} data-did="{did}"'
             f' data-addr="{row["issue_id"]}.{row["seq"]}"{picks}')
    if m["paged"]:
        return (f'<div {attrs}><div class="dec-h" data-fr-head><h3 class="dec-t">{head}</h3>'
                + ui.pill("warn", "직접 답할 결정", "priority_high") + '</div>' + ctx_html(m) + nums
                + _ctx_block(ctx, open_=True) + (_bg_html(pre, label=True) if pre else "")
                + f'<div class="sec-a">{page_go(row, "btn primary")}<p class="meta">{page_note(row)}</p></div></div>')
    if p and m["folded"]:
        # 승인 카드 — 승인 물음과 접힌 줄이 바로 선다. 「다르게 고르기」 안에 두면 접힌 갈림길을 못 본 채 「제안대로 답」이 함께 보낸다
        said = " · ".join(s["opts"][k]["head"] for s, k in zip(m["bundle"]["subs"], p["picks"]) if s["n"] not in m["folded"])
        return (f'<div {attrs} data-said="{ui.esc(said)} · {FOLD_KEEP}"><div class="dec-h" data-fr-head><h3 class="dec-t">{head}</h3>'
                '<span class="pill idle edpill">고친 조합 — 일괄에서 빠짐</span></div>' + ctx_html(m) + nums + _ctx_block(ctx, open_=True)
                + (_bg_html(pre, label=True) if pre else "") + _choices(token, row, m, kept) + _tail(token, row, m, kept)
                + _talk_answer(row) + '</div>')
    if p:
        rec = p["src"] == "rec"
        # 펼친 자리의 `.bgfull` 이 링크 실은 전문이다 — summary 안에는 링크를 못 넣는다(§5.2). 펼치면 clamp 줄은 숨는다.
        pre_html = (f'<details class="bgd"><summary><span class="lbl">배경 더 보기</span>'
                    f'<span class="clamp">{ui.esc(pre)}</span></summary>'
                    f'{_bg_html(pre, label=False)}</details>' if pre and not rec else "")
        shown = _ctx_block(ctx, open_=True) + (_bg_html(pre, label=True) if pre else "") if rec else ""
        memo = f'<p class="memo">제안 메모: {textlinks.esc(m["memo"])}</p>' if m["memo"] else ""
        return (f'<div {attrs}><div class="dec-h" data-fr-head><h3 class="dec-t">{head}</h3>'
                '<span class="pill idle edpill">고친 조합 — 일괄에서 빠짐</span></div>' + ctx_html(_folded_see(m)) + nums
                + f'<div class="quick"><div class="qprop"><p>{_dtag("prop", "제안")} <span class="qs">{ui.esc(p["short"])}</span></p>'
                + _result_line(m) + '</div>' + _def_form(token, row, m, kept) + f'</div>{memo}{_diff_line(m)}{shown}'
                + _talk_answer(row)
                + '<details class="more"><summary>다르게 고르기 · 근거 보기</summary>'
                + pre_html + ("" if rec else _ctx_block(ctx, open_=False)) + _choices(token, row, m, kept) + _tail(token, row, m, kept)
                + '</details></div>')
    pre_html = _bg_html(pre, label=True) if pre else ""
    return (f'<div {attrs}><div class="dec-h" data-fr-head><h3 class="dec-t">{head}</h3>'
            + ui.pill("warn", "직접 답할 결정", "priority_high") + '</div>' + ctx_html(m) + nums
            + _ctx_block(ctx, open_=True)
            + _reason_line(m, row["title"]) + pre_html + _choices(token, row, m, kept) + _tail(token, row, m, kept)
            + _talk_answer(row) + '</div>')


def _session_clause(on):
    """일괄 문구 끝의 세션 말(결정 23) — 다 답한 뒤 무엇이 일어나는지."""
    return "마지막 답이 나가면 세션을 이어 띄운다" if on else "다 답해도 세션은 띄우지 않는다(이어 발사 꺼짐)"


def _jump(row):
    return (f'<a href="#d{row["id"]}" data-jump="{row["id"]}">{row["seq"]}. {ui.esc(row["title"])}</a>')


def _bulk_html(token, iid, a, b, *, on, kept, where="위", parked=()):
    """「제안대로 n건 보내기」 줄(이슈 #1326 결정 6·7) — 이슈 상세 결정 카드와 `/decisions` 묶음 카드(이슈 #2389)가 이 한 벌을
    쓴다. `a` 는 제안이 있는 (행, 모델), `b` 는 빠지는 직접 답할 결정. 폼에는 화면이 「든다」고 보인 결정만 싣는다.
    `where` 는 덮는 목록이 줄의 위인지 아래인지 — `web/decide.js` 가 `data-where` 로 읽어 건수 글을 다시 쓴다(글을 고치면
    그쪽 `refresh` 도 같이). `parked` 는 빠지는 밀어 둔 결정 행. 나갈 답이 단추 곁에 펼쳐져 있어 「고르기」가 아니라 「보내기」다(이슈 #20056 판단 14·31)."""
    none = [r for r, m in b if not m["suggest"]]
    own = [r for r, m in b if m["suggest"]]
    ex = f' · {", ".join(_jump(r) for r in none)}은 제안이 없어 빠진다' if none else ""
    if own:
        ex += f' · {", ".join(_jump(r) for r in own)}은 {PROMOTE_ASK_BULK_WHY}'
    if parked:
        ex += f' · 밀어 둔 {", ".join(_jump(r) for r in parked)}은 그대로 둔다'
    n = len(a)
    return (f'<div class="bulk"><form class="bulkf" action="{ui.base()}/issues/{int(iid)}/decisions/accept-proposals"'
            ' method="post">' + ui.hidden("token", token) + kept
            + "".join(f'<input type="hidden" name="d" value="{r["id"]}:{_proposal_value(m)}" data-did="{r["id"]}">'
                      for r, m in a)
            + f'<button type="submit" class="btn primary">제안대로 {n}건 보내기</button></form>'
            + f'<span class="meta bulkm" data-where="{where}"><span class="bn">{where}에 보이는 답 {n}건이 나간다 · '
            + f'{BULK_GRACE_SECONDS}초 안에 되돌릴 수 있다</span>'
            + f'<span class="bx"></span>{ex} · {_session_clause(on)}</span></div>')


def decision_area(token, iid, rows, *, on, keep=(), data_key="", anchor=True, toggle_back="detail", ctx=None,
                  title="결정 대기"):
    """이슈 상세의 답할 결정 카드(이슈 #1326 결정 6·21) — 「제안이 있는 결정 N」(한 줄씩) → 일괄 줄 → 「직접 답할
    결정 N」(펴짐) → 「밀어 둔 결정 N」. 밀어 둔 것은 하나씩만 답한다 — 사람이 나중으로 미룬 답이 일괄에 묻어 나가지
    않게 대화 카드·공유 판처럼 뺀다(이슈 #20056 판단 21·30). 일괄 단추는 그것이 덮는 목록 바로 아래, 이슈에 하나다. 일괄 폼에는 화면이 「든다」고 보인
    결정만 싣는다(결정 7). 유예·되돌리기·beacon 은 `web/decide.js` 가 카드의 `data-grace` 를 읽어 맡는다.
    `ctx` 는 `context_lines` 결과(결정 id → 줄 목록, 이슈 #1498 §5.3) — 안 주면 함께 남긴 글 접이가 없다.
    `title` 은 카드 이름 — 이슈 상세는 「답할 결정」을 준다(이슈 #20621 결정 18)."""
    ctx = ctx or {}
    kept = "".join(ui.hidden(k, v) for k, v in keep)
    dk = f' data-key="{ui.esc(data_key)}"' if data_key else ""
    models = [(r, decision_model(r)) for r in rows]
    z = [(r, m) for r, m in models if r["deferred_at"]]
    a = [(r, m) for r, m in models if m["bulk"] and not r["deferred_at"]]
    # 제안이 있어도 일괄에 안 드는 결정(팀으로 올리기, 이슈 #20302)은 직접 답할 결정에 선다 — 한 건씩 「제안대로 답」은 산다
    b = [(r, m) for r, m in models if not m["bulk"] and not r["deferred_at"]]
    out = []
    if a:
        rows_a = "".join(_open_row(token, r, m, af="", dk=dk, kept=kept, ctx=ctx.get(r["id"], ())) for r, m in a)
        out.append(f'<h3 class="sec-h">제안이 있는 결정 {len(a)}</h3><div class="decs">{rows_a}</div>'
                   + _bulk_html(token, iid, a, b, on=on, kept=kept, parked=[r for r, _m in z]))
    if b:
        rows_b = "".join(_open_row(token, r, m, af="", dk=dk, kept=kept, ctx=ctx.get(r["id"], ())) for r, m in b)
        out.append(f'<h3 class="sec-h">직접 답할 결정 {len(b)}</h3><div class="decs">{rows_b}</div>')
    if z:
        rows_z = "".join(_open_row(token, r, m, af="", dk=dk, kept=kept, ctx=ctx.get(r["id"], ())) for r, m in z)
        out.append(f'<h3 class="sec-h">밀어 둔 결정 {len(z)}</h3><div class="decs">{rows_z}</div>')
    aid = ' id="idec"' if anchor else ""
    # `data-dec-open` — 이 이슈의 열린 결정이 여기 다 있다. 여기 없는 결정의 초안은 걷는다(`web/decide.js`)
    return (f'<div class="card dz"{aid} data-dec-open data-iid="{int(iid)}" data-grace="{BULK_GRACE_SECONDS}"'
            f' data-wait="{1 if on else 0}" aria-label="{ui.esc(title)}">'
            f'<div class="card-head"><span class="card-title">{ui.esc(title)}</span>'
            f'<span class="pill warn">{len(rows)}</span>' + _wait_toggle(token, iid, on, toggle_back) + '</div>'
            '<div class="resbox" role="status" aria-live="polite"></div>' + "".join(out) + '</div>')


@textlinks.drawn_by(textlinks.by_decision, 1)
@textlinks.one_text()
def _decision_row(token, row, *, focus=False, readonly=False, carried_ref="", keep=(), data_key="", ctx=(), gone=(), fix=""):
    """결정 한 건. `.row`/`.row-name`/`.meta` 는 이 파일이 새로 만든 이름이
    아니라 다른 화면이 이미 쓰는 목록 관용구다 — 새 접두를 지어내면 이
    화면만 다른 모양이 된다. (본을 뜬 자리는 판정 화면이었는데 그 화면은
    이슈 #442 로 접혔다 — 관용구 자체는 인박스·머지 큐가 계속 쓴다.)

    `drow`·`tabindex="-1"`(이슈 #404 Ruling R14): 이 행은 다른 목록처럼
    상세로 이어지는 `<a>` 가 없다(자유 답변 입력·선택지 버튼이 행 안에
    있다) — `ui.KEYS_JS` 의 j/k 가 잡을 링크가 없어 행 자체를 포커스
    대상으로 삼는다. `tabindex="-1"` 은 탭 순서엔 안 끼되 JS `.focus()`
    는 받게 해, 기존 `.row:focus-within` 강조 링(web/shell.css)을 CSS 추가 없이
    그대로 재사용한다.

    `focus`(이슈 #404 Ruling R15): 알림 딥링크 `/decisions?d=<id>`(스펙
    §8.1)가 가리키는 그 한 행에만 `render_page` 가 True 를 준다 — 표준
    `autofocus` 속성을 얹으면 브라우저가 로드 시 그 행으로 스크롤·포커스를
    대신 해 준다(JS 0줄). `tabindex="-1"` 이 이미 있어 포커스 자체는 늘
    가능했다 — `autofocus` 는 "로드 시 어디로" 만 정한다.

    `readonly`(최종 리뷰 finding 2): `all`·`expired` 보기는 이미 종결된
    행(answered·carried·expired·dropped)도 같이 낸다 — 그 행에 답 폼을
    그대로 그리면 폼이 실제로 작동해 `carried` 행에 답하거나 `expired`
    행을 다시 확정하는 창구가 된다. 답 대신 상태 알약 하나만 낸다.
    `keep`(이슈 #1082): 답 폼마다 더 실을 숨은 칸 `(이름, 값)` — 작업 흐름 상세 패널이 `back=flow` 를 실어
    답한 뒤 `/issues` 로 돌아온다. `data_key`: 행의 포커스 복원 열쇠(`scroll_keep.js`) — 패널이 목록 행의 열쇠
    (`issue-N`)를 달아 답한 뒤 목록의 같은 행으로 포커스가 돌아온다. 둘 다 비면 출력은 종전과 같다.
    `carried_ref`(호출자가 미리 붙인 이월 대상 주소)는 `state=="carried"`
    일 때만 쓴다. (`f=""`(열림) 보기는 목록만이라 이 행을 쓰지 않는다 — 이슈 #2403 판단 1.)"""
    af = " autofocus" if focus else ""
    body = _body_text(row)
    body_p = f'<p class="meta">{textlinks.esc(body)}</p>' if body else ""
    if readonly:
        st = row["state"]
        strip = ""
        if st == "answered":
            by_ = row["answered_by"] or ""
            by = (f' · {ui.esc(ANSWERED_BY_LABEL.get(by_, by_))}'
                  if by_ else "")
            pill = (f'→ {answer_html(row)} '
                    f'({ui.ts(row["answered_at"])}{by})')
            strip = answer_strip(row, gone)   # 48px 그림 줄은 `<p>` 밖(블록 요소다, 이슈 #2403 판단 25)
            if fix:
                strip += fix_form(token, row, fix)
        elif st == "carried":
            pill = f'→ {ui.esc(carried_ref or "#" + str(row["carried_to"]))} 로 이월'
        else:
            pill = ui.esc(_DECISION_STATE_KO.get(st, st))
        # 답할 수 없게 된 결정 — 남은 초안을 `web/decide.js` 가 걷는다(이슈 #20683). 팀원 요청은 열려 있어도 여기로 온다
        shut = f' data-dgone="{row["id"]}"' if st != "open" else ""
        return (f'<div class="row drow" id="d{row["id"]}" tabindex="-1"{af}{shut}>'
                '<div class="row-main">'
                f'<div class="row-name">{row["seq"]}. {textlinks.esc(row["title"])}</div>'
                f'{body_p}'
                f'<p class="meta">{pill}</p>{strip}'
                '</div></div>')
    kept = "".join(ui.hidden(k, v) for k, v in keep)
    dk = f' data-key="{ui.esc(data_key)}"' if data_key else ""
    # 열린 결정은 제안 한 줄 꼴 또는 직접 답할 결정 꼴이다(이슈 #1326, 위 「결정 행 부품」 머리말).
    return _open_row(token, row, decision_model(row), af=af, dk=dk, kept=kept, ctx=ctx)


def waiting_cards(conn):
    """사람 답을 기다리는 질문 카드 — 산 세션 것만(`permask.card_waits`). 레지스트리를 못 읽으면 산 세션을 가리지 않는다. 그 밖의
    실패는 던진다 — 화면(`question_cards`)은 접고, 메뉴 숫자(`menucount.decision_count`, 이슈 #20115)는 못 셈으로 친다."""
    import permask
    import sessguard
    try:
        live = {r["sid"] for r in sessguard.shown_rows()}
    except Exception:  # noqa: BLE001 — 못 읽으면 가리지 않는다
        live = None
    return permask.card_waits(conn, live=live)


def waiting_perms(conn):
    """열린 권한 요청(`permask.waiting`, 이슈 #20151)에 이슈 제목을 단다. 무엇이 실패하든 빈 목록 — `question_cards` 와 같다."""
    import permask
    try:
        got = permask.waiting(conn)
        titles = tracker.issue_titles(conn, [p["iid"] for p in got if p["iid"] is not None])
        return [{**p, "title": titles.get(p["iid"]) or ""} for p in got]
    except Exception:  # noqa: BLE001
        return []


def question_cards(conn):
    """`/decisions` 머리 줄의 질문 카드(이슈 #2391) — `waiting_cards` 에 이슈 제목을 단다. 질문 카드는
    결정 행이 아니라 이슈 대화 면의 카드라(#2112 설계 5.6) 이 화면은 답하는 자리가 아니라 그 자리로 잇는 줄이다. 무엇이 실패하든 빈 목록 — 머리 줄 하나가 결정 대기함을 죽이면 안 된다."""
    try:
        got = waiting_cards(conn)
        for c in got:
            t = tracker.get(conn, c["iid"])
            c["title"] = (t or {}).get("title") or ""
        return got
    except Exception:  # noqa: BLE001
        return []


PERM_TITLE = "권한 요청 {n}건 — 세션이 승인을 기다린다"
PERM_HINT = "누르면 명령 전문이 있는 승인 화면이 열린다 — 승인과 거절은 그 화면에서 한다"
QCARD_TITLE = "질문 카드 {n}건 — 세션이 답을 기다린다"
QCARD_HINT = "결정이 아니라 이슈 대화 화면의 카드다 — 카드에서 고르거나 대화 글로 답하면 세션이 이어 간다"
QCARD_LATE = "30분 마감 지남 · 카드는 대화 화면에 남아 있다"


def _list_row(href, *, icon, title, more="", sub, tip, aria, mute=False, key="", goal="", ask_iid=None, find=""):
    """결정 화면 목록 한 줄(이슈 #2403 판단 1·2) — 아이콘 하나와 두 줄, 행 전체가 링크 하나(`a.row` — j/k 가 걷고 Enter 가
    연다). 첫 줄은 답할 것(결정 제목·질문), 「외 n건」은 잘리지 않는 따로 칸. 둘째 줄은 「결정 · #번호 · n분째 · 세션 낱말」.
    `href` 는 접두 없는 콘솔 경로(접두는 여기서 `ui.addr`), `tip` 은 이슈 제목(툴팁), `aria` 는 줄의 이름. HTML 인자(`sub`)는
    이스케이프된 것, 나머지는 날 글이다. `goal` 은 그 이슈가 하려는 것(결정의 목적 칸, 이슈 #2416) — 있으면 첫 줄 아래 흐린 한 줄.
    `ask_iid` 는 결정을 기다리는 이슈 번호 — 주면 `data-ask-iid` 로 실어 다른 탭의 「답함 · 보내는 중」 알약 자리가 된다(#20004 2.6).
    `find` 는 필터 칸의 행 속성(`ui.find_attrs`, #20485 6-1 판단 56) — 줄 하나가 한 건이다."""
    more_html = f'<span class="dl-more">{ui.esc(more)}</span>' if more else ""
    goal_html = (f'<span class="dl-goal">{ui.esc(GOAL_LABEL)} · {ui.esc(projects._plain(goal))}</span>' if goal else "")
    dk = f' data-key="{ui.esc(key)}"' if key else ""
    if ask_iid is not None:
        dk += f' data-ask-iid="{int(ask_iid)}"'
    dk += find
    return (f'<a class="row dl-row" href="{ui.esc(ui.addr(href))}"{dk} title="{ui.esc(tip)}" aria-label="{ui.esc(aria)}">'
            f'<span class="dl-ic{" mute" if mute else ""}">{ui.icon(icon)}</span>'
            f'<span class="dl-txt"><span class="dl-t"><span class="dl-tt">{ui.esc(title)}</span>{more_html}</span>'
            f'{goal_html}<span class="dl-sub">{sub}</span></span>'
            f'<span class="dl-go">{ui.icon("chevron_right")}</span></a>')


def _question_card_block(cards, names=None):
    """질문 카드 줄(이슈 #2391 → #2403 판단 5) — 결정 줄과 같은 목록 꼴로 맨 위. 첫 줄은 물음, 둘째 줄은 「질문 카드 · #번호
    · 세션이 답을 기다린다」(마감이 지났으면 그 말), 누르면 그 회차 대화 화면으로 간다(여기서 답하지 않는다). `names` 는
    「전체」의 이름 머리 재료 `{이슈: 범위 키}`(`repo_tag`, 이슈 #20179 판단 60) — None 이면 이름이 없다."""
    rows = "".join(
        _list_row(c["path"], icon="contact_support",
                  title=c.get("question") or "(물음 글을 못 읽었다)",
                  sub=((repo_tag(names.get(c["iid"])) if names is not None else "")
                       + f'<span class="dl-k">질문 카드</span> · <span class="num">#{int(c["iid"])}</span> · '
                       + ui.esc(QCARD_LATE if c.get("late") else "세션이 답을 기다린다")),
                  tip=f'#{int(c["iid"])} {c.get("title") or ""}',
                  aria=f'{c.get("question") or ""} — #{int(c["iid"])} 대화에서 답하기', key=f'qc-{int(c["iid"])}',
                  find=ui.find_attrs(f'{c.get("question") or ""} #{int(c["iid"])} {c.get("title") or ""}', (c["iid"],), f'qc-{int(c["iid"])}'))
        for c in cards)
    return ('<div class="card qcards dlist" data-wd-fgroup><div class="card-head"><span class="card-title">'
            f'{ui.esc(QCARD_TITLE.format(n=len(cards)))}</span></div>'
            f'<p class="meta">{ui.esc(QCARD_HINT)}</p>{rows}</div>')


def _perm_block(perms, now, names=False):
    """열린 권한 요청 줄(이슈 #20151) — 질문 카드 줄과 같은 꼴로 맨 위. 첫 줄은 명령, 둘째 줄은 「권한 요청 · #번호 · n분째 · 세션
    이름」(이슈 없는 세션은 「이슈 없음」), 누르면 승인 화면이다. `names`(「전체」)면 둘째 줄 맨 앞에 요청의 범위 이름(`repo_tag` —
    이슈 없는 요청은 작업 폴더의 저장소, 이슈 #20179 판단 56·60)."""
    def line(p):
        no = "이슈 없음" if p["iid"] is None else f'#{int(p["iid"])}'
        age = _age_word(p["created"], now)
        head = repo_tag(p.get("scope"), free=p["iid"] is None) if names else ""
        sub = head + " · ".join(x for x in ('<span class="dl-k">권한 요청</span>', f'<span class="num">{no}</span>',
                                     f'<span class="num">{ui.esc(age)}</span>' if age else "",
                                     ui.esc(p["who"].removeprefix(no).strip())) if x)       # 발사 세션 이름은 「#번호」로 시작한다
        return _list_row(p["path"], icon="lock_open", title=p["line"], sub=sub, tip=f'{no} {p["title"] or p["who"]}',
                         aria=f'권한 요청 {p["line"]} — {no} 승인 화면 열기', key=f'perm-{p["id"]}',
                         find=ui.find_attrs(f'{p["line"]} {no} {p["title"] or p["who"]}', (p["iid"],), f'perm-{p["id"]}'))
    return ('<div class="card qcards dlist" data-wd-fgroup><div class="card-head"><span class="card-title">'
            f'{ui.esc(PERM_TITLE.format(n=len(perms)))}</span></div>'
            f'<p class="meta">{ui.esc(PERM_HINT)}</p>{"".join(map(line, perms))}</div>')


def _age_word(created, now):
    """「N분째」 — 가장 먼저 물은 결정부터 지금까지(옛 「지금」 결정 행 꼬리였던 `next_action.age_text` 와 같은 글). 모르면 ''."""
    import sessionlist   # 함수 안 — sessionlist 는 sessguard·transcript 를 싣는다
    at = sessionlist.kst(created)
    if at is None:
        return ""
    try:
        return sessionlist.dur_text(max(0, int((now - at).total_seconds() // 60))) + "째"
    except TypeError:
        return ""


def _live_issues(conn, ids):
    """산 세션이 묶인 이슈 id 집합 — 레지스트리를 한 번 읽어 `sessguard.live_bound` 로 가린다. 못 읽으면 빈 집합(세션 낱말이
    「산 세션」을 말하지 않을 뿐 목록은 선다)."""
    try:
        import sessguard
        reg = sessguard.shown_rows()
        return {i for i in ids if sessguard.live_bound(conn, i, reg)}
    except Exception:  # noqa: BLE001 — 낱말 하나가 결정 목록을 죽이면 안 된다
        return set()


def _parked_days(rows):
    """밀어 둔 결정 행들의 민 날(겹침 없이 이른 차례). 하나라도 못 읽으면 [] — 가장 이른 날이라고 말할 수 없다."""
    try:
        return sorted({datetime.datetime.strptime((r["deferred_at"] or "")[:10], "%Y-%m-%d") for r in rows})
    except ValueError:
        return []


def _parked_title(rows):
    """밀어 둔 결정만 남았을 때의 카드 제목 — 「답할 결정 N건 — MM-DD 에 밀어 둔 것」(민 날이 여럿이면 가장 이른 날 「부터」)."""
    days = _parked_days(rows)
    when = f'{days[0]:%m-%d} {"부터" if len(days) > 1 else "에"} ' if days else ""
    return f"답할 결정 {len(rows)}건 — {when}밀어 둔 것"


def repo_tag(key, *, free=False):
    """「전체」 결정 화면 줄의 둘째 줄 맨 앞 저장소 이름(이슈 #20179 판단 60) — 「관제소 · 결정 · #n · …」. 이름은 `scope.name`(표시줄·
    고르개·이슈 화면 이름 칸과 같은 이름), 본문색 굵게이고 「안 정함」은 경고색(`.un`). 이슈 없는 줄(`free`)은 이슈의 판정이 아니라
    작업 폴더의 판정이라 「<저장소> 폴더」, 폴더를 못 읽었으면 「폴더 모름」이다(판단 56 — `flow_view.repo_cell` 과 같은 규칙)."""
    import repos
    import scope
    if free:
        text = scope.name(key or repos.NO_ISSUE) + ("" if key in (None, repos.NO_ISSUE) else " 폴더")
    else:
        text = scope.name(key)
    un = " un" if not free and key == "" else ""
    return f'<span class="dl-rp{un}">{ui.esc(text)}</span> · '


def _decision_line(iid, items, *, title, word, now, parked=False, repo=None, ask=False):
    """결정 목록 한 줄 — 이슈 하나. 첫 줄은 그 이슈의 첫(물은 차례) 결정 제목, 여럿이면 「외 n건」. 누르면 대화 화면 결정
    카드가 펴진 채 열린다(`#dec`, 판단 3). 밀어 둔 구역 줄은 `snooze` 와 「MM-DD 밀어 둠」(흐린 색, 그 줄에서 가장 이른
    날 — 못 읽으면 「밀어 둔 결정」)이고 그 줄의 첫 밀어 둔 결정에서 카드를 편다(`#dec-<id>` — `#dec` 는 첫 열린
    결정이라 같은 이슈의 밀어 두지 않은 결정이 펴진다). 같은 이슈가 두 구역에 다 서면 줄 열쇠(`data-key`)를 구역으로 가른다. `repo` 는 「전체」의 이름 머리(`repo_tag`)에
    쓸 이슈의 범위 키 — None 이면 이름이 없다(범위를 골랐다)."""
    items = sorted(items, key=lambda r: r["seq"])
    first, n = items[0], len(items)
    more = f"외 {n - 1}건" if n > 1 else ""
    age = _age_word(min((r["created"] or "") for r in items), now)
    days = _parked_days(items) if parked else []
    k = (f'<span class="dl-k mute">{f"{days[0]:%m-%d} 밀어 둠" if days else "밀어 둔 결정"}</span>' if parked
         else '<span class="dl-k">결정</span>')
    sub = ((repo_tag(repo) if repo is not None else "") + f'{k} · <span class="num">#{int(iid)}</span>'
           + (f' · <span class="num">{ui.esc(age)}</span>' if age else "") + f' · {ui.esc(word)}')
    href = f"/issues/{int(iid)}/talk#dec-{int(first['id'])}" if parked else f"/issues/{int(iid)}/talk#dec"
    if ask:        # 팀원 요청의 물음은 요청 카드에서 답한다(이슈 #20494 판 2 Task 6) — 대화 면 결정 카드로 보내지 않는다
        href = f"/issues/{int(iid)}#{askcard.CARD_ID}"
    return _list_row(href, icon="snooze" if parked else "contact_support",
                     title=first["title"] or "", more=more, sub=sub, tip=f"#{int(iid)} {title}",
                     aria=f'{first["title"] or ""}{" " + more if more else ""} — #{int(iid)} 대화에서 답하기',
                     mute=parked, key=f"{'park' if parked else 'dec'}-{int(iid)}", goal=latest_goal(items), ask_iid=iid,
                     find=ui.find_attrs(f'{first["title"] or ""} #{int(iid)} {title}', (iid,), str(first["id"])))


def focus_redirect(q):
    """`/decisions?d=<id>`(알림·판 링크)가 열린 결정(밀어 둔 것 포함)을 가리키면 그 결정에서 대화 화면 결정 카드를 펴는 주소
    (`/issues/<iid>/talk#dec-<id>`, 이슈 #2403 판단 7·31), 열려 있지 않은 결정이면 기록에서 그 행에 초점을 둔 「전체」 보기
    (`/decisions?f=all&d=<id>`, 판단 7). 그 밖(형식 밖·18자리 넘는 수·없는 결정)은 None(지금처럼 결정 화면을 그린다). 열림
    보기(`f` 빈 값)만 넘긴다 — 다른 보기는 기록을 훑는 자리다. 닫힌 결정의 이슈가 기기가 기억한 범위 밖이면 `&repo=<낱말>` 을
    더해 그 범위로 잠시 본다(`_peek_for`, 이슈 #20179 판단 73) — 열린 결정의 대화 면은 이슈 정보라 범위를 안 따른다. 알림 보기 단추의 `&o=<n>`(이슈 #2406 W5)은 열린 결정일 때
    `#dec-<id>-o<n>` 으로 옮겨 카드가 그 보기를 미리 고른다(`pick_option`).

    기대는 곳: 대화 결정 카드(`web/deccard.js`)는 답 POST 가 302(`_back` 기본 `/decisions?d=<id>`)를 따라 `/decisions` 경로에
    닿았는지로 받아짐을 잰다. 답한 결정의 `?d=` 를 다른 경로로 넘기면 그 판정이 깨진다(`?f=all` 은 같은 경로라 괜찮다)."""
    if (q.get("f") or [""])[0]:
        return None
    raw = (q.get("d") or [""])[0]
    if not raw.isdecimal() or len(raw) > 18:      # sqlite 정수(64비트) 밖이면 바인딩이 OverflowError 를 던진다
        return None
    try:
        did = int(raw)
    except ValueError:
        return None
    conn = tracker.connect()
    try:
        row = _moved(conn, did) or tracker.get_decision(conn, did)     # 이미 나간 알림은 옛 번호를 든다(이슈 #20431)
        did = row["id"] if row is not None else did
        peek = _peek_for(conn, row["issue_id"]) if row is not None and row["state"] != "open" else ""
        ask = row is not None and tracker.is_ask(conn, row["issue_id"])
    finally:
        conn.close()
    if row is None:
        return None
    if ask and row["state"] == "open":      # 팀원 요청의 물음은 요청 카드에서 답한다(이슈 #20494 판 2 Task 6)
        return f'/issues/{int(row["issue_id"])}#{askcard.CARD_ID}'
    if row["state"] != "open":
        return f"/decisions?f=all&d={did}{peek}"
    o = pick_option(q, row)
    return f'/issues/{int(row["issue_id"])}/talk#dec-{did}' + (f"-o{o}" if o else "")


def _peek_for(conn, iid):
    """닫힌 결정 알림의 잠시 보기 꼬리(이슈 #20179 판단 73, 갈림길 2) — 그 결정이 달린 이슈의 범위가 **기기가 기억한 범위**(`ui.scope()`)
    밖이면 `&repo=<낱말>`, 안이거나 기억한 범위가 「전체」면 빈 글. 들어온 주소의 잠시 보기는 보지 않는다 — 302 뒤 화면은 새 주소의
    `repo=` 가 없으면 기억한 범위로 거른다. 낱말이 없거나 지금 등록 밖인 키(잠시 보기가 「없음」으로 접힌다)는 「전체」로 잠시 본다 —
    그래야 초점 행이 선다. 302 는 방문 기록을 늘리지 않아 `history.replaceState` 가 필요 없다."""
    import repos
    import scope
    mem = ui.scope()
    if mem is None:
        return ""
    key = repos.scope_of(conn, iid)
    if key == mem:
        return ""
    word = scope.word_of(key)
    if word is None or word == scope.ALL or not scope.parse(word, conn)[0]:
        word = scope.ALL
    return f"&repo={urllib.parse.quote(word)}"


def pick_option(q, row):
    """알림 단추가 실은 보기 번호 `o`(이슈 #2406 W5, `batch._decision_actions`) — 1부터의 십진수이고 그 결정의 보기 수 안이며 묶음
    결정이 아닐 때만 그 수, 그 밖(없음·형식 밖·범위 밖·묶음)은 0. 대화 결정 카드가 `#dec-<id>-o<n>` 을 보고 그 보기를 미리 고른 채
    편다 — 답은 보내지 않는다(사람이 한 번 더 누른다)."""
    raw = (q.get("o") or [""])[0]
    if not raw.isdecimal() or len(raw) > 3:
        return 0
    n = int(raw)
    if not 1 <= n <= len(tracker.decision_options(row)) or parse_bundle(row) is not None:
        return 0
    return n


def _row_key(r):
    """결정 행의 최근도 — (등록 시각, seq). `created` 는 NOT NULL 이지만
    옛 백필 행이 빈 문자열일 수 있어 `or ""` 로 받는다(빈 값은 문자열 비교에서
    가장 작아 맨 아래로 간다 — 시각을 모르는 행을 최근으로 올리지 않는다)."""
    return ((r["created"] or ""), r["seq"])


def _group_key(item):
    """(issue_id, 행들) → 그 이슈 묶음의 최근도. 묶음 안에서 가장 늦은
    행 하나가 묶음을 대표한다."""
    iid, rows = item
    return (max(_row_key(r) for r in rows), iid)


def _by_recent(gs):
    """{issue_id: 행들} → (issue_id, 행들) 목록, 최근 묶음이 위(`_group_key` 내림차순) — 결정 화면 열림 보기 목록과 「다음 결정」
    차례(`open_issue_order`)가 이 한 벌을 쓴다."""
    return sorted(gs.items(), key=_group_key, reverse=True)


def open_issue_order(conn):
    """결정 화면 열림 보기 목록(「답할 결정」)의 이슈 차례 — 밀어 둔 결정은 빼고 센다(밀어 둔 것뿐인 이슈는 목록 아래 밀어 둔 구역이라
    빠진다). `render_page` 의 열림 보기와 같은 행·같은 정렬이다(이슈 #2403 판단 34)."""
    gs = {}
    for r in tracker.decisions(conn, state="open"):
        if not r["deferred_at"]:
            gs.setdefault(r["issue_id"], []).append(r)
    return [iid for iid, _rows in _by_recent(gs)]


def next_open_issue(conn, iid):
    """대화 결정 카드 다 답함 줄의 「다음 결정 #번호」(이슈 #2403 판단 17 꼬리·34) — 열림 보기 목록 차례에서 이 이슈 다음 것, 끝이면
    앞에서 첫 것. 이 이슈가 목록에 없으면(밀어 둔 결정뿐) 목록의 첫 것. 다른 이슈가 없으면 None."""
    order = open_issue_order(conn)
    iid = int(iid)
    if iid in order:
        i = order.index(iid)
        order = order[i + 1:] + order[:i]
    return order[0] if order else None


# 「전체」 보기 한 쪽의 이슈 묶음 수(이슈 #20589) — 결정 4,863건을 한 장에 그려 7.3MB 였다. 카드·답 그림·이월 주소를 이 쪽 것만 짓는다
ALL_PAGE = 50


def _group_text(iid, items, titles):
    """기록 보기 이슈 묶음 카드의 맞출 글 — 번호, 이슈 제목, 그 묶음 결정들의 제목. 카드의 `data-title` 과 서버 거름(`_all_page`)이 이 한 벌을 본다."""
    return f'#{int(iid)} {titles.get(iid) or f"이슈 #{iid}"} ' + " ".join(r["title"] or "" for r in items)


def _all_page(gs, titles, *, q="", page=None, focus=None):
    """「전체」 보기 한 쪽 → `([(이슈, 행들)], page_span)`, 최근 묶음이 위다. `q` 로 목록 전체를 먼저 거른 뒤 쪽을 나눈다 — `span["total"]` 은 거른
    수, `span["all"]` 은 거르지 않은 수. 거르는 규칙은 화면(`web/rowfind.js`)과 같은 `tracker.filter_match` 다.

    `focus`(알림 링크 `&d=<id>` 의 결정 번호)는 그 결정이 든 쪽을 고른다. 쪽 번호나 글이 있으면 고르지 않는다 — 주소의 `d` 는 필터를 쳐도
    남아서, 친 글의 첫 쪽이 아니라 그 행이 든 쪽으로 튄다."""
    full = _by_recent(gs)
    q = (q or "").strip()
    pick = [g for g in full if tracker.filter_match(q, _group_text(*g, titles), ids=(g[0],))] if q else full
    if focus is not None and not q and not page:
        page = next((i // ALL_PAGE + 1 for i, (_iid, rs) in enumerate(pick) if any(r["id"] == focus for r in rs)), None)
    span = ui.page_span(len(pick), page, ALL_PAGE)
    span["all"] = len(full)
    return pick[span["start"]:span["end"]], span


def _all_href(page, q=""):
    """「전체」 보기 한 쪽의 콘솔 안 경로(이스케이프까지) — 1쪽은 쪽 번호를 안 단다. 초점(`d`)은 잇지 않는다."""
    q = (q or "").strip()
    return ui.esc("/decisions?f=all" + (f"&q={urllib.parse.quote(q, safe='')}" if q else "")
                  + (f"&page={int(page)}" if int(page) > 1 else ""))


def _wait_toggle(token, iid, on, back):
    """결정 재개 표식 스위치(이슈 #580, 꼴은 이슈 #1326 결정 23) — `/decisions` 카드 머리와 이슈 상세 결정 카드
    머리가 이 한 벌을 쓴다. `on` 은 지금 표식이 있느냐, `back` 은 폼에 실을 `back` 값("detail" 이면 처리 뒤 이슈
    상세로 돌아온다). 동작인지 설정인지가 읽히게 `role="switch"`·`aria-checked` 에 상태 글(꺼짐/켜짐)을 늘 단다.
    POST 는 종전 그대로(누르면 뒤집는다)."""
    tip = ("표식을 뗀다 — 다 답해도 세션을 띄우지 않는다" if on
           else "사람이 마지막 결정에 답하면 이 이슈에 세션을 이어 띄운다")
    return (f'<form action="{ui.base()}/issues/{iid}/wait-decision" method="post" class="swf">' + ui.hidden("token", token)
            + ui.hidden("on", "0" if on else "1") + ui.hidden("back", back)
            + f'<button type="submit" class="btn ghost wait-sw" role="switch" aria-checked="{"true" if on else "false"}"'
            + ui.tip(tip) + f'>{ui.icon("play_circle")}다 답하면 이어 발사'
            + f'<span class="swst{" on" if on else ""}">{"켜짐" if on else "꺼짐"}</span></button></form>')


TALK_LINK = "대화"


def _scope_test(conn, f, sc, rows):
    """결정 행 거르기 재료(이슈 #20179 판 4 작업 6) → `({이슈: 범위 키}, 이슈가 범위 안인가)`. 열림 보기는 이슈가 몇 안 돼 이슈마다
    범위를 읽는다(`repos.scopes_of` — 「전체」면 줄의 이름 머리 재료다). 기록 보기(「전체」·「만료」·「세션이 정한 것」)는 이슈가 수백이라
    범위가 설 때만 이슈 전부를 한 번 훑는 집합(`repos.scope_ids`, 같은 판정)으로 가르고 이름은 쓰지 않는다. 「전체」(`sc` None)는 늘 참.
    그 집합은 이슈만 들어 일반 대화의 결정은 대화마다 범위를 읽어 더한다(이슈 #20544)."""
    import repos
    if f == "":
        of = repos.scopes_of(conn, sorted({r["issue_id"] for r in rows}))
        if sc is None:
            return of, lambda iid: True
        return of, lambda iid: (of[iid] if iid in of else repos.scope_of(conn, iid)) == sc
    if sc is None:
        return {}, lambda iid: True
    inn = repos.scope_ids(conn, sc)
    chats = {r[0] for r in conn.execute("SELECT id FROM issue_live WHERE kind=?", (tracker.CHAT_KIND,))}
    inn |= {iid for iid in chats & {r["issue_id"] for r in rows} if repos.scope_of(conn, iid) == sc}
    return {}, lambda iid: iid in inn


SCOPE_PICK = "저장소 고르기"


def scope_empty(sc, others=0):
    """보는 저장소에 답할 것이 0건일 때(r2 12절) — 「<이름>에 답할 결정 0건」, 다른 저장소에 손댈 것(`others` — 내 차례 + 결정, 고르개의
    「다른 저장소 n」과 같은 셈)이 있으면 「다른 저장소에 손댈 것이 n건 있다.」와 「저장소 고르기」. 그 링크는 고르개(`web/scope.js`)가
    `data-scope-open` 을 받아 판을 열고, 스크립트가 없으면 「전체」 잠시 보기(`?repo=all`)로 간다. 꼴은 이슈 화면 빈 상태(`flow_view.scope_empty`)와 같고, 클래스는 `.sc-empty` 다 — 셸 CSS 가 이슈 화면 빈 상태 규칙에 함께 묶는다."""
    import scope
    more = ""
    if others:
        more = (f'<p>다른 저장소에 손댈 것이 {int(others):,}건 있다.</p>'
                f'<a class="ni-new" href="{ui.esc(ui.addr(f"/decisions?repo={scope.ALL}"))}" data-scope-open data-keep-label="next">'
                f'{ui.icon("source")}{SCOPE_PICK}</a>')
    return (f'<div class="card"><div class="sc-empty"><h3>{ui.icon("check_circle")}'
            f'{ui.esc(scope.name(sc))}에 답할 결정 0건</h3>{more}</div></div>')


def _group_card(token, iid, items, *, titles, f, focus_did, carried_ref, ctx, gone=None, ask=False, fixes=None):
    """`/decisions` 기록 보기(「전체」·「만료」)의 이슈 묶음 카드 한 장. 열림 보기는 목록만이라(이슈 #2403 판단 1) 이 카드를
    쓰지 않는다 — 그 보기에 있던 밀어두기 단추·「제안대로 n건 보내기」 줄(#2389)·이어 발사 스위치는 대화 결정 카드와 정보 면 결정
    카드로 갔다. 머리에는 그 이슈 대화 면 입구가 선다. `ask`(팀원 요청, `tracker.is_ask`)면 행은 모두 읽기만이고 답 폼 대신
    「요청 카드에서 답하기」 한 줄이다(이슈 #20494 판 2 Task 6)."""
    items = sorted(items, key=_row_key, reverse=True)
    head = titles.get(iid) or f"이슈 #{iid}"
    # 기록 보기는 이슈 묶음 카드 하나가 한 건이다(필터 칸)
    fa = ui.find_attrs(_group_text(iid, items, titles), (iid,), f"g{int(iid)}")
    return (f'<div class="card dz" data-iid="{int(iid)}"{fa}>'
            '<div class="card-head">'
            f'<a class="card-title wrap" href="{ui.base()}/issues/{iid}?back=/decisions">'
            f'#{iid} {ui.esc(head)}</a>'
            f'<span class="pill idle">결정 {len(items)}</span>'
            f'<a class="btn ghost dtalk" href="{ui.base()}/issues/{iid}/talk"{ui.tip("이 이슈의 대화 면으로 간다")}>'
            f'{ui.icon("chat")}{TALK_LINK}</a>'
            + '</div>'
            + (askcard.link_line(iid) if ask else "")
            + "".join(_decision_row(
                token, r, focus=(r["id"] == focus_did),
                readonly=ask or (f in ("all", "expired") and r["state"] != "open"),
                carried_ref=carried_ref.get(r["id"], ""), ctx=ctx.get(r["id"], ()), gone=(gone or {}).get(r["id"], ()),
                fix=(fixes or {}).get(r["id"], ""))
                      for r in items)
            + '</div>')


def render_page(token, q):
    """`/decisions` 대기함(이슈 #404) — `[결정 필요]` 를 이슈별로 묶어 한
    화면에서 답한다. 지금까지 이 결정들의 유일한 표면은 조용시간에 자주
    막히는 폰 알림뿐이었다 — 화면 자체가 없어 `/search` 도 결정 히트를
    품은 이슈로 돌려보낼 뿐이었다(docs/console-screens.md:489)."""
    f = (q.get("f") or [""])[0]
    fq = (q.get("q") or [""])[0]       # 필터 칸 글(#20485 6-1) — 칸이 주소 `q` 에 남긴다
    # 알림 딥링크(스펙 §8.1, 이슈 #404 Ruling R15) — `_loc(did)` 가 내는
    # `?d=<id>` 를 읽어 그 행 하나에만 autofocus 를 얹는다. isdecimal() +
    # try/except 는 parse_decision_path·handle_answer 와 같은 방어 스타일
    # (isdecimal() 은 자리수를 안 보므로 4300자리 넘는 문자열은 int() 가
    # ValueError 를 던진다) — 형식 밖·범위 밖은 에러가 아니라 그냥 조용히
    # 포커스 없이 렌더한다(옛 알림 링크가 이미 답변된 결정을 가리켜도 된다).
    raw_d = (q.get("d") or [""])[0]
    focus_did = None
    if raw_d.isdecimal():
        try:
            focus_did = int(raw_d)
        except ValueError:
            pass
    conn = tracker.connect()
    try:
        if f == "expired":
            rows = tracker.decisions(conn, state="expired")
        elif f == "all":
            rows = tracker.decisions(conn)
        elif f == "revert":
            rows = []           # 저녁 한 장이 스스로 읽는다(아래 `sheet`)
        else:
            skip = askcopy.not_to_answer(conn)       # 남의 요청의 물음은 내 목록에 안 선다(이슈 #20494 판 2, M-3)
            rows = [r for r in tracker.decisions(conn, state="open") if r["issue_id"] not in skip]
        # 보는 저장소(이슈 #20179 판 4 작업 6) — 결정 행은 그 이슈의 범위로 거른다(잠시 보기가 이긴다). 열림 보기는 이슈가 몇 안 돼
        # 이슈마다 범위를 읽고(「전체」면 이름 머리 재료로도 쓴다), 기록 보기는 이슈 전부를 한 번 훑는 집합(`repos.scope_ids`)으로 가른다.
        sc = ui.shown_scope()
        rscope, inside = _scope_test(conn, f, sc, rows)
        others = 0
        if sc is not None:
            others = sum(1 for r in rows if not inside(r["issue_id"]) and not r["deferred_at"]) if f == "" else 0
            rows = [r for r in rows if inside(r["issue_id"])]
        ids = sorted({r["issue_id"] for r in rows})
        titles, waiting = {}, set()
        if ids:
            # tracker.all_issues 는 없다(가장 가까운 건 상태 필터가 붙는
            # list_issues 뿐이라 여기엔 과하다) — 필요한 id 만 한 쿼리로
            # 집는다. 행마다 tracker.get 을 부르면 카드 수만큼 쿼리가 는다.
            # `issue` 가 아니라 `issue_live` 뷰를 본다 — 목록형 쿼리는
            # 조각(kind='idea')을 가려야 한다는 계약을 그물이 강제한다
            # (test_inbox_leak.py::test_no_new_raw_list_queries). 일반 대화는
            # 결정 카드를 올리므로 제목이 서야 한다(이슈 #20544).
            # **보관분의 결정도 그대로 낸다**(이슈 #712 · 머지 전 리뷰 I6).
            # 보관은 "그 이슈를 그 날짜까지 안 본다"는 뜻이지 "이미 던져진
            # 물음을 취소한다"는 뜻이 아니다 — 결정은 사람이 답해야 비로소
            # 닫히는 사실이고, 답을 미루면 그 이슈가 돌아왔을 때 다시 막힌
            # 채로 선다. 위험했던 것은 답하는 행위가 세션을 띄우던 것인데,
            # 그쪽은 `batch.resume_on_decision` 에 보관 게이트를 달아 막았다.
            marks = ",".join("?" * len(ids))
            for r in conn.execute(
                    f"SELECT id, title, tags FROM issue_live"
                    f" WHERE id IN ({marks})", ids):
                titles[r["id"]] = r["title"]
                # 결정 재개 표식(이슈 #580) — 카드 머리 토글이 같은 쿼리로 읽는다.
                if tracker.WAIT_DECISION_TAG in (r["tags"] or "").split(","):
                    waiting.add(r["id"])
        # 「전체」 보기는 쪽으로 나눈다(이슈 #20589) — 아래 이월 주소·답 그림·함께 남긴 글도 이 쪽 행만 읽는다
        span = None
        if f == "all":
            gs = {}
            for r in rows:
                gs.setdefault(r["issue_id"], []).append(r)
            shown, span = _all_page(gs, titles, q=fq, page=(q.get("page") or [""])[0], focus=focus_did)
            rows = [r for _iid, rs in shown for r in rs]
            ids = sorted(iid for iid, _rs in shown)
        # 사람이 그 자리에서 고르지 않은 답(`tracker.UNPICKED_BY`) — 열림 보기는 건수와 길만 낸다
        unpicked = 0
        if f == "":
            import settle           # 함수 안 — settle 이 이 모듈을 부른다
            gone_did = settle.replaced_dids(conn)
            unpicked = sum(1 for r in tracker.unpicked_answers(conn, _cutoff_iso(REVERT_DAYS)) if inside(r["issue_id"]) and r["id"] not in gone_did)
        sheet = ""
        if f == "revert":
            import settled_page     # 함수 안 — settled_page 가 이 모듈을 부른다
            sheet = settled_page.render(conn, token, day=(q.get("day") or [""])[0], inside=None if sc is None else inside,
                                        now=tracker._now(), row=(q.get("row") or [""])[0],
                                        keep=(q.get("keep") or [""])[0])
        fixes = fixables(conn, rows) if f == "all" else {}
        # 최종 리뷰 finding 2 — `all` 보기에 섞이는 `carried` 행의 이월
        # 주소를 conn 이 살아 있는 여기서 미리 구한다(닫힌 뒤엔 못 뗀다).
        # `f=""`(열림) 보기는 rows 가 늘 open 이라 이 목록이 비고, 렌더
        # 루프의 `readonly` 도 늘 False 라 오늘과 바이트 단위로 같다.
        carried_ref = {r["id"]: _carried_to_ref(conn, r["carried_to"])
                       for r in rows if r["state"] == "carried"}
        # 답 그림의 지워진 첨부(이슈 #2403 판단 25) — 그림 줄의 점선 칸을 conn 이 살아 있는 여기서 잰다
        gone = gone_map(conn, rows)
        # 결정과 함께 남긴 글(이슈 #1498 §5.3) — 답 폼을 그리는 열린 결정만, 이 화면에서 한 번 읽는다. 열림 보기는 목록만이라
        # 답 폼이 없다(이슈 #2403 판단 1) — 대신 줄의 세션 낱말에 쓸 산 세션을 한 번 가린다.
        ctx = context_lines(conn, [r for r in rows if r["state"] == "open"]) if f else {}
        live = _live_issues(conn, ids) if f == "" else set()
        cards = question_cards(conn) if f == "" else []
        perms = waiting_perms(conn) if f == "" else []
        asks = askcopy.ask_ids(conn, ids)       # 팀원 요청 이슈 — 줄·묶음이 요청 카드로 간다(이슈 #20494 판 2 Task 6)
        # 질문 카드는 카드 이슈의 범위, 권한 요청은 `permask.waiting` 이 단 범위(이슈 없는 요청은 작업 폴더의 저장소, 판단 55)로 거른다
        if cards:
            import repos
            rscope.update(repos.scopes_of(conn, [c["iid"] for c in cards if c["iid"] not in rscope]))
        if sc is not None:
            others += sum(1 for c in cards if rscope.get(c["iid"]) != sc) + sum(1 for p in perms if p.get("scope") != sc)
            cards = [c for c in cards if rscope.get(c["iid"]) == sc]
            perms = [p for p in perms if p.get("scope") == sc]
    finally:
        conn.close()
    names = sc is None    # 「전체」면 줄 둘째 줄 맨 앞에 저장소 이름(판단 60)

    # 밀어 둔 결정(이슈 #1936)은 열림 보기에서만 갈라 맨 아래 구역으로 보낸다. 전체·만료 보기는 종전대로
    # 한 목록이다 — 그 보기들은 「지금 답할 것」이 아니라 기록을 훑는 자리다.
    parked = [r for r in rows if f == "" and r["deferred_at"]]
    if parked:
        rows = [r for r in rows if not r["deferred_at"]]

    def _groups(rs):
        g = {}
        for r in rs:
            g.setdefault(r["issue_id"], []).append(r)
        return g

    groups = _groups(rows)

    def _cards(gs):
        return [_group_card(token, iid, items, titles=titles, f=f, focus_did=focus_did,
                            carried_ref=carried_ref, ctx=ctx, gone=gone, ask=iid in asks, fixes=fixes)
                for iid, items in sorted(gs.items(), key=_group_key, reverse=True)]

    body = []
    # **최근 등록이 위다**(이슈 #477 1항). `tracker.decisions` 는
    # `ORDER BY issue_id, seq` 오름차순으로 주고 **그 계약은 그대로 둔다** —
    # batch 의 만료 스윕·`_fold_carry_chains` 백필·CLI 가 "seq 오름차순이 곧
    # 등록 순서" 를 전제로 돌기 때문이다(그쪽을 뒤집으면 이월 사슬 접기가
    # 엉뚱한 방향으로 접힌다). 뒤집는 자리는 **표시 한 곳**이다.
    #
    # 이슈 묶음의 정렬 키는 id 가 아니라 **그 묶음에서 가장 늦게 등록된
    # 결정의 created** 다 — 오래된 이슈에 오늘 달린 결정이 "최근" 이고,
    # id 로 세우면 그게 화면 바닥으로 내려간다. created 가 같거나 비면
    # issue_id·seq 가 tiebreak(둘 다 단조 증가라 흔들리지 않는다).
    if perms:
        body.append(_perm_block(perms, datetime.datetime.now(), names=names))
    if cards:
        body.append(_question_card_block(cards, rscope if names else None))
    if f == "":
        # 열림 보기는 목록만(이슈 #2403 판단 1·2·4) — 이슈마다 한 줄, 누르면 대화 화면 결정 카드.
        # 답 폼·「제안대로 n건 보내기」·이어 발사 스위치는 대화 결정 카드와 정보 면 결정 카드에 산다.
        import decision_panel   # 함수 안 — decision_panel 은 이 모듈을 싣는다
        now = datetime.datetime.now()
        pgroups = _groups(parked)

        def _word(iid):      # 이슈마다 하나다 — 두 구역에 나뉘어 서도 세션이 뜨는 조건은 그 이슈의 열린 결정 전부다(이슈 #20056 판단 35)
            left = decision_panel.parked_left(groups.get(iid, []) + pgroups.get(iid, []))
            return decision_panel.session_word(iid in live, iid in waiting, left)

        def _lines(gs, parked=False):
            return "".join(
                _decision_line(iid, items, title=titles.get(iid) or "", now=now, parked=parked, word=_word(iid), ask=iid in asks,
                               repo=rscope.get(iid) if names else None)
                for iid, items in _by_recent(gs))
        label = f'{ui.icon("snooze")}밀어 둔 결정 {len(parked)}건 — 배지·재알림에서 빠짐'
        if not groups and perms:
            # 위에 권한 요청이 있고 답할 결정은 0건 — 빈 카드(「대기 중인 결정 없음」)를 세우지 않는다. 할 일이 있는데 「다 됐다」로
            # 읽힌다(판단 86). 밀어 둔 결정이 있으면 그 한 줄(접힌 줄)만 — 펴면 행이 선다. 질문 카드만 있을 때는 판단 밖이라 지금 그대로다
            if parked:
                body.append(f'<div class="card dlist" data-wd-fgroup><details class="dfr" data-wd-fgroup data-keep-tab="parked"><summary class="meta">{label}'
                            f'{ui.icon("expand_more")}</summary>{_lines(pgroups, parked=True)}</details></div>')
        elif groups or parked:
            # 카드 머리 알약은 새 결정만 센다 — 메뉴 배지와 같은 수다(`menucount.decision_count`). 밀어 둔 수는 그 구역 머리가 든다.
            if groups:
                # 잠시 보기 동안은 목록 카드 머리가 그 범위 이름을 단다(이슈 #20179 판 4 작업 8, 판단 81) — 레일 배지(기억한 범위)와 본문이 같은 것으로
                # 읽히지 않게
                pk = ui.peek_here()
                cap = "답할 결정" if pk is None else f"{ui.peek_name(pk)} 답할 결정"
                head = (f'<span class="card-title">{ui.esc(cap)}</span>'
                        f'<span class="pill idle num">{sum(len(v) for v in groups.values())}</span>')
                hint = ""
            else:
                head = f'<span class="card-title wrap">{ui.esc(_parked_title(parked))}</span>'
                hint = '<p class="meta dl-hint">새로 온 결정은 없다. 밀어 둔 결정은 배지와 재알림에서 빠지므로 여기서만 보인다.</p>'
            below = _lines(pgroups, parked=True)
            if len(parked) > PARKED_INLINE:
                below = (f'<details class="dfr" data-wd-fgroup data-keep-tab="parked"><summary class="meta">{label}{ui.icon("expand_more")}</summary>'
                         f'{below}</details>')
            elif parked and groups:
                below = f'<h3 class="meta dl-h">{label}</h3>{below}'
            body.append(f'<div class="card dlist" data-wd-fgroup><div class="card-head">{head}</div>{hint}{_lines(groups)}{below}</div>')
        elif sc is not None:
            # 「다른 저장소에 손댈 것 n」은 고르개·레일의 「다른 저장소 n」과 같은 셈(메뉴 숫자의 내 차례 + 결정, `scope_picker.other_count`,
            # 판단 64)이다(이슈 #20179 판 4 작업 7). 메뉴 셈이 없을 때(손잡이가 안 꽂힌 시험·셈 실패)만 이 화면이 거른 결정·카드·권한 수다
            import scope_picker
            menu = scope_picker.menu_other(sc)
            body.append(scope_empty(sc, others if menu is None else menu))
        else:
            body.append(ui.empty("대기 중인 결정 없음"))
    else:
        # 기록 보기(세션이 정한 것·만료·전체)는 목록 카드가 이슈마다라 머리가 없다 — 잠시 보기 동안은 그 범위 이름 머리 한 줄(판단 81, 갈림길 2 의
        # 범위 밖 닫힌 결정 알림이 오는 `?f=all&d=<n>&repo=<낱말>`)
        pk = ui.peek_here()
        if pk is not None:
            body.append(f'<h2 class="pkh">{ui.icon("visibility")}{ui.esc(ui.peek_name(pk))} 결정 · {dict(_FILTERS).get(f, "열림")}</h2>')
        body.extend(_cards(groups))
        if not groups and f != "revert" and not (span and span["all"]):     # 글에 맞는 것이 없을 때는 아래 0건 줄이 말한다
            body.append(ui.empty("만료된 결정 없음" if f == "expired" else "대기 중인 결정 없음"))
        body.append(sheet)
    if unpicked:
        # 이 보기가 받는 질문은 「지금 답할 것이 뭐냐」라, 세션이 정한 것을 카드로 세우면 답할 결정처럼 읽힌다(이슈 #570) — 건수와 길만 낸다
        body.append(f'<p class="meta"><a href="{ui.base()}/decisions?f=revert">세션이 정한 것 {unpicked}건</a>(최근 {REVERT_DAYS}일)</p>')

    chips = "".join(ui.filter_chip(label, "/decisions" + ("?f=" + v if v else ""), f == v, keepq=True) for v, label in _FILTERS)
    # 답 폼 스크립트(`web/decide.js`)는 폼이 서는 보기만 — 열림 보기는 목록만이라 싣지 않는다(이슈 #2403 판단 1)
    # 기록 보기(「세션이 정한 것」·「전체」·「만료」)의 답 그림 줄은 누르면 같은 화면 덮개로 연다(이슈 #2403 판단 25, `web/talkmedia.js`)
    # 칩 줄과 목록은 뿌리 하나(`data-fresh-root`)에 든다 — 뒤로 되살아난 뒤 셸 신선도(`web/fresh.js` F.regrow)가 문서를 다시 싣지 않고
    # 이 뿌리만 갈아 끼운다(이슈 #20200 판 1). 스크립트는 뿌리 밖이다 — 갈아 끼운 뿌리 안의 스크립트는 돌지 않는다
    # 필터 칸(#20485 6-1, 판단 56) — 보기 칩 줄 끝. 칩은 `data-keepq` 라 보기를 바꿔도 친 글이 남는다. 목록 뿌리(`data-wd-rows`)는 칩 줄 밖
    # 목록 묶음이다. 전체 수는 거르지 않은 한 건(줄·묶음 카드)의 수 — 줄은 행 하나가 한 건이다
    inner = "".join(body)
    paged, zero = "", ui.filter_zero("결정이")
    if span is None:
        total = len(set(re.findall(r'data-at="([^"]*)"', inner)))
    else:
        # 나눠 싣는 목록(이슈 #20589, 머지 큐 전부 보기와 같은 꼴) — 맨 앞 표지는 서버가 이 글로 센 수다. 0건 줄과 쪽 줄은 뿌리 안에 두어 글을
        # 고쳐 목록을 다시 받으면 함께 바뀐다(`web/rowfind.js`)
        total, paged = span["all"], " data-wd-paged"
        inner = (f'<i hidden data-wd-total="{span["total"]}" data-q="{ui.esc(fq.strip())}"></i>{inner}'
                 + ui.filter_zero("결정이", "" if span["total"] else fq)
                 + (ui.pager(span, lambda n: _all_href(n, fq), label="결정 전체", empty="맞는 것 0건") if span["all"] else ""))
        zero = ""
    bar = ui.row_find_bar("이슈 번호·물음", "결정", q=fq, total=total)
    return ui.page("결정", f'<div data-fresh-root><div class="chips" data-dl-tools data-viewbar data-app-name-room>{chips}{bar}</div>'
                   f'<div data-wd-rows{paged}>{inner}</div>{zero}</div>'
                   + ui.ROWFIND_SCRIPTS + (f'<script>{ui.DECSEND_JS}</script><script>{ui.DECIDE_JS}</script>' if rows and f else "")
                   + (f'<script>{ui.TALKMEDIA_JS}</script>' if f else "")
                   + (f"<style>{ui.SETTLED_CSS}</style><script>{ui.SETTLED_JS}</script>" if f == "revert" else "")
                   + (f"<style>{ui.ASKCARD_CSS}</style>" if f and asks else ""),     # 기록 묶음의 「요청 카드에서 답하기」 누르는 자리
                   active="/decisions", fresh="decisions perms", acts=(ui.SCOPE_ACT, ui.FIND_ACT))


# ------------------------------------------------------------ 백필(Task 12)

def backfill(conn):
    """2026-09-08 이전 `[결정 필요]` 로그(실데이터 144건, Task 2 측정 —
    브리프의 "136건"은 그보다 낡았다)를 결정 행으로 옮긴다(이슈 #404).

    멱등이다 — `idx_decision_log` + `issues.decision_from_log` 의 기존-행
    반환이 같은 로그의 두 번째 행을 막는다. **이번 호출에서 새로 만든 행만**
    상태를 판정한다(아래 `made` 는 `before is None` 인 것만 담는다) — 이미
    있던 행까지 다시 판정하면 재실행마다 `answer_decision` 이 `answered_at`
    을 지금 시각으로 다시 찍어 멱등이 깨진다.

    상태 판정에만 옛 휴리스틱(`tracker.is_user_reply`)을 쓴다: 런타임 판정은
    이미 `issue_decision.state` 로 옮겼고, 옛 로그에는 그 시절의 근거(로그
    뒤에 사람 글이 있었는가)밖에 안 남아 있다. 이슈가 지워졌어도(고아 —
    `tracker.delete` 는 `issue_log` 를 안 지운다) 이미 닫혔어도 답할 창구가
    없기는 매한가지라 같이 `expired` 로 접는다(Ruling R21b) — **단, 접혔거나
    (`carried`) 답이 있는(`answered`) 행은 만료 판정에서 뺀다.**

    **판정 순서 — 답변 → 이월 접기 → 만료, 이 순서가 실측으로 강제됐다.**
    2026-09-08 이전 이월(`issues._carry_decisions` docstring 참조)은 로그만
    복제하고, 그 복제가 나온 **옛 이슈는 거의 항상 그 결정을 못 답한 채로
    닫혀 있다** — 그게 애초에 이월이 일어난 이유다. 만료 판정(이슈 닫힘 →
    expired)을 접기보다 먼저 돌리면 옛 사본이 접을 상대가 남기 전에 전부
    `expired` 로 먼저 굳어 버린다 — 라이브 DB 실측: `(#N 이월)` 접두 로그
    66건인데 만료를 먼저 돌리는 순서로는 0건이 접혔다. 접기를 먼저 돌리면
    옛 사본이 `carried` 로 남아 사슬이 보인다(그 상태 자체가 "답할 필요
    없음"의 근거라 `expired` 로 다시 셀 필요가 없다).

    `notified_at` 은 **절대 박지 않는다** — 박으면 옛 결정 다수가 백필 직후
    1시간 만에 `batch.py` 기본값 자동 확정 타이머로 무더기 확정된다.

    **상태 확정은 전부 조건부다(Ruling R23-2)** — 백필이 수백 건을 훑는
    동안 라이브 콘솔에서 사람이 그중 하나에 실제로 답할 창은 실재한다.
    답변 단계는 `answer_decision(..., expect_state="open")`, 만료 단계는
    `set_decision_state(..., expect_state="open")` 로 걸어, 그 사이 사람이
    먼저 답했으면(상태가 더 이상 'open' 이 아니면) 백필의 UPDATE 는 조용히
    실패하고(rowcount 0) 사람의 답을 안 덮어쓴다 — `answer_decision` 의
    `expect_state`(R19)·`claim_decision_carried`(R22)와 같은 경합급 방어다.
    이겼을 때만 그 행을 `answered`/`expired` 로 센다 — **졌으면(=사람이
    이미 답했거나 다른 경로로 상태가 바뀌었으면) `open` 으로 센다**: 그
    행에 대해 백필이 실제로 한 일은 없기 때문이다(그 행의 진짜 최종 상태는
    `answered` 지만, 그건 백필의 성과가 아니라 사람의 것이다 — 통계는
    "백필이 무엇을 했는가"를 잰다).

    `dry_run` 인자는 없다 — 이 함수는 늘 진짜로 쓴다. "세어만 본다"는 CLI
    (`bin/backfill-decisions --dry-run`)가 sqlite3 backup API 로 뜬 **임시
    사본**에 이 함수를 그대로 돌려서 만든다(Ruling R18) — `issues.
    decision_from_log`·`tracker.answer_decision`·`tracker.set_decision_state`
    가 전부 내부에서 `conn.commit()` 하므로, 그 위에 `conn.rollback()` 으로
    되돌리는 설계는 라이브 DB 에 이미 커밋된 쓰기를 못 되돌린다."""
    import issues as imod
    stats = {"created": 0, "open": 0, "expired": 0, "answered": 0, "carried": 0}
    rows = conn.execute(
        "SELECT id, issue_id, text FROM issue_log WHERE text LIKE ? ORDER BY id",
        (tracker.DECISION_PREFIX + "%",)).fetchall()
    made = []
    for r in rows:
        before = conn.execute("SELECT id FROM issue_decision WHERE log_id=?",
                              (r["id"],)).fetchone()
        did = imod.decision_from_log(conn, r["issue_id"], r["id"], r["text"])
        if did is None:
            continue          # [결정 필요] 로 시작 안 함 — decision_from_log 의 판정
        if before is None:
            stats["created"] += 1
            made.append((did, r["issue_id"], r["id"]))
    # outcome — 이 실행에서 만든 행마다 백필 자신이 무엇을 했는지 기록한다
    # (DB 최종 상태를 다시 읽는 방식이 아니다 — 그러면 사람이 이겨 'answered'
    # 로 남은 행도 백필이 한 것처럼 세게 된다, 위 docstring 참조). 기본값
    # 'open' — 아무 단계에서도 확정하지 못했으면 그대로 open 이다.
    outcome = {did: "open" for did, iid, lid in made}
    # 1단 — 옛 휴리스틱으로 이미 답이 있었던 것만 먼저 접는다. 사람이 실제로
    # 남긴 답은 이월·만료보다 강한 신호다.
    for did, iid, lid in made:
        if _heuristic_answered(conn, iid, lid):
            if tracker.answer_decision(conn, did, answer="(옛 로그 판정)",
                                       by="backfill", expect_state="open"):
                outcome[did] = "answered"
            # else: 그 사이 사람이 먼저 답했다 — outcome 은 'open' 그대로
            # 둔다(백필의 성과가 아니다). 사람의 답은 안 건드렸다.
    # 2단 — 아직 열린 행 중 (#N 이월) 사슬을 접는다. 만료 판정보다 먼저
    # 돌려야 하는 이유는 위 docstring 실측 근거 참조. 접기 자체의 경합
    # 방어(claim_decision_carried 의 state='open' 조건부)는 Task 11 것
    # 그대로라 여기서 새로 걸 게 없다 — 접힌 행만 outcome 을 옮겨 싣는다.
    _fold_carry_chains(conn)
    for did, iid, lid in made:
        if outcome[did] == "open" and \
                tracker.get_decision(conn, did)["state"] == "carried":
            outcome[did] = "carried"
    # 3단 — 접히지도 답변되지도 않고 아직 열린 것만 이슈 상태로 만료를 가른다.
    for did, iid, lid in made:
        if outcome[did] != "open":
            continue          # 이미 answered 또는 carried — 만료로 덮지 않는다
        issue = tracker.get(conn, iid)
        if issue is None or issue["state"] == "done":
            if tracker.set_decision_state(conn, did, "expired",
                                          expect_state="open"):
                outcome[did] = "expired"
            # else: 그 사이 사람이 먼저 답했다 — outcome 은 'open' 그대로.
    for did, iid, lid in made:
        stats[outcome[did]] += 1
    return stats


def _heuristic_answered(conn, iid, log_id):
    """그 결정 로그 **뒤에** 사람 로그(옛 판정 기준)가 있었는가 — 백필
    전용이다(`tracker.is_user_reply` 자체의 docstring 이 이미 그 계약을
    진다: 세션이 답을 대신 옮겨 적으면 `[` 로 시작해 영원히 미응답으로
    보이고, 오입력 한 줄이 앞의 결정을 전부 응답으로 접기도 한다)."""
    return any(tracker.is_user_reply(r["text"]) for r in conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=? AND id>? ORDER BY id",
        (iid, log_id)))


def _fold_carry_chains(conn):
    """`(#N 이월)` 로 복제된 같은 질문을 사슬로 접는다 — 가장 최신 사본만
    열어 두고 나머지는 `carried` 로 닫는다(2026-09-08 이전 이월은 로그를
    복제만 했다 — `issues._carry_decisions` docstring 참조. 실데이터
    144건 중 44건이 이 복제였다). 접은 수를 반환한다.

    출발점은 이번에 새로 만든 행만이 아니라 **현재 열린 결정 전부**다 —
    사슬이 세 세대 이상이면(`(#212 이월) (#210 이월) (#209 이월)` 류) 한
    바퀴로 다 못 접는다: 오래된 이슈부터 도는 이 함수가 먼저 옛 세대 둘을
    접어 중간 세대를 열어 두고, 그다음 그 중간 세대를 최신 세대에 접는
    식으로 사슬을 따라간다(순서는 `tracker.decisions` 의
    `ORDER BY issue_id, seq` — 이슈 id 오름차순이 곧 생성 시각 순서다).

    `tracker.claim_decision_carried` 로 접기 전에 조건부 확정하는 이유는
    여기도 R22 급 경합이 있어서다 — 백필이 옛 사본을 훑는 사이 사람이 그
    사본에 먼저 답했으면 그 답을 접기가 덮으면 안 된다. `issue_decision`
    에 직접 SQL 을 쏘지 않는다 — 상태 전이는 전부 tracker.py 헬퍼를 거친다
    (Task 11 독립 리뷰 Important 2 — 결정 쓰기는 tracker 에만)."""
    folded = 0
    for row in tracker.decisions(conn, state="open"):
        d = tracker.parse_decision(row["body"])
        if not d["carried_from"]:
            continue
        for src_iid in d["carried_from"]:
            for old in tracker.decisions(conn, src_iid, state="open"):
                if old["title"] != row["title"] or old["id"] == row["id"]:
                    continue
                if not tracker.claim_decision_carried(conn, old["id"]):
                    continue      # 그 사이 사람이 답했다(R22) — 접지 않는다
                tracker.link_decision_carried(conn, old["id"], row["id"])
                tracker.set_decision_carried_from(conn, row["id"], old["id"])
                folded += 1
    return folded


def migrate_status_quo_defaults(conn, ids):
    """열린 결정 몇 건에 「현 상태 유지」 선택지를 붙이고 기본값으로 박는다.
    바꾼 행 수를 반환한다. 멱등이다(이슈 #659).

    **대상 id 는 호출자가 명시한다.** 산문 기본값이 무행동인지 행동인지는
    기계가 못 가른다 — 되돌리기 어려운 행동을 자동 확정하지 않겠다는 판단은
    `confirm_default` 의 계약 그대로 지킨다(이슈 #404). 여기 오는 id 는
    사람이 설계 §3 에서 읽고 무행동으로 판정한 것들이다.

    원래 `default_note` 를 라벨에 병기해 의미를 보존한다 — 확정되면 그 문장이
    `[기본값 적용]` 로그에 그대로 남는다.
    """
    n = 0
    for did in ids:
        row = tracker.get_decision(conn, did)
        if row is None or row["state"] != "open":
            continue
        opts = tracker.decision_options(row)
        if any(o.startswith(tracker.STATUS_QUO_PREFIX) for o in opts):
            continue
        note = (row["default_note"] or "").strip()
        opts.append(f"{tracker.STATUS_QUO_PREFIX} — {note}" if note
                    else tracker.STATUS_QUO_LABEL)
        if tracker.set_decision_options_default(conn, did, opts, len(opts)):
            n += 1
    return n


# ------------------------------------------------------------ 결정 글 검사(이슈 #1498)
#
# 세션이 올리는 `[결정 필요]` 한 줄에 사람이 카드 한 장만 보고 답할 거리가 있는가 — 배경(왜 지금 묻나)·보기별
# 결과·제안·이유. 잣대 문장은 `specs/2026-11-05-decision-card-1498-design.md` §3.2 가 정본이고 여기는 그 문장을 옮긴
# 것이다. 받는 자리(`issues.handle_log`, 세션 CLI 출처만)와 시험이 이 함수 하나를 쓴다. 파서(`tracker.parse_decision`)
# 결과를 그대로 쓰고 파서는 고치지 않는다 — 검사가 파서와 다르게 읽으면 통과한 글이 화면에서 다르게 그려진다.

LINT_BG_MIN = 10        # 배경 — 공백을 뺀 글자 수
LINT_RESULT_MIN = 4     # 보기 끝 괄호 결과 — 괄호 안 공백을 뺀 글자 수
# 묶음 표지를 느슨하게 — 보기 표지 바로 뒤 「이름:」. 이름에 경계(—·/)나 괄호가 끼면 이름이 아니라 보기 글 속
# 쌍점이다(「적는다(예: …」). 엄격한 판정(`_BUNDLE_PART_RE`, 이름 40자)보다 넓게 잡아야 「묶음을 쓰려다 꼴이 깨진
# 글」을 짚는다.
_LINT_NAME_RE = re.compile(r"[^:—·/()（）]{1,80}:\s")
_LINT_FORM = ("꼴: [결정 필요] <제목> — <배경> — 1) <보기> — <결과> 2) <보기> — <결과> "
              "· 기본값(답 없으면): <번호> · <이유>")


def _lint_head(text):
    """`[결정 필요]`·이월 머리를 뗀 원문. 저장 제목(60자 잘림)이 아니라 이 원문으로 잰다 — 잘린 제목으로 떼면
    (`_strip_head`) 제목 나머지가 배경으로 섞여 검사를 거짓으로 통과한다(설계 §2.1, 실측 34건)."""
    t = (text or "").strip()
    if t.startswith(tracker.DECISION_PREFIX):
        t = t[len(tracker.DECISION_PREFIX):].strip()
    while (m := tracker._CARRY_RE.match(t)):
        t = t[m.end():]
    return t


def _lint_background(body, marks):
    """괄호 밖 첫 경계(— 또는 ·) 뒤부터 첫 보기 표지 앞까지, 공백을 뺀 글. 경계가 없으면 빈 글이다."""
    return "".join(_lint_background_raw(body, marks).split())


def _lint_background_raw(body, marks):
    """`_lint_background` 의 공백을 빼기 전 글 — 칸 머리말(수치·목적·볼 것)을 떼려면 ` — ` 경계가 남아 있어야 한다."""
    return _lint_title_bg(body, marks)[1]


def _lint_title_bg(body, marks):
    """보기 앞 글 → (제목, 배경) — 괄호 밖 첫 경계(— 또는 ·)에서 가른다. 경계가 없으면 배경은 빈 글이다."""
    end = marks[0].start() if marks else len(body)
    depth = 0
    for i, ch in enumerate(body[:end]):
        if ch in "([（«":
            depth += 1
        elif ch in ")]）»":
            depth = max(0, depth - 1)
        elif depth == 0 and ch in "—·":
            return body[:i].strip(), body[i + 1:end].strip(" —·")
    return body[:end].strip(), ""


def _lint_bundle(body, marks):
    """첫 보기 표지부터를 묶음으로 나눈다 → [(물음 번호, 이름, [보기 글…])] 또는 None.

    `parse_bundle` 과 같은 정규식을 쓰되 row 없이 원문만 받고, 첫 `1) 이름:` 앞의 배경을 떼고 나눈다(설계 §2.2 —
    승인 묶음은 배경을 앞에 둔다). 판정 규칙은 `parse_bundle` 과 같다 — 물음 둘 이상, 물음마다 보기 둘 이상."""
    if not marks:
        return None
    parts = [p for p in _BUNDLE_SPLIT_RE.split(body[marks[0].start():]) if p.strip()]
    if len(parts) < 2:
        return None
    subs = []
    for p in parts:
        m = _BUNDLE_PART_RE.match(p.strip())
        if not m:
            return None
        opts = [o.strip() for o in re.split(r"\s/\s", m.group(3).strip())]
        if len(opts) < 2 or not all(opts):
            return None
        subs.append((int(m.group(1)), m.group(2).strip(), opts))
    return subs


def _lint_has_result(opt):
    """권장 표시를 뗀 보기가 ` — <글>` 을 품거나 `(…)` 로 끝나며 그 안이 4자 이상인가. 「현 상태 유지」는 면제."""
    s = _REC_RE.sub("", opt or "").strip()
    if s.startswith(tracker.STATUS_QUO_PREFIX):
        return True
    if re.search(r"\s—\s+\S", s):
        return True
    if s.endswith((")", "）")):
        depth = 0
        for i in range(len(s) - 1, -1, -1):
            if s[i] in ")）":
                depth += 1
            elif s[i] in "(（":
                depth -= 1
                if depth == 0:
                    return len("".join(s[i + 1:-1].split())) >= LINT_RESULT_MIN
    return False


def _lint_join(nums):
    return "·".join(f"{n}번" for n in nums)


_LINT_NO_RESULT = "에 「— <고르면 생기는 일>」 이 없다."


# 짧은 물음(이슈 #20153) — 대화 중 되묻기(「어느 사이트인가요?」)를 카드로 올리는 가벼운 꼴. 결정 글 꼬리의 기본값 메모가 표지라
# 제목에 머리표가 안 붙고 저장 칸도 안 는다. 기본값이 없어 자동 확정되지 않고, 보기가 없으면 글로 답한다.
SHORT_NOTE = "없음 — 짧은 물음"
SHORT_OPTS_MAX = 4
_SHORT_YESNO = re.compile(r"승인|(?:할|될|바꿀|둘|넣을|뺄)까요")


def is_short_note(note):
    return (note or "").strip() == SHORT_NOTE


def is_short_text(text):
    return is_short_note(tracker.parse_decision(text)["default_note"])


def _lint_short(text):
    """짧은 물음의 검사 — 배경·보기별 결과·제안은 안 본다. 사람이 무게를 달아 골라야 하는 결정(판 밖 등록, 보기를 준 경계 낱말)이
    이 꼴로 배경 없이 올라가는 것은 막는다. 보기가 없으면 해도 되냐는 물음(「합격선을 이대로 승인하시나요?」)일 때만 경계 낱말을
    본다 — 「예외가 어디서 났나요?」는 정하는 일이 아니라 알려 달라는 물음이다."""
    d = tracker.parse_decision(text)
    n = len(d["options"])
    problems = []
    if not d["title"].strip():
        problems.append("물음: 비었다.")
    if n == 1 or n > SHORT_OPTS_MAX:
        problems.append(f"보기: {n}개다 — 짧은 물음의 보기는 없거나 2~{SHORT_OPTS_MAX}개다.")
    word = next((w for w in BOUNDARY_WORDS if w in d["title"]), "") if n or _SHORT_YESNO.search(d["title"]) else ""
    if REG_TAG_RE.match(_lint_head(text)) or word:
        what = f"「{word}」 을 정하는 결정" if word else "판 밖 등록"
        problems.append(f"짧은 물음: {what}은 배경과 보기별 결과를 보고 골라야 한다 — "
                        "보통 결정(issue-ask --title …)으로 올린다.")
    return problems


# 자료 링크(이슈 #20571) — 물음이 설계서나 코드를 말하면 사람이 미리 알아야 하는 자리를 결정 안에서 열 수 있어야 한다.
# 「파일 링크」 = 관제소 `/code/<저장소>/<ref>/blob/<경로>` 또는 경로가 `.md` 로 끝나는 볼 것 주소(시안·그림은 빼고). 「파일 언급」 = 주소 밖
# 글의 `<이름>.<확장자>` 낱말. 파이썬 `\w` 는 한글도 물어 「merge_queue.py의」 를 놓치니 글자 묶음을 직접 적는다.
_CODE_PATH_RE = re.compile(r"/code/[^/\s]+/[^/\s]+/blob/\S")
_PLACE_RE = re.compile(r"/code/[^/\s]+/[^/\s]+/blob/|/docs/|^https?://github\.com/[^/\s]+/[^/\s]+/blob/")
# 주소로 치고 지울 것 — 디스크 절대경로(`/srv/x/a.py`)와 한글 뒤 빗금(「수정/a.py」)은 주소가 아니라 파일 언급이다
_TEXT_ADDR_RE = re.compile(r"https?://\S+|(?<![A-Za-z0-9_.~/가-힣-])/(?![/\\\s]|(?:home|tmp|opt|etc|usr|var|srv|mnt|root)/)\S+")
_NOT_FILE = {"node.js", "next.js", "vue.js", "react.js", "three.js", "d3.js"}      # 제품 이름
_FILE_NAME_RE = re.compile(r"(?<![A-Za-z0-9_.-])([A-Za-z0-9_][A-Za-z0-9_.-]*"
                           r"\.(?:md|py|js|css|html|java|xml|toml|json|yaml|yml|sh|sql|ts))(?![A-Za-z0-9_]|\.[A-Za-z])")
_SEE_FORM = "주소는 esq-view <파일 경로>:<줄> 이 낸다"


def _url_path(url):
    return re.split(r"[?#]", url, maxsplit=1)[0]


# 눈으로 보는 파일(시안 화면·그림)은 줄이 아니라 전체를 본다 — 파일 링크로 치지 않는다
_VIEW_EXT_RE = re.compile(r"\.(?:html?|png|jpe?g|gif|webp|svg|pdf|mp4)$", re.I)


def _is_file_link(url):
    path = _url_path(url)
    return not _VIEW_EXT_RE.search(path) and (path.endswith(".md") or bool(_CODE_PATH_RE.search(path)))


def _takes_place(url):
    """`#절`·`#L<줄>` 이 닿는 파일 링크인가 — 관제소 `/code`·`/docs` 와 GitHub 만이다. `/show/` 나 로컬 서버로 띄운 md 는 닻이 없다."""
    return _is_file_link(url) and bool(_PLACE_RE.search(_url_path(url)))


def _has_place(url):
    return bool(url.partition("#")[2])


def _lint_links(text, *, short=False):
    """자료 링크 검사 셋 — ⓐ 말한 파일마다 그 파일로 가는 볼 것 ⓑ 파일 링크가 있는 묶음은 승인 아닌 물음마다 `볼 것 <N>:`
    ⓒ 물음별 링크와 승인 아닌 보통 결정의 파일 링크는 `#` 자리까지. 짧은 물음(`short`)은 ⓐ 만 본다."""
    body, _clause = _cut_default(_lint_head(text))
    marks = tracker._option_marks(body)
    title, raw = _lint_title_bg(body, marks)
    tail = body[marks[0].start():] if marks else ""
    goal, see, rest = _ctx_split(raw)
    problems = []
    said = _TEXT_ADDR_RE.sub(" ", "\n".join((title, goal, rest, tail)))
    linked = {seg for _n, _lb, u in see for seg in _url_path(u).split("/")}
    miss = [f for f in dict.fromkeys(_FILE_NAME_RE.findall(said)) if f not in linked and f.lower() not in _NOT_FILE]
    if miss:
        problems.append("자료 링크: 글에 나온 파일 " + "·".join(f"「{f}」" for f in miss) + " 로 가는 볼 것이 없다 — "
                        "배경에 「볼 것: <라벨> <주소>#L<줄>」 칸을 단다(issue-ask 는 --see). " + _SEE_FORM + ". 링크할 수 없는 파일이면 이름 대신 무엇인지 풀어 쓴다.")
    if short:
        return problems
    subs = _lint_bundle(body, marks)
    names = {n: name for n, name, _opts in subs or ()}
    for n in dict.fromkeys(n for n, _lb, _u in see if n is not None and n not in names):
        problems.append(f"물음별 링크: 「볼 것 {n}:」 이 가리키는 물음 {n} 이 없다 — "
                        + ("있는 물음 번호로 고친다." if names else "묶음이 아닌 결정은 「볼 것: <라벨> <주소>」 로 쓴다."))
    if names and any(_is_file_link(u) for _n, _lb, u in see):
        have = {n for n, _lb, _u in see}
        for n, name in names.items():
            if "승인" not in name and n not in have:
                problems.append(f"물음별 링크: 물음 {n}({name})이 기대는 자리의 링크가 없다 — 배경에 "
                                f"「볼 것 {n}: <라벨> <주소>#L<줄>」 칸을 단다. {_SEE_FORM}.")
    for n, lb, u in see:
        if (n is not None or not (names or "승인" in title)) and _takes_place(u) and not _has_place(u):
            num = f" {n}" if n is not None else ""
            problems.append(f"링크 자리: 「볼 것{num}: {lb}」 이 파일 맨 위로 간다 — 볼 절이나 줄까지 「볼 것{num}: {lb} "
                            f"<주소>#L<줄>」 로 적는다. {_SEE_FORM}.")
    return problems


# 승인 카드(이슈 #20611) — 종류 → (제목 머리표, 안 준 제목, 보기 둘). 첫 보기를 사람이 고른 것이 승인이라 글을 세션이 못 바꾼다.
_APPROVE_FIX = tracker.APPROVE_FIX_LABEL.replace(" — ", " => ", 1)
_THOUGHTS_GOES = "녹음의 글과 소리를"
APPROVE_CARDS = {
    "design": ("[설계 승인]", "이 방법으로 만들까",
               ("승인한다 => 이 이슈에서 이어서 만들고 원래 코드에 합친다(머지)", _APPROVE_FIX)),
    "merge": ("[머지 승인]", "만든 것을 원래 코드에 합칠까",
              ("승인한다 => 세션이 합치고 이슈를 닫는다. push 와 배포는 저장소 설정을 따른다", _APPROVE_FIX)),
    "launch": ("[띄우기 승인]", "세션이 이 이슈를 띄워도 될까",
               ("승인한다 => 「띄울 것」에 적힌 이슈를 모두 세션이 번호마다 한 번 띄울 수 있다. 일부만이면 고칠 곳을 적는다",
                tracker.APPROVE_FIX_LAUNCH.replace(" — ", " => ", 1))),
    "thoughts": ("[녹음 지우기 승인]", "이 녹음을 지워도 될까",
                 (f"승인한다 => 「지울 것」에 적힌 {_THOUGHTS_GOES} 모두 지운다. 되돌릴 수 없다. 일부만이면 고칠 곳을 적는다",
                  tracker.APPROVE_FIX_THOUGHTS.replace(" — ", " => ", 1))),
}


TARGET_HEAD = "합칠 것:"
_LAUNCH_HEAD_RE = re.compile(r"띄울\s*것\s*(?:\d+\s*건)?\s*[:：]")
# 세션이 고른 `only=` 링크도 막는다 — 지워질 것과 다른 녹음을 보여 줄 수 있다
_THOUGHTS_HEAD_RE = re.compile(r"지울\s*것\s*(?:\d+\s*건)?\s*[:：]|/thoughts\?\S*\bonly=")


def with_merge_target(text, label, branch, pc=""):
    """머지 승인 카드 글의 배경 맨 앞(목적 칸 다음)에 「합칠 것: <저장소> 저장소의 <브랜치> 브랜치」 칸을 넣는다 — 접히거나 잘리는
    화면에서도 보이는 자리다. 다른 PC 의 브랜치면(`pc`) 「<PC> 에 있는 <브랜치> 브랜치」다."""
    return _with_lines(text, [f"{TARGET_HEAD} {label} 저장소의 {pc and pc + ' 에 있는 '}{branch} 브랜치"])


def with_launch_targets(text, items):
    """띄우기 승인 카드 글의 배경 맨 앞에 「띄울 것 <n>건: #<번호>, …」 한 칸과 번호마다 「#<번호> <제목>」 칸을 넣는다(이슈 #20693).
    번호를 한 칸에 모으는 까닭: 답 판이 배경을 세 줄에서 접는다(`decision_panel.PRE_LINES`) — 안 보이는 번호까지 승인되면 안 된다. 제목은
    남이 쓴 글이라 칸을 끊거나 보기로 읽힐 글자를 걷고, 그래도 카드가 다르게 읽히면 번호만 적는다."""
    def line(n, title):
        title = " ".join(re.sub(r"[—·/:：()\[\]=<>|]|[.](?=\s|$)", " ", title or "").split())
        return f"#{n} {title[:60]}" if title else ""
    head = f"띄울 것 {len(items)}건: " + ", ".join(f"#{n}" for n, _t in items)
    out = _with_lines(text, [head, *filter(None, (line(n, t) for n, t in items))])
    return out if same_choice(text, out) else _with_lines(text, [head])


def with_thought_targets(text, items):
    """녹음 지우기 승인 카드 글의 배경 맨 앞에 「지울 것 <n>건: 12/29 14:32, 15:01, …」 칸과 그 녹음만 보이는 「아이디어」 화면의 링크 칸을
    넣는다(이슈 #20838). `items` 는 `[(id, 때(초), 통화인가)]` 오래된 것부터다. 통화가 섞였으면(이슈 #20896) 제목과 첫 보기도 그렇게 적는다 — 통화에는
    소리가 없고 지워지는 것은 오간 말이다. 때는 빠짐없이 적고 날짜는 앞의 것과 다를 때만 적는다. 녹음의
    글은 싣지 않는다 — 팀 이슈의 카드는 팀 서버로 간다."""
    said, day, calls = [], "", sum(call for _rid, _at, call in items)
    for _rid, at, call in items:
        d, hm = time.strftime("%m/%d %H:%M", time.localtime(at)).split()
        said.append((hm if d == day else f"{d} {hm}") + ("(통화)" if call else ""))
        day = d
    if calls:
        both = calls < len(items)
        text = text.replace(APPROVE_CARDS["thoughts"][1], "이 녹음과 통화를 지워도 될까" if both else "이 통화를 지워도 될까", 1)
        text = text.replace(_THOUGHTS_GOES, "녹음의 글과 소리, 통화의 오간 말을" if both else "통화의 오간 말을", 1)
    only = ",".join(rid[:12] for rid, _at, _call in items)
    return _with_lines(text, [f"지울 것 {len(items)}건: " + ", ".join(said),
                              f"{SEE_HEAD} 지울 {thoughts_count(len(items) - calls, calls)} /thoughts?only={only}"])


def thoughts_count(recs, calls):
    """`녹음 2건` · `통화 1건` · `녹음 2건과 통화 1건`."""
    return "과 ".join([f"녹음 {recs}건"] * bool(recs or not calls) + [f"통화 {calls}건"] * bool(calls))


def _with_lines(text, lines):
    segs = text.split(" — ")
    at = 2 if len(segs) > 1 and GOAL_PREFIX_RE.match(segs[1]) else 1
    return " — ".join([*segs[:at], *lines, *segs[at:]])


def same_choice(a, b):
    """두 결정 글이 화면에서 같은 제목, 보기, 기본값으로 읽히나."""
    a, b = tracker.parse_decision(a), tracker.parse_decision(b)
    return all(a[k] == b[k] for k in ("title", "options", "default_opt"))


def _lint_approve(text, kind):
    """승인 카드의 정해진 자리 — 머리표, 보기 둘의 글, 제안도 기본값도 없음. 「합칠 것」 칸은 관제소가 적는다."""
    if TARGET_HEAD in text:
        return [f"승인 카드: 「{TARGET_HEAD}」 줄은 관제소가 --repo·--branch 로 적는다 — 그 글을 뺀다."]
    if kind == "launch" and _LAUNCH_HEAD_RE.search(text):
        return [f"승인 카드: 「띄울 것」 줄은 관제소가 --issues 로 적는다 — 그 글을 뺀다."]
    if kind == "thoughts" and _THOUGHTS_HEAD_RE.search(text):
        return ["승인 카드: 「지울 것」 줄과 그 녹음의 링크는 관제소가 --ids 로 적는다 — 그 글을 뺀다."]
    head, _title, opts = APPROVE_CARDS[kind]
    d = tracker.parse_decision(text)
    want = [" — ".join(o.split(f" {ASK_OPT_SEP} ", 1)) for o in opts]
    if d["title"].startswith(head + " ") and d["options"] == want and not d["default_opt"]:
        return []
    return [f"승인 카드: 머리표 {head} 와 보기 둘(「승인한다」·「고칠 곳을 적는다」)이 정해진 꼴과 다르다 — "
            f"issue-ask --approve {kind} 로 올린다."]


def lint_decision(text, *, approve=""):
    """`[결정 필요]` 원문 한 줄 → 빠진 칸마다 한 줄(「배경: …」 꼴). 빈 목록이면 통과(설계 §3.2). `approve` 는 승인 카드의 종류
    (`APPROVE_CARDS`)다 — 그 길 밖에서 온 승인 머리표는 거절한다. 답해도 승인으로 적히지 않는 카드라 사람이 헛답한다."""
    if approve:
        return _lint_approve(text, approve) + _lint_fields(text, ask=False) + _lint_links(text)
    if tracker.is_secret_opts(tracker.parse_decision(text)["options"]):
        return ["비밀값 카드: issue-secret 으로만 올린다 — 다른 길로 올린 카드는 값을 받을 자리가 없어 아무도 답하지 못한다."]
    if tracker.is_proof_opts(tracker.parse_decision(text)["options"]):
        return ["확인자 카드: API 세션의 proof prompt 로만 올린다 — 다른 길로 올린 카드는 띄울 발사문이 없다."]
    if is_short_text(text):
        return _lint_short(text) + _lint_links(text, short=True)
    title = tracker.parse_decision(text)["title"] or ""
    fake = [f"승인 카드: 머리표 {head} 는 issue-ask --approve {kind} 로만 올린다 — 다른 길로 올린 카드의 답은 승인이 되지 않는다."
            for kind, (head, _t, _o) in APPROVE_CARDS.items() if title.startswith(head)]
    return fake + _lint_fields(text) + _lint_links(text)


def _lint_fields(text, *, ask=True):
    """보통 결정과 묶음의 칸 검사 — 배경·수치·보기별 결과·제안·이유(자료 링크는 `_lint_links`). `ask=False` 면 제안과 이유를
    보지 않는다(승인 카드 — 세션이 권하지 않는다)."""
    body, _clause = _cut_default(_lint_head(text))
    marks = tracker._option_marks(body)
    problems = []
    raw = _lint_background_raw(body, marks)
    if raw and REG_TAG_RE.match(_lint_head(text)):
        # 수치 칸은 배경이 아니다 — 같이 세면 수치 글만으로 하한을 넘겨 배경 없는 판 밖 등록이 지나간다(#2373 리뷰)
        raw = reg_metrics(raw)[1]
    # 목적·볼 것 칸도 배경이 아니다 — 같이 세면 「목적:」 한 칸만으로 하한을 넘는다(#2416 리뷰)
    bg = "".join(ctx_fields(raw)[2].strip(" —·").split()) if raw else ""
    if not bg:
        problems.append("배경: 제목 뒤 「— <왜 지금 묻나> —」 가 없다.")
    elif len(bg) < LINT_BG_MIN:
        problems.append(f"배경: 제목 뒤 「— <왜 지금 묻나> —」 가 {LINT_BG_MIN}자보다 짧다.")
    if REG_TAG_RE.match(_lint_head(text)) and reg_metrics(body[:marks[0].start()] if marks else body)[0] is None:
        # 판 밖 등록은 「등록할까」를 묻는다 — 사람이 가늠할 크기·고칠 자리·안 하면 생기는 일이 없으면 답할 수 없다(이슈 #2373)
        problems.append(f"수치: 판 밖 등록 결정은 배경 끝에 「— {METRIC_FORM}」 칸이 있어야 한다 — 칸 하나라도 빠지면 "
                        "읽지 않는다. issue-ask --register 로 올리면 칸마다 따로 받는다.")

    # 묶음으로 쓰려던 글 — 「N) 이름:」 둘 이상에 보기 가름 ` / ` 까지. ` / ` 가 없으면 묶음일 수 없고, 「1) 된다: <결과>」
    # 처럼 쌍점으로 결과를 단 보통 결정이다(라이브 결정 175건 중 8건) — 그때는 보통 잣대가 칸을 짚는 편이 고칠 말이 곧다.
    # 묶음인지는 화면과 같은 판정(`_bundle_subs`)으로 정한다 — 검사가 따로 정하면 화면이 묶음으로 그리는 글(이름에
    # 괄호·가운뎃점)을 보통 결정으로 거절하고, 그 거절 문구를 따라 숫자 기본값을 달면 승인이 자동 확정으로 흐른다.
    named = sum(1 for m in marks if _LINT_NAME_RE.match(body, m.end()))
    is_bundle = bool(marks) and _bundle_subs(body[marks[0].start():]) is not None
    if is_bundle or (named >= 2 and " / " in body[marks[0].start():]):
        subs = _lint_bundle(body, marks) if is_bundle else None
        if subs is None:
            # 짚지 않으면 보통 결정으로 떨어져 「(권장) 하나」 칸이 엉뚱하게 걸린다(설계 §3.2 묶음 꼴).
            problems.append("묶음 꼴: 「N) 이름:」 이 둘 이상인데 묶음으로 읽히지 않는다 — 물음 이름은 쌍점 없이 "
                            "40자 이하, 물음 사이는 「 · 」, 한 물음의 보기 사이는 「 / 」 로 둘 이상, 보기 글에는 "
                            "「 / 」 를 쓰지 않는다. 묶음이 아니면 보기 머리의 「이름:」 을 뺀다.")
            return problems
        no_result = []
        for n, _name, opts in subs:
            miss = [k + 1 for k, o in enumerate(opts) if not _lint_has_result(o)]
            if miss:
                no_result.append(f"물음 {n} 의 {_lint_join(miss)} 보기")
        if no_result:
            problems.append("보기별 결과: " + ", ".join(no_result) + _LINT_NO_RESULT)
        for n, _name, opts in subs:
            recs = sum(1 for o in opts if _REC_RE.search(o))
            if recs != 1:
                state = "없다" if not recs else f"{recs}개다"
                problems.append(f"제안: 물음 {n} 에 「(권장)」 표시 보기가 {state}(물음마다 하나).")
        if tracker.parse_decision(text)["default_opt"]:
            # 설계 §2.2 — 숫자 조합을 두면 아무도 안 읽은 문서가 기한 뒤 승인으로 흐른다.
            problems.append("기본값: 묶음 결정은 「기본값(답 없으면): 없음 — 기다린다」 로 둔다 — 숫자 기본값은 기한 뒤 "
                            "자동 확정된다. 권하는 쪽은 물음마다 「(권장)」 으로 이미 골라 둔다.")
        return problems     # 묶음은 이유 칸을 안 본다 — 권장 = 문서에 적힌 쪽이라고 배경이 말한다

    d = tracker.parse_decision(text)
    options = d["options"]
    if len(options) < 2:
        problems.append("보기: 고를 보기가 둘 이상 없다 — 「1) <보기> — <결과> 2) <보기> — <결과>」 처럼 번호를 단다.")
        return problems
    miss = [k + 1 for k, o in enumerate(options) if not _lint_has_result(o)]
    if miss:
        problems.append(f"보기별 결과: {_lint_join(miss)} 보기" + _LINT_NO_RESULT)
    if not ask:
        return problems
    recs = [(k + 1, m) for k, o in enumerate(options) if (m := _REC_RE.search(o))]
    dflt = d["default_opt"]
    note = (d["default_note"] or "").strip()
    if not dflt:
        if len(recs) != 1:
            nm = re.match(r"^(\d+)", note)
            if nm:
                problems.append(f"제안: 기본값 번호 {nm.group(1)} 이 보기 범위(1~{len(options)}) 밖이다.")
            elif recs:
                problems.append(f"제안: 「(권장)」 표시 보기가 {len(recs)}개다 — 하나만 남기거나 숫자 기본값을 단다.")
            else:
                problems.append("제안: 숫자 기본값도 「(권장)」 표시 보기도 없다 — 「기본값(답 없으면): <번호> · <이유>」 를 "
                                "달거나, 눈 승인이면 권하는 보기 하나 끝에 「(권장, <이유>)」 를 단다.")
            return problems
    rec_reason = any((m.group(2) or "").strip() for _k, m in recs)
    if dflt:
        if not _NOTE_NUM_RE.sub("", note, count=1).strip() and not rec_reason:
            problems.append(f"이유: 기본값 {dflt} 뒤에 「· <이유>」 가 없다(눈 승인이면 권하는 보기 끝에 「(권장, <이유>)」).")
    elif not rec_reason:
        problems.append("이유: 「(권장)」 에 이유가 없다 — 권하는 보기 끝을 「(권장, <이유>)」 로 쓴다.")
    return problems


def lint_message(problems):
    """거절 본문 한 덩어리(설계 §3.4) — 머리 줄, 빠진 칸마다 한 줄, 고칠 꼴 한 줄, 묶음 꼴 안내. 문제가 없으면 빈 글."""
    if not problems:
        return ""
    # 「표식을 달지 마라」는 발사문 꼬리에서 옮겨 왔다(이슈 #1674) — 거절을 받은 그 자리에서 읽히는 말이 지시가 된다.
    return "\n".join(["결정을 올리지 않았다 — 빠진 것을 채워 같은 명령으로 다시 올려라. "
                       "다시 올리기 전에는 결정 대기 표식(issue-wait-decision)을 달지 마라.",
                      *(f"- {p}" for p in problems),
                      _LINT_FORM,
                      "칸을 손으로 잇지 않으려면 issue-ask 로 올려라 — 배경 줄·보기·수치를 칸마다 받아 이 꼴로 조립한다"
                      "(issue-ask --help).",
                      "spec·plan 승인 묶음 꼴은 watchdog:session-report ⑤ 를 보라."])


# ------------------------------------------------------------ 칸별 결정 등록(이슈 #2373, `bin/issue-ask`)
#
# 결정은 한 줄 글로 저장되고 화면이 그 줄을 다시 쪼갠다. 세션이 칸을 손으로 이으면 낫표 밖 「—」, 보기 글 속 `3)`,
# 문장 둘을 품은 배경처럼 파서가 다르게 읽는 자리가 생긴다. 그래서 칸마다(배경 줄 배열, 보기 배열, 수치) 받아 정해진
# 꼴로 조립하고, 올리기 전에 그 줄을 화면과 같은 파서로 되읽어 입력과 같은지 대조한다 — 같을 때만 올라가므로 조립된
# 결정은 화면에서 입력 그대로 갈린다. 저장 꼴은 그대로라 알림·재알림·닫기 게이트·이월은 바뀌지 않는다.
# 묶음 결정(spec·plan 승인)은 이 길 밖이다 — `issue-log` 로 올린다.

ASK_OPT_SEP = "=>"


def _ask_hint(flag, what, fix):
    return f"{flag}: {what} — {fix}"


# 이슈 안에서만 통하는 이름(이슈 #2416) — 사람은 그 이슈 과정을 외우지 않는다. 제목·목적·보기에 있으면 거절하고 풀어 쓰게
# 한다. 배경은 보지 않는다 — 풀어 쓴 설명이 서는 자리다. 갈래마다 (이름, 정규식, 고칠 말).
# 번호 뒤에 세는 말이 오면 이름이 아니라 수다(「판 3줄 문턱」, 「묶음 2개」, 「머지 큐 2건」) — 숫자를 덜 먹고 맞추지 않게
# `(?!\d)` 를 함께 건다.
_COUNT_UNIT = r"(?!\d)(?!\s*(?:개|건|곳|줄|단|벌|칸|장|번째|명|분|시간|일|가지|차례|회))"
_INNER_KINDS = (
    ("덧붙임 번호", re.compile(r"덧붙임\s*(?:\d+" + _COUNT_UNIT + r"|[①-⑳]+)"),
     "그 덧붙임에 든 일을 풀어 쓴다(예: 「덧붙임 3」 → 「대화 카드 손맛 셋」)"),
    ("묶음 번호", re.compile(r"(?<![가-힣])묶음\s*(?:\d+" + _COUNT_UNIT + r"|[①-⑳]+)"),
     "그 묶음에 든 일을 풀어 쓴다(예: 「묶음 4」 → 「그림 손맛 다섯」)"),
    ("머지 큐 번호", re.compile(r"머지\s*큐\s*\d+" + _COUNT_UNIT),
     "무엇이 머지를 기다리는지 쓴다(예: 「머지 큐 2194」 → 「사진 줄 변경의 머지」) — 번호는 --bg 에 둔다"),
    ("판 번호", re.compile(r"(?<![가-힣])판\s*\d+" + _COUNT_UNIT),
     "그 판이 하는 일을 풀어 쓴다(예: 「판 3 합격선」 → 「대화 카드 마무리의 합격선」)"),
    ("원문자 번호", re.compile(r"[①-⑳]+"),
     "그 번호가 가리키는 일을 풀어 쓴다(예: 「③만 넣는다」 → 「대화 카드 손맛 셋만 넣는다」)"),
)


def inner_names(text):
    """글 속 이슈 안 이름 → [(갈래 이름, 찾은 글, 고칠 말)…](찾은 차례). 없으면 []."""
    hits = []
    for kind, rx, fix in _INNER_KINDS:     # 긴 이름(덧붙임 ③④)을 먼저 잡아 그 속 원문자를 따로 세지 않는다
        for mt in rx.finditer(text or ""):
            if not any(a <= mt.start() < b for _a, _k, _f, _x, (a, b) in hits):
                hits.append((mt.start(), kind, mt.group(0), fix, mt.span()))
    return [(k, f, x) for _a, k, f, x, _s in sorted(hits)]


def _inner_hint(flag, text):
    """이슈 안 이름이 있으면 고칠 말 한 줄, 없으면 ''."""
    found = inner_names(text)
    if not found:
        return ""
    names = "·".join(f"「{f}」" for f in dict.fromkeys(f for _k, f, _x in found))   # 같은 이름은 한 번만
    fixes = list(dict.fromkeys(x for _k, _f, x in found))
    return _ask_hint(flag, f"{names} 은 이 이슈 안에서만 통하는 이름이다", "; ".join(fixes))


# 사람이 볼 것을 말하는 낱말(이슈 #2416) — 제목·배경에 나오는데 볼 길(`--see` 나 배경 속 주소)이 없으면 거절한다.
# 보기 글은 보지 않는다 — 「리포트에 관찰로만 남긴다」 같은 결과 글이 걸린다.
_SEE_WORD_RE = re.compile(r"시안|캡처|리포트|보고서|문서|설계서|계획서|(?<![A-Za-z])(?:spec|plan)(?![A-Za-z])|페이지|화면 링크",
                          re.I)
_BG_ADDR_RE = re.compile(r"https?://\S|(?:^|\s|[`(「])/(?![/\\\s])\S")


def compose_approve(kind, *, title="", bg=(), goal="", see=(), **kw):
    """승인 카드 한 줄(이슈 #20611) → (`[결정 필요]` 한 줄, 고칠 말 목록). 머리표와 보기 둘은 `APPROVE_CARDS` 의 것이고 제안도
    기본값도 없다. 나머지 칸은 `compose_decision` 과 같다."""
    _head, dflt, opts = APPROVE_CARDS[kind]
    return compose_decision(title=title or dflt, bg=bg, opts=opts, pick=None, why="", wait=True, goal=goal, see=see,
                            approve=kind, **kw)


def compose_decision(*, title, bg, opts, pick, why, wait=False, register=None, goal="", see=(), require_goal=False,
                     goal_from="", has_prior=False, approve=""):
    """칸마다 받은 결정 → (`[결정 필요]` 한 줄, 고칠 말 목록). 고칠 말이 하나라도 있으면 글은 ''.

    `bg` 는 배경 줄 목록(카드에서 줄마다 한 칸), `opts` 는 `"<보기> => <고르면 생기는 일>"` 목록, `pick` 은 권하는
    보기 번호(1부터), `why` 는 권하는 이유다. `wait` 이면 기본값 없이 사람 답을 기다린다(눈 승인·경계 결정) — 권하는
    보기 끝에 `(권장, <이유>)` 가 붙는다. 아니면 `pick` 이 기본값이다. `register` 는 판 밖 등록 수치 dict
    (size·spots·impact·basis·why) 또는 None 이다.

    `goal` 은 이 이슈가 하려는 것 한 문장(배경 첫 칸 `목적: …`), `see` 는 `"<라벨> => <주소>"` 목록(배경 칸 `볼 것: …`,
    주소는 http(s) 또는 `/` 관제소 경로 — 파일 경로를 주소로 바꾸는 것은 `bin/issue-ask` 몫)이다. `require_goal` 이면
    목적이 비었을 때 거절한다(`issue-ask` 가 앞 결정에서도 못 물려받았을 때, 이슈 #2416) — `has_prior` 는 그 이슈에 앞
    결정이 있었나(거절 말이 「첫 결정」인지 「앞 결정에 목적 줄이 없다」인지 가른다). `goal_from` 은 목적을 물려받은 결정
    주소다 — 물려받은 목적에 이슈 안 이름이 있으면 `--goal` 탓이 아니라 그 결정을 짚는다. `approve` 는 승인 카드의 종류로,
    `compose_approve` 만 준다."""
    hints = []
    title = " ".join((title or "").split())
    bg = [" ".join(b.split()) for b in (bg or []) if b and b.strip()]
    why = " ".join((why or "").split())
    goal = GOAL_PREFIX_RE.sub("", " ".join((goal or "").split()), count=1).strip()
    reg_head = "[판 밖 등록] " if register else f"{APPROVE_CARDS[approve][0]} " if approve else ""
    if not goal and require_goal:
        hints.append(_ask_hint("--goal", "이 이슈의 앞 결정에 목적 줄이 없다" if has_prior else "이 이슈 첫 결정이다",
                               "--goal 로 이 이슈가 하려는 것을 한 문장으로 적는다"))
    elif goal and " — " in goal:
        hints.append(_ask_hint("--goal", "「 — 」 가 있어 카드에서 두 줄로 갈린다", "쉼표로 바꾸고 한 문장으로 줄인다"))
    elif goal and goal_from and (found := inner_names(goal)):
        names = "·".join(f"「{f}」" for f in dict.fromkeys(f for _k, f, _x in found))
        hints.append(_ask_hint("--goal", f"물려받은 목적(결정 {goal_from})에 {names} 이 있다 — 이 이슈 안에서만 통하는 이름이다",
                               "--goal 로 풀어 쓴 목적을 주면 그것으로 바뀐다"))
    elif goal and (h := _inner_hint("--goal", goal)):
        hints.append(h)
    see_pairs = []
    for k, sv in enumerate(see or (), 1):
        label, sep, url = (sv or "").partition(ASK_OPT_SEP)
        label, url = " ".join(label.split()), url.strip()
        if not sep or not label or not url:
            hints.append(_ask_hint(f"--see {k}번째", f"「<라벨> {ASK_OPT_SEP} <주소>」 꼴이 아니다",
                                   f"라벨과 주소 사이에 「{ASK_OPT_SEP}」 를 둔다"))
        elif not SEE_URL_RE.match(url):
            hints.append(_ask_hint(f"--see {k}번째", f"「{url}」 은 주소가 아니다",
                                   "http(s) 주소, / 로 시작하는 관제소 경로, 저장소 안 파일의 절대경로 중 하나를 준다"))
        elif " — " in label:
            hints.append(_ask_hint(f"--see {k}번째", "라벨에 「 — 」 가 있어 카드에서 두 줄로 갈린다", "쉼표로 바꾼다"))
        see_pairs.append((label, url))
    if not title:
        hints.append(_ask_hint("--title", "비었다", "무엇을 정하는지 한 줄로 적는다"))
    elif re.search(r"[—·]", title):
        hints.append(_ask_hint("--title", "「—」·「·」 가 있다 — 그 자리에서 제목이 끊긴다",
                               "쉼표로 바꾸거나 뒷부분을 --bg 로 옮긴다"))
    elif len(reg_head + title) > tracker._TITLE_MAX:
        hints.append(_ask_hint("--title", f"{len(reg_head + title)}자다(상한 {tracker._TITLE_MAX}자, 머리표 포함)",
                               "줄이고 나머지는 --bg 로 옮긴다"))
    if not bg:
        hints.append(_ask_hint("--bg", "없다", "왜 지금 묻는지를 한 줄 이상 적는다(줄마다 --bg 하나)"))
    for k, b in enumerate(bg, 1):
        if " — " in b:
            hints.append(_ask_hint(f"--bg {k}번째", "「 — 」 가 있어 카드에서 두 줄로 갈린다",
                                   "쉼표로 바꾸거나 --bg 를 둘로 나눈다"))
    if title and (h := _inner_hint("--title", title)):
        hints.append(h)
    if not see_pairs and not any(_BG_ADDR_RE.search(b) for b in bg):
        said = _SEE_WORD_RE.search(" ".join([title] + bg))
        if said:
            hints.append(_ask_hint("--see", f"제목·배경이 「{said.group(0)}」 을 말하는데 볼 길이 없다",
                                   f"사람이 볼 것을 결정 안에 둔다 — --see \"<라벨> {ASK_OPT_SEP} <주소|저장소 안 파일 절대경로>\""))
    pairs = []
    for k, o in enumerate(opts or [], 1):
        head, sep, res = (o or "").partition(ASK_OPT_SEP)
        head, res = " ".join(head.split()), " ".join(res.split())
        if not sep or not head or not res:
            hints.append(_ask_hint(f"--opt {k}번째", f"「<보기> {ASK_OPT_SEP} <고르면 생기는 일>」 꼴이 아니다",
                                   f"보기와 결과 사이에 「{ASK_OPT_SEP}」 를 둔다"))
        elif h := _inner_hint(f"--opt {k}번째", f"{head} {res}"):
            hints.append(h)
        pairs.append((head, res))
    if len(pairs) < 2:
        hints.append(_ask_hint("--opt", f"{len(pairs)}개다", "고를 보기를 둘 이상 준다"))
    if approve:
        pass                  # 권하는 보기도 까닭도 없다 — 사람이 고른다
    elif not (isinstance(pick, int) and 1 <= pick <= max(len(pairs), 1)):
        hints.append(_ask_hint("--pick", f"{pick} 은 보기 번호(1~{len(pairs)}) 밖이다", "권하는 보기 번호를 준다"))
    if approve:
        pass
    elif not why:
        hints.append(_ask_hint("--why", "비었다", "왜 그 보기를 권하는지 한 줄로 적는다"))
    elif wait and ")" in why:
        hints.append(_ask_hint("--why", "「)」 가 있다 — 「(권장, …)」 괄호가 거기서 닫힌다", "괄호를 빼거나 쉼표로 바꾼다"))
    elif wait and (h := _inner_hint("--why", why)):
        hints.append(h)       # 권하는 보기 끝 「(권장, <이유>)」 로 카드에 선다 — 보기와 같은 잣대
    metric = ""
    if register:
        size, spots = str(register.get("size") or "").upper(), register.get("spots")
        impact = " ".join(str(register.get("impact") or "").split())
        basis, rwhy = register.get("basis") or "", " ".join(str(register.get("why") or "").split())
        if size not in ("S", "M", "L"):
            hints.append(_ask_hint("--size", f"「{size}」", "S·M·L 중 하나다"))
        if not (isinstance(spots, int) and spots >= 1):
            hints.append(_ask_hint("--spots", f"「{spots}」", "고칠 자리(파일·함수) 수를 1 이상 정수로 준다"))
        if not impact:
            hints.append(_ask_hint("--impact", "비었다",
                                   "안 하면 무엇이 얼마나 자주 생기는지 적는다(예: 「보류 행이 있을 때마다 다음을 잘못 읽는다」)"))
        elif re.search(r"\((실측|추정)", impact) or " — " in impact or "·" in impact:
            hints.append(_ask_hint("--impact", "「(실측」·「(추정」·「 — 」·「·」 가 있어 수치 칸이 거기서 갈린다",
                                   "실측·추정은 --basis 로, 근거는 --evidence 로 옮기고 「·」 는 쉼표로 바꾼다"))
        if basis not in ("실측", "추정"):
            hints.append(_ask_hint("--basis", f"「{basis}」", "실측(로그·DB·재현으로 센 값) 또는 추정 중 하나다"))
        if ")" in rwhy:
            hints.append(_ask_hint("--evidence", "「)」 가 있다", "괄호를 빼거나 쉼표로 바꾼다"))
        metric = f"수치: 크기 {size} · 고칠 자리 {spots}곳 · 안 하면 {impact}({basis}{', ' + rwhy if rwhy else ''})"
    if hints:
        return "", hints
    lines = []
    for k, (head, res) in enumerate(pairs, 1):
        rec = f" (권장, {why})" if wait and k == pick else ""
        lines.append(f"{k}) {head} — {res}{rec}")
    tail = "기본값(답 없으면): 없음 — 기다린다" if wait else f"기본값(답 없으면): {pick} · {why}"
    segs = ([f"{GOAL_HEAD} {goal}"] if goal else []) + bg + [f"{SEE_HEAD} {lb} {u}" for lb, u in see_pairs]
    text = (f"{tracker.DECISION_PREFIX} {reg_head}{title} — " + " — ".join(segs + ([metric] if metric else []))
            + " — " + " ".join(lines) + f" · {tail}")
    hints = _ask_roundtrip(text, title=reg_head + title, bg=bg, pairs=pairs, pick=pick, wait=wait, metric=bool(metric),
                           goal=goal, see=see_pairs, approve=approve)
    return ("" if hints else text), hints


def compose_short(*, ask, bg=(), opts=(), goal="", see=()):
    """짧은 물음 → (`[결정 필요]` 한 줄, 고칠 말 목록) — `bin/issue-ask --short`(이슈 #20153). `opts` 는 보기 글 목록이고 `=>` 결과는
    있어도 되고 없어도 된다. 목적·볼 것·배경 칸과 되읽기 대조는 보통 결정과 같다."""
    hints = []
    ask = " ".join((ask or "").split())
    bg = [" ".join(b.split()) for b in (bg or []) if b and b.strip()]
    if not ask:
        hints.append(_ask_hint("--short", "비었다", "물음을 한 줄로 적는다"))
    elif re.search(r"[—·]", ask):
        hints.append(_ask_hint("--short", "「—」·「·」 가 있다 — 그 자리에서 끊긴다", "쉼표로 바꾸거나 뒷부분을 --bg 로 옮긴다"))
    elif len(ask) > tracker._TITLE_MAX:
        hints.append(_ask_hint("--short", f"{len(ask)}자다(상한 {tracker._TITLE_MAX}자)", "줄이고 나머지는 --bg 로 옮긴다"))
    elif h := _inner_hint("--short", ask):
        hints.append(h)
    for k, b in enumerate(bg, 1):
        if " — " in b:
            hints.append(_ask_hint(f"--bg {k}번째", "「 — 」 가 있어 카드에서 두 줄로 갈린다",
                                   "쉼표로 바꾸거나 --bg 를 둘로 나눈다"))
    pairs = []
    for k, o in enumerate(opts or (), 1):
        head, _sep, res = (o or "").partition(ASK_OPT_SEP)
        head, res = " ".join(head.split()), " ".join(res.split())
        if not head:
            hints.append(_ask_hint(f"--opt {k}번째", "비었다", "보기 글을 적는다"))
        elif h := _inner_hint(f"--opt {k}번째", f"{head} {res}"):
            hints.append(h)
        pairs.append((head, res))
    if len(pairs) == 1 or len(pairs) > SHORT_OPTS_MAX:
        hints.append(_ask_hint("--opt", f"{len(pairs)}개다", f"짧은 물음의 보기는 없거나 2~{SHORT_OPTS_MAX}개다"))
    see_pairs = []
    for k, sv in enumerate(see or (), 1):
        label, sep, url = (sv or "").partition(ASK_OPT_SEP)
        label, url = " ".join(label.split()), url.strip()
        if not (sep and label and SEE_URL_RE.match(url)) or " — " in label:
            hints.append(_ask_hint(f"--see {k}번째", f"「<라벨> {ASK_OPT_SEP} <주소>」 꼴이 아니다",
                                   "라벨에 「 — 」 를 쓰지 않고 http(s) 주소나 / 로 시작하는 관제소 경로를 준다"))
        see_pairs.append((label, url))
    if hints:
        return "", hints
    segs = [ask] + ([f"{GOAL_HEAD} {goal}"] if goal else []) + bg + [f"{SEE_HEAD} {lb} {u}" for lb, u in see_pairs]
    if pairs:
        segs.append(" ".join(f"{k}) {h}" + (f" — {r}" if r else "") for k, (h, r) in enumerate(pairs, 1)))
    text = f"{tracker.DECISION_PREFIX} " + " — ".join(segs) + f" · 기본값(답 없으면): {SHORT_NOTE}"
    hints = _ask_roundtrip(text, title=ask, bg=bg, pairs=pairs, pick=None, wait=True, metric=False, goal=goal, see=see_pairs,
                           title_flag="--short")
    return ("" if hints else text), hints


def _ask_roundtrip(text, *, title, bg, pairs, pick, wait, metric, goal="", see=(), title_flag="--title", approve=""):
    """조립한 줄을 화면 파서로 되읽어 입력과 다른 칸마다 힌트 한 줄 — 같으면 빈 목록. 검사기 거절도 여기서 미리 본다."""
    hints = [f"검사기: {p}" for p in lint_decision(text, approve=approve)]
    d = tracker.parse_decision(text)
    if d["title"] != title:
        hints.append(_ask_hint(title_flag, f"되읽으니 제목이 「{d['title']}」 다", "괄호 짝을 맞추거나 짧게 줄인다"))
    want = [f"{h} — {r}" if r else h for h, r in pairs]
    got = [_REC_RE.sub("", o).strip() for o in d["options"]]
    if got != want:
        bad = next((k for k, (a, b) in enumerate(zip(got, want), 1) if a != b), min(len(got), len(want)) + 1)
        hints.append(_ask_hint(f"--opt {bad}번째", f"되읽으니 보기가 {len(got)}개로 갈리고 글이 다르다(입력 {len(want)}개)",
                               "보기 글 속 「숫자)」·「기본값」 낱말을 바꾼다"))
    if not wait and d["default_opt"] != pick:
        hints.append(_ask_hint("--pick", f"되읽으니 기본값이 {d['default_opt']} 이다", "--why 에서 「·」·숫자 머리를 뺀다"))
    row = {"body": text, "title": d["title"], "options": json.dumps(d["options"], ensure_ascii=False),
           "default_opt": d["default_opt"], "default_note": d["default_note"]}
    m = decision_model(row)
    if bool(m["metrics"]) != metric:
        hints.append(_ask_hint("--impact", "되읽으니 수치 칸이 안 읽힌다", "--impact·--evidence 의 괄호를 뺀다"))
    if m["goal"] != goal:
        hints.append(_ask_hint("--goal", f"되읽으니 목적이 「{m['goal']}」 다", "한 문장으로 줄인다 — 「다. 」 뒤 문장은 --bg 로 옮긴다"))
    if m["see"] != list(see):
        hints.append(_ask_hint("--see", f"되읽으니 볼 것이 {len(m['see'])}개다(입력 {len(see)}개)",
                               "라벨에서 「다. 」·괄호를 빼고 주소에 빈칸을 두지 않는다"))
    got_bg = bg_lines(projects._plain(m["pre"]))
    bg = [projects._plain(b) for b in bg]     # 화면은 마크다운 표시를 벗긴 글을 그린다 — 같은 꼴끼리 댄다
    if got_bg != bg:
        bad = next((k for k, (a, b) in enumerate(zip(got_bg, bg), 1) if a != b), min(len(got_bg), len(bg)) + 1)
        hints.append(_ask_hint(f"--bg {bad}번째", f"되읽으니 배경이 {len(got_bg)}줄로 갈린다(입력 {len(bg)}줄)",
                               "한 --bg 에 문장 하나만 둔다 — 「다. 」 뒤 문장은 다음 --bg 로 옮긴다"))
    return hints
