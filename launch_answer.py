"""보통 결정 카드의 사람 답으로 「위임대기」 이슈를 띄워도 되나(이슈 #20724).

세션이 `issue-launch <번호> --decision <이슈>.<순번>` 으로 어느 결정의 답인지 대면 관제소가 여기서 확인한다. 띄우기 승인 카드
(`issue-ask --approve launch`, 이슈 #20693)로 물었으면 승인이 이미 적혀 있어 이 길이 필요 없다. 확인은 셋이다.

- 사람 답인가(`by_person`). `answered_by` 로는 못 가른다 — 세션이 `issue-answer` 를 플래그 없이 쳐도 `user` 다. 답을 저장한 요청이
  남긴 로그 줄의 출처 칸을 본다. 줄의 글은 고칠 수 있어 「사람 것이다」의 근거로 안 쓴다.
- 이 이슈를 물었나(`_asked`). 제목의 번호는 「#20666 을 띄울까」처럼 띄울 것으로 적힌 것만 친다 — 「#20666 만 빼고」, 「#20666 이 끝나면」의
  번호와 배경에만 있는 번호는 물은 것이 아니다. 그 답 뒤에 같은 이슈를 띄울지 다시 답했으면 옛 답은 안 받는다(`_newer`).
- 띄우라는 답인가. 보기 답은 정해진 꼴(`_OPT_RE`)만 받는다 — 금지 낱말로 거르면 「띄우기는 다음 주에」가 샌다. 보기에 딸린 설명이
  정해진 꼴(`_EFFECT_RE`)이 아니거나 사람이 글로 답했으면 기계가 뜻을 확정하지 못하므로, 안 띄우거나 미루는 말이 섞이면 거절하고
  나머지는 세션이 읽은 뜻을 받아 답 원문과 나란히 적는다. 묶음 답은 어느 물음의 답인지 못 갈라 안 받는다.

모르면 거절한다. 거절돼도 승인 카드로 다시 물으면 되지만, 잘못 띄운 세션은 되돌리지 못한다. 쓰기는 `launchmode` 몫이다.
"""
import re

import launchmode
import tracker

READING_MAX = 200

_ADDR_RE = re.compile(r"#?(\d{1,12})\.(\d{1,6})")
_NUM_RE = re.compile(r"(?<![\w/#.])#(\d{1,12})(?![\w.]*\d)")
_ONE_ROUTE_RE = re.compile(r"POST /decisions/(\d{1,12})/answer")
_MANY_ROUTE_RE = re.compile(r"POST /issues/\d{1,12}/decisions/(answers|accept-proposals)")
_ALL_LINE = "[모두 제안대로] "
PHONE_SRC = "폰 알림 답 "              # 폰 알림에서 누른 답의 출처 — 뒤에 결정 번호(`phoneanswer._save`, 이슈 #20790)
PHONE_RE = re.compile(PHONE_SRC + r"(\d{1,12})")

_N = r"#\d{1,12}"
_WHEN = r"(?:지금 바로|지금|바로|이대로|곧바로|따로|먼저|다시)"
_LIST = rf"{_N}(?:(?:, ?| ?· ?|와 |과 | 와 | 과 ){_N})*"
_ALL = {"둘 다": 2, "셋 다": 3, "넷 다": 4, "다섯 다": 5, "모두": 0, "전부": 0}
_OPT_MAX = 120                        # 보기 머리 길이 — 넘으면 정해진 꼴이 아니다
_OPT_RE = re.compile(
    rf"(?:(?:네|예|응),? )?(?:{_WHEN} )*(?:(?P<all>{'|'.join(_ALL)}) |(?P<nums>{_LIST}) ?(?:만|을|를)? )?"
    rf"(?:{_WHEN} )*(?:띄운다|띄웁니다|띄워도 된다|띄워라|띄워 ?줘|띄워 ?주세요|띄워 달라)")
_ASK_RE = re.compile(rf"(?P<nums>{_LIST})(?: ?\([^()]*\))? ?(?:이슈)? ?(?:을|를|만|도)? ?(?:{_WHEN} |둘 다 |셋 다 |모두 |전부 )*"
                     r"띄(?:울까|울지|워도 (?:될|되)|울래|우나|웁니까)")
_REC_RE = re.compile(r"\s*\((?:권장|권함|추천)[^()]*\)\s*$")
# 보기의 「고르면 생기는 일」이 이 꼴이면 읽은 뜻을 안 받아도 된다
_EFFECT_RE = re.compile(rf"(?:{_WHEN} )*(?:세션(?: ?(?:하나|둘|셋|넷))?(?:이|가)? ?)(?:{_WHEN} )*(?:뜬다|뜹니다|시작한다)")
# 때와 조건을 다는 말 — 제목이나 고른 보기 어디에 있어도(권장 이유까지) 「지금 띄운다」가 아니라고 본다
_LATER_RE = re.compile(
    r"(?<![화측반정도전표장단])면(?=[ ,])|뒤|(?:이|직|그|한|은|된|난) ?후|후에|다음|나중|아직|보류|내일|모레|글피|밤|새벽|아침|점심|저녁|주말|요일|\d ?시(?![가-힣])|\d ?시에"
    r"|예약|사람이|직접|때(?!문)|까지|대신|취소|미루|미룬|미뤄|빼고|빼면|제외|말고|두고|끝나|(?:안|못) ?(?:띄|뜬|뜨)|(?:띄우|뜨)지|띄울 필요")
_LAUNCH_RE = re.compile(r"띄[우울운움워웠웁]|발사")
# 글 답에 섞이면 거절하는 말. 넓게 잡는다 — 헛거절은 승인 카드 한 장이고 헛통과는 사람이 안 바란 세션이다
_NOT_RE = re.compile(
    r"(?:안|못) ?(?:띄|돼|된|되|해|할|한)|않|띄우지|필요(?:는|가)? ?없|말고|말아|말자|마라|마세요|지 ?(?:마|말)(?=$|[\s.,!~])"
    r"|아직|나중|보류|취소|멈[추춰]|중단|그만|기다|아니|아냐|ㄴㄴ|노노|싫|이미|내가|제가|직접 띄[울운우]|둬|둔다|둡|두고|두자|두지|둘게"
    r"|미루|미룬|미뤄|빼|제외|대신|뒤|후에|다음|내일|모레|주말|요일|밤에|새벽|아침|저녁|끝나|닫히|닫으|머지되|\d ?시에|때(?!문)")
_ALL_TEXT_RE = re.compile(r"둘 ?다|셋 ?다|넷 ?다|다섯 ?다|모두|전부|다 띄")


def numbers(text):
    """글이 대는 이슈 번호(`#20666`) — 겹친 것은 하나."""
    return list(dict.fromkeys(int(n) for n in _NUM_RE.findall(text or "")))


def _find(conn, addr):
    m = _ADDR_RE.fullmatch((addr or "").strip())
    if not m:
        return None, f"--decision 은 <이슈>.<순번> 꼴이다(받은 값 {addr!r})"
    if len(m[1]) > 12:
        return None, "없는 결정이다"
    home = launchmode._live(conn, int(m[1]))
    d = next((dict(d) for d in tracker.decisions(conn, home) if d["seq"] == int(m[2])), None)
    return (d, "") if d else (None, f"없는 결정이다: {m[1]}.{m[2]}")


def by_person(conn, d):
    """결정 `d` 의 지금 답을 사람이 관제소 화면에서 했나.

    답을 저장한 시각부터의 로그 가운데 이 결정의 답 줄을 찾아 마지막 것의 출처를 본다 — 답 라우트로 온 `web` 이고 세션 칸이 비었어야
    한다. 폰 알림에서 누른 답은 라우트 자리에 `폰 알림 답 <번호>` 가 온다(이슈 #20790). 세션이 `bin/console post` 로 넣은 답은 `decisions._answer_log` 가 출처를 `session` 으로 적는다. 줄이 없으면 아니라고 본다. 다른 PC 에서
    받은 줄도 출처를 그대로 들고 와 같은 잣대로 본다(그 PC 의 관제소가 이 변경 전이면 세션이 넣은 답을 못 가른다).
    여러 건 답의 줄은 결정 번호가 없어 제목으로 찾으므로, 같은 이슈에 제목이 같은 결정이 또 있으면 안 친다."""
    if d["state"] != "answered" or d["answered_by"] != "user" or not d["answered_at"]:
        return False
    last, twin = None, sum(x["title"] == d["title"] for x in tracker.decisions(conn, d["issue_id"])) > 1
    for r in conn.execute("SELECT text, src_kind, src_detail, src_session FROM issue_log WHERE issue_id=? AND at>=? ORDER BY id",
                          (d["issue_id"], d["answered_at"])):
        text, route = r["text"] or "", r["src_detail"] or ""
        one, many = _ONE_ROUTE_RE.fullmatch(route) or PHONE_RE.fullmatch(route), _MANY_ROUTE_RE.fullmatch(route)
        if text.startswith(_ALL_LINE):
            mine = f"{d['issue_id']}.{d['seq']}" in text.replace("·", " ").split()
        elif text.startswith("[결정] "):
            mine = (launchmode._current(conn, int(one[1])) == d["id"] if one
                    else text.startswith(f"[결정] {d['title']} → "))
        else:
            continue
        if mine:
            last = bool((one or (many and (not twin or text.startswith(_ALL_LINE)))) and r["src_kind"] == "web" and not r["src_session"])
    return bool(last)


def _split(d):
    """답 → (고른 보기 글 또는 "", 사람이 적은 글 또는 ""). 붙은 그림·파일의 꼬리는 뗀다 — 그 번호(`#57`)가 이슈 번호로 읽힌다."""
    import decisions  # 함수 안 — decisions 가 큰 화면 모듈이라 띄울 때만 싣는다
    words = decisions._cut_tail(d["answer"] or "")[0].strip()
    opts, k = tracker.decision_options(d), d["answer_opt"]
    if not k or not 1 <= k <= len(opts):
        return "", words
    pick = opts[k - 1].strip()
    return pick, "" if words in (pick, f"{k}) {pick}") else words


def _asked(title):
    """제목이 띄울지 묻는 번호 → (번호들, 까닭). 번호는 있는데 띄울 것으로 적힌 꼴이 아니면 까닭이 선다."""
    if hit := _LATER_RE.search(title):
        return [], f"제목에 때나 조건을 다는 말이 있다(「{hit[0]}」)"
    found = [m["nums"] for m in _ASK_RE.finditer(title)]
    if len(found) > 1 or (not found and numbers(title)):
        return [], "제목이 「#<번호> 을 띄울까」 꼴이 아니라 어느 이슈를 띄울지 확정하지 못한다"
    return numbers(found[0]) if found else [], ""


def _newer(conn, d, iid):
    """결정 `d` 의 답과 같은 때나 그 뒤에 `iid` 를 띄울지 답한 다른 결정의 주소, 없으면 "" — 사람이 뜻을 바꿨을 수 있다.
    세션이 스스로 정한 것(`session-decided`)은 사람의 뜻이 아니라 안 본다(이슈 #20836)."""
    for r in conn.execute("SELECT d.id, d.issue_id, d.seq, d.title, a.kind, a.branch FROM issue_decision d LEFT JOIN launch_ask a ON a.did=d.id"
                          " WHERE d.state='answered' AND d.answered_at>=? AND d.id<>? AND COALESCE(d.answered_by,'')<>'session-decided'"
                          " ORDER BY d.answered_at DESC", (d["answered_at"], d["id"])):
        ns = launchmode.launch_numbers(r["branch"]) if r["kind"] == "launch" else numbers(r["title"]) if _LAUNCH_RE.search(r["title"]) else []
        if iid in (launchmode._live(conn, n) for n in ns):
            return f"{r['issue_id']}.{r['seq']}"
    return ""


def _is_bundle(d):
    import decisions  # 함수 안 — `_split` 과 같다
    return decisions.parse_bundle(d) is not None


def _pick_why(pick, asked, iid, live):
    """고른 보기가 이 이슈를 띄우라는 정해진 꼴이 아니면 까닭."""
    head = _REC_RE.sub("", pick.partition(" — ")[0]).strip().rstrip(".")
    m = _OPT_RE.fullmatch(head) if len(head) <= _OPT_MAX else None
    if not m:
        return f"고른 보기 「{head[:80]}」 이 띄우라는 정해진 꼴(「띄운다」·「둘 다 띄운다」·「#{iid}만 띄운다」)이 아니다"
    if hit := _LATER_RE.search(pick):
        return f"고른 보기에 때나 조건을 다는 말이 있다(「{hit[0]}」)"
    named = live(numbers(m["nums"] or ""))
    if named:
        return "" if iid in named else f"고른 보기는 {launchmode._named(named)} 만 띄우라고 했다"
    if not asked:
        return "어느 이슈를 띄울지 제목에도 고른 보기에도 없다"
    if m["all"]:
        n = _ALL[m["all"]]
        return "" if n in (0, len(asked)) else f"「{m['all']}」 라고 했는데 제목이 댄 이슈는 {len(asked)}개다"
    return "" if len(asked) == 1 else f"제목이 {launchmode._named(asked)} 을 물었는데 답이 어느 것인지 말하지 않는다"


def _effect(pick):
    """고른 보기에 딸린 설명 가운데 정해진 꼴이 아니라 세션이 읽은 뜻을 받아야 하는 것 — 없으면 ""."""
    rest = _REC_RE.sub("", pick.partition(" — ")[2]).strip().rstrip(".")
    return "" if _EFFECT_RE.fullmatch(rest) else rest


def _words_why(words, asked, iid, live, title, picked):
    """사람이 글로 적은 답이 거절할 답이면 까닭. `picked` 는 정해진 꼴의 보기도 함께 골랐나(어느 이슈인지는 거기서 정해졌다)."""
    if hit := _NOT_RE.search(words):
        return f"사람이 적은 답에 안 띄우거나 미루는 말로 읽히는 말이 있다(「{hit[0]}」)"
    named = live(numbers(words))
    if picked:
        return "" if not named or iid in named else f"사람이 적은 답은 {launchmode._named(named)} 을 말한다"
    if not (_LAUNCH_RE.search(title) or _LAUNCH_RE.search(words)):
        return "제목도 답도 띄우기를 말하지 않는다"
    if len(asked) == 1:
        return ""
    if not asked:
        return "" if iid in named else "어느 이슈를 띄울지 제목에도 답에도 없다"
    if iid in named or (not named and _ALL_TEXT_RE.search(words)):
        return ""
    return f"제목이 {launchmode._named(asked)} 을 물었는데 답이 #{iid} 를 말하지 않는다"


def check(conn, row, addr, reading=""):
    """결정 `addr` 의 답으로 이슈 `row` 를 띄워도 되나 → (결정 번호, 기록할 글, 거절 까닭). 까닭이 비어야 띄운다. 쓰지 않는다."""
    d, why = _find(conn, addr)
    if why:
        return None, "", why
    iid, at = row["id"], f"{d['issue_id']}.{d['seq']}"
    if d["state"] != "answered":
        return None, "", f"결정 {at} 에 아직 답이 없다" if d["state"] == "open" else f"결정 {at} 은 답 없이 닫혔거나 옮겨 갔다"
    if not by_person(conn, d):
        return None, "", f"결정 {at} 의 답은 사람이 관제소 화면에서 한 것으로 확인되지 않는다"
    if d["answered_at"] < (row["created"] or ""):
        return None, "", f"결정 {at} 의 답은 #{iid} 이 생기기 전 것이다"
    if any((s["created"] or "") >= d["answered_at"] for s in tracker.sessions_for(conn, iid)):
        return None, "", f"결정 {at} 의 답 뒤에 #{iid} 이 이미 한 번 떴다 — 답 하나로 한 번만 띄운다"

    def live(ns):
        return list(dict.fromkeys(launchmode._live(conn, n) for n in ns))
    asked, why = _asked(d["title"])
    if why:
        return None, "", f"결정 {at}: {why}"
    asked = live(asked)
    if asked and iid not in asked:
        return None, "", f"결정 {at} 은 {launchmode._named(asked)} 을 물었다 — #{iid} 은 묻지 않았다"
    if newer := _newer(conn, d, iid):
        return None, "", f"결정 {at} 의 답 뒤에 {newer} 에서 #{iid} 을 다시 답했다 — 마지막 답을 댄다"
    pick, words = _split(d)
    if not pick and not words:
        return None, "", f"결정 {at} 의 답에 글이 없다"
    if not pick and _is_bundle(d):
        return None, "", f"결정 {at} 은 물음 여럿을 묶은 카드라 어느 물음의 답인지 가르지 못한다"
    if pick and (why := _pick_why(pick, asked, iid, live)):
        return None, "", f"결정 {at}: {why}"
    note = f"답 「{_short(' / '.join(x for x in (pick, words) if x))}」"
    if words and (why := _words_why(words, asked, iid, live, d["title"], bool(pick))):
        return None, "", f"결정 {at}: {why}"
    if unsure := words or _effect(pick):
        reading = " ".join((reading or "").split())
        if not reading:
            return None, "", (f"결정 {at} 의 답에 기계가 확정하지 못하는 글이 있다(「{_short(unsure)}」) — 그 답을 어떻게 읽었는지 --reading \"<읽은 뜻>\" 으로 함께 준다. "
                              "답 원문과 나란히 기록된다")
        if len(reading) > READING_MAX:
            return None, "", f"--reading 은 {READING_MAX}자까지다(받은 {len(reading)}자)"
        if hit := _NOT_RE.search(reading):
            return None, "", f"읽은 뜻이 띄우라는 것이 아니다(「{hit[0]}」)"
        note += f", 세션이 읽은 뜻 「{reading}」"
    return d["id"], note, ""


def _short(text, n=300):
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n - 1] + "…"
