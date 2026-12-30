"""다른 화면에서 고객 기록으로 들어오는 길(이슈 #20796, 판단 19·5절) — 이슈 상세와 회의록의 머리 줄, 「고객 고치기」·「고객 정하기」
단추, 비서의 메일 줄.

이름표가 비었거나 고객 자료를 못 읽으면 아무것도 안 세운다(None). 이 줄 때문에 화면이 지지 않고, 로그에는 오류의 종류만 적는다
(글에 고객 이름이 들 수 있다). `whos` 는 `((고객 id, 이름), …)` 이고 빈 튜플은 「못 알아봤다」다 — None 과 다르다.

회의록 제목을 파일에서만 고치면 지어 둔 이슈 상세의 고객 줄은 길게 1분 옛것이다(받아들인 것)."""
import collections.abc
import sys

import customer
import customer_page
import plugin_registry
import tracker
import ui

# 미리 지어 둔 이슈 상세의 지문(`console._PB_OWN_SQL`)에 드는 물음 — 이름표, 고친 연결, 이 이슈의 프로젝트 이름 가운데 하나가 바뀌면
# 상세를 새로 짓는다. `?1`(이슈 번호)을 다 써야 한다
OWN_SQL = (
    "SELECT c.id, c.name, n.name FROM customer c JOIN customer_name n ON n.customer_id=c.id WHERE ?1 IS NOT NULL ORDER BY n.rowid",
    # 이슈의 고친 연결은 이 이슈 것만 — 다 읽으면 하나를 고칠 때마다 지어 둔 상세가 모두 낡는다
    "SELECT kind, key, customer_id FROM customer_fix WHERE kind IN ('project', 'meeting') AND ?1 IS NOT NULL"
    " OR kind='issue' AND key=CAST(?1 AS TEXT) ORDER BY 1, 2",
    "SELECT p.key, p.name FROM issue_project ip JOIN project p ON p.id=ip.project_id WHERE ip.issue_id=?1 ORDER BY 1",
)


def _failed(e):
    print(f"[customer_doors] {type(e).__name__}", file=sys.stderr, flush=True)


def book(conn):
    """이름표, 비었거나 못 읽으면 None."""
    try:
        got = customer.book(conn)
        return got if got.all() else None
    except Exception as e:  # noqa: BLE001
        return _failed(e)


class _Meeting(collections.abc.Mapping):
    """`IssueBook` 의 notes — 묻는 회의록 하나만 읽는다(목록을 통째로 읽으면 회의록 수만큼 느려진다). 합친 회의록에 든 것을 물으면
    제공자가 합친 것의 줄(다른 `id`)을 줄 수 있다(이슈 #20811) — `whole` 이 그 id 를 준다."""

    def __init__(self):
        self._got = {}

    def _row(self, mid):
        if mid not in self._got:
            read = plugin_registry.provider_method("meeting_sheet", "title")
            row = read(mid) if read and mid else None
            self._got[mid] = row
            if row:
                self._got.setdefault(row["id"], row)
        return self._got[mid]

    def whole(self, mid):
        row = self._row(mid)
        return row["id"] if row else mid

    def __getitem__(self, mid):
        row = self._row(mid)
        if row is None:
            raise KeyError(mid)
        return row["text"]

    def __iter__(self):
        return iter(self._got)

    def __len__(self):
        return len(self._got)


def issue(conn, row):
    """이슈의 `whos`. 부르는 쪽이 연 `conn` 으로 그 이슈 것만 읽는다."""
    names = book(conn)
    if names is None:
        return None
    try:
        notes = _Meeting()
        ids = customer.IssueBook(conn, names, notes, [row["id"]], notes.whole).of(row)[0]
        return tuple((cid, names.name(cid)) for cid in ids)
    except Exception as e:  # noqa: BLE001
        return _failed(e)


def one(names, kind, key, text):
    """프로젝트를 안 타는 기록(회의록·메일) 하나의 `whos` — `names` 는 `book` 의 값(None 이면 None)."""
    if names is None:
        return None
    try:
        cid = names.of(kind, key, text).customer_id
        return ((cid, names.name(cid)),) if cid else ()
    except Exception as e:  # noqa: BLE001
        return _failed(e)


def meeting(mid, text):
    """회의록의 `whos`. `text` 는 `meeting_sheet` 가 고객을 가리라고 내는 글이다."""
    try:
        conn = tracker.connect()
        try:
            return one(book(conn), "meeting", mid, text)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        return _failed(e)


def mail_line(names, key, title):
    """비서의 메일 줄 판에 드는 「가온물산 기록 보기」. 못 알아본 대화면 빈 글."""
    return "".join(f'<a class="mi" href="{ui.url(f"{customer_page.PREFIX}{cid}")}">{ui.icon("history")}{ui.esc(name)} 기록 보기</a>'
                   for cid, name in one(names, "mail", key, title) or ())


def line(whos):
    """머리 줄의 「고객 가온물산, 마루운수」. 알아본 고객이 없으면 빈 글."""
    return "고객 " + ", ".join(customer_page.link(cid, name) for cid, name in whos) if whos else ""


def head(kind, key, whos, cls, *, ask=False):
    """머리 줄이 서는 자리. 알아본 고객이 없으면 숨어 서고(고르면 거기에 이름이 선다), `ask` 면 「고객 정하기」가 선다. None 이면 빈 글."""
    if whos is None:
        return ""
    inner = line(whos) or (pick_button(kind, key, whos) if ask else "")
    return (f'<span class="{cls}" data-cu-head data-kind="{ui.esc(kind)}" data-key="{ui.esc(str(key))}"{" data-cu-ask" if ask else ""}'
            f'{"" if inner else " hidden"}>{inner}</span>')


def assets(token, *blank):
    """고르는 단추가 선 화면에만 싣는 꼴과 스크립트 — 판은 `/customers/` 의 조각이다. `blank`(종류, 열쇠)는 고른 것을 되돌려 고객이 없어졌을 때
    머리에 다시 설 「고객 정하기」다."""
    seed = f'<template data-cu-blank>{pick_button(*blank, ())}</template>' if blank else ""
    return (f'<style>{ui.CUPAN_CSS}</style><div data-cu-doors="{ui.url(customer_page.PREFIX)}" data-token="{ui.esc(token)}" hidden>{seed}</div>'
            f"<script>{ui.CUPAN_JS}</script><script>{ui.CUPICK_JS}</script>")


def pick_button(kind, key, whos, *, cls="", pact=""):
    """「고객 고치기」(알아봤다)·「고객 정하기」 — 고르는 판(`/customers/pick?kind=&key=`)을 여는 단추. 누름은 `web/cupick.js` 가 받는다.
    `pact` 는 폰 「이 화면」 칸이 대신 누를 때의 이름이고 알아본 동안만 단다."""
    css = f' class="{cls}"' if cls else ""
    act = (f' data-cu-act="{pact}"' + (f' data-pact="{pact}"' if whos else "")) if pact else ""
    return (f'<button type="button"{css} data-cu-pick data-kind="{ui.esc(kind)}" data-key="{ui.esc(str(key))}"{act}>'
            f'{ui.icon("person_search")} <span>{"고객 고치기" if whos else "고객 정하기"}</span></button>')
