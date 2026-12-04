import talkhl


def test_lexer_for_picks_by_name_path_and_fallback():
    assert talkhl.lexer_for(name="sql").name == "SQL"
    assert talkhl.lexer_for(name="pytb") is not None
    assert talkhl.lexer_for(name="text") is None and talkhl.lexer_for(name="zzz") is None
    assert talkhl.lexer_for(path="/w/a/B.java").name == "Java"
    assert talkhl.lexer_for(path="bin/x", text="#!/bin/bash\necho 1\n").name == "Bash"   # shebang 폴백(codeview)
    assert talkhl.lexer_for(path="/tmp/run.log") is None


def test_hl_lines_keeps_line_count_on_crlf_multiline_tokens_and_errors(monkeypatch):
    src = 'class A {\n  /* 한글\n   주석 */\n  int a = 1;\n}'          # 끝 개행 없음 + 여러 줄 토큰
    out = talkhl.hl_lines(src, talkhl.lexer_for(path="A.java"))
    assert len(out) == 5 and '<span class="kt">int</span>' in out[3]
    assert '<span class="w">' not in "".join(out)                    # 공백 토큰은 벗긴다
    assert len(talkhl.hl_lines("a\r\nb\r\n", talkhl.lexer_for(name="bash"))) == 2
    # 줄 가운데 단독 CR — pygments 는 줄바꿈으로 바꿔 줄이 하나 는다. 어긋나면 맨글(줄이 밀려 엉뚱한 줄을 보이지 않게)
    assert talkhl.hl_lines("echo a\rb\necho c\n", talkhl.lexer_for(name="bash")) == ["echo a\rb", "echo c"]
    assert talkhl.hl_lines("", talkhl.lexer_for(name="json")) == []
    assert talkhl.hl_lines("<b>", None) == ["&lt;b&gt;"]
    java = talkhl.lexer_for(path="A.java")
    assert '<span class="kt">int</span>' in talkhl.hl_lines("int a;\n<x>", java)[0]   # 바꿔치기 전엔 칠한다
    import pygments
    monkeypatch.setattr(pygments, "highlight", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    out = talkhl.hl_lines("int a;\n<x>", java)
    assert "<span" not in "".join(out) and out == ["int a;", "&lt;x&gt;"]       # 터지면 그 칸만 맨글


def test_memo_reuses_and_evicts_by_count():
    talkhl.memo_clear()
    calls = []
    make = lambda: (calls.append(1), "<p>x</p>")[1]
    assert talkhl.memo(["a", {"k": 1}], make) == talkhl.memo(["a", {"k": 1}], make) == "<p>x</p>"
    assert len(calls) == 1
    talkhl.memo(["a", {"k": 2}], make)
    assert len(calls) == 2 and talkhl.memo_size()[0] == 2


def test_memo_evicts_least_recent_by_count_and_bytes_and_skips_oversize(monkeypatch):
    monkeypatch.setattr(talkhl, "MEMO_MAX", 2)
    monkeypatch.setattr(talkhl, "MEMO_BYTES", 10)
    talkhl.memo_clear()
    never = lambda: "MADE"                                    # 맞으면 부르지 않는다
    talkhl.memo(["a"], lambda: "aa")
    talkhl.memo(["b"], lambda: "bb")
    assert talkhl.memo(["a"], never) == "aa"                  # 꺼내기가 a 를 새로 만든다
    talkhl.memo(["c"], lambda: "cc")                          # 칸 수 초과 — 가장 오래 안 쓴 b 를 버린다
    assert talkhl.memo_size() == (2, 4)
    assert talkhl.memo(["a"], never) == "aa" and talkhl.memo(["c"], never) == "cc"
    assert talkhl.memo(["b"], never) == "MADE"                # b 는 버려졌다
    talkhl.memo_clear()
    talkhl.memo(["x"], lambda: "1234567")
    talkhl.memo(["y"], lambda: "12345")                       # 7 + 5 > 10 — 글자 수로 x 를 버린다
    assert talkhl.memo_size() == (1, 5)
    assert talkhl.memo(["z"], lambda: "z" * 11) == "z" * 11   # 한 값이 상한보다 크면 돌려만 준다
    assert talkhl.memo_size() == (1, 5)
    assert talkhl.memo(["z"], never) == "MADE"
    talkhl.memo_clear()


def test_sniff_json_whole_text_decides_and_bracket_logs_are_plain():
    big = "[\n" + ",\n".join(f'  {{"i": {i}}}' for i in range(300)) + "\n]"
    assert talkhl.sniff_result("issue show 2237", big) == ("json", "")
    assert talkhl.sniff_result("x", '{\n  "id": 2237,\n  "title": "잘린') == ("json", "")
    assert talkhl.sniff_result("x", "[guard] 막음: 같은 이슈에 산 세션\n[guard] 끝") == ("plain", "")


def test_sniff_order_diff_stack_grep_and_plain():
    assert talkhl.sniff_result("git diff", "diff --git a/A.java b/A.java\n@@ -1 +1 @@\n-a\n+b") == ("diff", "")
    js = "Exception in x\n\tat com.a.B.c(B.java:12)\n\tat com.a.D.e(D.java:3)"
    assert talkhl.sniff_result("./gradlew test", js) == ("jstack", "")
    assert talkhl.sniff_result("python3 x.py", "Traceback (most recent call last):\n  File \"x.py\", line 1") == ("pystack", "")
    g = "menu/A.java:35:  when(x)\nmenu/B.java:40:  y()\n--\nmenu/C.java:2:z"
    assert talkhl.sniff_result("rg -n when", g) == ("grep", "")
    assert talkhl.sniff_result("git log --oneline -1", "24976b731c [#2236] 머지") == ("plain", "")


def test_sniff_order_and_thresholds_pin_the_boundaries():
    assert talkhl.sniff_result("x", '{"a": 1,\n@@ -1 +1 @@') == ("json", "")             # JSON 이 바뀐 곳보다 먼저
    assert talkhl.sniff_result("x", "\tat com.a.B.c(B.java:12)") == ("plain", "")        # at 한 줄은 스택이 아니다
    g2 = "a/B.java:1:x\na/B.java:2:y\n머리\n가운데\n끝"
    assert talkhl.sniff_result("x", g2) == ("plain", "")                                  # 찾기 줄 2/5 — 절반 미만
    assert talkhl.sniff_result("x", g2.rsplit("\n", 1)[0]) == ("grep", "")               # 2/4 — 절반
    assert talkhl.sniff_result("cat a/B.java; cat a/C.py", "x") == ("plain", "")          # 확장자 둘
    assert talkhl.sniff_fence('{"a": 1') == ""                                            # 울타리는 읽혀야 JSON


def test_deeply_nested_json_does_not_raise():
    deep = "[" * 100000                                                                   # json.loads → RecursionError
    assert talkhl.sniff_result("x", deep) == ("plain", "")
    assert talkhl.sniff_fence(deep) == ""


def test_diff_header_zone_ends_at_first_hunk():
    d = talkhl.result_rows("git diff", "diff --git a/q.sql b/q.sql\n--- a/q.sql\n+++ b/q.sql\n@@ -1,2 +1 @@\n"
                                       "--- old comment\n select 1;", kind="diff", ext="")
    assert d[1].startswith('<span class="dl hdr">') and d[2].startswith('<span class="dl hdr">')
    assert d[4].startswith('<span class="dl del"><span class="sg">-</span>')               # 지운 SQL 주석 `-- old comment`
    bare = talkhl.result_rows("x", "@@ -1 +1 @@\n--- old\n+++ new", kind="diff", ext="")
    assert bare[1].startswith('<span class="dl del">') and bare[2].startswith('<span class="dl add">')   # 머리 칸 없음


def test_grep_dash_context_lines_split_path_and_number():
    g = "a/B.java-34-int y;\na/B.java:35:int x;\n--\na/C.java-2-z"
    assert talkhl.sniff_result("rg -C1 x", g) == ("grep", "")
    r = talkhl.result_rows("rg -C1 x", g, kind="grep", ext="")
    assert r[0].startswith('<span class="dl ctx"><span class="nt">a/B.java</span>-<span class="mi">34</span>-<span class="kt">int</span>')
    assert '<span class="nt">a/B.java</span>:<span class="mi">35</span>:' in r[1] and r[2] == '<span class="dl ctx">--</span>'


def test_result_rows_json_pystack_file_and_jstack_head():
    assert '<span class="nt">&quot;a&quot;</span>' in talkhl.result_rows("x", '{"a": 1}', kind="json", ext="")[0]
    tb = 'Traceback (most recent call last):\n  File "x.py", line 1, in <module>\nValueError: x'
    assert talkhl.result_rows("x", tb, kind="pystack", ext="")[0] == \
        '<span class="dl ctx"><span class="gt">Traceback (most recent call last):</span></span>'
    assert '<span class="kd">class</span>' in talkhl.result_rows("x", "class B {}", kind="file", ext=".java")[0]
    js = talkhl.result_rows("x", "java.lang.IllegalStateException: boom\n\tat a.B.c(B.java:1)", kind="jstack", ext="")
    assert js[0] == '<span class="dl ctx"><span class="gr">java.lang.IllegalStateException: boom</span></span>'


def test_command_opened_file_only_when_every_segment_opens_one_extension():
    body = "package a;\n\nclass B {}"
    assert talkhl.sniff_result("cd /w/x && sed -n 40,100p a/B.java", body) == ("file", ".java")
    assert talkhl.sniff_result("cat a/B.java; echo ====; cat a/C.java", body) == ("file", ".java")
    assert talkhl.sniff_result("sed -n 1,60p ~/m/ref.md", "---\nname: x") == ("file", ".md")
    # 실측 ② 의 겹명령 — 다른 출력이 섞인다
    assert talkhl.sniff_result("watchdog proof dir --issue 2238; cd w && cat A.java | sed -n 150,320p", body)[0] == "plain"
    assert talkhl.sniff_result("grep -n x env.sh | head -40; cat dev/a.json 2>/dev/null | head -5", "4:# x")[0] == "plain"
    assert talkhl.sniff_result("cat $D/tmp/tests.log", "exit=1")[0] == "plain"          # .log 렉서 없음


def test_fence_sniff_json_diff_shell_sql():
    assert talkhl.sniff_fence('{"a": 1}') == "json"
    assert talkhl.sniff_fence("@@ -1 +1 @@\n-a\n+b") == "diff"
    assert talkhl.sniff_fence("rg -n Foo src/") == "shell"
    assert talkhl.sniff_fence("ALTER TABLE emg_ts_auth_group\n  ADD COLUMN START_DATE VARCHAR(8);") == "sql"
    assert talkhl.sniff_fence("[가나은행] 11/18 현장 기술지원 결과 보고") == ""


def test_result_rows_shapes():
    d = talkhl.result_rows("git diff", "diff --git a/A.java b/A.java\n@@ -1 +1 @@\n-int a;\n+int b;", kind="diff", ext="")
    assert d[0].startswith('<span class="dl hdr">') and d[1].startswith('<span class="dl hunk">')
    assert '<span class="sg">-</span><span class="kt">int</span>' in d[2] and d[3].startswith('<span class="dl add">')
    nl = talkhl.result_rows("git diff", "diff --git a/A.java b/A.java\n+int b;\n\\ No newline at end of file", kind="diff", ext="")
    assert nl[2] == '<span class="dl ctx">\\ No newline at end of file</span>'       # 표 없는 줄은 파일 글이 아니다
    g = talkhl.result_rows("rg", "a/B.java:35:int x;", kind="grep", ext="")
    assert '<span class="nt">a/B.java</span>:<span class="mi">35</span>:' in g[0] and '<span class="kt">int</span>' in g[0]
    s = talkhl.result_rows("t", "\tat com.a.B.c(B.java:12)", kind="jstack", ext="")
    assert '<span class="nf">c</span>' in s[0] and '<span class="mi">12</span>' in s[0]
    assert talkhl.result_rows("x", "<a>\nb", kind="plain", ext="") == ['<span class="dl ctx">&lt;a&gt;</span>',
                                                                       '<span class="dl ctx">b</span>']


# ── 카드 칸(Task 4) ─────────────────────────────────────────────────────────
def test_edit_rows_mark_only_changed_lines_with_signs():
    rows = talkhl.edit_rows("A.java", "int a = 1;\nint b = 2;\nint c;", "int a = 1;\nint b = 3;\nint c;")
    assert [r.split('"')[1] for r in rows] == ["dl ctx", "dl del", "dl add", "dl ctx"]
    assert '<span class="sg">-</span>' in rows[1] and '<span class="sg">+</span>' in rows[2] and "sg" not in rows[0]
    assert '<span class="kt">int</span>' in rows[0]
    assert [r.split('"')[1] for r in talkhl.edit_rows("a.py", "", "x = 1\n")] == ["dl add"]
    assert [r.split('"')[1] for r in talkhl.edit_rows("a.py", "x\n", "x\n")] == ["dl ctx"]          # 같은 글(P9)


def test_edit_rows_paint_each_text_whole_so_multiline_tokens_hold():
    old = 'a = 1\ns = """\nb = 2\n"""'
    new = 'a = 1\ns = """\nb = 3\n"""'
    rows = talkhl.edit_rows("a.py", old, new)
    assert [r.split('"')[1] for r in rows] == ["dl ctx", "dl ctx", "dl del", "dl add", "dl ctx"]
    assert '<span class="s2">b = 3</span>' in rows[3]          # 줄 하나만 칠하면 `b = 3` 은 이름·연산자가 된다


def test_read_rows_number_from_the_tab_prefix_and_leave_reminders_plain():
    rows = talkhl.read_rows("/w/x.py", "274\tdef f():\n275\t    return 1\n<system-reminder>x</system-reminder>")
    assert '<span class="gn">274</span><span class="k">def</span>' in rows[0] and '<span class="gn">275</span>' in rows[1]
    assert rows[2] == '<span class="dl ctx">&lt;system-reminder&gt;x&lt;/system-reminder&gt;</span>'
    assert talkhl.read_rows("/w/x.py", "그림 설명\n없음") is None
    assert talkhl.read_rows("/w/x.py", "1\ta\nb") is None                              # 절반이면 None
    assert talkhl.read_rows("/w/x.py", "1\ta\n2\tb\nc") is not None
    assert len(talkhl.read_rows("/w/x.py", "1\ta\n2\t")) == 2                                     # 빈 몸 끝 줄도 한 줄


def test_card_blocks_cut_at_head_and_cap_with_a_full_view_button():
    out = talkhl.card_blocks("Bash", {"command": "seq 300"}, "\n".join(str(i) for i in range(300)), running=False,
                             error=False, call=f"{'a' * 8}:toolu_1", head=20, cap=200)
    assert '<div class="blk in"><span class="lb2">입력</span><pre class="hl">' in out
    assert "나머지 280줄" in out and "나머지 100줄 · " in out and 'data-act="tool-all" data-call="aaaaaaaa:toolu_1"' in out
    assert out.count('class="dl ctx"') == 200 and "전체 기록에서" not in out
    assert "x200" in out.split('class="meta more20"')[0]
    running = talkhl.card_blocks("Bash", {"command": "sleep 9"}, "", running=True, error=False, head=20, cap=200)
    assert 'class="blk res' not in running
    bare = talkhl.card_blocks("Bash", {"command": "seq 300"}, "\n".join(str(i) for i in range(300)), running=False,
                              error=False, head=20, cap=200)
    assert "나머지 100줄" in bare and "<button" not in bare                 # call 이 비면 단추 없이 글만
    few = talkhl.card_blocks("Bash", {"command": "seq 3"}, "1\n2\n3", running=False, error=True, head=20, cap=200)
    assert "x200" not in few and "more20" not in few and '<div class="blk res bad"><span class="lb2">오류</span>' in few
    empty = talkhl.card_blocks("Bash", {"command": "true"}, "", running=False, error=False, head=20, cap=200)
    assert "<pre>(출력 없음)</pre>" in empty


def test_card_blocks_paint_each_place():
    ed = talkhl.card_blocks("Edit", {"file_path": "/w/A.java", "old_string": "int a;", "new_string": "int b;"}, "ok",
                            running=False, error=False, head=20, cap=200)
    assert '<span class="path">/w/A.java</span>' in ed and 'class="dl del"' in ed and '<span class="kt">int</span>' in ed
    assert '<pre class="hl rows">' in ed.split('class="blk res')[0] and "모두 바꿈" not in ed
    ra = talkhl.card_blocks("Edit", {"file_path": "/w/A.java", "old_string": "a", "new_string": "b", "replace_all": True},
                            "ok", running=False, error=False, head=20, cap=200)
    assert '<span class="path">/w/A.java</span><span class="meta">모두 바꿈</span>' in ra
    wr = talkhl.card_blocks("Write", {"file_path": "/w/a.py", "content": "def f():\n  pass\n"}, "ok", running=False,
                            error=False, head=20, cap=200)
    assert '<span class="k">def</span>' in wr
    rd = talkhl.card_blocks("Read", {"file_path": "/w/a.py", "offset": 10}, "10\tdef f():", running=False, error=False,
                            head=20, cap=200)
    assert '<span class="nt">&quot;offset&quot;</span>' in rd and '<span class="gn">10</span>' in rd and "파일 · .py" in rd
    rp = talkhl.card_blocks("Read", {"file_path": "/w/a.py"}, "File does not exist.", running=False, error=True,
                            head=20, cap=200)
    assert 'class="kind"' not in rp and '<span class="dl ctx">File does not exist.</span>' in rp
    bj = talkhl.card_blocks("Bash", {"command": "issue show 1"}, '{"id": 1}', running=False, error=False, head=20, cap=200)
    assert '<span class="kind">JSON</span>' in bj and '<span class="nt">&quot;id&quot;</span>' in bj
    bf = talkhl.card_blocks("Bash", {"command": "cd /w && cat a/B.java"}, "class B {}", running=False, error=False,
                            head=20, cap=200)
    assert '<span class="kind">파일 · .java</span>' in bf and '<span class="nb">cd</span>' in bf       # 입력은 bash 렉서
    assert '<span class="kd">class</span>' in bf
    bp = talkhl.card_blocks("Bash", {"command": "ls"}, "a\r\nb\r", running=False, error=False, head=20, cap=200)
    assert 'class="kind"' not in bp and "\r" not in bp                    # 맨글 줄 끝 CR 은 걷는다(P16)
    gp = talkhl.card_blocks("Grep", {"pattern": "x"}, "a\nb", running=False, error=False, head=20, cap=200)
    assert "결과 2줄" in gp
    ot = talkhl.card_blocks("WebFetch", {"url": "https://x"}, "<b>", running=False, error=False, head=20, cap=200)
    assert '<span class="nt">&quot;url&quot;</span>' in ot and '<span class="dl ctx">&lt;b&gt;</span>' in ot


def test_card_blocks_cut_before_painting_but_sniff_the_whole_result():
    body = "{\n" + ",\n".join(f'  "k{i}": {i}' for i in range(300)) + "\n}"
    out = talkhl.card_blocks("Bash", {"command": "cat x"}, body, running=False, error=False, head=20, cap=200)
    assert '<span class="kind">JSON</span>' in out and out.count('class="dl ctx"') == 200
    assert "&quot;k198&quot;" in out and "&quot;k199&quot;" not in out            # 칠하기는 잘린 200줄에만
    grep = "\n".join(["보통 줄"] * 200 + [f"a/B.java:{i}:int x;" for i in range(300)])   # 앞 200줄엔 찾기 줄이 없다
    g = talkhl.card_blocks("Bash", {"command": "rg x"}, grep, running=False, error=False, head=20, cap=200)
    assert '<span class="kind">찾기 줄</span>' in g                               # 냄새는 결과 전체로
    blank = "\n".join(["x"] * 199 + ["", "y"])                                     # 잘린 200줄의 끝이 빈 줄
    assert talkhl.card_blocks("Bash", {"command": "x"}, blank, running=False, error=False, head=20,
                              cap=200).count('class="dl ctx"') == 200


def test_card_blocks_do_not_touch_the_input_dict():
    inp = {"file_path": "/w/A.java", "old_string": "int a;", "new_string": "int b;", "replace_all": True}
    snap = dict(inp)
    talkhl.memo_clear()
    talkhl.card_blocks("Edit", inp, "ok", running=False, error=False, head=20, cap=200)
    assert inp == snap


def test_card_memo_skips_pygments_on_the_second_render(monkeypatch):
    import pygments
    real, calls = pygments.highlight, []

    def counting(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(pygments, "highlight", counting)
    talkhl.memo_clear()
    args = ("Bash", {"command": "cat a.json"}, '{"a": [1, 2]}')
    first = talkhl.card_blocks(*args, running=False, error=False, call="s:t", head=20, cap=200)
    n = len(calls)
    assert n >= 2                                                             # 입력 bash + 결과 json
    sniffs = []
    monkeypatch.setattr(talkhl, "sniff_result", lambda *a, **k: (sniffs.append(1), ("plain", ""))[1])
    again = talkhl.card_blocks(*args, running=False, error=False, call="s:t", head=20, cap=200)
    assert again == first and len(calls) == n and sniffs == []                # 냄새도 메모 안에서만 맡는다
    talkhl.card_blocks(*args, running=False, error=False, call="s:u", head=20, cap=200)
    assert len(calls) > n                                                     # 열쇠가 다르면 다시 짓는다
    talkhl.memo_clear()


def test_talk_css_row_container_overrides_string_delimiter_colour():
    import re
    import ui
    css = ui.TALK_CSS
    m = re.search(r"#sessionchat\.talk pre\.rows>\.dl\{([^}]*)\}", css)
    assert m and "display:block" in m.group(1) and "color:var(--text)" in m.group(1)   # `.hl .dl`(문자열 색)을 누른다(P1)
    for cls in ("add", "del", "hdr", "hunk"):
        assert f"pre.rows>.dl.{cls}{{" in css
    assert "pre.rows .dl" not in css                                                   # 자손 고르개 금지
    assert "--res-bg:color-mix(" in css and "--diff-add:color-mix(" in css and "--diff-del:color-mix(" in css
    assert "#sessionchat.talk .hl .cs{" in css


# ── 세션 글 코드 울타리(Task 5) ────────────────────────────────────────────────
def test_talk_fence_labels_lexers_and_smells():
    assert talkhl.fence("bash", "rg -n x").startswith('<div class="cblk"><span class="lb2">bash</span><pre class="hl">')
    sql = talkhl.fence("", "ALTER TABLE t\n  ADD COLUMN a VARCHAR(8);")
    assert '<span class="lb2">SQL</span>' in sql and '<span class="k">ALTER</span>' in sql
    assert talkhl.fence("", "[가나은행] 보고 초안") is None and talkhl.fence("text", "x") is None
    html = talkhl.fence("html", "<b>")
    assert '<span class="nt">b</span>' in html and "<b>" not in html


def test_talk_fence_diff_uses_row_containers_and_other_smells_their_lexer():
    diff = talkhl.fence("", "@@ -1 +1 @@\n-a\n+b")
    assert '<span class="lb2">바뀐 곳</span>' in diff
    assert '<pre class="hl rows">' in diff and 'class="dl del"' in diff and 'class="dl add"' in diff   # 사전 점검 P4
    for tag in ("diff", "Patch", "UDIFF"):                       # 이름표 붙은 diff 도 같은 줄 그릇, 이름표는 쓴 그대로
        tagged = talkhl.fence(tag, "@@ -1 +1 @@\n-a\n+b")
        assert f'<span class="lb2">{tag}</span><pre class="hl rows">' in tagged and 'class="dl del"' in tagged
    js = talkhl.fence("", '{"a": [1, 2]}')
    assert '<span class="lb2">JSON</span><pre class="hl">' in js and '<span class="nt">&quot;a&quot;</span>' in js
    sh = talkhl.fence("", "git log -1\nls")
    assert sh == '<div class="cblk"><span class="lb2">셸</span><pre class="hl">git log -1\nls</pre></div>'   # 줄은 `\n` 으로
    up = talkhl.fence("SQL", "select 1")
    assert '<span class="lb2">SQL</span>' in up and '<span class="k">select</span>' in up      # 이름표는 소문자로 렉서를 고른다
    assert talkhl.fence("zzz", "x") is None and talkhl.fence("", "") is None


def test_talk_fence_is_memoised_by_content(monkeypatch):
    import pygments
    calls = []
    real = pygments.highlight

    def counting(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(pygments, "highlight", counting)
    talkhl.memo_clear()
    first = talkhl.fence("sql", "SELECT 1;")
    n = len(calls)
    assert n == 1 and talkhl.fence("sql", "SELECT 1;") == first and len(calls) == n
    assert talkhl.fence("zzz", "x") is None and talkhl.fence("zzz", "x") is None          # None 도 메모에서 None 으로
    talkhl.fence("sql", "SELECT 2;")
    assert len(calls) == n + 1
    talkhl.memo_clear()


def test_talk_css_fence_block_sits_on_result_background_without_margin():
    import re
    import ui
    css = ui.TALK_CSS
    m = re.search(r"#sessionchat\.talk \.md \.cblk\{([^}]*)\}", css)
    assert m and "background:var(--res-bg)" in m.group(1)                  # 대비 기준선 ⑤ 를 잰 바탕
    m = re.search(r"#sessionchat\.talk \.md \.cblk pre\{([^}]*)\}", css)
    assert m and "margin:0" in m.group(1) and "background:none" in m.group(1)   # 셸 `.rows`·`.md pre` 를 덮는다(P15)


def test_result_all_paints_up_to_the_cap_then_goes_plain(monkeypatch):
    import codeview
    out = talkhl.result_all("Read", {"file_path": "/w/a.py"}, "1\tx = 1\n2\ty = 2")
    assert '<span class="gn">2</span>' in out and '<span class="n">y</span>' in out
    monkeypatch.setattr(codeview, "CODE_HL_MAX_LINES", 1)
    flat = talkhl.result_all("Read", {"file_path": "/w/a.py"}, "1\tx = 1\n2\ty = 2")
    assert "8,000줄이 넘어 칠하지 않았다" in flat and '<span class="n">' not in flat


def test_talk_css_full_view_hides_the_cut_rows_over_the_tv_a_rule():
    """사전 점검 P3 — [다 보기] 뒤(`.blk.res.all`) 잘린 앞 줄·`x200`·「나머지」 줄을 숨긴다. 「전부 펼침」의 `display:block`
    (`#sessionchat.talk.tv-a .ln.tool .blk .x200`, 1·6·0)을 이기려면 숨김에도 `.tv-a` 가 든다."""
    import ui
    css = ui.TALK_CSS
    assert ("#sessionchat.talk.tv-a .ln.tool .blk.res.all>pre:not(.all),"
            "#sessionchat.talk.tv-a .ln.tool .blk.res.all>.meta{display:none}") in css
    assert ("#sessionchat.talk .ln.tool .blk.res.all>pre:not(.all),"
            "#sessionchat.talk .ln.tool .blk.res.all>.meta{display:none}") in css
