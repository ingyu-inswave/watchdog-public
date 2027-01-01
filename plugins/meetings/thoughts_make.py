"""「아이디어」 목록이 묶음(`ideabatch`)에서 읽는 것(이슈 #20897 판 2, `specs/2027-01-01-ideas-batch-20897-design.md` 4.1·4.7) — 녹음과 주제가 어느
묶음에 들었나, 글만 써지고 이슈가 없나, 고르면 몇 건이 되나. 한 화면이 `Look` 하나를 쓰고, 그리는 것은 `thoughts_page`·`thoughts_work` 다.

화면은 누르기 전에 건수를 말한다. 그 수가 `ideabatch.start` 의 것과 같으려면 화면도 서버가 아는 셋을 알아야 한다: 이미 그 녹음의 이슈가
있나(`data-own="x"`), 그 녹음 하나의 글이 이미 있나(`data-own="<uid>"`), 같은 것을 고른 안 끝난 묶음이 있나(`data-jobs`). 세는 쪽은
`web/pickmake.js` 의 `wdPick.count` 이고 시험이 둘을 견준다. 글은 로그와 예외 글에 싣지 않는다."""
import json
import time

import ideabatch
import ideamake
import meetings
import memos
import memounits
import thoughtclean
import thoughts_work
import tidy
import ui
import went

CSS = meetings._web("pickmake.css")
JS = meetings._web("pickmake.js")
WRITE, OPEN = "이슈 글 쓰기", "살펴보고 만들기"
_SAID = {"write": ("hourglass_top", "이슈 글 쓰는 중", " run"), "ready": ("sticky_note_2", "이슈 글 다 씀", ""), "making": ("hourglass_top", "이슈를 만드는 중", " run"),
         "lost": ("warning_amber", "이슈 글을 못 썼다", " bad"), "err": ("warning_amber", "이슈를 못 만들었다", " bad")}


class Look:
    """한 화면이 보는 묶음들. `view` 는 `thoughts_work.book()`(못 읽었으면 None), `memos_` 는 `thoughts_work.tidied` 의 답이다."""

    def __init__(self, view, states, memos_=None):
        self.view, self.states = view, states
        self.plain = tidy.setting("thoughts.issue_text") == "raw"
        self.every = [self._fit(b) for b in ideabatch._every()]
        self.at = {}                    # 녹음이나 주제 → (묶음, 건) — 가장 최근 것
        for b in self.every:
            rest = ideabatch.left(b)
            if rest:
                states.jobs[b["id"]] = len(rest)
            for it in rest:
                for i in (*it["rids"], *it["tops"], *it["uids"]):
                    self.at.setdefault(i, (b, it))
        self._run, self._own = {}, {}
        self.texts = {}                 # 녹음 → 그 녹음의 이슈 글마다 갈 곳이 정해졌나
        for m in thoughts_work.tidied(view, states) if memos_ is None else memos_:
            if m.meta.get("one") or m.meta.get("each"):
                for u in (u for u in m.units if u.kind != "todo"):
                    for rid in went.rids(m.meta, u):
                        self.texts.setdefault(rid, []).append(bool(m.state.get(u.key)))

    def _fit(self, b):
        """써진 글을 옮기고 다른 길로 생긴 이슈를 적어 지금으로 맞춘 묶음. 진 세션은 알린 뒤에 거둔다(`ideabatch._pending`)."""
        if self.view is None or not (ideabatch._pending(b, self.states.get) or any(ideabatch._filed(self.view, it) for it in ideabatch.left(b))) \
                or ideabatch.running(b["id"]):
            return b
        return ideabatch.refresh(b["id"], self.view) or b

    # ── 남은 일인가 ──

    def tidied(self, item):
        """「정리 안 한 것」에서 빠지나(설계서 4.7) — 주제로 나눈 정리가 됐거나, 그 녹음의 이슈가 있거나, 이슈 글이 모두 갈 곳을 찾았다. 글만 써진 것은 남은 일이다.
        주제에서 나온 이슈만 있으면 남은 주제가 없을 때만 빠진다 — 그 메모를 지운 뒤에도 남은 일은 목록에 서야 한다(`thoughtclean` 의 잣대)."""
        if item["kind"] != "text":
            return item["tidied"]
        texts = self.texts.get(item["id"])
        return bool(any(m["state"] == "done" and not (m["one"] or m["each"]) for m in item["memos"]) or item["issues"] and self._settled(item)
                    or self.view and any(self.view.whole(m["mid"]) for m in item["memos"]) or texts and all(texts))

    def _settled(self, item):
        """이슈가 있는 녹음에 남은 일이 없나."""
        return bool(self.view.solo(item["id"])) or not thoughtclean._Look(self.view, self.states).standing(item)

    def own(self, item):
        """그 녹음 하나의 글이 이미 있으면 그 주제의 uid(`ideabatch._own` 이 쓸 글), 없으면 빈 글."""
        rid = item["id"]
        if rid not in self._own:
            found = None
            if self.view and item["id"] in self.texts:
                found, _edited = ideabatch._own(self.view, rid, self.every)
            self._own[rid] = memounits.uid(found[0], found[2].key) if found else ""
        return self._own[rid]

    def code(self, item):
        """건수를 셀 때 화면이 알아야 할 것 — `x` 는 만들 수 없다(이미 그 녹음의 이슈가 있거나 글이 비었다), uid 는 이미 있는 글, 빈 글은 새로 쓸 것."""
        if item["kind"] != "text":
            return ""
        if not item["text"].strip() or self.view and item["issues"] and self.view.solo(item["id"]):
            return "x"
        return "" if self.plain else self.own(item)

    def add(self, picks, items):
        """하루 칸의 `data-ids` 에 `code` 를 더한다."""
        by = {i["id"]: i for i in items}
        return [p + ([[]] if len(p) == 4 else []) + [c] if (c := self.code(by[p[0]])) else p for p in picks]

    def jobs(self):
        """안 끝난 묶음 `[[하나씩인가, 고른 것, 남은 건, 처음 건수]]` — 같은 것을 다시 고르면 서버가 그 묶음을 준다."""
        return [[b["many"], b["picks"], n, b["n"]] for b in self.every if (n := len(ideabatch.left(b)))]

    # ── 행 ──

    def stage(self, i):
        """그 건이 지금 어디까지 왔나 — `_SAID` 의 이름. 묶음에 없으면 빈 글."""
        if i not in self.at:
            return ""
        b, it = self.at[i]
        if b["id"] not in self._run:
            self._run[b["id"]] = ideabatch.running(b["id"])
        if self._run[b["id"]]:
            return "making"
        if it["state"] == "write":
            return "lost" if (self.states.get(b["mid"]) or {}).get("state") == "fail" else "write"
        return "err" if it["why"] else "lost" if it["raw"] and b["said"] else "ready"

    def line(self, i, now, acts=True):
        """`[지금 줄, 단추]` — 둘 다 살펴보는 화면으로 간다. 묶음에 없으면 빈 목록."""
        stage = self.stage(i)
        if not stage:
            return []
        b, _it = self.at[i]
        m = self.states.get(b["mid"]) if stage == "write" and b["mid"] else None
        more = [f'{thoughts_work.when(m["at"], now)} 시작'] if m and m["at"] else []
        out = [_line(stage, thoughts_work.job_href(b["id"]), not self._has_issue(i), more)]
        return out + [f'<div class="th-acts">{thoughts_work.job_link(b["id"], len(ideabatch.left(b)))}</div>'] if acts else out

    def job_of(self, now):
        """주제 행이 읽는 것 — `uid → (묶음, 남은 건수, 지금 줄)`, 묶음에 없으면 빈 것."""
        return lambda u: (self.at[u][0]["id"], len(ideabatch.left(self.at[u][0])), self.line(u, now, acts=False)[0]) if u in self.at else ()

    def _has_issue(self, rid):
        return bool(self.view and self.view.issues_of(rid))

    def rows(self, item, now):
        """(행에 그릴 메모, 그 앞에 설 줄) — 묶음에 들었거나 글만 써진 녹음은 그 글의 메모 대신 「이슈는 아직 없다」가 선다."""
        rid, ms = item["id"], item["memos"]
        if item["off"]:
            return ms, []
        head = self.line(rid, now)
        if not head and item.get("ready"):
            mid, ids = item["ready"]
            n = f"{len(ids)}건 " if len(ids) > 1 else ""
            head = [_line("ready", memos.page_of(mid, memos.load_meta(mid) or {}), not item["issues"]),
                    f'<div class="th-acts"><button type="button" class="th-lk" data-do="make" data-ids="{",".join(ids)}">{n}{OPEN}</button></div>']
        if head:
            return [m for m in ms if not (m["one"] or m["each"])], head
        return [{**m, "blank": not item["issues"]} if m["one"] or m["each"] else m for m in ms], []

    def act(self, item, cls, icon=""):
        """펼친 자리와 ⋯ 의 단추 — 쓸 글이 있으면 「이슈 글 쓰기」, 없으면 「살펴보고 만들기」. 행에 이미 그 단추가 섰거나 둘 자리가 아니면 빈 글."""
        if not item["can_off"] or item.get("ready"):
            return ""
        return f'<button type="button" class="{cls}" data-do="make">{icon}{OPEN if self.plain else WRITE}</button>'


def _line(stage, href, blank, more=()):
    icon, said, cls = _SAID[stage]
    return (f'<a class="th-m{cls}" href="{ui.addr(href)}">{ui.icon(icon)}<span>'
            + " · ".join([said, *(["이슈는 아직 없다"] if blank else []), *more]) + "</span></a>")


def soon_html(every, now=None):
    """녹음을 지우기까지의 줄이 설 자리. 남겨 둔 것과 다 지운 것은 안 싣는다 — 「이슈가 된 것」의 지우기 줄이 맡고, 방금 바뀐 것은 스크립트가 든다."""
    import make_page            # 늦게 — 그쪽이 `thoughts_page` 를 싣는다
    now = time.time() if now is None else now
    some = [b for b in every if b["rounds"] and (ideamake.countdown(b, now) or {}).get("state") in ("new", "count")]
    return f'<div class="th-soon" data-th-soon>{make_page.strip(some, now)}</div>'


def landing(mid):
    """알림이 연 메모의 묶음이 아직 있으면 그 번호, 없으면 빈 글."""
    bid = (memos.load_meta(mid) or {}).get("batch") or ""
    return bid if bid and ideabatch.load(bid) else ""


def pick_html():
    """몇 건으로 만드나 — 둘 이상 골랐을 때 선다. 칸마다의 수와 켜진 칸은 스크립트가 적는다."""
    return ('<div class="th-two" role="radiogroup" aria-label="몇 건으로 만드나" data-th-two hidden>'
            + "".join(f'<label><input type="radio" name="th-many" value="{v}"><b>{name}</b><span data-th-seg="{v}"></span></label>'
                      for v, name in (("each", "하나씩 따로"), ("one", "하나로 묶기")))
            + '</div><p class="th-one" data-th-one>행을 누르면 골라진다</p>')


def root_attrs(look):
    return f" data-jobs='{ui.esc(json.dumps(look.jobs()))}'"
