"""비밀값 공용 꼴(`claude-plugin/lib/secretshape.py`, 이슈 #20765) — 이름 판정, 환경 출력 가리기, 명령 판정.

견본 비밀값은 조각을 이어 짓는다(커밋 가림 필터가 글을 고치지 않게).
"""
import importlib.util
import json
import os
import time

import pytest

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "claude-plugin", "lib", "secretshape.py")
_spec = importlib.util.spec_from_file_location("secretshape", _PATH)
secretshape = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(secretshape)

mask = secretshape.mask_env

V = "Zq7" + "-demo-" + "value" + "9"
PW = "DB_PASS" + "WORD"
MARK = "[가림: " + PW + "]"


def _head(kind="RSA "):
    return "-----BEGIN " + kind + "PRIVATE" + " KEY-----"


def _foot(kind="RSA "):
    return "-----END " + kind + "PRIVATE" + " KEY-----"


@pytest.mark.parametrize("name", [
    "ESQ_MARIADB_ROOT_PW", PW, "GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "API_KEY", "PGPASSWORD",
    "MYSQL_PWD", "clientSecret", "apiKey",
    "PASSWORD2", "DB_PASSWORD2", "TOKEN1", "PW1", "SECRET_2", "ACCESS_KEY_1",
])
def test_secret_names(name):
    assert secretshape.is_secret_name(name)


@pytest.mark.parametrize("name", [
    "PWD", "OLDPWD", "WATCHDOG_TOKEN_FILE", "KEY_PATH", "SECRET_DIR", "TOKEN_URL",
    "KEYBOARD", "MONKEY", "PASSAGE", "PATH", "GIT_ASKPASS", "MAX_THINKING_TOKENS", "",
    "KEY_PATH2", "SECRET_DIR_1", "UTF8", "8",
])
def test_plain_names(name):
    assert not secretshape.is_secret_name(name)


def test_mask_line_keeps_name_and_other_lines():
    assert mask(PW + "=" + V + "\nPWD=/srv/x\n") == PW + "=" + MARK + "\nPWD=/srv/x\n"


@pytest.mark.parametrize("text", [
    "HOME=/h\x00" + PW + "=" + V + "\x00LANG=C\x00",
    PW + "=" + V + "\x00LANG=C\x00",
    'declare -x ' + PW + '="' + V + '"\ndeclare -x LANG="C"\n',
    "export " + PW + "='" + V + "'\nexport LANG='C'\n",
    "config/.env:" + PW + "=" + V + "\n",
    "config/.env:12:" + PW + "=" + V + "\n",
    "-Dspring.datasource.pass" + "word=" + V + "\n",
])
def test_mask_forms(text):
    out = mask(text)
    assert V not in out
    assert "[가림: " in out
    assert mask(out) == out


def test_mask_nul_value_with_newline_goes_to_nul():
    out = mask("A=1\x00" + PW + "=" + V + "\nsecond-part\x00B=2\x00")
    assert out == "A=1\x00" + PW + "=" + MARK + "\x00B=2\x00"


def test_mask_quoted_multiline_value():
    out = mask('declare -x ' + PW + '="' + V + '\nsecond \\" part"\ndeclare -x LANG="C"\n')
    assert out == 'declare -x ' + PW + '="' + MARK + '"\ndeclare -x LANG="C"\n'


def test_mask_shell_escaped_single_quote():
    out = mask("export " + PW + "='ab'\\''" + V + "'\nLANG=C\n")
    assert out == "export " + PW + "='" + MARK + "'\nLANG=C\n"


def test_mask_docker_inspect_stays_json():
    doc = [{"Config": {"Env": ["PATH=/usr/bin", PW + "=" + V + ' "q" x', PW + "="], "Image": "db"}}]
    for text in (json.dumps(doc, indent=2), json.dumps(doc, separators=(",", ":"))):
        out = mask(text)
        assert V not in out
        env = json.loads(out)[0]["Config"]["Env"]
        assert env == ["PATH=/usr/bin", PW + "=" + MARK, PW + "="]
        assert json.loads(out)[0]["Config"]["Image"] == "db"


def test_mask_value_with_space_and_equals_to_line_end():
    assert mask(PW + "=a b=" + V + " tail\nLANG=C") == PW + "=" + MARK + "\nLANG=C"


def test_mask_private_key_block_is_one_spot():
    body = "MIIE" + "owIBAAKCAQEA" + "7abcdEFGH"
    for kind in ("RSA ", "OPENSSH ", ""):
        text = "before\n" + _head(kind) + "\n" + body + "\n" + body + "\n" + _foot(kind) + "\nafter\n"
        out = mask(text)
        assert out == "before\n[가림: 비밀 키]\nafter\n"
    assert mask("SSH_KEY=" + _head() + "\n" + body + "\n" + _foot() + "\nLANG=C\n") == "SSH_KEY=[가림: 비밀 키]\nLANG=C\n"


def test_mask_private_key_without_footer_goes_to_end():
    assert mask("x\n" + _head() + "\nMIIEabc\nmore\n") == "x\n[가림: 비밀 키]"


def test_mask_url_password_only():
    url = "mysql://app:" + V + "@db.local:3306/esq"
    out = mask("DATABASE_URL=" + url + "\n")
    assert V not in out
    assert out == "DATABASE_URL=mysql://app:[가림: 주소 비밀번호]@db.local:3306/esq\n"
    assert mask(out) == out


def test_mask_repeated_value_without_name():
    out = mask(PW + "=" + V + "\nconnecting with " + V + " now\n")
    assert out == PW + "=" + MARK + "\nconnecting with " + MARK + " now\n"


def test_mask_short_value_is_not_chased():
    assert mask(PW + "=abc\nabc def\n") == PW + "=" + MARK + "\nabc def\n"


def test_mask_value_equal_to_label_does_not_nest():
    out = mask(PW + "=" + PW + "\n")
    assert mask(out) == out
    assert "[가림: [가림" not in out


def test_mask_given_values():
    out = mask("log " + V + " end\n", values=[V, "", "ab"])
    assert out == "log [가림: 비밀값] end\n"


def test_mask_numbered_names():
    assert mask(PW + "2=" + V + "\n") == PW + "2=[가림: " + PW + "2]\n"


def test_mask_short_lowercase_word_is_not_chased():
    out = mask("SORT_KEY=username\nlogin username ok\n")
    assert out == "SORT_KEY=[가림: SORT_KEY]\nlogin username ok\n"
    for chased in ("abcdefghij", "userNam", "user12"):
        assert chased not in mask("SORT_KEY=" + chased + "\nlogin " + chased + " ok\n")


@pytest.mark.parametrize("value", ["username", "abc", "Q9"])
def test_mask_given_values_are_always_masked(value):
    assert mask("SORT_KEY=" + value + "\nlogin " + value + " ok\n", values=[value, " "]) == \
        "SORT_KEY=[가림: SORT_KEY]\nlogin [가림: 비밀값] ok\n"
    assert mask("see " + value + ".", values=[value]) == "see [가림: 비밀값]."


def test_rules_timing_on_repeated_names():
    text = "token=" * 40_000
    start = time.monotonic()
    for _name, rx in secretshape.RULES:
        rx.findall(text)
    mask(text)
    assert time.monotonic() - start < 10


def test_mask_four_shapes_without_env_name():
    jwt = "ey" + "J" + "hbGciOiJI" + "." + "eyJzdWIiOiIx" + "." + "c2lnbmF0dXJl"
    tok = "a1b2c3d4e5" + "f6g7h8i9j0k1l2"
    text = "비밀" + "번호: " + V + "\nauth " + jwt + "\napi_" + "key: " + tok + "\n"
    out = mask(text)
    for gone in (V, jwt, tok):
        assert gone not in out
    assert "비밀" + "번호: [가림: " in out
    assert mask(out) == out


def test_mask_empty_value_and_idempotent():
    assert mask(PW + "=\nLANG=C\n") == PW + "=\nLANG=C\n"
    assert mask('declare -x ' + PW + '=""\n') == 'declare -x ' + PW + '=""\n'
    text = "\n".join([PW + "=" + V, "GH_TOKEN='" + V + "x'", "U=http://a:" + V + "@h/", "PWD=/x"])
    assert mask(mask(text)) == mask(text)


def test_mask_timing_on_large_text():
    line = ("2026-12-28 12:00:00 INFO worker.pool request id=abc-def.ghi path=/a/b/c status=200 "
            "PATH=/usr/bin:/bin LS_COLORS=rs=0:di=01;34:ln=01;36 " + "x" * 40 + "\n")
    text = line * (2_000_000 // len(line)) + PW + "=" + V + "\n" + "a." * 100_000 + "\n" + "b-" * 100_000
    start = time.monotonic()
    out = mask(text)
    assert time.monotonic() - start < 10
    assert V not in out


def test_mask_timing_with_many_distinct_secrets():
    text = "".join("X%d_TOKEN=v%020d\n" % (i, i) for i in range(2_000_000 // 34))
    start = time.monotonic()
    out = mask(text + "again v%020d\n" % 7)
    assert time.monotonic() - start < 10
    assert "v%020d" % 7 not in out


@pytest.mark.parametrize("cmd", [
    "env", "env | grep DB", "printenv", "printenv " + PW, "cd x && env",
    "cat /proc/12/environ | tr '\\0' '\\n'", "tr '\\0' '\\n' < /proc/self/environ",
    "cat /proc/$(pgrep -f app)/environ", "export -p", "declare -p", "declare -x", "set",
    "set | grep PW", "docker inspect c", "docker exec c env", "docker exec -it -u root c printenv",
    "docker compose exec db printenv", "ssh h env", "ssh -p 22 h 'cd a && env'", "bash -c 'env'",
    "env -0", "env 2>&1 | head", "(env)>x", "cat <<'E'\nit's\nE\nenv", "env > /tmp/x", "sudo -u app env", "ls\nenv", "echo \"$(env)\"",
    "timeout 5 env", "env FOO=1 printenv",
    "env # 확인", "set # x", "docker exec c env # x", 'echo "# t"; env', "ssh h -- env", "nice -n 5 env",
    "stdbuf -oL env", "stdbuf -o L env", "time -p env", "setsid env", "su -c env", "su - app -c 'env'",
    "xargs env", "ls | xargs -n 1 -I {} env", 'echo "`env`"', "nohup " * 3000 + "env",
])
def test_env_dump(cmd):
    assert secretshape.is_env_dump(cmd)


@pytest.mark.parametrize("cmd", [
    "env FOO=1 python3 x.py", "/usr/bin/env python3 x", "set -e; ls", "set -euo pipefail\nls",
    "cat environ.py", "grep env README.md", "git log", 'echo "env"', "export FOO=1",
    "declare -x FOO=1", "docker ps", "docker exec c ls", "ssh h ls", "bash -c 'ls'", "",
    "# env", "ls # env", "command -v env", "xargs grep env", "nice -n 5 ls", "su app", "ssh h -- ls",
    'echo "`ls`"',
])
def test_not_env_dump(cmd):
    assert not secretshape.is_env_dump(cmd)


CODE_DUMPS = [
    "python3 -c 'import os; print(dict(os.environ))'", 'python3 -c "import os\nfor k, v in os.environ.items(): print(k, v)"',
    "python3.14 -Ic 'from os import environ; print(environ)'", "/usr/bin/python3 -c 'import os,json; print(json.dumps({**os.environ}))'",
    "node -e 'console.log(process.env)'", "node -p process.env", "docker exec c node --print 'JSON.stringify(process.env)'",
    "ruby -e 'puts ENV.to_h'", "perl -e 'print \"$_=$ENV{$_}\\n\" for keys %ENV'", "php -r 'print_r(getenv());'",
    "jq -n env", "jq -n --arg a b '$ENV'", "jq -n '{a: env}'", "gawk 'BEGIN{for (k in ENVIRON) print k, ENVIRON[k]}'",
    "ssh h \"python3 -c 'import os; print(os.environ)'\"", "cd a && FOO=1 timeout 5 python3 -c 'import os; print(os.environ)'",
]


@pytest.mark.parametrize("cmd", CODE_DUMPS)
def test_code_on_the_command_line_that_dumps_the_environment(cmd):
    assert secretshape.is_env_dump(cmd) and secretshape.runs_env_dump(cmd)


@pytest.mark.parametrize("cmd", [
    "python3 -c 'import os; print(os.environ[\"HOME\"])'", "python3 -c 'from os import environ; print(environ.get(\"HOME\"))'",
    "node -e 'console.log(process.env.HOME)'", "node -e 'console.log(process.env[\"HOME\"])'", "ruby -e 'puts ENV[\"HOME\"]'",
    "grep -n os.environ a.py", "sed -n '/process.env/p' a.js", "python3 x.py os.environ", "python3 -m pytest -k environ", "jq .env a.json",
    "jq --arg env dev '.[$env]' a.json", "jq '{env: .a}' a.json", "jq -n env.HOME", "cat > a.py <<'E'\nprint(os.environ)\nE",
])
def test_code_that_reads_one_name_or_only_mentions_it(cmd):
    assert not secretshape.is_env_dump(cmd)


@pytest.mark.parametrize("cmd", [
    "python3 - <<'PY'\nimport os\nprint(os.environ)\nPY", "cd a && FOO=1 python3 <<PY\nimport os\nfor k in os.environ: print(k)\nPY\nls",
    "bash <<'X'\nset -e\nenv\nX", "timeout 9 sh -s <<X\nprintenv\nX", "ssh h bash <<'X'\nenv\nX", "docker exec -i c sh <<'X'\nenv\nX",
    "node - <<'JS'\nconsole.log(process.env)\nJS",
])
def test_code_fed_by_heredoc(cmd):
    assert secretshape.is_env_dump(cmd) and secretshape.runs_env_dump(cmd)


@pytest.mark.parametrize("cmd", [
    "cat > s.sh <<'X'\nenv\nX\nfalse", "git commit -F - <<'X'\nprint(os.environ)\nenv\nX", "python3 a.py <<'X'\nenv\nX",
    "python3 - <<'PY'\nimport os, subprocess\nenv = dict(os.environ, A='1')\nsubprocess.run(['x'], env=env)\nprint('ok')\nPY",
    "cat > s.sh <<'A'\npython3 - <<'B'\nprint(os.environ)\nB\nA", "bash <<'X'\nls\nX",
])
def test_heredoc_that_only_writes_or_passes_on_is_left_alone(cmd):
    assert not secretshape.runs_env_dump(cmd)


@pytest.mark.parametrize("cmd", [
    "python3 -c 'import os, subprocess; subprocess.run([\"false\"], env=dict(os.environ, A=\"1\"), check=True)'",
    "python3 -c 'import os; assert \"A\" in os.environ'", "node -e 'spawnSync(\"x\", {env: {...process.env, A: 1}})'",
])
def test_passing_the_environment_on_keeps_the_exit_code(cmd):
    assert not secretshape.runs_env_dump(cmd)


@pytest.mark.parametrize("text", [
    "{'HOME': '/srv/x', '%s': '%s', 'Z': '1'}", '{"HOME":"/srv/x","%s":"%s","Z":"1"}', "{\n  HOME: '/srv/x',\n  %s: '%s',\n  Z: '1'\n}",
    '{"HOME"=>"/srv/x", "%s"=>"%s", "Z"=>"1"}', "[('HOME', '/srv/x'), ('%s', '%s'), ('Z', '1')]", "{b'%s': b'%s'}",
])
def test_mask_pairs_printed_by_code(text):
    out = mask(text % (PW, V))
    assert out == text % (PW, MARK) and mask(out) == out


def test_mask_pair_with_escapes_goes_to_the_closing_quote():
    assert mask("{'%s': 'a\\'b-%s\\nc', 'Z': '1'}" % (PW, V)) == "{'%s': '%s', 'Z': '1'}" % (PW, MARK)


@pytest.mark.parametrize("piece", ["a", "'a", "'a':'", "\\", "'%s': '" % "PASS", "python ", "environ ", "env=dict("])
def test_code_shapes_stay_linear(piece):
    text = piece * (60_000 // len(piece))
    start = time.process_time()
    mask(text), secretshape.is_env_dump(text), secretshape.runs_env_dump("python3 -c '" + text.replace("'", "") + "'")
    assert time.process_time() - start < 3


def test_teampromote_uses_the_shared_shapes():
    import teampromote

    rules = teampromote._secret_rules(values=[])
    names = {n for n, _rx in rules}
    assert {n for n, _rx in secretshape.RULES} == {
        "secret:private-key", "secret:ko-password", "secret:jwt", "secret:named-value", "secret:md-password"}
    assert {n for n, _rx in secretshape.RULES} <= names
    assert any(rx.search("key file\n" + _head() + "\nMIIE") for _n, rx in rules)


@pytest.mark.parametrize("piece", ["-ey" + "J" + "a" * 12, "to" + "ken=", "암호: AES-256" + "-GCM" * 5, "암호:AES-1", "-gcm"])
def test_rules_stay_linear_on_long_runs(piece):
    """한 덩어리로 이어진 긴 글 — 시작 자리마다 끝까지 다시 읽으면 수십 초가 걸린다. 관제소는 요청마다 이 규칙을 돌린다."""
    text = piece * (200_000 // len(piece))
    start = time.monotonic()
    for _name, rx in secretshape.RULES:
        rx.search(text)
    assert time.monotonic() - start < 0.8


@pytest.mark.parametrize("cmd", [
    "python3 -m pytest test_t.py -q -k environ -p no:cacheprovider", "python3 deploy.py -e ENV", "perl -ne 'print if /ENV/' f",
    "perl -pi -e 's/ENV/PROD/' f", "jq -e '{env} | .x' a.json", "jq '.items[]|{name,env}' a.json", "jq '{env, name}' a.json",
    "awk 'END{exit (\"X\" in ENVIRON) ? 0 : 1}' f", "python3 - <<'X'\nprint('ENV is set')\nX", "ruby run.rb -e ENV",
    "python3 -c \"import os, subprocess as s; e=os.environ.copy(); s.run(['false'], env=e, check=True)\"",
    "python3 - <<'X'\nimport os\nenv = {k: v for k, v in os.environ.items() if k != 'A'}\nX",
    "node server.js -e process.env", "python3 -c 'import os; print(len(os.environ.keys()))'",
])
def test_code_that_does_not_print_the_environment_keeps_its_exit_code(cmd):
    assert not secretshape.runs_env_dump(cmd)


@pytest.mark.parametrize("cmd, opens", [
    ("cat app.conf", True), ("cd a && sed -n 1,5p f", True), ("grep -n x f", True), ("git diff", True), ("x=1 head -5 f | sort", True),
    ("python3 d.py", False), ("python3 d.py | head -5", False), ("./show.sh | grep PASS", False), ("echo hi", False),
])
def test_commands_that_open_a_file(cmd, opens):
    assert secretshape.opens_file(cmd) is opens
