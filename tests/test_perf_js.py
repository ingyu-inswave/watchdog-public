"""web/perf.js 순수 부분(이슈 #20163) — 크기·속도 글, 프로세스 이름·명령줄 굵게, 코어 격자 열, 기다림 줄, 메모리 막대 폭, swap 장치 풀이,
표 줄 세우기. node 위 빈 창(`var window = {}`)으로 `window.wdPerf.pure` 만 부른다(test_statusbar_js.py 와 같은 방식). DOM·키·갱신은
tests/live/perf.mjs 가 사본 콘솔에서 잰다. node 가 없으면 건너뛴다."""
import json
import os
import re
import shutil
import subprocess

import pytest

import ui

GB = 1024 ** 3


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — perf.js 동작 검사를 건너뛴다")
    js = "var window = {};\n" + str(ui.PERF_JS) + "\nvar P = window.wdPerf.pure;\nconsole.log(JSON.stringify((function(){" + body + "})()));"
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30, env={**os.environ, "TZ": "Asia/Seoul"})
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _call(*exprs):
    return _run("return [" + ",".join(exprs) + "];")


def test_loads_without_a_document():
    """node 의 빈 창에서도 순수 부분만 내놓고 물러난다 — 화면 뼈대(`[data-perf]`)가 없으면 아무것도 그리지 않는다."""
    assert _run("return Object.keys(P).sort();") == sorted(
        ["size", "rate", "core1", "pname", "cmdHtml", "dots", "grid", "psiOver", "memParts", "swapLine", "sortRows", "topoText",
         "issueId", "topUsers", "nextView", "issueHref", "spark", "stateWord", "runText", "total", "pcTable", "gate", "shownName", "gpuHead", "gpuApps"])


def test_size_and_rate():
    """`statusbar._size` 와 같은 규칙 — 1024 단위, 99.95 넘으면 소수 없음, B 는 소수 없음. 없는 값은 「—」."""
    got = _call("P.size(0)", "P.size(1536)", f"P.size({66000453632})", "P.rate(65416.6)", "P.size(1023)", f"P.size({200 * GB})",
                "P.size(null)", "P.rate(null)", "P.core1(45.1)", "P.core1(290.4)")
    assert got == ["0B", "1.5K", "61.5G", "63.9K/s", "1023B", "200G", "—", "—", "0.5", "2.9"]
    import statusbar
    for b in (0, 1536, 66000453632, 1023, 200 * GB, 5 * 1024 ** 4):
        assert _call(f"P.size({b})") == [statusbar._size(b)], b


def test_pname_and_cmd_bold():
    got = _call('P.pname("2.1.340")', 'P.pname("python3")',
                'P.cmdHtml("/usr/bin/python3 x.py","python3")', 'P.cmdHtml("[pytest-xdist r","[pytest-xdist r")',
                'P.cmdHtml("<script>","x")', 'P.cmdHtml("claude --dangerously-skip-permissions","2.1.340")',
                'P.cmdHtml("/opt/x/chrome-headless-shell --a","chrome-headless")', 'P.cmdHtml(null,"x")',
                'P.cmdHtml("/c/chrome-headless-shell-linux64/chrome-headless-shell --x","chrome-headless")',
                'P.cmdHtml("/opt/Agmon App/agmon-app /opt/Agmon App/res/cli.mjs","agmon-app")', 'P.cmdHtml("tmux new -s a","tmux: server")')
    assert got[0] == "claude 2.1.340" and got[1] == "python3"
    assert got[2] == "/usr/bin/<b>python3</b> x.py" and got[2].count("<b>") == 1
    assert "<b>" not in got[3] and got[3] == "[pytest-xdist r"
    assert got[4] == "&lt;script&gt;"
    assert got[5] == "<b>claude</b> --dangerously-skip-permissions"        # 판 번호 이름은 「claude」 를 찾는다
    assert got[6] == "/opt/x/<b>chrome-headless-shell</b> --a"             # 15자에서 잘린 이름은 그 낱말 끝까지
    assert got[7] == ""
    assert got[8] == "/c/chrome-headless-shell-linux64/<b>chrome-headless-shell</b> --x"   # 디렉터리 이름이 아니라 실행 파일
    assert got[9] == "/opt/Agmon App/<b>agmon-app</b> /opt/Agmon App/res/cli.mjs"
    assert got[10] == "tmux new -s a"


def test_cmd_html_escapes_around_the_bold_name():
    got = _call('P.cmdHtml("a&b /bin/node \\"<x>\\"","node")')[0]
    assert got == 'a&amp;b /bin/<b>node</b> &quot;&lt;x&gt;&quot;'


def test_grid_columns_hybrid():
    topo = {"kind": "hybrid", "p": list(range(16)), "e": list(range(16, 24)), "p_cores": 8, "threads": 2}
    assert _call(f"P.grid({json.dumps(topo)}, 24)") == [[["P코어", list(range(8))], ["P코어", list(range(8, 16))], ["E코어", list(range(16, 24))]]]
    assert _call(f"P.topoText({json.dumps(topo)}, 24)") == ["논리 CPU 24 · P코어 8개×2스레드 + E코어 8개"]


def test_grid_columns_plain():
    """하이브리드가 아니거나 sysfs 가 없으면 P/E 를 가르지 않고 열마다 8칸으로 흐른다(Review Focus 2)."""
    got = _call('P.grid({"kind":"plain","cores":6,"threads":2}, 12)', "P.grid(null, 3)",
                'P.grid({"kind":"hybrid","p":[0,1],"e":[],"p_cores":1,"threads":2}, 2)',
                'P.topoText({"kind":"plain","cores":6,"threads":2}, 12)', 'P.topoText({"kind":"plain","cores":null,"threads":null}, 4)')
    assert got[0] == [["CPU", list(range(8))], ["CPU", [8, 9, 10, 11]]]
    assert got[1] == [["CPU", [0, 1, 2]]]
    assert got[2] == [["CPU", [0, 1]]]                                     # E 코어를 못 읽은 하이브리드도 그냥 흐른다
    assert got[3] == "논리 CPU 12 · 코어 6개×2스레드" and got[4] == "논리 CPU 4"


def test_psi_over_picks_levels_largest_first():
    """문턱을 넘은 기다린 시간의 열쇠 — 큰 것부터. PSI 를 못 읽는 커널은 빈 목록(사실 줄이 「못 읽음」이라 말한다)."""
    got = _call('P.psiOver(null, 10)', 'P.psiOver({"cpu":13.4,"memory":0,"io":0.6}, 10)', 'P.psiOver({"cpu":0.2,"memory":0,"io":9.6}, 10)',
                'P.psiOver({"cpu":10.4,"memory":12,"io":null}, 10)', 'P.psiOver({"cpu":0,"memory":0,"io":9.96}, 10)', 'P.psiOver({"cpu":9.94,"memory":0,"io":0}, 10)')
    assert got == [[], ["cpu"], [], ["memory", "cpu"], ["io"], []]       # 9.96 은 화면이 10.0 으로 보이는 값이라 넘은 것이다


def test_view_cycles_name_one_issue():
    """단축키 v — 이름별 → 프로세스별 → 이슈별 → 이름별(이슈 #20268). 보는 법 단추는 셋이고 이슈별이 마지막이다."""
    assert _call('P.nextView("name")', 'P.nextView("one")', 'P.nextView("issue")', 'P.nextView("x")') == ["one", "issue", "name", "name"]
    js = str(ui.PERF_JS)
    assert re.findall(r'data-view="(\w+)"', js) == ["name", "one", "issue"] and ">이슈별</button>" in js
    assert "setView(nextView(view))" in js


def test_wait_line_top_users_by_view():
    """기다림 줄 「가장 많이 쓰는 것」 — 이름별은 이름 둘, 이슈별은 이슈 둘(「그 밖」 제외), 프로세스별·재는 중은 없음."""
    rows = ('[{"name":"java","kind":null,"cpu":50},{"name":"#7 느린 <이슈>","kind":"issue","iid":7,"cpu":300},'
            '{"name":"그 밖","kind":"other","cpu":900},{"name":"이슈 없는 세션","kind":"free","cpu":120},{"name":"#9","kind":"issue","iid":9,"cpu":10}]')
    got = _call(f'P.topUsers({{"state":"ready","view":"name","rows":{rows}}})',
                f'P.topUsers({{"state":"ready","view":"issue","rows":{rows}}})',
                f'P.topUsers({{"state":"ready","view":"one","rows":{rows}}})',
                f'P.topUsers({{"state":"measuring","view":"issue","rows":{rows}}})', 'P.topUsers(null)')
    assert got[0].startswith("<b>그 밖</b> 9.0코어") and "<b>#7" in got[0]       # 이름별은 그대로 위 둘(이 값에서는 종류를 보지 않는다)
    assert got[1] == "<b>#7 느린 &lt;이슈&gt;</b> 3.0코어 · <b>이슈 없는 세션</b> 1.2코어"
    assert got[2] == got[3] == got[4] == ""


def test_issue_links_only_for_issue_and_numbered_gate_rows():
    got = _call('P.issueId({"kind":"issue","iid":7})', 'P.issueId({"kind":"gate","iid":12})', 'P.issueId({"kind":"gate","iid":null})',
                'P.issueId({"kind":"free","iid":null})', 'P.issueId({"kind":"other"})', 'P.issueId({})', 'P.issueId(null)',
                'P.issueId({"kind":"issue","iid":0})')
    assert got == [7, 12, None, None, None, None, None, 0]
    js = str(ui.PERF_JS)
    assert "(window.WD_BASE || '') + '/issues/'" in js                         # 주소 접두를 붙인다
    assert "e.target.closest('a.iss')" in js                                   # 링크 누름은 줄을 펼치지 않는다


def test_wait_level_matches_the_server():
    """탭 줄 표지(서버 `perf_view.wait_level`)와 화면의 모자람 판정(`psiOver`)이 같은 값에서 같은 말을 한다."""
    import perf_view
    for psi in ({"cpu": 9.94, "memory": 0, "io": 0}, {"cpu": 9.96, "memory": 0, "io": 0}, {"cpu": 10, "memory": None, "io": 3},
                {"cpu": 0.0, "memory": 0.0, "io": 0.0}):
        assert (len(_call(f"P.psiOver({json.dumps(psi)}, 10)")[0]) > 0) is (perf_view.wait_level(psi) == "warn"), psi


def test_mem_parts_widths_sum_to_100():
    m = {"total": 66000453632, "used": 31223255040, "cache": 29018611712, "free": 3982557184, "avail": 33001168896}
    for x in (m, {**m, "cache": None, "free": None}, {**m, "used": 0, "cache": 0, "free": 0}):
        w = _call(f"P.memParts({json.dumps(x)})")[0]
        assert abs(w["u"] + w["c"] + w["f"] - 100) <= 0.1, (x, w)
    w = _call(f"P.memParts({json.dumps(m)})")[0]
    assert w["u"] > w["c"] > w["f"] > 0


def test_swap_file_all_zero_says_0B():
    zram = {"name": "/dev/zram0", "kind": "zram", "size": 33 * GB, "used": 12 * GB, "prio": 100, "hist": [12 * GB],
            "zram": {"orig": 12109254656, "compr": 5011751515, "mem_used": 5103833088}}
    file96 = {"name": "/swap64.img", "kind": "file", "size": 64 * GB, "used": 0, "prio": -1, "hist": [0] * 96, "zram": None}
    got = _call(f"P.swapLine({json.dumps(file96)}, {json.dumps(zram)})", f"P.swapLine({json.dumps(zram)}, null)",
                f"P.swapLine({json.dumps({**file96, 'hist': [None, 0, 0]})}, {json.dumps(zram)})",
                f"P.swapLine({json.dumps({**file96, 'hist': [0, 4096]})}, null)",
                f"P.swapLine({json.dumps({**zram, 'zram': None})}, null)",
                f"P.swapLine({json.dumps({**file96, 'name': '/a<b>'})}, {json.dumps(file96)})")
    assert got[0] == "/swap64.img · zram 이 차면 쓴다 · 8분 내내 0B"
    assert "실제로 차지한 메모리" in got[1] and "2.4배 압축" in got[1] and got[1].endswith("먼저 쓴다")
    assert got[2].endswith("지금까지 0B") and "8분 내내" not in got[2]       # 막 뜬 콘솔 — 8분이 안 찼다
    assert "0B" not in got[3]
    assert got[4] == "압축 값 못 읽음 · 먼저 쓴다"
    assert got[5].startswith("/a&lt;b&gt; · 앞 swap 이 차면 쓴다")


def test_sort_rows_keeps_server_order_ties():
    rows = [{"key": "a", "cpu": 10, "rss": 5}, {"key": "b", "cpu": 30, "rss": 5}, {"key": "c", "cpu": 10, "rss": 9},
            {"key": "d", "cpu": 30, "rss": 1}, {"key": "e", "cpu": None, "rss": 2}]
    got = _call(f"P.sortRows({json.dumps(rows)}, 'cpu').map(function(r){{return r.key;}})",
                f"P.sortRows({json.dumps(rows)}, 'rss').map(function(r){{return r.key;}})")
    assert got == [["b", "d", "a", "c", "e"], ["c", "a", "b", "e", "d"]]


def test_dots_height_and_right_edge():
    """그래프 높이는 점 줄 수 × 4px(CPU 32줄 = 128px, 폰 20줄 = 80px — K2). 오른쪽 끝 열이 지금, 빈 값·0 은 점이 없다."""
    svg = _call("P.dots([null, 0, 50, 100], {rows: 32})")[0]
    assert 'style="height:128px"' in svg and 'viewBox="0 0 288 128"' in svg
    assert svg.count("<path") == 1 and "M286.5 126h0" in svg and "M283.5 126h0" in svg
    assert re.search(r"M286\.5 126h0(m0-4h0){31}", svg)                     # 100% 는 32점
    phone = _call("P.dots([1], {rows: 20, tone: function(){return 'wr';}})")[0]
    assert 'style="height:80px"' in phone and 'class="wr"' in phone


def test_icons_are_literal_calls():
    """아이콘 이름은 글자 그대로 `icon('…')` — `icon_scan.RE_CALL` 이 보는 꼴만 쓴다. 쓰는 이름은 모두 폰트 안에 있다."""
    import icon_scan
    js = str(ui.PERF_JS)
    names = set(icon_scan.RE_CALL.findall(js))
    assert names == {"warning", "info", "pause", "expand_more", "sort", "progress_activity", "arrow_right_alt", "priority_high"}
    have = set(open(os.path.join(os.path.dirname(__file__), "..", "assets", "msr-icons.txt"), encoding="utf-8").read().split())
    assert names <= have
    assert not re.search(r"\bicon\(\s*[a-zA-Z_]", js.replace("function icon(n, fill)", ""))      # 변수·삼항 안 이름 없음


def test_check_tab_is_found_by_its_address_not_by_order():
    """점검 탭은 주소로 찾는다(이슈 #20228) — 탭 줄이 「성능 · PC · 점검」이라 `aria-current` 가 아닌 첫 탭은 PC 탭이다.
    차례로 찾으면 「점검 탭 열기」·디스크 판 링크가 PC 탭으로 가고, 점검 실패 수가 PC 탭 표지를 덮는다."""
    import perf_view
    js = str(ui.PERF_JS)
    assert "a.tab:not([aria-current])" not in js
    sel = '.itabs a.tab[href$="' + perf_view.CHECK_PATH.lstrip("/") + '"]'   # 앞 / 를 빼야 접두 그물(test_base_path)이 주소로 안 본다
    assert js.count(sel) == 2, sel          # checkHref·tabs
    h = perf_view.render_page(bad=3, warn="", pc_bad={"down": 1, "fix": 0})
    tabs = re.findall(r'<a class="tab" href="([^"]+)"[^>]*>([^<]+)', h)
    assert [label.strip() for href, label in tabs if href.endswith(perf_view.CHECK_PATH)] == ["점검"]


def test_scripts_contract_with_the_page():
    """뼈대(`perf_view.render_page`)와 그리기가 같은 표지를 쓴다 — data-perf·data-src·data-tick, 탭 줄 `.itabs .tsub`."""
    import perf_view
    h = perf_view.render_page(bad=None, warn="")
    js = str(ui.PERF_JS)
    for needle in ("[data-perf]", "data-src", "data-tick", ".itabs .tsub"):
        assert needle in js, needle
    assert "data-perf" in h and 'class="tsub"' in h and 'class="itabs"' in h
    # 판 머리 id — 상태 표시줄 링크 조각(/infra#cpu …)이 가리킨다
    for pid in ("cpu", "mem", "swap", "procs", "disk", "net"):
        assert f'id="{pid}"' in js, pid
    # 키는 창 캡처로 keys.js 보다 먼저 받고, 받은 키는 막는다
    assert "window.addEventListener('keydown'" in js and "}, true);" in js and "stopImmediatePropagation" in js


# ── 등록 PC 줄(이슈 #20559) ──

LIM = {"cpu": 90, "mem": 90, "psi": 10, "load": 1}


def _pc(name, ncpu, cpu, *, state="ok", mem=None, load=None, psi=None, runs=(), hist=None, alert=False, last=None, local=False):
    return {"name": name, "local": local, "state": state, "alert": alert, "ncpu": ncpu, "cpu": cpu, "hist": hist if hist is not None else [cpu] * 96,
            "mem": mem, "mem_hist": [], "load": load, "psi": psi, "runs": list(runs), "last": last, "home": None}


def _total(pcs):
    return _call(f"P.total({json.dumps(pcs)}, {json.dumps(LIM)})")[0]


def test_total_weights_cpu_by_logical_cpu_count():
    """전체 CPU 는 쓰는 CPU ÷ 전체 CPU — 24스레드 98%·8스레드 0%·20스레드 22% 가 40% 가 아니라 54%(결정 5). 메모리·부하도 같은 무게."""
    pcs = [_pc("tower", 24, 98, mem={"used": 65, "total": 100}, load=[24, 0, 0], local=True),
           _pc("lg", 8, 0, mem={"used": 24, "total": 100}, load=[0, 0, 0]),
           _pc("x1", 20, 22, mem={"used": 43, "total": 100}, load=[2.6, 0, 0])]
    t = _total(pcs)
    assert t["live"] == 3 and t["missing"] == 0 and t["cores"] == 52
    assert round(t["cpu"]) == 54 and round(sum(p["cpu"] for p in pcs) / 3) == 40
    assert round(t["mem"] * 10) / 10 == 44.0 and round(t["load"] * 1000) == round((24 + 0 + 2.6) / 52 * 1000)
    assert t["hist"][-1] == t["cpu"] and len(t["hist"]) == 96


def test_total_leaves_out_unmeasured_pcs_everywhere_and_says_so():
    """CPU 값이 없는 PC(옛 프로그램·재는 중·안 닿음)는 CPU·메모리·부하 모두에서 같이 빠진다(결정 28) — 그 수는 `live`, 빠진 수는 `missing`.
    그래프는 CPU 가 있는 PC 가 모두 값을 가진 칸만 찍는다."""
    pcs = [_pc("a", 10, 50, mem={"used": 50, "total": 100}, load=[5, 0, 0], hist=[None] * 10 + [50] * 86),
           _pc("old", 10, None, state="old", mem={"used": 100, "total": 100}, load=[10, 0, 0], hist=[]),
           _pc("b", 30, 10, mem={"used": 10, "total": 100}, load=[3, 0, 0], hist=[10] * 96),
           _pc("d", 10, None, state="down", last=1.0, hist=[])]
    t = _total(pcs)
    assert (t["live"], t["missing"], t["cores"]) == (2, 2, 40)
    assert round(t["cpu"]) == 20 and round(t["mem"]) == 30 and round(t["load"] * 1000) == 200   # 40 코어에 부하 8 — 옛 PC 의 값이 안 섞인다
    assert t["hist"][:10] == [None] * 10 and round(t["hist"][-1]) == 20
    assert _total([_pc("d", 10, None, state="down", hist=[])])["cpu"] is None
    assert _total([])["cpu"] is None


def test_total_counts_attention_and_runs():
    """「주의 n대」 = 모자람 + 늘 켜 둔 PC 의 안 닿음(결정 29). 가끔 켜는 PC 의 안 닿음은 세지 않는다. 도는 실행은 안 닿는 PC 를 뺀다."""
    run = {"repo": "e", "kind": "esq-test", "issue_id": 7, "label": "x", "mins": 3}
    pcs = [_pc("a", 8, 10, psi={"cpu": 12, "memory": 0, "io": 0}, runs=[run, run]), _pc("b", 8, 10, psi={"cpu": 1, "memory": 0, "io": 0}),
           _pc("c", 8, None, state="down", alert=True, last=1.0, runs=[run]), _pc("d", 8, None, state="down", alert=False, last=1.0)]
    t = _total(pcs)
    assert t["short"] == 2 and t["runs"] == 2


def test_state_words_only_when_something_needs_doing():
    """상태 낱말은 손쓸 것이 있을 때만(결정 4) — 모자람(PSI 가장 큰 것)·안 닿음(마지막 HH:MM). 바쁘다는 낱말은 없다."""
    import datetime
    import zoneinfo
    last = 1797638545.0
    hm = datetime.datetime.fromtimestamp(last, zoneinfo.ZoneInfo("Asia/Seoul")).strftime("%H:%M")
    ps = {"cpu": 12, "memory": 30, "io": 0}
    got = _call(f'P.stateWord({json.dumps(_pc("a", 8, 99, psi=ps))}, 10)', f'P.stateWord({json.dumps(_pc("a", 8, 99, psi={"cpu": 99, "memory": 1, "io": 9.94}))}, 10)',
                f'P.stateWord({json.dumps(_pc("a", 8, 1, psi={"cpu": 1, "memory": 1, "io": 11}))}, 10)',
                f'P.stateWord({json.dumps(_pc("a", 8, 1, state="down", last=last, alert=True))}, 10)', f'P.stateWord({json.dumps(_pc("a", 8, 1, state="down", last=last))}, 10)',
                f'P.stateWord({json.dumps(_pc("a", 8, 1, state="old"))}, 10)')
    assert got[0] == {"w": "메모리 모자람", "ic": "warning", "c": "wr", "n": ""}          # 넘은 것 가운데 가장 큰 것
    assert got[1]["w"] == "CPU 모자람" and got[2]["w"] == "디스크 밀림"
    assert got[3] == {"w": "닿지 않음", "ic": "priority_high", "c": "dg", "n": "· 마지막 " + hm}
    assert got[4]["c"] == "mu" and got[4]["w"] == "닿지 않음"                                 # 가끔 켜는 PC — 위험색이 아니다
    assert _call(f'P.stateWord({json.dumps({**_pc("a", 8, 1, state="down"), "lost": "이름 안 풀림"})}, 10)')[0]["w"] == "이름 안 풀림"
    assert got[5]["w"] == "" and got[5]["c"] == "mu"                                         # 옛 프로그램은 낱말이 아니라 줄 글로 말한다


def test_run_text_oldest_first_and_escaped():
    r = lambda k, i, m: {"repo": "e", "kind": k, "issue_id": i, "label": "", "mins": m}   # noqa: E731
    got = _call(f'P.runText({json.dumps(_pc("a", 8, 1, runs=[r("esq-test", None, 3), r("claude-test", 20559, 14)]))})',
                f'P.runText({json.dumps(_pc("a", 8, 1, runs=[r("<b>x</b>", 5, 1)]))})', f'P.runText({json.dumps(_pc("a", 8, 1))})',
                f'P.runText({json.dumps(_pc("a", 8, None, state="down", runs=[r("esq-test", 1, 3)]))})')
    assert got[0] == "claude-test #20559 · 14분째 · 외 1건"       # 가장 오래 돈 하나와 나머지 수
    assert got[1] == "&lt;b&gt;x&lt;/b&gt; #5 · 1분째" and got[2] == "" and got[3] == ""


def test_spark_columns_and_warn_tone():
    """8분 96칸을 cols 칸으로 나눠 칸 평균 — 폭은 cols × 4px, 칸 평균이 문턱 이상이면 주의색 줄."""
    svg = _call("P.spark([0].concat(new Array(95).fill(100)), 24, 6, 90)")[0]
    assert 'viewBox="0 0 96 24"' in svg and 'style="width:96px;height:24px"' in svg and 'class="pf-dots sp-24"' in svg
    assert svg.count('class="wr"') == 1 and 'class="k"' in svg and "M2 22h0" in svg           # 첫 칸 평균 75 는 보통색, 나머지는 주의색
    assert _call("P.spark([], 16, 6, 90)")[0].count("<path") == 0                                # 값이 없으면 바닥선만
    assert 'viewBox="0 0 64 24"' in _call("P.spark([50], 16, 6, 90)")[0]


def test_pc_table_marks_selected_escapes_and_single_pc_is_not_a_link():
    """줄은 `a.pr[data-pick]`(고르는 링크), 고른 줄에 aria-current. 이름은 esc·인코딩, 한 대면 「전체」 줄도 링크도 없이 줄 하나."""
    pcs = [_pc('x<1>"', 8, 50, mem={"used": 1, "total": 2}, load=[1, 1, 1], local=True), _pc("lg", 8, 5, mem={"used": 1, "total": 2}, load=[1, 1, 1])]
    h = _call(f"P.pcTable({json.dumps({'pcs': pcs, 'want': 'lg', 'L': LIM, 'paused': False, 'stale': False})})")[0]
    assert h.count('class="pr"') == 2 and h.count("data-pick=") == 2 and h.count('class="pr tot"') == 1 and h.count('id="pf-pause"') == 1
    assert 'data-pick="x&lt;1&gt;&quot;"' in h and 'href="?pc=x%3C1%3E%22"' in h and "<1>" not in h
    assert re.search(r'<a class="pr" href="\?pc=lg" data-pick="lg" data-pact="pc-lg" aria-current="true"', h) and h.count("aria-current") == 1
    one = _call(f"P.pcTable({json.dumps({'pcs': pcs[:1], 'want': '', 'L': LIM, 'paused': True, 'stale': True})})")[0]
    assert "<a " not in one and 'class="pr tot"' not in one and one.count('id="pf-pause"') == 1 and 'aria-pressed="true"' in one and 'class="pcl stale"' in one
    assert "메모리" in one and "부하" in one and 'class="lb">CPU' in one                      # 한 대면 줄에 값 이름이 붙는다(전체 줄이 열 이름을 못 겸한다)


def test_pc_table_row_wording_per_state():
    pcs = [_pc("ok", 8, 50, mem={"used": 1, "total": 2}, load=[1, 1, 1]), _pc("old", 8, None, state="old", mem={"used": 1, "total": 2}),
           _pc("wait", 8, None, state="wait"), {**_pc("dry", 8, None, state="wait"), "dry": True}, _pc("down", 8, None, state="down", last=1.0, alert=True, hist=[])]
    h = _call(f"P.pcTable({json.dumps({'pcs': pcs, 'want': 'ok', 'L': LIM})})")[0]
    assert "옛 프로그램" in h and "재는 중" in h and "값 못 받음" in h and "닿지 않음" in h and "닿으면 다시 찬다" in h and "1대 합" in h            # 값 있는 PC 는 하나뿐


def test_gate_drops_answers_that_a_newer_ask_overtook():
    """늦게 온 옛 답은 버린다 — 새로 물은 뒤에는 앞 물음의 답이 거짓이다. 이름이 모르는 것이면 서버가 이 머신으로 답한 것이라 그 PC 로 돌아온다."""
    got = _run("var g = P.gate(), a = g.next(), b = g.next(); return [g.live(a), g.live(b), g.live(g.next()), g.live(b)];")
    assert got == [False, True, True, False]
    j = json.dumps({"pc": "tower", "pcs": [{"name": "tower"}, {"name": "lg"}]})
    assert _call(f"P.shownName('lg', {j})", f"P.shownName('gone', {j})", f"P.shownName('', {j})", "P.shownName('x', null)") == ["lg", "tower", "tower", ""]


def test_pc_table_without_pcs_still_has_the_pause_button():
    """서버가 PC 줄을 못 주면(옛 답) 줄은 없어도 멈춤 단추 하나는 남는다 — 키 p 와 단추가 같은 일을 한다."""
    h = _call("P.pcTable({pcs: [], want: '', L: {}, paused: false})", "P.pcTable({})")
    assert all(x.count('id="pf-pause"') == 1 and "<a " not in x for x in h)


# ── GPU(이슈 #20864) ────────────────────────────────────────────────────────────

CARD = {"id": "0000:01:00.0", "name": "NVIDIA <b>4090", "util": 45.4, "used": 6 * GB, "total": 24 * GB, "temp": 61.0, "asleep": False, "why": "", "hist": []}


def _text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def test_gpu_card_says_use_memory_and_temperature():
    one, two, bare = _call(f"P.gpuHead({json.dumps(CARD)}, 0)", f"P.gpuHead({json.dumps(CARD)}, 2)",
                           f"P.gpuHead({json.dumps({**CARD, 'util': None, 'used': None, 'total': None, 'temp': None})}, 0)")
    assert "NVIDIA &lt;b&gt;4090" in one and "width:25%" in one and "0000:01:00.0" not in one and _text(two).startswith("GPU 2 NVIDIA") and "GPU" not in _text(one)
    assert _text(one).endswith("사용률 45% 메모리 6.0G / 24.0G 온도 61°")
    assert "사용률 — 메모리 — / —" in _text(bare) and "온도" not in bare


def test_gpu_card_that_could_not_be_read_gives_the_reason_not_zeros():
    bad, nap = _call(f"P.gpuHead({json.dumps({**CARD, 'why': '드라이버 <x>'})}, 0)", f"P.gpuHead({json.dumps({**CARD, 'asleep': True})}, 0)")
    assert "GPU 는 있는데 값을 못 읽었다 — 드라이버 &lt;x&gt;" in bad and "사용률" not in bad
    assert "쉬는 중" in nap and "사용률" not in nap


def test_gpu_processes_or_nothing():
    apps = [{"pid": 7, "gpu": "0000:01:00.0", "mem": 2 * GB, "name": "python3 <x>"}, {"pid": 8, "gpu": None, "mem": None, "name": "b"}]
    none, empty, some = _call(f"P.gpuApps({json.dumps({'cards': [CARD], 'apps': None, 'apps_more': 0})})",
                              f"P.gpuApps({json.dumps({'cards': [CARD], 'apps': [], 'apps_more': 0})})",
                              f"P.gpuApps({json.dumps({'cards': [CARD], 'apps': apps, 'apps_more': 3})})")
    assert none == empty == "" and "python3 &lt;x&gt;" in some and "2.0G" in some and "외 3개" in some and "GPU 1" not in some


def test_gpu_processes_point_at_the_card_number_when_there_are_many():
    cards = [CARD, {**CARD, "id": "0000:02:00.0"}]
    apps = [{"pid": 7, "gpu": "0000:02:00.0", "mem": GB, "name": "a"}, {"pid": 8, "gpu": None, "mem": GB, "name": "b"}]
    two, = _call(f"P.gpuApps({json.dumps({'cards': cards, 'apps': apps, 'apps_more': 0})})")
    assert _text(two).endswith("7 a GPU 2 1.0G 8 b 1.0G") and "0000:" not in two


def test_gpu_process_list_that_could_not_be_read_says_why():
    bad, = _call(f"P.gpuApps({json.dumps({'cards': [CARD], 'apps': None, 'apps_more': 0, 'apps_why': '멈췄다 <x>'})})")
    assert "프로세스 목록을 못 읽었다 — 멈췄다 &lt;x&gt;" in bad
