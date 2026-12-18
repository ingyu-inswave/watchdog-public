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
        ["size", "rate", "core1", "pname", "cmdHtml", "dots", "grid", "waitText", "memParts", "swapLine", "sortRows", "topoText",
         "issueId", "topUsers", "nextView", "issueHref"])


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


def test_wait_line_without_psi():
    got = _call('P.waitText(null, {"now":46}, 10)', 'P.waitText({"cpu":13.4,"memory":0,"io":0.6}, {"now":46}, 10)',
                'P.waitText({"cpu":0.2,"memory":0,"io":9.6}, {"now":46}, 10)', 'P.waitText({"cpu":10.4,"memory":12,"io":null}, {}, 10)',
                'P.waitText({"cpu":0,"memory":0,"io":9.96}, {}, 10)', 'P.waitText(null, {"now":null}, 10)')
    assert got[0] == {"warn": False, "l1": "CPU 사용률 46%"}
    assert got[1] == {"warn": True, "l1": "CPU 가 모자라다"}
    assert got[2] == {"warn": False, "l1": "자원이 넉넉하다"}
    assert got[3] == {"warn": True, "l1": "메모리가 모자라다"}               # 넘은 것 가운데 가장 큰 것
    assert got[4] == {"warn": True, "l1": "디스크가 밀린다"}                 # 화면이 보이는 소수 한 자리(10.0)로 잰다 — perf_view.wait_level 과 같다
    assert got[5] == {"warn": False, "l1": "CPU 사용률 못 읽음"}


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
    """탭 줄 표지(서버 `perf_view.wait_level`)와 기다림 줄(화면 `waitText`)이 같은 값에서 같은 판정이다."""
    import perf_view
    for psi in ({"cpu": 9.94, "memory": 0, "io": 0}, {"cpu": 9.96, "memory": 0, "io": 0}, {"cpu": 10, "memory": None, "io": 3},
                {"cpu": 0.0, "memory": 0.0, "io": 0.0}):
        assert _call(f"P.waitText({json.dumps(psi)}, {{}}, 10).warn")[0] is (perf_view.wait_level(psi) == "warn"), psi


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
    assert names == {"check_circle", "warning", "info", "pause", "expand_more", "arrow_downward", "progress_activity", "arrow_right_alt"}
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
