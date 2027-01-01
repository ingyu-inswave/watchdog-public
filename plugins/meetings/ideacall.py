"""끝난 아이디어 통화를 아이디어 항목으로 남기고 정리한다(이슈 #20896) — 제공자 `idea_call`. 부르는 쪽은 `plugins/call` 이고 두
플러그인은 이 자리로만 만난다. 계약은 `plugin_registry.PROVIDER_SLOTS` 의 주석에 있다. 오간 말은 로그와 예외 글에 싣지 않는다."""
import hashlib
import re
import time

import ideabatch
import ideafrom
import thoughts
import thoughts_work
import tidy

MINE_MIN = 50       # 사람이 이보다 적게 말한 통화는 남기기만 한다 — 정리할 거리가 없다
FOUND_MAX, NEAR = 3, 200        # `search` 가 내는 수와 발췌의 길이


def _rid(key):
    return hashlib.sha256(f"call:{key}".encode()).hexdigest()[:32]


def _text(lines):
    """`(text.txt 에 적을 글, 사람의 말이 있나)`. 한 말이 한 줄이어야 줄머리로 사람을 가린다."""
    said = [(ln["who"], " ".join(ln["text"].split())) for ln in lines]
    said = [(who, text) for who, text in said if text]
    return "\n".join(thoughts.SAID[who] + text for who, text in said), any(who == "me" for who, _text in said)


def _near(text, at):
    """`at` 둘레의 발췌. 낱말 사이에서만 자른다 — 거르기는 받는 쪽이 이 뒤에 하니, 반 토막 난 비밀값은 못 알아본다."""
    lo, hi = max(0, at - NEAR // 3), at - NEAR // 3 + NEAR
    while lo and not text[lo - 1].isspace():
        lo -= 1
    while hi < len(text) and not text[hi].isspace():
        hi += 1
    return ("…" if lo else "") + " ".join(text[lo:hi].split()) + ("…" if hi < len(text) else "")


def _like(word):
    """낱말 하나를 글에서 찾는 꼴. 받침 없이 끝난 낱말은 받침이 붙은 것도 맞다 — 찾는 쪽은 「회의 줄이」로 적고 말한 사람은 「회의를 줄인다」라고 했다."""
    last = ord(word[-1])
    if len(word) > 1 and 0xAC00 <= last <= 0xD7A3 and (last - 0xAC00) % 28 == 0:
        return re.compile(f"{re.escape(word[:-1])}[{word[-1]}-{chr(last + 27)}]")
    return re.compile(re.escape(word))


class Door:
    least = MINE_MIN        # 통화 방이 끝내는 말과 화면의 글을 이것으로 가른다

    @staticmethod
    def reads():
        """정리할 글을 누가 읽을지 아나. 모르면 화면이 「끝나면 남기기만 한다」라고 말하니 저절로 정리하지 않는다."""
        return tidy.reader().get("kind") != "none"

    @staticmethod
    def seed(ref):
        return ideafrom.seed(ref)

    @staticmethod
    def search(words):
        """`words` 는 「회의 줄이 / 미팅 시간」처럼 「/」로 나눈 글귀들. 한 글귀의 낱말이 모두 들었거나 글귀를 통틀어 낱말이 둘 넘게 든 녹음과 통화를
        낸다 — 같은 것을 딴 낱말로 말했을 때 한 글귀가 통째로 맞는 일은 드물다. 글귀가 통째로 든 것, 낱말이 많이 든 것, 새것 차례다. 정리된 것은 그
        메모가 검색 색인에 있어 뺀다. 상대의 말에 든 것도 친다 — 그 이야기를 한 통화다."""
        ways = [way for x in words.lower().split("/") if (way := x.split())]
        like = {w: _like(w) for way in ways for w in way}
        states, got = thoughts_work.States(), []
        for item in thoughts.all_items() if ways else ():
            call, said = thoughts.is_call(item), [("me", item["text"].strip())]
            if call:
                said = thoughts.turns(item["text"])
            text = "\n".join(words for _who, words in said)
            low = text.lower()
            at = {w: m.start() for w, rx in like.items() if (m := rx.search(low))}
            whole, many = any(all(w in at for w in way) for way in ways), sum(len(w) > 1 for w in at)
            if not whole and many < 2 or any((states.get(m["mid"]) or {}).get("state") == "done" for m in item["memos"]):
                continue
            got.append((not whole, -many, len(got), item, call, said, text, min(at.values())))
        out = []
        for *_rank, item, call, said, text, at in sorted(got, key=lambda g: g[:3])[:FOUND_MAX]:
            t = time.localtime(item["at"])      # 날짜로 적는다 — 이 제목은 통화에 남아 며칠 뒤에도 읽힌다
            head = tidy.name_of(next((words for who, words in said if who == "me"), ""))
            out.append({"title": f"{head} · {t.tm_mon}/{t.tm_mday} {thoughts_work.hm(item['at'])} {'통화' if call else '녹음'}",
                        "text": _near(text, at),
                        "href": f"/thoughts/call/{item['id']}" if call else f"/thoughts#{item['id']}"})
        return out

    @staticmethod
    def keep(call):
        text, mine = _text(call["lines"])
        return thoughts.make_call(_rid(call["key"]), call, text) if mine else ""

    @staticmethod
    def amend(rid, lines, whole=False):
        text, mine = _text(lines)
        return mine and thoughts.amend_call(rid, text, whole)

    @staticmethod
    def tidy(rid):
        meta = thoughts.load_meta(rid)
        if meta is None or not thoughts.is_call(meta):
            return {"why": "gone", "say": "그 통화가 남아 있지 않다"}
        if meta["memos"]:           # 다시 듣는 2분 사이에 사람이 먼저 정리를 눌렀다. 저절로 하는 정리가 둘째 벌을 만들지 않는다
            return {"mid": meta["memos"][-1]["mid"]}
        view = thoughts_work.book()
        if ideabatch.of([rid]) or view and view.issues_of(rid):     # 받아쓴 그대로 만들면 메모가 없다
            return {"why": "made", "say": "이미 이슈로 만들려고 골랐다"}
        if meta["mine"] < MINE_MIN:
            return {"why": "short", "say": "한 말이 짧아 정리하지 않고 남겼다"}
        who = tidy.reader()         # 통화가 끝난 지금의 계정이다. 거는 사이에 바꿨으면 걸기 전에 보인 것과 다르다
        if who.get("kind") == "none":
            thoughts.unread(rid)
            return {"why": "unread", "say": "읽을 계정을 몰라 정리하지 않고 남겼다"}
        try:
            return {"mid": ideafrom.start([rid], who["key"], once=f"call-{rid}")}
        except tidy.NoTidy as e:
            gone = e.word == "gone" and rid in e.extra.get("ids", [rid])        # 이어 온 것만 그새 없어졌으면 이 통화는 남아 있다
            if not gone:
                thoughts.untidied(rid, e.message)
            return {"why": "gone" if gone else "launch", "say": e.message}
