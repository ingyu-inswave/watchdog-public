"""폰 위쪽 손잡이 브라우저 시험과 `acts` 짝 시험(이슈 #20111 판 3 작업 5, 시안 8절 「다음 사람이 따를 규칙」 3·4항).

폰 화면의 위쪽은 보는 자리다. 모집단(`hotkeys.screens()` 와 메뉴에 없는 화면 `ui.PHONE_EXTRA`)을 진짜 콘솔 라우트(`LiveConsole`)로
열어 390x844·360x800 터치 폰 꼴에서 위 1/3 의 누르는 것을 모으고(`tests/live/phone-top.mjs`), 표 `ui.PHONE_TOP`(`"*"` 과 그 화면
주소 꼴)의 선택자로 거둔다. 거둬지지 않은 것이 있거나 선택자의 수가 적힌 수를 넘으면 빨갛고, 적으면 「표를 줄여라」 한 줄을 낸다.
짝 시험은 화면마다 떠 있는 메뉴 「이 화면」 칸의 대상이 실제로 있는지(주소는 200 이나 302, `data-pact` 는 본문에 하나) 본다 —
브라우저가 없어도 돈다. 고정 자료는 이 파일이 빈 트래커에 심는다(번호는 `ui.PHONE_EXTRA` 의 번호와 같아야 한다)."""
import json
import os
import re
import socket
import subprocess
import sys
import urllib.parse

import pytest

import batch
import commits
import config
import console
import customer
import hotkeys
import issue_report
import sessionlist
import tracker
import ui
from helpers import LiveConsole
from test_codeview import repo  # noqa: F401 — 저장소 `edge` 를 세우는 fixture(코드 파일 화면)
from test_decpanel_js import PW, needs_browser

JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live", "phone-top.mjs")
# 공개 레포 발행 트리에는 `tests/live/` 가 없다 — 그 자리에서는 브라우저 시험을 건너뛴다(tests/test_pubgate.py 그물).
needs_js = pytest.mark.skipif(not os.path.isfile(JS), reason="tests/live/phone-top.mjs 없음(발행 트리)")
HOME = os.path.expanduser("~")                       # 브라우저(Playwright 설치본)는 진짜 자리에 있다
LANES = ({"name": "390x844", "w": 390, "h": 844}, {"name": "360x800", "w": 360, "h": 800})
WAIT_MS = 2500                                       # 화면이 선 뒤 — 스크립트가 나중에 붙이는 단추까지 본다
_HEAD = re.compile(r"(a|button|input)\.[a-z][a-z0-9-]*")      # 머리 줄 행의 꼴 — tests/test_page_acts.py 글자 시험이 읽는다
RED = "폰 머리에는 단추를 두지 않는다. ui.page(acts=…) 로 넣으면 떠 있는 메뉴의 「이 화면」에 선다"

# 고정 자료의 번호 — `ui.PHONE_EXTRA` 가 이 번호로 주소를 적는다. 빈 트래커에 차례로 심으므로 번호는 늘 같다.
FIX = {"issue": 1, "talk": 2, "report": 1, "merge": 1, "customer": 1}


# ── 고정 자료와 콘솔 ────────────────────────────────────────────────────────

def _seed(conn):
    """이슈 둘(상세·대화), 결정 하나, 결과 리포트 한 장, 머지 요청 하나, 두 이슈가 든 고객 하나 — 번호가 `FIX` 와 어긋나면 그 자리에서 멈춘다."""
    iid = tracker.create(conn, "폰 위쪽 시험 이슈", body="본문 한 줄", state="doing", size="M")
    tracker.update(conn, iid, tags="repo:edge", prio="normal", owner="me")
    talk = tracker.create(conn, "폰 위쪽 시험 대화", body="대화 이슈", state="doing", size="S")
    tracker.add_decision(conn, iid, title="고를 것 하나", body="어느 쪽", options=("가", "나"))
    rid = issue_report.save(conn, iid, "결과 리포트", "<!doctype html><title>r</title><h1>결과</h1><p>본문</p>".encode())
    mid = conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated) "
                       "VALUES(?,?,?,?,?,?,?,datetime('now'),datetime('now'))",
                       (iid, "edge", f"i{iid}-top", "main", "초록", "merged", "")).lastrowid
    conn.commit()
    customer.save(conn, 0, "폰 위쪽", [])
    got = {"issue": iid, "talk": talk, "report": rid, "merge": mid, "customer": customer.book(conn).all()[0]["id"]}
    assert got == FIX, f"고정 자료의 번호가 ui.PHONE_EXTRA 와 어긋난다 — {got}"


@pytest.fixture
def live(monkeypatch, repo):  # noqa: F811
    """시험 콘솔 — 바깥으로 나가는 연결은 자기 포트만, 자식 프로세스는 git·rg·tar 만(시안 inv/pipe.py 와 같은 막이)."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: ({}, 0))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    real_popen = subprocess.Popen                    # 루트 conftest 가 함수로 감쌌을 수 있다 — 자리째 한 겹 더 감싼다

    def _popen(args, *a, **k):
        v = args if isinstance(args, str) else str(args[0])
        if os.path.basename(v.split()[0]) not in ("git", "tar", "rg", "node"):      # node 는 이 시험이 띄우는 브라우저
            raise FileNotFoundError("폰 위쪽 시험: 자식 프로세스 금지 " + v)
        return real_popen(args, *a, **k)
    monkeypatch.setattr(subprocess, "Popen", _popen)
    conn = tracker.connect()
    try:
        _seed(conn)
    finally:
        conn.close()
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real_error = lc.srv.handle_error

    def _quiet_gone(request, client_address):
        """화면을 닫으면 열린 긴 대기(`/fresh?wait=1` 따위)의 답이 끊긴다 — 그 소리만 삼킨다."""
        if not isinstance(sys.exc_info()[1], (console.ClientGone, BrokenPipeError, ConnectionResetError)):
            real_error(request, client_address)
    lc.srv.handle_error = _quiet_gone
    real_connect = socket.socket.connect

    def _only_self(self, address, *a, **k):
        if isinstance(address, tuple) and address[:2] not in (("127.0.0.1", port), ("localhost", port)):
            raise ConnectionRefusedError(f"폰 위쪽 시험: 바깥 연결 금지 {address}")
        return real_connect(self, address, *a, **k)
    monkeypatch.setattr(socket.socket, "connect", _only_self)
    with lc:
        yield lc


def _population():
    out = [p for p, _l, _g in hotkeys.screens()]
    return out + [a for a in ui.PHONE_EXTRA if a not in out]


def test_phone_extra_is_fourteen_screens_off_the_menu():
    """메뉴에 없는 화면 14장(시안 inv/inventory.cjs 의 DETAIL 12장 가운데 기술지원 `/field` 는 서브탭 칸이 됐다, 이슈 #20243 판단 5 —
    토큰 사용량 `/usage` 가 더해졌고(이슈 #20436) 상태별이 빠졌고(이슈 #20619) 「최근 2주」 `/river` 와 「전체 지도」 `/map`(이슈 #20806), 고객 하나의 화면(이슈 #20796)이 더해졌다 — 메뉴에 오른
    화면과 겹치지 않는다."""
    assert len(ui.PHONE_EXTRA) == 14 == len(set(ui.PHONE_EXTRA))
    assert "/usage" in ui.PHONE_EXTRA
    assert "/field" in {p for p, _l, _g in hotkeys.screens()}
    menu = {p for p, _l, _g in hotkeys.screens()}
    assert not menu & set(ui.PHONE_EXTRA)
    assert all(a.startswith("/") for a in ui.PHONE_EXTRA)


def test_issue_tabs_are_in_the_table():
    """이슈 화면 머리의 탭 일곱(작업·내가 할 일·끝남·만든 순·스카이라인·최근 2주·전체 지도, 이슈 #20145 판 3 → #20152 판 1 → #20328 판 2 → #20361 → #20619 → #20806) — 폰
    머리에 서는 누르는 것이라 까닭과 함께 표에 있다. 기술지원 탭은 걷었다(`/field`). 만든 순에도 같은 탭 줄이 서고 보기 칩은 없다."""
    for key in ("/issues", "/issues?view=made"):
        rows = {sel: (n, why) for sel, n, why in ui.PHONE_TOP[key]}
        n, why = rows[".wf-tabs a"]
        assert n == 7 and why.startswith("작업·내가 할 일·끝남·만든 순·스카이라인·최근 2주·전체 지도 탭 — ") and "44px" in why and "기술지원 탭" not in why
        assert ".wf-seg > a.chip" not in rows


# ── 표 읽기 ─────────────────────────────────────────────────────────────

def _key_re(key):
    """표의 열쇠(화면 주소 꼴) → 정규식. `<n>` 은 번호 자리, `<*>` 는 아무 글이다."""
    return re.compile(re.escape(key).replace(re.escape("<n>"), r"\d+").replace(re.escape("<*>"), r".+"))


def _rows(addr):
    """그 화면에 맞는 표 행 — `"*"` 먼저, 그다음 주소 꼴이 맞는 열쇠의 행. [(열쇠, 선택자, 수, 까닭)]."""
    out = [("*",) + r for r in ui.PHONE_TOP["*"]]
    for key, rows in ui.PHONE_TOP.items():
        if key != "*" and _key_re(key).fullmatch(addr):
            out += [(key,) + r for r in rows]
    return out


def test_table_keys_fit_their_addresses():
    """열쇠 꼴 읽기 — 번호 자리와 아무 글 자리, 쿼리는 글자 그대로. `"*"` 행이 늘 먼저다."""
    assert _key_re("/issues/<n>").fullmatch("/issues/12") and not _key_re("/issues/<n>").fullmatch("/issues/12/talk")
    assert _key_re("/code/<*>/blob/<*>").fullmatch("/code/edge/main/blob/doc/r.md")
    assert not _key_re("/issues").fullmatch("/issues?view=made")
    star = len(ui.PHONE_TOP["*"])
    assert [r[0] for r in _rows("/issues/1")][:star] == ["*"] * star and len(_rows("/issues/1")) > star


# ── 브라우저 시험 ───────────────────────────────────────────────────────

def _browse(live, tmp_path, addrs, geo=()):
    """→ {"shots": [lane·화면마다 센 것], "geo": [태블릿 lane 마다 ＋·조수 단추·하단 줄의 상자]}."""
    spec = {"base": live.base, "wait": WAIT_MS, "lanes": list(LANES) if addrs else [], "addrs": addrs,
            "sels": {a: [r[1] for r in _rows(a)] for a in addrs}, "geo": list(geo), "geoAddr": "/issues"}
    f = tmp_path / "spec.json"
    f.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    p = subprocess.run(["node", JS, str(f)], capture_output=True, text=True, timeout=600,
                       env={**os.environ, "HOME": HOME, "PLAYWRIGHT_MODULE": PW})
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def _tally(shots):
    """(거두지 못한 것, 넘친 것, 열쇠·선택자마다 가장 많이 센 수)."""
    loose, over, most = [], [], {}
    for s in shots:
        rows = _rows(s["addr"])
        n = {}
        for e in s["els"]:
            hit = next((r for r in rows if r[1] in e["sels"]), None)     # 표 차례로 먼저 맞는 행 하나가 거둔다
            if hit is None:
                loose.append(f'{s["lane"]} {s["addr"]}: {e["name"]!r} <{e["tag"]} class="{e["cls"]}"> ({e["x"]},{e["y"]}) 안: {e["up"]}')
                continue
            n[hit[:2]] = n.get(hit[:2], 0) + 1
        for key, sel, cap, _why in rows:
            got = n.get((key, sel), 0)
            most[(key, sel)] = max(most.get((key, sel), 0), got)
            if got > cap:
                over.append(f'{s["lane"]} {s["addr"]}: {sel} {got}개 > 표 {cap}')
    return loose, over, most


@needs_browser
@needs_js
def test_phone_top_handles_are_all_in_the_table(live, tmp_path, capsys):
    """390x844·360x800 터치 폰에서 화면마다 위 1/3 의 누르는 것이 모두 표로 거둬지고 수가 표를 넘지 않는다."""
    addrs = _population()
    shots = _browse(live, tmp_path, addrs)["shots"]
    if os.environ.get("PHONE_TOP_DUMP"):                # 표를 고칠 때 — 센 것 전부를 이 파일에 적는다
        with open(os.environ["PHONE_TOP_DUMP"], "w", encoding="utf-8") as f:
            json.dump(shots, f, ensure_ascii=False, indent=1)
    assert len(shots) == len(addrs) * len(LANES)
    for s in shots:
        assert s["code"] == 200 and s["at"], (s["lane"], s["addr"], s["code"], s["errs"])
        assert s["scroll"] == [0, 0], (s["lane"], s["addr"], s["scroll"])
    # 그물이 비지 않았다 — 서브탭은 묶음이 있는 화면마다 선다(머리 검색은 판 4 가 폰에서 걷었다, 시안 결정 45)
    assert sum(any("div.chips[data-subnav] > a.chip" in e["sels"] for e in s["els"]) for s in shots) >= len(shots) // 2
    # 폰 머리에는 화면 보내기·검색·화면 마킹이 서지 않는다
    assert not [(s["lane"], s["addr"]) for s in shots for e in s["els"] if {"topsend", "topsearch", "topmark"} & set(e["cls"].split())]
    loose, over, most = _tally(shots)
    assert not loose, RED + "\n" + "\n".join(loose)
    assert not over, "표에 적힌 수를 넘었다 — " + RED + "\n" + "\n".join(over)
    # 머리 줄(`"*"` 의 `태그.클래스` 행)은 글자 시험이 패널까지 세므로 여기서 줄이라고 하지 않는다 — 화면 마킹은 패널에서만 선다.
    # 아무 화면에도 안 맞는 열쇠(그 플러그인을 껐다)의 행은 센 수 0 으로 든다.
    less = [f"{k} {sel} 표 {cap} > 센 수 {most.get((k, sel), 0)}" for k, rows in ui.PHONE_TOP.items() for sel, cap, _w in rows
            if most.get((k, sel), 0) < cap and not (k == "*" and _HEAD.fullmatch(sel))]
    if less:
        with capsys.disabled():
            print("\n표를 줄여라 — " + " · ".join(less))


@needs_browser
@needs_js
def test_tablet_touch_places_plus_and_secretary_at_the_column_edge(live, tmp_path):
    """태블릿 터치(768~1179, 폰 판정과 같다)에서 ＋ 는 칼럼 오른쪽 끝에서 8·하단 줄 위 12, 조수 단추는 오른쪽 끝에서 4 로
    하단 줄 칸 높이에 선다 — 폭 1024 는 820 칼럼(하단 줄)이 가운데 서고 768 은 화면 폭이다(작업 4 리뷰 Minor 6·우려 4)."""
    geo = _browse(live, tmp_path, [], geo=({"name": "768x1024", "w": 768, "h": 1024},
                                           {"name": "1024x768", "w": 1024, "h": 768}))["geo"]
    assert [g["lane"] for g in geo] == ["768x1024", "1024x768"]
    for g in geo:
        fab, sec, nav = g["fab"], g["sec"], g["nav"]
        assert fab and sec and nav, g
        assert (fab["r"] - fab["l"], fab["b"] - fab["t"]) == (48, 48) and (sec["r"] - sec["l"], sec["b"] - sec["t"]) == (56, 48), g
        assert nav["r"] - fab["r"] == 8 and nav["t"] - fab["b"] == 12, g             # 칼럼 끝 안쪽, 하단 줄 위
        assert nav["r"] - sec["r"] == 4 and sec["t"] >= nav["t"] and sec["b"] <= nav["b"], g
        assert nav["r"] <= g["w"] and (g["w"] == 768 or nav["r"] - nav["l"] == 820), g


# ── 짝 시험 ─────────────────────────────────────────────────────────────

_HERE = re.compile(r'<div class="fabsec fabhere"[^>]*>.*?<div class="fabcells">(.*?)</div></div>', re.S)
_CELL = re.compile(r'<(a|button)\b([^>]*)\bdata-fk="([^"]+)"')


def _cells(html):
    """「이 화면」 칸 → [(열쇠, "addr" | "pact", 대상)]."""
    m = _HERE.search(html)
    out = []
    for tag, attrs, key in _CELL.findall(m.group(1) if m else ""):
        if tag == "a":
            out.append((key, "addr", re.search(r'\bhref="([^"]+)"', attrs).group(1).replace("&amp;", "&")))
        else:
            out.append((key, "pact", re.search(r'\bdata-fab-pact="([^"]+)"', attrs).group(1)))
    return out


def test_every_act_cell_has_its_target(live):
    """화면마다 「이 화면」 칸의 대상이 있다 — 주소 칸은 200 이나 302, 대신 누르는 칸은 본문의 `data-pact` 가 하나."""
    seen, bad = 0, []
    for addr in _population():
        st, html = live.get(addr)
        assert st == 200, (addr, st)
        for key, kind, target in _cells(html):
            seen += 1
            if kind == "addr":
                path = target[len(config.BASE_PATH):] if config.BASE_PATH and target.startswith(config.BASE_PATH) else target
                code, _loc, _b = live.get_raw(urllib.parse.urljoin(addr, path))
                if code not in (200, 302):
                    bad.append(f"{addr} 칸 {key}: {target} → {code}")
            else:
                # 화면 스크립트가 그리는 단추(Git 작업대의 보기 설정 — 스크립트가 본문에 인라인으로 실린다)는 객체 글 꼴 `'data-pact': '대상'` 이다
                n = html.count(f'data-pact="{target}"') + html.count(f"'data-pact': '{target}'")
                if n != 1:
                    bad.append(f'{addr} 칸 {key}: data-pact="{target}" 가 본문에 {n}개')
    assert seen, "「이 화면」 칸이 있는 화면이 모집단에 하나도 없다 — 그물이 비었다"
    assert not bad, "\n".join(bad)


# ── 이슈 목록 「더 보기」(판 4 결정 48) ──────────────────────────────────────

ACTS_JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live", "phone-acts.mjs")


@needs_browser
@needs_js
def test_issue_list_more_cell_opens_the_hidden_menu_in_view(live, tmp_path):
    """390x844 터치 폰 — 두 보기 쪽에서 지금 보기 칸이 켜지고, 「더 보기」 칸이 위에서 걷은 ⋯ 의 판을 맨 위와 굴린 자리 둘 다에서
    화면 안에 연다(누르면 판이 맨 위에 서고 지금 항목 그대로). 판 밖을 누르면 닫힌다."""
    spec = {"base": live.base, "addrs": ["/issues", "/issues?view=made"],
            "shots": os.environ.get("PHONE_ACTS_SHOTS", "")}
    f = tmp_path / "spec.json"
    f.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    p = subprocess.run(["node", ACTS_JS, str(f)], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "HOME": HOME, "PLAYWRIGHT_MODULE": PW})
    assert p.returncode == 0, p.stderr[-3000:]
    runs = json.loads(p.stdout.strip().splitlines()[-1])["runs"]
    if os.environ.get("PHONE_ACTS_DUMP"):
        with open(os.environ["PHONE_ACTS_DUMP"], "w", encoding="utf-8") as fh:
            json.dump(runs, fh, ensure_ascii=False, indent=1)
    assert len(runs) == 4
    on = {"/issues": "turn", "/issues?view=made": "made"}
    for r in runs:
        assert not r["errs"], r
        # 「보는 저장소」 칸은 「이 화면」에서 빠지고 「어디서나」 맨 앞 칸이 맡는다(#20420 ①) — DOM 차례는 `ui.seat` 대로
        assert [c[1] for c in r["cells"]] == ["더 보기"] + ["모두 펼치기"] * (r["addr"] == "/issues") + ["필터 칸", "막힌 이슈", "맡길 거리", "만든 순", "작업"], r
        assert [c[0] for c in r["cells"] if c[2] == "page"] == ([on[r["addr"]]] if r["addr"] in on else []), r
        assert not {"맡길 거리", "막힌 이슈"} & set(r["items"]), r                          # 칸에 이미 있어 폰의 ⋯ 판에서는 뺀다
        assert r["summary"] == 0, r                                    # ⋯ 는 위에서 걷었다
        assert r["open"] and not r["fab"] and r["inView"] and r["hit"], r
        assert r["items"][:3] == ["사슬 보기", "기술지원 시작", "조수 시작"] or "사슬 보기" in r["items"], r
        assert r["closed"], r


# ── 이슈 상세 칸 일곱(판 4 결정 47) ──────────────────────────────────────

IDACTS_JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live", "phone-idacts.mjs")


@needs_browser
@needs_js
def test_issue_detail_cells_reach_the_walked_head(live, tmp_path):
    """390x844 터치 폰 — 이슈 상세의 「이 화면」 칸 여덟(고객을 알아본 이슈다)이 서고 머리의 완료·편집·고정·⋯ 는 걷혔다(정보·대화 탭과 설정 줄은 남는다).
    「더 보기」·「이슈 설정」 칸은 시트를 화면 안에 열고 기기의 뒤로 한 번이 시트만 닫는다. 고정·완료 칸은 화면을 떠나지 않고 아래
    알림 줄에 「되돌리기」를 세우고, 되돌리면 처음 그대로다."""
    iid = FIX["issue"]
    spec = {"base": live.base, "addr": f"/issues/{iid}", "shots": os.environ.get("PHONE_IDACTS_SHOTS", "")}
    f = tmp_path / "spec.json"
    f.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    p = subprocess.run(["node", IDACTS_JS, str(f)], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "HOME": HOME, "PLAYWRIGHT_MODULE": PW})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert not got.get("fail") and not got["errs"], (got.get("fail"), got["errs"])
    assert got["cells"] == [["done", "완료로 닫기", False], ["cu", "고객 고치기", False], ["set", "이슈 설정", False], ["more", "더 보기", False],
                            ["edit", "편집", False], ["go", "답하기", False], ["pin", "고정", False], ["talk", "대화", False]]
    assert got["walked"] == [False, False, False, False, True, True]
    for k, label, panel in (("more", "더 보기", "panel"), ("set", "설정", "set")):
        assert got[k]["up"] and got[k]["label"] == label and got[k][panel] and got[k]["inView"] and not got[k]["fab"], got[k]
        assert not got[k + "Back"]["up"] and got[k + "Back"]["path"] == f"/issues/{iid}", got[k + "Back"]
    assert got["pin"] == {"toast": ["고정했다", True], "name": "고정 해제", "title": True, "path": f"/issues/{iid}"}
    assert got["pinUndo"]["name"] == "고정" and got["pinUndo"]["toast"][0] == "고정을 풀었다"
    assert got["done"]["toast"] == ["완료로 닫았다", True] and "done" not in got["done"]["keys"]
    assert got["doneUndo"]["path"] == f"/issues/{iid}"
    assert got["posts"].count(f"/issues/{iid}/pin") == 2 and got["posts"].count(f"/issues/{iid}/state") == 2
    assert got["backOnce"] == "/keys"                                # 뒤로 한 번이면 들어오기 전 화면
    assert got["go"] == {"hash": "#idec", "path": f"/issues/{iid}", "inView": True}     # 답하기 — 같은 쪽 결정 카드
    assert got["goBack"] == {"hash": "", "path": f"/issues/{iid}"}
    conn = tracker.connect()
    try:
        row = tracker.get(conn, iid)
    finally:
        conn.close()
    assert not row["pinned"] and row["state"] == "doing"


def test_field_rows_are_the_new_window_line_and_the_pick_button():
    """`/field` 위쪽에 남는 것은 「새 기술지원 창」 줄과 정리 띠 「골라 닫기」 둘이다(이슈 #20243 판 3 작업 16, 판단 37·40) — 시작 폼 칸은 폰에서 접혀
    위쪽에 서지 않는다."""
    assert [sel for sel, _n, _w in ui.PHONE_TOP["/field"]] == ["button.fw-new", ".fw-band button"]
    assert all(n == 1 for _s, n, _w in ui.PHONE_TOP["/field"])
