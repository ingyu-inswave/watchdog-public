"""막혀 쉬는 세션이 무엇을 기다리나(이슈 #20698) — 대화 기록의 마지막 글로 물음, 다른 세션 기다림, 묻지 않고 멈춤을 가른다.

`claude agents` 와 잡 `state.json` 은 세 경우를 모두 `blocked` 라 적는다. 그 말만 믿으면 답할 것이 없는 세션도 「사람 입력을 기다린다」로
알린다. 세션 목록(`sessionlist.collect`), 대화 면(`sessionchat`), 대화 목록(`plainlist`), 폰 알림(`tick`)이 이 판정 하나를 읽는다. 열린 결정,
질문 카드, 권한 요청, 계정 한도는 부르는 쪽이 먼저 본다.

- **물음**: 마지막 글에 사람에게 바란 문장이 있다(`claude-plugin/lib/asktext.py` 의 `wanted`). 묻고 턴을 끝낸 뒤 옆 세션 글이나 배경 작업이
  깨워 다시 멈췄으면 앞 턴의 그 물음이다 — 그 사이 사람 글이 없으면 답을 못 받은 것이다.
- **다른 세션 기다림**: 물음이 없고, 기다린다는 문장이나 바로 앞 문장들이 상대 세션을 짚으며, 그 상대가 살아 있고, 말을 주고받은 지 `PEER_MAX_S` 가
  안 지났다. 상대가 「아직이다, 끝나면 알리겠다」고 답한 뒤에도 기다림은 이어지므로 답이 왔는지는 보지 않는다.
- 둘 다 아니면 묻지 않고 멈춘 것이다. 물음을 놓쳤을 수 있어 소리 없는 알림은 간다.
"""
import importlib.util
import os
import re
import time
from typing import NamedTuple

import transcript

PEER_MAX_S = 3600                # 이만큼 답이 없으면 사람이 봐야 한다. 안전 막이라 설정으로 빼지 않는다
_IN_RE = re.compile(r'<cross-session-message\b[^>]*?\bfrom="(?:uds:)?([^"]*)"[^>]*?\bfrom-name="([^"]*)"')
_REF_TAIL = re.compile(r"\s*\[[^\[\]]*\]\s*$")        # 보낼 때 이름 뒤에 붙기도 하는 ` [ref]`
_NUM = re.compile(r"#(\d+)")
_WAITS = re.compile(r"기다(?:리|립|린|려)|대기|(?:답|연락|줄|회신)이 오면")
# 이 낱말이 든 문장의 기다림은 상대 세션의 답이 아니다
_OTHER = re.compile(r"머지|push|배포|착지|결정|카드|subagent|리뷰")
_HUMAN = re.compile(r"사용자|사람|승인|여쭌|여쭤|물은|물어본")       # 기다리는 것이 사람이다 — 앞 문장에 옆 세션이 나와도 세션 기다림이 아니다
_ANSWER = re.compile(r"답(?:변|장)?(?:을|이)? ?(?:기다(?:리|립|린|려)|대기)")      # 누구의 답인지 안 적었다 — 짚은 세션이 없으면 사람이다
_CLEAR = re.compile(r"(?:하실|할|답하실|답할|답을 기다리는|기다리는) ?(?:일|것|물음|결정)[은이도]? ?없")      # 「지금 하실 일은 없습니다」
_REF_ISSUE = re.compile(r"^\W*blocked:.*결정.*/issues/(\d+)\s*$", re.M | re.I)


def _load():
    """물음 규칙은 멈춤 훅과 함께 쓰는 플러그인 `lib/` 에 있다(그 폴더를 sys.path 에 얹지 않는 까닭은 `worktree_archive._wtloss`)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude-plugin", "lib", "asktext.py")
    spec = importlib.util.spec_from_file_location("asktext", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


asktext = _load()


class Peer(NamedTuple):
    name: str
    sock: str
    at: float            # 마지막으로 말을 주고받은 때(epoch 초)


class Read(NamedTuple):
    want: object         # 사람에게 바란 문장, ""=물음이 없다, None=마지막 글을 못 읽었다
    peer: object         # 마지막 글이 기다린다고 짚은 상대(`Peer`), 없으면 None
    issue: object        # `blocked: 관제소 결정 답 대기 — …/issues/N` 이 가리킨 이슈 번호, 없으면 None


NONE = Read(None, None, None)


def say(rows):
    """턴을 끝낸 글 — 마지막 도구 호출이나 받은 글 뒤에 세션이 쓴 글 전부. 멈춤 훅의 `last_assistant_message` 와 같은 몫이다."""
    out = []
    for r in reversed(rows):
        if not transcript._wanted(r) or r.get("type") not in ("user", "assistant"):
            continue
        if r["type"] == "user":
            break
        out.append("\n".join(t for t in transcript._texts(r) if t.strip()))
        if transcript._blocks(r, "tool_use"):
            break
    return "\n\n".join(t for t in reversed(out) if t)


def last_peer(rows):
    """마지막으로 말을 주고받은 옆 세션. 보낸 글은 상대에게 닿은 것(`msg_id`)만 센다 — subagent 로 보낸 글에는 그 칸이 없다."""
    to, got = {}, None
    for r in rows:
        if not transcript._wanted(r):
            continue
        at = transcript._epoch(r.get("timestamp"))
        if r.get("type") == "assistant":
            for b in transcript._blocks(r, "tool_use"):
                if b.get("name") == "SendMessage":
                    to[b.get("id")] = str((b.get("input") or {}).get("to") or "")
            continue
        res = r.get("toolUseResult")
        if isinstance(res, dict) and res.get("success") and res.get("msg_id"):
            who = next((to[b.get("tool_use_id")] for b in transcript._blocks(r, "tool_result") if to.get(b.get("tool_use_id"))), "")
            if who and at is not None:
                sock = who[4:] if who.startswith("uds:") else ""
                got = Peer("" if sock else _REF_TAIL.sub("", who), sock, at)
            continue
        texts = transcript._texts(r) if r.get("type") == "user" else [str((r.get("attachment") or {}).get("prompt") or "")]
        m = next((m for m in map(_IN_RE.search, texts) if m), None)
        if m and at is not None:
            got = Peer(m.group(2), m.group(1), at)
    return got


def _names(text, peer):
    """글이 그 상대를 짚었나 — 이름의 이슈 번호나 이름 앞머리, 이름을 모르면 「세션」이라는 말."""
    num = _NUM.search(peer.name)
    if num:
        return re.search(rf"#{num.group(1)}(?!\d)", text) is not None
    return peer.name[:12] in text if peer.name else "세션" in text


def _peer(text, rows):
    """기다린다는 문장이나 그 앞 두 문장이 옆 세션을 짚었으면 그 `Peer`(누구의 답인지 안 적은 「답을 기다립니다」는 바로 앞 문장까지다).
    이름과 기다림이 글의 딴 곳에 따로 나온 것은 아니다 — 사람 답을 기다리는 세션이 「내가 할 일은 없다」로 숨는다."""
    before, hits = [], []
    for line in text.splitlines():
        if line.lstrip().startswith(">"):
            continue
        for s in asktext._SENT.split(line):
            bare = asktext._QUOTED.sub("", s)
            if _WAITS.search(bare) and not _OTHER.search(bare) and not _HUMAN.search(bare):
                hits.append(" ".join(before[-1 if _ANSWER.search(bare) else -2:] + [s]))
            if s.strip():
                before.append(s)
    peer = last_peer(rows) if hits else None
    return peer if peer is not None and any(_names(h, peer) for h in hits) else None


def _unanswered(text, rows):
    """앞 턴이 묻고 끝났는데 그 뒤로 사람 글이 없으면 그 물음 — 옆 세션 글이나 배경 작업 알림만 온 것이다. 물음 문장만 본다(부탁까지
    보면 카드로 답한 것이 되살아난다). 그 턴에 결정 카드를 올렸으면 그 카드가 답할 자리이고, 지금 글이 답할 것이 없다고 하면 끝난 것이다."""
    if _CLEAR.search(text):
        return ""
    ts = transcript.turns(rows)
    for tn, was in zip(reversed(ts), reversed(ts[:-1])):
        if any(e["t"] in ("prompt", "mine") or e["t"] == "other" and e["who"] != "peer" for e in tn["entries"]):
            return ""
        want = asktext.wanted(was["last_say"]) if was["end"] and not was["end"].get("why") else ""
        if asktext.asks(want):
            carded = any(e["t"] == "tool" and "issue-ask" in str(e["input"].get("command") or "") for e in was["entries"])
            return "" if carded else want
    return ""


def read(rows):
    """줄 → `Read`. 줄이 없으면 못 읽은 것(`NONE`)이고, 줄은 있는데 턴을 끝낸 글이 없으면 물음이 없는 것이다."""
    if not rows:
        return NONE
    text = say(rows)
    if not text.strip():
        return Read("", None, None)
    m = _REF_ISSUE.search(text)
    want, issue = asktext.wanted(text) or _unanswered(text, rows), int(m.group(1)) if m else None
    peer = None if want else _peer(text, rows)
    if not want and peer is None:
        want = next((s for s in asktext._sentences(text) if _ANSWER.search(s) and not asktext._CARD.search(s) and not _OTHER.search(s)
                     and not _CLEAR.search(s) and not asktext._NOTHING.search(s) and "세션" not in s and "회신" not in s), "")
    return Read(want, peer, issue)


_MEMO = {}                       # 기록 자리 → ((mtime_ns, 크기), Read). 답은 줄만 보고 정해진다
_MEMO_MAX = 512


def of_path(path):
    """기록 파일의 `Read` — 안 바뀐 기록은 다시 열지 않는다. 없거나 못 읽으면 `NONE`(기억하지 않는다)."""
    try:
        st = os.stat(path) if path else None
    except OSError:
        st = None
    if st is None:
        return NONE
    key = (st.st_mtime_ns, st.st_size)
    hit = _MEMO.get(path)
    if hit and hit[0] == key:
        return hit[1]
    rows = transcript.tail_rows(path)
    if not rows:
        return NONE
    if len(_MEMO) >= _MEMO_MAX:
        _MEMO.clear()
    got = read(rows)
    _MEMO[path] = (key, got)
    return got


def asks(got):
    """글로 물었나(부탁이나 할 일이 아니라 물음 문장) — 머지나 push 를 기다리는 세션도 이것이 있으면 사람 차례다."""
    return asktext.asks(got.want)


def peer_wait(peer, registry, now=None):
    """그 상대를 아직 기다려도 되면 `machinewait.Wait("peer", …)`, 아니면 None(사람 몫). `registry` 는 `sessguard.registry_rows` 의 행 —
    못 읽었으면(None) 상대가 사는지 모르니 사람 몫이다. `now` 는 epoch 초."""
    if peer is None or registry is None or (time.time() if now is None else now) - peer.at > PEER_MAX_S:
        return None
    row = next((r for r in registry if (peer.sock and r.get("sock") == peer.sock) or (peer.name and r.get("name") == peer.name)), None)
    if row is None:
        return None
    import machinewait      # 함수 안 — 트래커를 싣는다. 글만 읽는 자리(`sessfacts`)는 트래커 없는 PC 에서도 돈다
    num = _NUM.search(peer.name or row.get("name") or "")
    return machinewait.Wait("peer", (int(num.group(1)),) if num else ())
