"""화면 목록 — 다른 화면의 목록(설정 칸·단축키·배치 …)을 검색 창에 싣는 원천 레지스트리와 맞춤 규칙(이슈 #20485 6-1).

**짓는 쪽과 읽는 쪽이 갈린다.** 짓기(`sync`)와 내걸기(`publish`)는 색인기의 이름 갈래 회차만 부르고, 검색 경로는 내건 표를
읽기만 한다(`current`·`search`·`stale`, 그물 `tests/test_talk.py`). 설정 저장은 `mark_stale` 로 「다시 짓는 중」만 알린다.

**이름 색인의 조각(`nameindex.Segment`) 밖에 표 하나로 둔다**(계획이 정한 것 1). 이름 색인은 이름의 부분수열로 맞추고
설명·보기 글을 못 본다 — 「sonnet」으로 모델 칸이 나와야 하고(판단 9), 검색 창의 원천 머리 수가 그 화면 필터의 수와 같아야
한다(판단 34·47). 그래서 화면과 같은 낱말 맞춤(`match_rank`)으로 이 표를 찾는다.

**원천 하나**(`Source`)는 제 항목(`items`)과 값싼 버전(`version`)을 낸다. 회차마다 버전만 재고 버전이 바뀐 원천만 항목을 다시 만든다
(판단 35). 버전 재기나 짓기가 던진 원천은 지난 항목을 두고 까닭을 표의 `error` 에 남긴다 — 나머지 원천은 새것으로 선다.
항목에는 바뀌는 상태(지금 값·켬·꺼짐)를 싣지 않는다 — 표는 지은 때의 것이라 낡는다(판단 33). `at` 은 닿는 화면의 자리 열쇠다: 설정 칸은 스펙 키, 폼 밖 카드는 카드 id, 단축키는 `keytable.row_keys` 의 열쇠, 배치는 `job-<id>`, 할 일은 행 열쇠
`todo-<id>`, 머지 요청은 요청 id, 관전은 워크트리 슬러그, 고객은 고객 번호(`/customers/<번호>` 로 바로 연다). `screen` 에 물음표가 있으면 주소는 `&` 로 잇는다(`searchstream.list_rows`).
`conn` 은 이름으로 읽는 연결(`sqlite3.Row`)이어야 한다.
"""
import os
import re
import time
from collections import namedtuple

import config
import customer
import defaults
import keytable
import tracker

# `fields` 는 정규화한 글 다섯 (이름, 키, 카드, 보기, 설명) — 차례가 곧 등급이다(판단 45). 빈 칸은 "".
Entry = namedtuple("Entry", "at title sub fields")
# `open` 은 화면에 거르기를 걸지 않고 제 주소로 여는 원천만 든다 — `open(at)` 이 그 행의 주소다.
Source = namedtuple("Source", "key setting label screen screen_name items version count open", defaults=(None,))
# `entries` 는 {원천: (Entry, …)} — 켜진 원천만, `ORDER` 차례. `error` 는 마지막 짓기 실패 글이나 None.
Table = namedtuple("Table", "built_at entries error")

ORDER = ("customers", "settings", "keys", "batch", "todos", "merge", "live")   # 고객은 이름을 치면 첫 줄이다
SOURCES = {}

_TABLE = None
# 「다시 지을 것」 — 알린 횟수와 표가 담은 횟수. 참·거짓 하나로 두면 짓는 도중에 온 알림을 그 회차의 내걸기가 지운다.
_MARKED = 0
_BUILT = 0


def register(src):
    if src.key in SOURCES:
        raise ValueError(f"화면 목록 원천이 겹친다: {src.key}")
    SOURCES[src.key] = src


# ── 맞춤(판단 9·45) ──────────────────────────────────────────────────────────────

# 빈칸으로 보는 글자 — 공백·`_`·`.`·`/`·백틱(도움말의 코드 조각)·`-`. 패턴 글 하나를 파이썬(`norm`)과 JS(`NORM_JS`)가 같이 쓴다
GAP_PATTERN = r"[\s_./`-]+"
_GAP = re.compile(GAP_PATTERN)
# 화면 스크립트가 질의를 같은 규칙으로 정규화하는 함수 식(`web/settingsfind.js` 가 싣는다) — `tests/test_findlist.py` 가 node 로 `norm` 과 맞춰 본다
NORM_JS = "function(t){return String(t==null?'':t).toLowerCase().replace(/" + GAP_PATTERN + "/g,' ').trim();}"


def norm(text):
    return _GAP.sub(" ", (text or "").casefold()).strip()


def words(q):
    return norm(q).split()


def match_rank(ws, fields):
    """낱말마다 그 낱말을 품은 가장 앞 칸, 그중 가장 뒤 값. 한 낱말이라도 어느 칸에도 없으면 None."""
    rank = 0
    for w in ws:
        at = next((i for i, f in enumerate(fields) if w in f), None)
        if at is None:
            return None
        rank = max(rank, at)
    return rank


# ── 내건 표 ──────────────────────────────────────────────────────────────────────

def current():
    return _TABLE


def _put(table, marked):
    global _TABLE, _BUILT
    _TABLE = table
    _BUILT = marked


def publish(table):
    _put(table, _MARKED)


def mark_stale():
    global _MARKED
    _MARKED += 1


def stale():
    return _MARKED != _BUILT


def search(q, *, table=None, per=8):
    """원천마다 `(원천 열쇠, [(항목, 등급)] 앞 per 개, 맞은 수)` — 맞은 것이 없는 원천은 뺀다. 원천 안은 (등급, 원래 차례)."""
    table = _TABLE if table is None else table
    if table is None:
        return []
    ws, out = words(q), []
    for key, entries in table.entries.items():
        hit = [(e, r) for e in entries for r in (match_rank(ws, e.fields),) if r is not None]
        if hit:
            hit.sort(key=lambda h: h[1])                 # 안정 정렬 — 같은 등급은 원래 차례
            out.append((key, hit[:per], len(hit)))
    return out


# ── 짓기(색인기만) ───────────────────────────────────────────────────────────────

def enabled(conn):
    """켜진 원천 열쇠 — `ORDER` 차례, 그 밖에 등록된 원천은 뒤에 등록 차례."""
    keys = [k for k in ORDER if k in SOURCES] + [k for k in SOURCES if k not in ORDER]
    return tuple(k for k in keys if defaults.get(conn, SOURCES[k].setting))


def version(conn):
    """`{켜진 원천: 버전}` — 재다 던진 원천은 값이 그 예외다(원천 하나가 회차 전체를 세우지 않는다)."""
    out = {}
    for k in enabled(conn):
        try:
            out[k] = SOURCES[k].version(conn)
        except Exception as e:                           # noqa: BLE001
            out[k] = e
    return out


def sync(memo, conn):
    """버전이 바뀐 원천의 항목만 다시 만들어 내건다 — 내걸었으면 True. 원천 하나가 던지면(버전이든 짓기든) 그 원천은 지난 항목을 두고
    까닭을 `Table.error` 에 남기며, 나머지는 짓는다. 진 원천의 버전은 남기지 않아 다음 회차가 다시 해 본다(잠깐 잠긴 DB 가 다음
    바뀜까지 굳지 않게). 져도 회차는 끝난 것이라 「다시 짓는 중」은 걷는다 — 검색 창은 그때부터 실패를 말한다."""
    marked = _MARKED                                     # 버전을 재기 전에 — 잰 뒤에 온 알림은 다음 회차 몫이다
    old = _TABLE.entries if _TABLE is not None else {}
    was, seen, entries, errors, built = memo.get("versions") or {}, {}, {}, [], False
    for k, v in version(conn).items():
        if k in old and k in was and was[k] == v:
            entries[k], seen[k] = old[k], v
            continue
        try:
            if isinstance(v, Exception):
                raise v
            entries[k], seen[k], built = tuple(SOURCES[k].items(conn)), v, True
        except Exception as e:                           # noqa: BLE001 — 원천 하나가 나머지를 막지 않는다
            errors.append(f"{k}: {type(e).__name__}: {e}")
            entries[k] = old.get(k, ())
    memo["versions"] = seen
    error = " · ".join(errors) or None
    if _TABLE is not None and not built and error == _TABLE.error and tuple(entries) == tuple(old):
        _put(_TABLE, marked)                             # 지은 것이 없다(같은 값을 다시 저장했거나 같은 까닭으로 또 졌다) — 알림만 거둔다
        return False
    # 실패한 원천은 지난 항목이라 시각도 지난 것을 둔다 — 검색 창이 「<시각>에 지은 색인으로 찾았다」 로 읽는다(판단 51)
    at = _TABLE.built_at if errors and _TABLE is not None else time.time()
    _put(Table(at, entries, error), marked)
    return True


def count(conn, key):
    return SOURCES[key].count(conn)


# ── 핵심 원천 넷 ─────────────────────────────────────────────────────────────────

def _joined(conn):
    import teamrange                                     # 함수 안 — 팀 모듈 사슬을 import 때 싣지 않는다
    return teamrange.joined(conn)


def _skipped():
    """「켤 때 빠진 것」 카드가 서 있나 — 할 말이 있을 때만 서는 카드라(`mylinks_view.skipped_card`) 없을 때 실으면 없는 자리로 간다."""
    import plugin_registry
    import ui
    return bool(plugin_registry.skipped_rows() or ui.SITE_LINK_BAD)


def _customers(conn):
    """고객 하나에 한 행. 이름과 달리 부르는 이름을 한 칸에 넣어 어느 것을 쳐도 이름 맞음이다. 보조 글의 수는 그릴 때 센다
    (`searchstream._counted`) — 표는 지은 때의 것이라 낡는다."""
    return [Entry(str(c["id"]), c["name"], "고객", (norm(" ".join((c["name"], *c["aliases"]))), "", "", "", ""))
            for c in customer.book(conn).all()]


def _customers_version(conn):
    # 고치면 이름 행을 지우고 다시 넣어 rowid 가 되쓰인다 — 수와 큰 번호로는 못 가리니 행 그대로를 견준다
    return tuple(tuple(r) for r in conn.execute("SELECT customer_id, name FROM customer_name ORDER BY rowid"))


register(Source("customers", "search.find.customers", "고객", "/projects", "고객과 프로젝트",
                _customers, _customers_version, lambda conn: len(customer.book(conn).all()), lambda at: f"/customers/{at}"))


def _settings(conn):
    """설정 화면의 칸과 폼 밖 카드. 폰에만 서는 「폰」 카드는 뺀다(판단 71). 「공장값 바꾸기」 카드는 발행하는 관제소에서만 낸다. 데스크톱 창은 칸만 낸다 — 카드 행은 이름 색인의 손 행
    몫이다(판단 41). 「화면 마킹」 칸은 화면처럼 팀에 든 콘솔에서만 낸다."""
    import driver
    import factory_basket
    import devdoor
    import settings_page
    import termset_view
    titles, joined, drivers, out = dict(defaults.GROUPS), _joined(conn), driver.visible(conn), []
    off = settings_page.off_keys(conn)
    options = defaults.session_options(conn)
    claude = driver.uses_claude(conn)
    for s in defaults.SPECS:
        if s.key in off or s.group == settings_page.TERM_GROUP:          # 「PC 에 붙기」의 칸은 그 카드 행 하나가 말까지 든다(이슈 #20898)
            continue
        if (s.group == settings_page.MARK_GROUP and not joined) or (s.group == settings_page.DRIVER_GROUP and not drivers):
            continue
        card = titles[s.group]
        out.append(Entry(s.key, s.label, f"설정 · {card}",
                         (norm(s.label), norm(s.key), norm(card), norm(" ".join(lb for _v, lb in options.get(s.key, s.options))), norm(defaults.help_of(s, claude)))))
    for cid, title, lead in settings_page.CARDS:
        if (cid == "sec-stage" or (cid == "sec-skipped" and not _skipped()) or (cid == "sec-factory" and not factory_basket.publisher())
                or (cid == "sec-door" and not devdoor.can_stand())):
            continue
        words = norm(termset_view.words()) if cid == termset_view.CARD else ""
        out.append(Entry(cid, title, "설정 · 카드", (norm(title), "", "", words, norm(lead))))
    return out


def _settings_version(conn):
    # 불변 튜플이라 바뀐 것이 없으면 같은 객체 견주기로 끝난다 — 플러그인이 칸을 더하면 새 튜플이다(`defaults.add_specs`)
    import devdoor
    import driver
    import factory_basket
    import settings_page
    return (defaults.SPECS, defaults.GROUPS, _joined(conn), _skipped(), factory_basket.publisher(), driver.visible(conn),
            settings_page.off_keys(conn), driver.catalog("session", conn), devdoor.can_stand())


def _keys(conn):
    out = []
    for at, r, fold in keytable.row_keys():
        place = r.where or r.grp or fold
        out.append(Entry(at, r.d, f"단축키 · {' '.join(r.keys)} · {place}",
                         (norm(r.d), norm(" ".join(r.keys + r.alt)), norm(place), "", norm(r.more))))
    return out


def _jobs(conn):
    import batch
    return batch.live_jobs(conn)


def _batch(conn):
    return [Entry(f"job-{j['id']}", j["name"], "배치", (norm(j["name"]), norm(j.get("catalog_key")), "", "", ""))
            for j in _jobs(conn)]


def _batch_version(conn):
    return tuple((j["id"], j["name"]) for j in _jobs(conn))


register(Source("settings", "search.find.settings", "설정", "/settings", "설정",
                _settings, _settings_version, lambda conn: len(_settings(conn))))
register(Source("keys", "search.find.keys", "단축키", "/keys", "단축키",
                _keys, lambda conn: (keytable.ROWS, keytable.FOLDS), lambda conn: len(keytable.all_rows())))
register(Source("batch", "search.find.batch", "배치", "/batch", "배치",
                _batch, _batch_version, lambda conn: len(_jobs(conn))))


# ── 목록 화면 원천 셋(판 2, 판단 57) — 공장값은 끔 ────────────────────────────────

def _todos(conn):
    out = []
    for r in tracker.open_todos(conn):
        label, text, num = r["label"] or "", r["text"], f"#{r['issue_id']}" if r["issue_id"] else ""
        out.append(Entry(f"todo-{r['id']}", label or text[:40], " · ".join(x for x in ("할 일", num, text) if x),
                         (norm(label), norm(num), "", "", norm(text))))
    return out


def _todos_version(conn):
    # 끝낸 수도 잰다 — 마지막이 아닌 「했다」를 되돌리거나 같은 초에 둘을 끝내면 MAX(done_at) 이 그대로다
    return tuple(conn.execute("SELECT COUNT(*), COUNT(done_at), MAX(id), MAX(done_at) FROM human_todo").fetchone())


def _merge(conn):
    return [Entry(str(r["id"]), r["branch"], f"머지 큐 · #{r['issue_id']} · {r['repo']}",
                  (norm(r["branch"]), norm(f"#{r['issue_id']} {r['issue_id']}"), norm(r["repo"]), "", ""))
            for r in tracker.merge_reqs(conn)]


def _merge_version(conn):
    return tuple(conn.execute("SELECT COUNT(*), MAX(id), MAX(updated) FROM merge_request").fetchone())


def _live(conn):
    """관전 화면의 워크트리. 브랜치는 `git worktree list` 한 번(`codeopen.worktree_rows`)에서 읽는다 — 화면의 `livediff.probe_all_cached` 는
    변경 수까지 세느라 워크트리 185개에 15초·CPU 92초라(2026-12-18 실측) 5초 회차에 태우지 않는다. 없는 저장소는 빈 목록이다."""
    import codeopen                                      # 함수 안 — 관전 화면 사슬을 import 때 싣지 않는다
    import livediff
    branch = {r["path"]: r["branch"] for r in codeopen.worktree_rows({p: p for p in config.CODE_OPEN_REPOS})}
    out = []
    for wt in (*livediff.worktrees().values(), *_live_far()):
        br = wt.branch if wt.pc else branch.get(wt.path) or ""
        out.append(Entry(wt.slug, wt.slug, f"관전 · {br or 'detached'}",
                         (norm(wt.slug), norm(br), norm(os.path.basename(wt.repo.rstrip("/"))), "", "")))
    return out


def _live_far():
    """다른 PC 의 워크트리(이슈 #20676) — 그 PC 가 올린 목록에서 읽고 묻지 않는다."""
    import wtread
    return wtread.far_trees().trees.values()


def _live_version(conn):
    """저장소마다 `.git/worktrees` 의 mtime — 워크트리가 생기거나 지워지면 바뀐다(프로세스를 안 띄운다). 없으면 None. 다른 PC 의 것은 이름과 브랜치다."""
    out = [(wt.slug, wt.branch) for wt in _live_far()]
    for repo in config.CODE_OPEN_REPOS:
        try:
            out.append((repo, os.stat(os.path.join(repo, ".git", "worktrees")).st_mtime_ns))
        except OSError:
            out.append((repo, None))
    return tuple(out)


def _live_count(conn):
    import livediff
    return len(livediff.worktrees()) + len(_live_far())


register(Source("todos", "search.find.todos", "할 일", "/todos", "할 일",
                _todos, _todos_version, tracker.open_todo_count))
# 머지 요청이 모두 서는 곳은 「전부 보기」 쪽뿐이다(판단 74)
register(Source("merge", "search.find.merge", "머지 큐 요청", "/merge?all=1", "머지 큐",
                _merge, _merge_version, lambda conn: conn.execute("SELECT COUNT(*) FROM merge_request").fetchone()[0]))
register(Source("live", "search.find.live", "관전 워크트리", "/live", "관전",
                _live, _live_version, _live_count))
