#!/usr/bin/env python3
"""scrub.scrub_text 검증.

견본은 조각을 이어 짓는다(`"ATA" "TT…"`, `"-" "p값"`) — 이 디렉터리도 관제소 발행 트리라
`scrub_text()` 를 이 파일 자체에 대면 0건이어야 한다(4단계 판 B 게이트 ①). 쪼개는 자리는 값과
키워드 사이가 아니라 키워드 안이다 — `"-p" "값"` 처럼 끊으면 `" "` 가 따옴표 값으로 읽혀 걸린다."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scrub import scrub_text  # noqa: E402

FAKE = {
    "atlassian": "ATA" "TT3xFfGF0abcdefGHIJKLmnop0123456789QRSTUVWXyz_=-abcDEF12=ABCD1234",
    "github_oauth": "gho_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5",
    "github_pat": "github_" "pat_11ABCDEFG0abcdefghij_KLMNOPqrstuvwxyz0123456789ABCDEFGH",
    "anthropic": "sk-ant-api03-" + "a" * 50,
    "openai": "sk-" + "A1b2C3d4E5" * 5,
    "aws": "AKIA" "IOSFODNN7EXAMPLE",
    "slack": "xox" "b-123456789012-abcdefghijklmnop",
    "discord": "MTk4NjIyNDgzNDcxOTI1MjQ4" ".Gj_abc.aBcDeFgHiJkLmNoPqRsTuVwXyZ012345",
    "discord_webhook": "https://discord" ".com/api/webhooks/123456789012345678/" + "AbC-dEf_9" * 7,
}
JIRA = "ATA" "TTfake_jira_token_value_0123456789"


def expect(cond, msg):
    if not cond:
        print(f"FAIL: {msg}")
        return 1
    print(f"ok: {msg}")
    return 0


def main():
    fails = 0
    # 각 패턴 마스킹
    for name, secret in FAKE.items():
        text = f"앞 {secret} 뒤"
        out, n = scrub_text(text)
        fails += expect(n >= 1, f"{name} 1건 이상 탐지 (n={n})")
        fails += expect(secret not in out, f"{name} 원문 사라짐")
        fails += expect("REDACTED" in out, f"{name} 마스킹 태그 삽입")

    # Discord 웹훅 URL — ptb·canary 채널과 옛 discordapp 도메인도. 앞뒤 글은 남는다.
    tok = "AbC-dEf_9" * 7
    for host in ("discord", "ptb.discord", "canary.discord", "discord" "app"):
        url = "https://" + host + ".com/api/webhooks/" + "123456789012345678/" + tok
        out, n = scrub_text(f'URL="{url}"')
        fails += expect(n == 1 and out == 'URL="[REDACTED-DISCORD-WEBHOOK]"', f"Discord 웹훅 마스킹: {host}")
    # 토큰이 없거나 짧으면 주소 안내일 뿐이다 — 문서의 엔드포인트 설명은 그대로 둔다
    for text in ["https://discord" ".com/api/webhooks/123456789012345678",
                 "https://discord" ".com/api/webhooks/123456789012345678/short",
                 "https://discord" ".com/api/webhooks/<id>/<token>"]:
        out, n = scrub_text(text)
        fails += expect(n == 0 and out == text, f"웹훅 주소 안내는 미마스킹: {text[-24:]}")

    # 커밋 마스킹이 건너뛰는 자리 — 자기 디렉터리와 일부러 추적하는 웹훅 파일만
    from scrub import masking_exempt  # noqa: E402
    for path, want in [("tools/secret-scrub/tests/test_scrub.py", True),
                       ("tools/watchdog/secret-scrub/tests/test_scrub.py", True),
                       ("secret-scrub/tests/test_scrub.py", True),      # 관제소 작업 레포 자리(이슈 #2294)
                       ("x/secret-scrub/tests/test_scrub.py", False),
                       ("tools/discord/webhook.txt", True),
                       ("tools/discord/CLAUDE.md", False),
                       ("x/tools/discord/webhook.txt", False),
                       ("projects/p/s.jsonl", False)]:
        fails += expect(masking_exempt(path) is want, f"masking_exempt({path}) == {want}")

    # WireGuard PrivateKey — 키만 마스킹, 키워드는 보존
    wg = "PrivateKey = " + "b" * 43 + "="
    out, n = scrub_text(wg)
    fails += expect(n == 1 and "PrivateKey" in out and "REDACTED-WG-PRIVKEY" in out
                    and "b" * 43 not in out, "WireGuard 개인키 마스킹")

    # 실제값 매칭 (패턴으로 못 잡는 32-hex 시크릿) — 픽스처는 가짜 값
    am = "0123456789abcdef0123456789abcdef"
    out, n = scrub_text(f"secret={am}", extra_values=(am,))
    fails += expect(n == 1 and am not in out, "실제값(32-hex) 매칭 마스킹")

    # 짧은 값은 오탐 안 함
    out, n = scrub_text("status=ok port=8085", extra_values=("ok", "8085"))
    fails += expect(n == 0, "짧은 실제값은 미마스킹(오탐 회피)")

    # 평범한 텍스트는 그대로
    plain = "git commit -m '버그 수정' && echo done; path=/usr/bin"
    out, n = scrub_text(plain)
    fails += expect(n == 0 and out == plain, "평범한 텍스트 불변")

    # 멱등성: 두 번 돌려도 동일
    once, _ = scrub_text(f"x {FAKE['atlassian']} y")
    twice, n2 = scrub_text(once)
    fails += expect(n2 == 0 and once == twice, "멱등성")

    # 이메일은 안 건드림
    out, n = scrub_text("email: someone@example.com")
    fails += expect(n == 0, "이메일 미마스킹")

    # ── 명령줄 비밀번호 (agmon harness 유출 재발 방지, 2026-08-27) ──
    # 값만 가리고 명령 형태는 남긴다 — 무엇을 했는지는 읽혀야 한다.
    cli_pw = [
        ("ssh" "pass -p Hunter2secret ssh host", "sshpass -p", "Hunter2secret"),
        ("ssh" "pass -p 'Hunter2 secret' ssh host", "sshpass -p", "Hunter2 secret"),
        ("mysql -uroot -" "pHunter2secret -e 'show databases'", "-uroot", "Hunter2secret"),
        ("mariadb -uedgesquare -" "pHunter2secret db", "-uedgesquare", "Hunter2secret"),
        ("mariadb -uroot -" "p'Hunter2secret' db", "-uroot", "Hunter2secret"),
        ("mysqldump -uroot -" "pHunter2secret db > d.sql", "mysqldump", "Hunter2secret"),
        # 명령과 -p 사이에 DB 이름·호스트가 끼는 형태 (실측: 22회차 제출본 잔존분)
        ("mysql -h 192.0.2.1 -uedgesquare edgesquare -" "pHunter2secret", "edgesquare", "Hunter2secret"),
        ("webtopadmin -uroot -" "pHunter2secret", "-uroot", "Hunter2secret"),
        ("sh -lc 'mariadb -uroot wedgemanager -" "pHunter2secret'", "wedgemanager", "Hunter2secret"),
        # -u 앞이 공백이 아닌 자리 (sed 치환문 안 등, 실측 잔존분)
        ("sed -i 's|old|-uedgesquare -" "pHunter2secret|' f", "-uedgesquare", "Hunter2secret"),
        ("export DB_PASS" "WORD=Hunter2secret", "DB_PASSWORD", "Hunter2secret"),
        ("MYSQL_ROOT_PASS" "WORD=Hunter2secret docker run", "MYSQL_ROOT_PASSWORD", "Hunter2secret"),
        ("계정 P" "W=Hunter2secret 입니다", "PW=", "Hunter2secret"),
        ("PASS" "WORD: Hunter2secret", "PASSWORD", "Hunter2secret"),
        ("ROOT_P" "WD=Hunter2secret", "ROOT_PWD", "Hunter2secret"),
    ]
    for text, keep, secret in cli_pw:
        out, n = scrub_text(text)
        fails += expect(n >= 1, f"CLI 비밀번호 탐지: {text[:34]}")
        fails += expect(secret not in out, f"CLI 비밀번호 값 제거: {text[:34]}")
        fails += expect(keep in out, f"명령 형태 보존({keep}): {text[:34]}")

    # `=` 뒤 공백은 대입이 아니다 — 문서에서 패턴 이름을 언급하는 흔한 형태.
    # (실측: 보고서 본문의 "PWD= 14건" 이 커밋본에서 훼손됐다)
    for text in ["mysql -p 34건·PWD= 14건 등이 남아 있었습니다",
                 "환경변수 PASSWORD= 형태는 대상이 아니다",
                 "PW= 뒤에 값이 붙은 경우만 센다"]:
        out, n = scrub_text(text)
        fails += expect(n == 0 and out == text, f"= 뒤 공백은 대입 아님: {text[:30]}")

    # 단 = 뒤 공백 다음이 따옴표로 감싼 값이면 소스 코드의 대입이다(이슈 #20216 — `pass" "word = "…"`
    # 가 커밋본에 평문으로 남았다). 따옴표는 그대로 두고 값만 바꿔 커밋본 코드가 깨지지 않게 한다.
    from scrub import commit_values  # noqa: E402
    spaced = [
        ('pass' 'word = "S3cretVal!"', "S3cretVal!", 'pass' 'word = "[REDACTED-CLI-PASSWORD]"'),
        ("p" "w = 'abc123'", "abc123", "p" "w = '[REDACTED-CLI-PASSWORD]'"),
        ('db_pass' 'word  =  "Hunter22x"', "Hunter22x", 'db_pass' 'word  =  "[REDACTED-CLI-PASSWORD]"'),
        ('conn(pass' 'word = "Hunter22x", host="h")', "Hunter22x",
         'conn(pass' 'word = "[REDACTED-CLI-PASSWORD]", host="h")'),
        ('{"content": "PASS' 'WORD = \\"Hunter22x\\"\\nx = 1"}', "Hunter22x",
         '{"content": "PASS' 'WORD = \\"[REDACTED-CLI-PASSWORD]\\"\\nx = 1"}'),
        ('pass' 'word = "Hunter22x"  # 운영 값', "Hunter22x", 'pass' 'word = "[REDACTED-CLI-PASSWORD]"  # 운영 값'),
        ('let p' 'w = "Hunter22x";', "Hunter22x", 'let p' 'w = "[REDACTED-CLI-PASSWORD]";'),
        # 소문자 밑줄 값·대문자 밑줄 없는 값은 비밀번호로 본다(상수 이름 빼기는 밑줄 낀 대문자만)
        ("p" "w = 'my_secret_9x';", "my_secret_9x", "p" "w = '[REDACTED-CLI-PASSWORD]';"),
        ('PASS' 'WORD = "CHANGEIT";', "CHANGEIT", 'PASS' 'WORD = "[REDACTED-CLI-PASSWORD]";'),
        ('pass' 'word = "Hunter22x"\nhost = "h"', "Hunter22x", 'pass' 'word = "[REDACTED-CLI-PASSWORD]"\nhost = "h"'),
    ]
    for text, secret, want in spaced:
        for label, extra in (("커밋 규칙", commit_values()), ("기록 규칙", ())):
            out, n = scrub_text(text, extra)
            fails += expect(n == 1 and secret not in out and out == want,
                            f"띄어 쓴 따옴표 대입은 가린다({label}): {text[:30]}")
            twice, n2 = scrub_text(out, extra)
            fails += expect(n2 == 0 and twice == out, f"멱등성(띄어 쓴 대입, {label}): {text[:24]}")
    # 양 상태 — 공백 뒤 맨 낱말·비교·참조·자리표시·빈 값·글 속 언급은 그대로 둔다
    spaced_keep = [
        "P" "W = process.env.X",
        "pass" "word = getpass()",
        'if pass' 'word == "abc123": ok()',
        'if p' 'w != "abc123": ok()',
        "if p" "w == x: ok()",            # == 는 비교다 — 옛 규칙은 커밋본을 `if pw=[…] x:` 로 깨뜨렸다
        "ok = p" "wd==other_pwd",
        'pass' 'word = "$DB_PW"',
        'pass' 'word = "${DB_PW}"',
        'pass' 'word = "<값>"',
        'pass' 'word = ""',
        'pass' 'word = " "',
        'label_pass' 'word = "비밀번호를 입력하세요"',
        '{"note": "P' 'WD = ", "next": "x"}',
        # 닫는 따옴표 뒤가 식이면 문자열은 조각이다(실측: dbbench 시험의 견본 이름 짓기)
        'P' 'W = "PASS" + "WORD"      # 조각으로 짓는다',
        "p" "w = 'abc'.join(parts)",
        'p' 'w = "abc" if a else b',
        # 코드 상수 — 세션 기록 표본 대조에서 나온 꼴(경로, 환경변수 이름, 그 낱말 자체, 한 글자)
        "const P" "W = '/opt/app/tests/e2e/node_modules/playwright/index.mjs';",
        'static final String CHANGE_PASS' 'WORD = "/api/wem/authentication/change/pass' 'word";',
        'static final String ENV_P' 'WD = "APP_ADMIN_P' 'WD";',
        'static final String TAG_PASS' 'WORD     = "pass' 'word";',
        "(\"SET PASS" "WORD = 'x'\", \"mysql\"),",
        'static final String TAG_NEW_PASS' 'WORD = "newPass' 'word";',
    ]
    for text in spaced_keep:
        for label, extra in (("커밋 규칙", commit_values()), ("기록 규칙", ())):
            out, n = scrub_text(text, extra)
            fails += expect(n == 0 and out == text, f"띄어 쓴 대입이 아닌 자리는 둔다({label}): {text[:30]}")

    # `:` 뒤 값은 같은 줄에서만 — 개행을 건너면 코드가 망가진다(실측: Python
    # `if not pw:` 다음 줄의 `return` 이 값으로 잡혀 커밋본에서 사라졌다).
    for text in ["    if not pw:\n        return ('비번 파일 없음', 1)\n",
                 "db_password:\n  host: x\n",
                 "PWD:\r\n  next_line_value\n"]:
        out, n = scrub_text(text)
        fails += expect(n == 0 and out == text,
                        f"`:` 값은 개행 안 넘음: {text[:20]!r}")
    # 양 상태 — 같은 줄의 값은 여전히 가린다
    out, n = scrub_text("db_pass" "word: Hunter2secretvalue\n")
    fails += expect(n == 1 and "Hunter2secretvalue" not in out, "`:` 같은 줄 값은 가림")

    # 코드 꼴 값은 커밋 규칙이 가리지 않는다(이슈 #20189) — 가리면 작업 트리는 멀쩡해 시험은
    # 초록인데 커밋본 코드만 깨진다(실측: JS `hasPassword: false`, CSS `--rpw:112px`,
    # Python `password=os.environ[…]`, 세션 기록의 `const pw=require(`).
    from scrub import commit_values  # noqa: E402
    code_like = [
        "const opts = {hasPass" "word: false, needPw: true};",
        "x = {pw: null, pwd: undefined}",
        "PASS" "WORD=None python3 run.py",
        "pass" "word=os.environ['DB_PW']",
        "const pw=require('pw-lib')",
        "pw" "d=String(v)",
        "user.pass" "word = crypto.randomUUID()",
        ".all .row{--rpw:112px}",
        ".all .row{--rpw: 0}",
        "--row-pw: 4px; width: var(--rpw);",
        "{pw: 12, gap: 3}",
        "count_wrong_pass" "word=0",
    ]
    for text in code_like:
        out, n = scrub_text(text, commit_values())
        fails += expect(n == 0 and out == text, f"코드 꼴 값은 커밋본에 남는다: {text[:36]}")
    # 같은 글을 기록 규칙(기본값 — harness 제출본·대화 보관)은 지금처럼 가린다
    for text in ["hasPass" "word: false", "pass" "word=os.environ['X']", "--rpw:112px"]:
        _, n = scrub_text(text)
        fails += expect(n >= 1, f"기록 규칙은 코드 꼴 값도 가린다: {text[:30]}")
    # 양 상태 — 코드 꼴 값 옆의 진짜 비밀번호는 커밋 규칙에서도 가린다
    real_pw = [
        ("PASS" "WORD=1234", "1234"),            # 네 자리부터는 PIN 일 수 있다
        ("pass" "word: true123", "true123"),     # 리터럴로 시작할 뿐 리터럴이 아니다
        ("p" "w: 'false'", "false"),                # 따옴표 안 글자는 문자열 값이다
        ("p" "w=null!x", "null!x"),
        ("db-pass" "word: Hunter2secret", "Hunter2secret"),   # 하이픈 낀 설정 키
        ("- pass" "word: Hunter2secret", "Hunter2secret"),    # YAML 목록 항목
        ("spring.datasource.pass" "word: Hunter2secret", "Hunter2secret"),
        ("MYSQL_P" "WD=root1234", "root1234"),
        ("p" "w=Hunter2.secret", "Hunter2.secret"),  # 점 낀 값은 호출·첨자가 아니면 비밀번호
    ]
    for text, secret in real_pw:
        out, n = scrub_text(text, commit_values())
        fails += expect(n >= 1 and secret not in out, f"커밋 규칙도 진짜 값은 가린다: {text[:34]}")
        twice, n2 = scrub_text(out, commit_values())
        fails += expect(n2 == 0 and twice == out, f"멱등성(커밋 규칙): {text[:30]}")
    # 발행 게이트(pubgate·teampromote·migrate)가 읽는 PATTERNS 도 커밋 규칙이다 — 커밋본에 남은
    # 코드 꼴 값을 발행 게이트가 비밀로 세면 발행이 빨갛게 선다
    from scrub import PATTERNS  # noqa: E402
    fails += expect(not any(p.search("const o = {hasPass" "word: false}") for p, _ in PATTERNS),
                    "PATTERNS 는 코드 꼴 값을 잡지 않는다")

    # 오탐 금지 — -p 로 시작하는 흔한 옵션들은 비밀번호가 아니다
    not_pw = [
        "find . -name '*.log' -prune -o -print",
        "find /var -type f -printf '%f\\n'",
        "ssh -o PubkeyAuthentication=yes -pubkey host",
        "curl -X POST --path-as-is http://h/p",
        "docker run -p8080:8080 img",
        "tar -pxzf a.tgz",
        "git log --pretty=oneline",
        "gradle -Pmode=release build",
        "echo '비밀번호를 입력하세요'",
        "PASSWORD_FILE=/run/secrets/db_pw",
        "rsync -uavz --prune-empty-dirs src/ dst/",
        "find /home -user root -prune -o -print",
        "psql -U postgres -p 5432 -h localhost",
    ]
    for text in not_pw:
        out, n = scrub_text(text)
        fails += expect(n == 0 and out == text, f"오탐 없음: {text[:40]}")

    # 멱등성 — 이미 가린 것을 다시 돌려도 그대로 (패턴 종류별로 전부)
    for text in ["mysql -uroot -" "pHunter2secret db",
                 "ssh" "pass -p Hunter2secret ssh h",
                 "P" "W=Hunter2secret",
                 "export DB_PASS" "WORD=Hunter2secret",
                 "PASS" "WORD: Hunter2secret"]:
        once, _ = scrub_text(text)
        twice, n2 = scrub_text(once)
        fails += expect(n2 == 0 and once == twice, f"멱등성: {text[:30]}")

    # JSON 안에 실린 명령 — 따옴표가 \" 로 이스케이프된 형태
    esc = 'cmd: \"sshpass -p\\"Hunter2secret\\" ssh h\"'
    out, n = scrub_text(esc)
    fails += expect(n >= 1 and "Hunter2secret" not in out, "이스케이프 따옴표 안 비밀번호")

    # 값이 아니라 *참조* 면 가리지 않는다 — 환경변수·명령 치환은 비밀이 아니고,
    # 가리면 "어떻게 주입했는지"라는 정보만 잃는다.
    for ref in ['mariadb -uroot -p"$MARIADB_PW" db',
                'mariadb -uroot -p"${MARIADB_PW}" db',
                'mysql -uroot -p"$(cat ~/.pw)" db',
                'PW=$MYSQL_PW',
                'Authorization: Bearer $(cat token)']:
        out, n = scrub_text(ref)
        fails += expect(n == 0 and out == ref, f"참조는 미마스킹: {ref[:38]}")

    # Bearer 토큰 — 실제 값이면 가린다
    out, n = scrub_text("curl -H 'Author" "ization: Bearer abcdef0123456789xyz' url")
    fails += expect(n == 1 and "abcdef0123456789xyz" not in out and "Bearer" in out,
                    "Bearer 토큰 값 마스킹")

    # ── 독립 리뷰 반영 (2026-08-27) ──
    # I5: -p 로 시작하는 옵션을 비밀번호로 오인하면 데이터가 깨지고,
    #     "여기 비밀번호가 있었다"는 허위 신호까지 남는다. denylist 로는 못 막아
    #     값 쪽 성질로 가른다 — 순수 소문자 영단어는 비밀번호가 아니라 옵션이다.
    opt_fp = [
        "kubectl exec -u admin pod && find . -perm 0644",
        "rsync -u src/ dst/ -progress",
        "tar -u -f a.tar -preserve x",
        "curl -u alice https://x -parallel-max 5",
        "chown -u www /var/w; grep -perl-regexp foo",
        "mysqldump -u root --single-transaction -pipe",
    ]
    for text in opt_fp:
        out, n = scrub_text(text)
        fails += expect(n == 0 and out == text, f"옵션 오탐 없음: {text[:38]}")

    # I4: 값이 없는 대화형 형태. JSON 문자열 경계를 넘어 다음 키를 삼키면 안 된다.
    json_edge = [
        '{"cmd":"mysql -uroot -p","out":"Enter password:"}',
        '{"cmd":"sshpass -p","note":"prompt"}',
        '{"a":"export PW=","b":"x"}',
        '{"cmd":"mysql -h db -uroot -p", "exit":0}',
    ]
    for text in json_edge:
        out, n = scrub_text(text)
        json.loads(out)  # 깨지면 여기서 예외
        fails += expect(out == text, f"JSON 경계 보존: {text[:38]}")

    # I1: -u 와 -p 사이에 따옴표가 끼어도 잡아야 한다 (harness 는 전부 JSON 안 명령)
    quoted_gap = [
        ("mariadb -uroot --batch -e 'select 1' edgemgr -" "pHunter2secret", "Hunter2secret"),
        ('mariadb -uroot --batch -e "select 1" edgemgr -' 'pHunter2secret', "Hunter2secret"),
    ]
    for text, secret in quoted_gap:
        out, n = scrub_text(text)
        fails += expect(n >= 1 and secret not in out, f"따옴표 낀 갭: {text[:40]}")

    # 실전 잔존: 여는 따옴표만 있고 닫는 따옴표가 멀리/밖에 있는 형태.
    # harness 는 긴 셸 명령을 JSON 한 줄에 싣기 때문에 닫는 짝이 창 밖으로 나간다.
    open_quote = [
        ("docker run mariadb:11 mariadb -h 192.0.2.1 -u edgesquare -" "p'wH70ySecret", "wH70ySecret"),
        (r"export ESQ_P" r"W=\'edgesquareSecret", "edgesquareSecret"),
        (r'SIAN_ID=\"a@b.c\" SIAN_P' r'W=\"12345678', "12345678"),
    ]
    for text, secret in open_quote:
        out, n = scrub_text(text)
        fails += expect(n >= 1 and secret not in out, f"여는 따옴표만: {text[:34]}")

    # 그래도 JSON 경계는 넘지 않는다
    for text in ['{"cmd":"mysql -uroot -p","out":"x"}',
                 '{"a":"export PW=","b":"y"}']:
        out, n = scrub_text(text)
        json.loads(out)
        fails += expect(out == text, f"열린 따옴표 폴백이 JSON 을 안 깬다: {text[:30]}")

    # I2: -u 와 -p 가 멀어도(85자) 잡아야 한다
    far = ("mysql -uedgesquare -h 192.0.2.4 --default-character-set=utf8mb4 "
           "--protocol=TCP edgesquare -" "pHunter2secret")
    out, n = scrub_text(far)
    fails += expect(n >= 1 and "Hunter2secret" not in out, "먼 -u..-p 갭")

    # I7: 연결 URI 안의 자격증명
    for text, secret in [
        ("mysql:" "//appuser:Hunter2secret@db.example:3306/edge", "Hunter2secret"),
        ("psql postgresql:" "//u:Hunter2secret@h/db", "Hunter2secret"),
        ("curl -" "u admin:Hunter2secret https://api.example.com", "Hunter2secret"),
    ]:
        out, n = scrub_text(text)
        fails += expect(n >= 1 and secret not in out, f"URI/basic 자격증명: {text[:34]}")

    # URI 오탐 금지 — 비밀번호가 없는 흔한 URL 은 그대로
    for text in ["https://github.com/inswave/EdgeSquare",
                 "https://192.0.2.8:8097/infra",
                 "git@github.com:inswave/EdgeSquare.git"]:
        out, n = scrub_text(text)
        fails += expect(n == 0 and out == text, f"URL 오탐 없음: {text[:34]}")

    # ── 25회차 제출본에서 샌 세 형태 (평가자 지적, 2026-09-13) ──
    sec = "Hunter2secret"
    leak_cases = [
        # sshpass -e 가 읽는 환경변수 대입
        (f"SSHPASS" f"='{sec}' timeout 25 sshpass -e ssh -o BatchMode=yes u@h", "SSHPASS 따옴표형"),
        (f"export SSHPASS={sec}; timeout 30 sshpass -e ssh u@h", "SSHPASS export 붙임형"),
        (f"DB_PASS={sec} ./run.sh", "*_PASS 대입"),
        # 띄어 쓴 긴 옵션 인자
        (f"tools/site-ops/install-report.sh --url http://h --user admin --pass {sec} --out /x",
         "--pass 띄어쓰기"),
        (f"bin/ddl-sync plan --db 'jdbc:oracle:thin:@h:1521:xe' --db-user esq --db-pass {sec} > o",
         "--db-pass 띄어쓰기"),
        (f"tool --password={sec}", "--password= 붙임"),
        # JSON 키 (평문 JSON)
        (f'{{"loginId": "a", "pass' f'word": "{sec}"}}', "JSON password 키"),
        # 26회차 zip 재검사에서 더 나온 두 자리
        (f"tools/webtop-sample/assign-users.sh --base http://h --id admin --p" f"w '{sec}' 1:G001",
         "--pw 따옴표"),
        (f"CREATE USER 'edge'@'%' IDENTIFIED" f" BY '{sec}';", "SQL IDENTIFIED BY"),
    ]
    for text, label in leak_cases:
        out, n = scrub_text(text)
        fails += expect(n >= 1 and sec not in out, f"25회차 누수형 마스킹: {label}")
        again, n2 = scrub_text(out)
        fails += expect(n2 == 0 and again == out, f"25회차 누수형 멱등: {label}")
    # harness 실제 모양 — JSON 문자열 안 셸 명령에 이스케이프된 로그인 본문과 sed 치환문
    for cmd, label in [
        (f"curl -s -X POST -H 'Content-Type: application/json' -d '{{\"loginId\":\"a\",\"p" f"wd\":\"{sec}\"}}' http://h",
         "curl 본문 \\\"pwd\\\""),
        (f"sed -i 's/\"p" f"wd\":\"1234\"/\"p" f"wd\":\"{sec}\"/' f.json", "sed 치환문 \\\"pwd\\\""),
        # agmon 이 긴 명령을 잘라 실어 닫는 따옴표 없이 문자열이 끝나는 판
        (f"curl -d '{{\"loginId\":\"a\",\"p" f"wd\":\"{sec}", "잘린 명령 \\\"pwd\\\""),
    ]:
        doc = json.dumps({"name": "Bash", "command": cmd}, ensure_ascii=False)
        out, n = scrub_text(doc)
        fails += expect(sec not in out and '\\"pwd\\":\\"1234\\"' not in out,
                        f"harness 이스케이프 JSON 마스킹: {label}")
        try:
            json.loads(out)
            fails += expect(True, f"harness 이스케이프 JSON 유효: {label}")
        except json.JSONDecodeError:
            fails += expect(False, f"harness 이스케이프 JSON 유효: {label}")

    # 같은 자리의 오탐 금지 — 참조·다음 옵션·자리표시·비슷한 이름
    for text in [
        "ESQ_NO_BYPASS=1 git worktree remove x",
        'SSHPASS="$PW" sshpass -e ssh u@h',
        "tools/x.sh --url --user --pass -h",
        'bin/ddl-sync plan --db-user "<user>" --db-pass "<password>"',
        "tool --password-file /etc/secret.txt",
        "tool --pw-file /etc/secret.txt",
        '{"passwordPolicy": "strict", "bypass": "yes"}',
        'curl -d \'{"pwd":"$PW"}\'',
    ]:
        out, n = scrub_text(text)
        fails += expect(n == 0 and out == text, f"25회차 형태 오탐 없음: {text[:40]}")

    # 값 추출 — 게이트가 같은 값을 다른 자리에서 다시 찾는 데 쓴다
    from scrub import find_password_values  # noqa: E402
    vals = find_password_values(
        f"export SSHPASS" f"='{sec}'; mysql -uroot -" "pAnother9pw -e 'select 1'; PW=\"$X\"")
    fails += expect(sec in vals and "Another9pw" in vals and not any("$" in v for v in vals),
                    f"find_password_values 가 값만 꺼낸다 ({sorted(vals)})")

    # 값 출처 — ~/.watchdog/ 비밀 파일(이슈 #928: 관제소 토큰이 이 출처가 없어 origin 에 나갔다)
    import tempfile
    from scrub import load_secret_values  # noqa: E402
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        wd = home / ".watchdog"; wd.mkdir()
        tok = "FAKEtok-0123456789abcdefghijKLMNO"      # 관제소 토큰 모양(32자, 하이픈 포함)
        old = "OLDtok-zyxwvutsrqponmlkjihgfedcb"
        (wd / "token").write_text(tok + "\n")
        (wd / "token.old-20261007").write_text(old + "\n")
        (wd / "iptime_pw").write_text("ab12cd34e")       # 9자 — 전용 파일 하한(8)으로 잡힌다
        (wd / "jira-cred").write_text("JIRA_API_TOKEN='" + JIRA + "'\n")
        (wd / "ttyd-cred").write_text("TTYD_CRED=user1:ttydSecretPass22\n")
        acc = wd / "claude-accounts" / "edge01"; acc.mkdir(parents=True)
        (acc / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
            "accessToken": "sk-ant-oat01-FAKEaccess" + "x" * 30,
            "refreshToken": "sk-ant-ort01-FAKErefresh" + "y" * 30, "expiresAt": 1}}))
        cl = home / ".claude"; cl.mkdir()
        (cl / ".env").write_text("DB_HOST=localhost\nAGENTMEMORY_SECRET=0123456789abcdef0123456789abcdef\n")
        (cl / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
            "accessToken": "sk-ant-oat01-MAINaccess" + "z" * 30}}))
        vals = set(load_secret_values(home))
        for label, v in [("관제소 token", tok), ("교체된 옛 token.old-*", old), ("iptime_pw(9자)", "ab12cd34e"),
                         ("jira-cred 값", JIRA),
                         ("ttyd-cred 전체", "user1:ttydSecretPass22"), ("ttyd-cred 비밀번호 부분", "ttydSecretPass22"),
                         ("보조 계정 accessToken", "sk-ant-oat01-FAKEaccess" + "x" * 30),
                         ("보조 계정 refreshToken", "sk-ant-ort01-FAKErefresh" + "y" * 30),
                         ("본 계정 accessToken", "sk-ant-oat01-MAINaccess" + "z" * 30),
                         (".env 32-hex", "0123456789abcdef0123456789abcdef")]:
            fails += expect(v in vals, f"load_secret_values 가 {label} 을 싣는다")
        fails += expect("localhost" not in vals, ".env 의 짧은 비밀 아닌 값(localhost)은 안 싣는다")
        fails += expect("user1" not in vals, "ttyd 사용자명은 안 싣는다")
        # Discord 웹훅 값 출처 둘 — 관제소 ~/.watchdog/discord-webhook, claude-home tools/discord/webhook.txt
        hook_wd = "https://discord" ".com/api/webhooks/111111111111111111/" + "W" * 40
        hook_home = "https://discord" ".com/api/webhooks/222222222222222222/" + "H" * 40
        (wd / "discord-webhook").write_text(hook_wd + "\n")
        (cl / "tools" / "discord").mkdir(parents=True)
        (cl / "tools" / "discord" / "webhook.txt").write_text(hook_home)
        vals2 = set(load_secret_values(home))
        fails += expect(hook_wd in vals2, "load_secret_values 가 ~/.watchdog/discord-webhook 을 싣는다")
        fails += expect(hook_home in vals2, "load_secret_values 가 tools/discord/webhook.txt 를 싣는다")
        out, n = scrub_text(f"curl -H 'X-Watchdog-Token: {tok}' …; iptime pw ab12cd34e; {old}", extra_values=vals)
        fails += expect(n == 3 and tok not in out and old not in out and "ab12cd34e" not in out,
                        f"~/.watchdog 값 셋이 본문에서 가려진다 (n={n})")
        # 지문은 규칙만 — 값이 바뀌어도(OAuth 갱신) 목록을 버리지 않는다(이슈 #1823).
        # 값 대조는 목록과 무관하게 늘 다시 한다 — 그 쪽은 test_hooks 2-2 가 push 로 잰다.
        import inspect  # noqa: E402
        from scrub import _cache_path, _value_hits  # noqa: E402
        fails += expect(not inspect.signature(_cache_path).parameters, "캐시 지문은 값을 받지 않는다(규칙만)")
        fails += expect(_value_hits(f"a {tok} b {tok} {old}", tuple(vals)) == 3, "값 대조는 값 셋을 센다")
        fails += expect(_value_hits("FakePw9x 아무 패턴", tuple(vals)) == 0, "값 대조는 패턴을 보지 않는다")

    # HTML 이스케이프된 자리표시(`&lt;…&gt;`)는 값이 아니다 — 날 글 `<…>` 처럼 둔다(이슈 #20305).
    # 앰퍼샌드가 값 글자라 `&lt` 가 값으로 잡혀 시험 글·설명 글이 커밋본에서 가려졌다(실측 #20303 첫 커밋 10건).
    from scrub import commit_values  # noqa: E402
    lt, gt = "&" "lt;", "&" "gt;"
    for text in [
        f"export ESQ_ADMIN_P" f"WD={lt}비밀번호{gt}",
        f"P" f"WD={lt}그 계정의 비밀번호{gt} 로 바꾼다",
        f"pass" f"word: {lt}값{gt}",
        f"P" f"W=&" f"#60;x&" f"#62;",
        f"P" f"W=&" f"#x3C;x&" f"#x3E;",
        f"tool --pass {lt}password{gt}",
        f"mysql -uroot -" f"p{lt}pw{gt} db",
    ]:
        for rule, vals in (("기록", ()), ("커밋", commit_values(()))):
            out, n = scrub_text(text, vals)
            fails += expect(n == 0 and out == text, f"이스케이프 자리표시는 그대로({rule}): {text[:40]}")
    # 양 상태 — 진짜 값은 여전히 가린다(엔티티가 값 머리가 아니면)
    for text, secret in [
        (f"P" f"WD=Ab{lt}cd9xyz", "Ab"),
        (f"P" f"WD=hunter2xyz", "hunter2xyz"),
    ]:
        for rule, vals in (("기록", ()), ("커밋", commit_values(()))):
            out, n = scrub_text(text, vals)
            fails += expect(n == 1 and secret not in out, f"이스케이프 곁 진짜 값은 가린다({rule}): {text[:30]}")

    print(f"\n{'PASS' if fails == 0 else 'FAIL'}: {fails} 실패")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
