#!/usr/bin/env python3
"""커밋되는 콘텐츠에서 시크릿을 마스킹한다 (claude-home 동기화 누수 차단).

두 갈래로 탐지한다:
1. 알려진 토큰 *모양* 패턴 (Atlassian/GitHub/Anthropic/OpenAI/AWS/Slack/Discord/WireGuard).
2. ~/.claude/.env · credentials.json · channels/discord/.env · ~/.watchdog/ 의 비밀
   파일(관제소 token·iptime_pw·jira-cred·ttyd-cred·claude-accounts OAuth)의 *실제 값*
   매칭 — 값을 스크립트에 하드코딩하지 않고 런타임에 읽어, 패턴으로 못 잡는 시크릿
   (예: AGENTMEMORY_SECRET 32-hex, 관제소 토큰 32자)까지 마스킹한다. 관제소 토큰은
   이 출처가 없어 origin 21파일에 평문으로 나갔다(이슈 #928).

pre-commit 훅에서 `--staged` 로 호출하면 staged blob 만 마스킹하고 작업트리는
건드리지 않는다 (라이브 세션 transcript 기록과의 race 회피).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

# (정규식, 치환태그) — 더 구체적인 것을 앞에. 태그는 어떤 패턴과도 안 겹친다(멱등).
# 명령줄 비밀번호의 "값" 자리 (아래 PATTERNS 가 공유).
# 앞의 부정 전방탐색들이 오탐·정보손실·멱등성을 한꺼번에 막는다.
_PW_VALUE = (
    r"(?!\[REDACTED)"          # 이미 가린 자리는 그대로 (멱등)
    r"(?!\\?[\"']?\$)"         # $VAR·${VAR}·$(cmd) 는 참조라 비밀이 아니다
    # HTML 이스케이프된 자리표시 `&lt;값&gt;`(`&#60;`·`&#x3c;`)는 날 글 `<값>` 처럼 값이 아니다 —
    # `&` 가 값 글자라 `&lt` 가 잡혀 리포트 훑기와 커밋본 시험 글이 가려졌다(이슈 #20305)
    r"(?!&(?:lt|#0*60|#[xX]0*3[cC]);)"
    r"(?:"
    r"\\\"(?!\$)[^\"\\\\]{1,}\\\""   # JSON 안 이스케이프 따옴표: \"값\"
    r"|'[^'\n]{1,}'"
    # 큰따옴표 값은 안에 , : 가 없을 때만 — JSON 문자열의 닫는 따옴표와
    # 다음 키의 여는 따옴표를 한 쌍으로 오인해 문서를 깨뜨리기 때문이다
    # (독립 리뷰 I4: {"cmd":"mysql -uroot -p","out":…} 가 파싱 불능이 됐다).
    r'|"[^"\n,:]{1,}"'
    # 여는 따옴표만 있고 닫는 짝이 멀리 있는 형태. harness 는 긴 셸 명령을 JSON
    # 한 줄에 싣기 때문에 닫는 따옴표가 늘 가까이 있지 않다 — 실측에서
    # `-p` 뒤 작은따옴표, `ESQ_PW=` 뒤 `\'`, `SIAN_PW=` 뒤 `\"` 세 형태가 이 사유로 샜다.
    # JSON 구분자(, : } ])는 값에서 배제해 문자열 경계를 넘지 않는다.
    r"|\\?'[^'\"\s\\,:}\]]{1,}"
    r'|\\?"[^\'"\s\\,:}\]]{1,}'
    r"|[A-Za-z0-9!@#$%^&*_.+=/-]{1,}"
    r")"
)

# 대입·키 자리의 값이 코드다 — 비밀번호가 아니다(이슈 #20189). 이 자리 규칙은 커밋본만
# 고치므로, 코드 꼴 값을 가리면 작업 트리는 멀쩡해 시험은 초록인데 커밋된 파일이 깨진다
# (실측: JS `hasPassword: false`, CSS `--rpw: 0`, Python `password=os.environ[…]`).
#   - 리터럴 true·false·null·none·undefined·nil 이 값 전체일 때(`true123` 은 비밀번호로 본다)
#   - 세 자리 이하 숫자가 값 전체일 때 — 네 자리부터는 PIN 일 수 있어 가린다
#   - 함수 호출·첨자(`getpass()`, `os.environ[…]`) — 이름 뒤에 ( 나 [ 가 바로 온다
_VAL_END = r"(?![A-Za-z0-9!@#$%^&*_.+=/-])"
_CODE_VALUE = (
    r"(?!(?:true|false|null|none|undefined|nil)" + _VAL_END + r")"
    r"(?!\d{1,3}" + _VAL_END + r")"
    r"(?![A-Za-z_][A-Za-z0-9_.]*[(\[])"
)

# DB 클라이언트 이름. -u…-p 짝을 이 명령들 안에서만 본다 — 앵커 없이 -u 만
# 닻으로 쓰면 `chown -u www; grep -perl-regexp` 처럼 서로 다른 명령의 -u 와
# -p 가 이어붙어 옵션을 비밀번호로 오인한다(독립 리뷰 I5).
_DB_CMD = r"(?:mysql|mysqldump|mariadb|mariadb-dump|psql|mongo|mongosh|redis-cli)"

# -u 와 -p 사이의 간격. 따옴표는 허용해야 한다 — harness 데이터는 전부 JSON 안
# 명령 문자열이라 `-e 'select 1'` 같은 인자가 정상적으로 끼어든다(독립 리뷰 I1).
# 대신 명령 구분자(; & | 개행)는 막아 다른 명령으로 건너뛰지 못하게 한다.
_GAP = r"[^\n;&|]{0,120}?"

# 값이 "비밀번호다운가". DB 명령어 앵커가 없는 자리에서만 쓴다 — 앵커가 없으면
# -perm·-progress 같은 옵션과 구분할 단서가 값밖에 없기 때문이다.
# 짧은 순수 소문자(erm·rogress·reserve)와 하이픈 낀 소문자(erl-regexp·arallel-max)는
# 옵션 이름으로 보고 뺀다. 열 자 이상 소문자(edgesquare 류)는 비밀번호로 본다.
_PW_LIKE = r"(?![a-z]{1,9}(?:[\s\"'\\]|$))(?![a-z]+-[a-z-]+)"

# -p 로 시작하는 흔한 옵션들. 값 성질만으로는 -proot(비밀번호 root)와
# -perm(옵션)을 못 가르므로 이름으로 뺀다.
_NOT_PW_OPT = (r"(?!rune\b|rint|ubkey|ublic|ath\b|ort\b|refix|assword-file"
               r"|erm\b|rogress|reserve|arallel|erl-|erl\b|ipe\b|retty|roject"
               r"|ackage|atch\b|ort-|ost\b)")

_TOKEN_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"), "[REDACTED-ANTHROPIC-KEY]"),
    (re.compile(r"ATATT[A-Za-z0-9_=\-]{20,}"), "[REDACTED-ATLASSIAN-TOKEN]"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "[REDACTED-GITHUB-TOKEN]"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "[REDACTED-GITHUB-TOKEN]"),
    (re.compile(r"sk-[A-Za-z0-9]{40,}"), "[REDACTED-OPENAI-KEY]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED-AWS-KEY]"),
    (re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"), "[REDACTED-SLACK-TOKEN]"),
    # Discord 웹훅 URL — 주소 하나가 곧 발송 권한이다(ptb·canary 채널, 옛 discordapp 도메인 포함).
    (re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]{20,}"),
     "[REDACTED-DISCORD-WEBHOOK]"),
    # Discord 봇 토큰: 3-파트 점 구조
    (re.compile(r"[MNO][A-Za-z0-9_\-]{23,}\.[A-Za-z0-9_\-]{6}\.[A-Za-z0-9_\-]{27,}"),
     "[REDACTED-DISCORD-TOKEN]"),
    # WireGuard 개인키: PrivateKey = <base64 44자>
    (re.compile(r"(PrivateKey\s*=\s*)[A-Za-z0-9+/]{42,}="), r"\1[REDACTED-WG-PRIVKEY]"),
]

# PASSWORD= / PASSWD= / PWD= / PW= <값>  (구분자 = 또는 :) — 아래 _PW_PATTERNS 의 대입·키 두 규칙.
# 값이 경로면 비밀번호가 아니라 파일 위치이므로 건드리지 않는다.
# `=` 뒤에는 공백 없이 붙은 값만 — 셸 대입에 공백이 올 수 없기 때문이고,
# 문서에서 "PWD= 14건" 처럼 패턴 이름만 언급하는 자리를 훼손하지 않는다.
# `:` 뒤에는 공백을 허용한다(설정·표 표기가 그렇다). **같은 줄 안에서만**
# (`[ \t]*`, `\s*` 금지) — `\s*` 는 개행을 건너 다음 줄 첫 낱말을 값으로
# 잡는다. 실측(2026-08-27, 이슈 #197 커밋): Python 의 `if not pw:` 다음
# 줄 `return (…)` 이 `pw: [REDACTED]` 로 접혀 **커밋본의 return 이 사라졌다**
# — 작업트리는 멀쩡해 테스트는 초록이고 커밋된 코드만 NameError 다.
# `==` 는 비교라 대입이 아니다 — 값 글자에 `=` 가 들어 `if pw == x:` 가 `if pw=[REDACTED…] x:` 로
# 커밋본에서 깨졌다(이슈 #20216).
_ASSIGN_EQ = re.compile(r"\b([A-Za-z_]*(?:PASSWORD|PASSWD|PWD|PW))[ \t]*=(?![=/])" + _CODE_VALUE + _PW_VALUE,
                        re.IGNORECASE)
# `:` 쪽 이름은 앞이 낱말 글자나 하이픈이 아닌 자리에서 시작한다(하이픈 낀 설정 키
# `db-password:` 는 통째로 잡는다). 그래서 `--` 로 시작하는 CSS 사용자 속성(`--rpw: 0`,
# `--row-pw: 4px`)은 이름 시작 자리가 없어 걸리지 않는다(이슈 #20189).
_ASSIGN_COLON = re.compile(r"(?<![\w-])((?:[A-Za-z_][A-Za-z0-9_]*-)*[A-Za-z_]*(?:PASSWORD|PASSWD|PWD|PW))"
                           r"[ \t]*:[ \t]*(?!/)" + _CODE_VALUE + _PW_VALUE, re.IGNORECASE)
# 위 둘의 옛 꼴 — 코드 꼴 값도 가린다. 남이 읽는 기록(주간보고 harness 제출본·대화 보관)은 과하게
# 가려도 잃는 것이 적고, harness 게이트(LEFTOVER)가 `pw: false` 같은 자리를 잔존으로 센다.
_ASSIGN_EQ_STRICT = re.compile(r"\b([A-Za-z_]*(?:PASSWORD|PASSWD|PWD|PW))[ \t]*=(?![=/])" + _PW_VALUE,
                               re.IGNORECASE)
_ASSIGN_COLON_STRICT = re.compile(r"\b([A-Za-z_]*(?:PASSWORD|PASSWD|PWD|PW))[ \t]*:[ \t]*(?!/)"
                                  + _PW_VALUE, re.IGNORECASE)
_EQ_REPL, _COLON_REPL = r"\1=[REDACTED-CLI-PASSWORD]", r"\1: [REDACTED-CLI-PASSWORD]"
# `=` 뒤에 공백을 둔 대입은 값이 따옴표로 감싸였을 때만 본다(이슈 #20216) — 소스 코드의
# `password = "<값>"` 이 커밋본에 평문으로 남았다. 공백 뒤 맨 낱말(`PWD= 14건`, `PW = process.env.X`)은
# 위 규칙의 까닭대로 대입으로 보지 않는다. 그룹 1 이 여는 따옴표까지 들고 닫는 따옴표는 전방탐색이라,
# 가린 뒤에도 따옴표 짝이 남아 커밋본 코드가 문법을 잃지 않는다. 값은 공백 없는 글자만 — 공백 든
# 문자열은 화면 문구(`"비밀번호를 입력하세요"`)다. `$`·`<`·`%`·`{` 로 시작하면 참조·자리표시·서식이다.
# 큰따옴표 값에서 , : \ 를 빼는 까닭은 _PW_VALUE 와 같다(JSON 문자열 경계를 넘지 않는다).
# 닫는 따옴표 뒤는 문장 끝이어야 한다 — 뒤에 `+`·`.`·`%` 가 오면 그 문자열은 식의 조각이다(실측:
# 견본 이름을 조각으로 짓는 시험 코드 `PW = "PASS" + "WORD"` 가 걸렸다). 끝은 줄끝, `, ; ) ] }`,
# 주석(`#`·`//`), JSON 문자열 안이면 이스케이프된 줄바꿈·따옴표(`\n`·`\"`)다.
# 커밋·기록 두 규칙이 같은 꼴이다 — 따옴표 값은 코드 꼴 값(_CODE_VALUE)이 될 수 없다.
_STMT_END = r"[ \t]*(?:[,;)\]}#\r\n]|//|\\[nrt\"]|$)"
# 값이 코드 상수인 자리도 뺀다 — 세션 기록 표본(24만 파일) 대조에서 커밋본 코드를 바꿀 꼴로 나왔다.
#   - `/` 로 시작하는 경로(`PW = '/home/…/node_modules/…'`, `CHANGE_PASSWORD = "/api/…/password"`) — 위 규칙의 (?!/) 와 같다
#   - 밑줄 낀 대문자 이름(`ENV_PWD = "APP_ADMIN_PWD"`) — 환경변수 이름 상수다
#   - 값이 그 낱말 자체이거나 글자로만 그 낱말로 끝남(`TAG_PASSWORD = "password"`, `= "newPassword"`) — 태그·키 이름이다
#   - 한 글자(`SET PASSWORD = 'x'`) — 값 글자는 두 자 이상만 본다
_NOT_CONST = (r"(?!(?-i:[A-Z][A-Z0-9]*_[A-Z0-9_]*)(?:\\?[\"']))"
              r"(?!(?:[A-Za-z]*(?:password|passwd)|pwd|pw)(?:\\?[\"']))")
_ASSIGN_EQ_SPACED = re.compile(
    r"\b([A-Za-z_]*(?:PASSWORD|PASSWD|PWD|PW)[ \t]*=[ \t]+(?:\\\"|\"|'))"
    r"(?!\[REDACTED)(?![$<%{/])" + _NOT_CONST +
    r"(?:(?<=\\\")[^\s\"\\,:]{2,}(?=\\\"" + _STMT_END + r")"     # JSON 안 이스케이프 따옴표: \"값\"
    r"|(?<=[ \t]\")[^\s\"\\,:]{2,}(?=\"" + _STMT_END + r")"       # "값"
    r"|(?<=')[^\s'\\]{2,}(?='" + _STMT_END + r"))",               # '값'
    re.IGNORECASE)

# 비밀번호 *자리* 패턴. 모두 그룹 1 이 보존할 앞부분이고 그 뒤가 값이다 —
# find_password_values 가 이 계약으로 값을 꺼낸다. 대입·키 패턴은 구분자(= :)가
# 그룹 1 밖에 있어 _SEP_HEAD 로 떼고, URI 는 값 뒤에 그룹 2 '@' 가 붙는다.
_PW_PATTERNS: list[tuple[re.Pattern, str]] = [
    # ── 명령줄·설정에 적힌 비밀번호 (2026-08-27) ──
    # agmon harness 가 터미널 이력을 그대로 싣는 탓에 21·22 회차 제출본으로
    # 평문이 나갔다. 값만 가리고 명령 형태는 남긴다 — 무엇을 했는지는 읽혀야 한다.
    #
    # sshpass 의 -p 는 오직 비밀번호라 문맥 판별이 필요 없다.
    (re.compile(r"(sshpass\s+(?:-p|--password=)\s*)" + _PW_VALUE),
     r"\1[REDACTED-CLI-PASSWORD]"),
    # DB 클라이언트의 -u<계정> … -p<값>. 붙여 쓴 값만 비밀번호이고 `-p <값>`
    # 처럼 띄우면 그건 비밀번호가 아니다(대화형 프롬프트 / psql 은 포트).
    (re.compile(r"(" + _DB_CMD + _GAP + r"-u\s?[A-Za-z0-9_.-]+" + _GAP + r"\s-p)"
                + _NOT_PW_OPT + _PW_VALUE),
     r"\1[REDACTED-CLI-PASSWORD]"),
    # -u 없이 DB 명령어에 바로 붙는 형태
    (re.compile(r"(" + _DB_CMD + r"(?:\s+-[A-Za-z]\S*)*\s+-p)" + _NOT_PW_OPT + _PW_VALUE),
     r"\1[REDACTED-CLI-PASSWORD]"),
    # DB 명령어가 앞에 없는 -u…-p 짝(sed 치환문 안, 사내 래퍼 명령 등).
    # 앵커가 없으니 값이 비밀번호다울 때만 — 실측으로 두 형태 모두 확인했다:
    #   sed -i 's|old|-uedgesquare -p<값>|' · webtopadmin -uroot -p<값>
    (re.compile(r"((?<![A-Za-z0-9_.-])-u\s?[A-Za-z0-9_.-]+[^\n;&]{0,60}?\s-p)"
                + _NOT_PW_OPT + _PW_LIKE + _PW_VALUE),
     r"\1[REDACTED-CLI-PASSWORD]"),
    # PASSWORD= / PASSWD= / PWD= / PW= <값>  (구분자 = 또는 :)
    # 값이 경로면 비밀번호가 아니라 파일 위치이므로 건드리지 않는다.
    # `=` 뒤에는 공백 없이 붙은 값만 — 셸 대입에 공백이 올 수 없기 때문이고,
    # 문서에서 "PWD= 14건" 처럼 패턴 이름만 언급하는 자리를 훼손하지 않는다.
    # `:` 뒤에는 공백을 허용한다(설정·표 표기가 그렇다). **같은 줄 안에서만**
    # (`[ \t]*`, `\s*` 금지) — `\s*` 는 개행을 건너 다음 줄 첫 낱말을 값으로
    # 잡는다. 실측(2026-08-27, 이슈 #197 커밋): Python 의 `if not pw:` 다음
    # 줄 `return (…)` 이 `pw: [REDACTED]` 로 접혀 **커밋본의 return 이 사라졌다**
    # — 작업트리는 멀쩡해 테스트는 초록이고 커밋된 코드만 NameError 다.
    (_ASSIGN_EQ, _EQ_REPL),
    (_ASSIGN_EQ_SPACED, r"\1[REDACTED-CLI-PASSWORD]"),
    (_ASSIGN_COLON, _COLON_REPL),
    # Authorization: Bearer <토큰>
    (re.compile(r"(Authorization:\s*Bearer\s+)" + _PW_VALUE, re.IGNORECASE),
     r"\1[REDACTED-BEARER-TOKEN]"),
    # 연결 URI 안의 자격증명 — `://` 뒤 사용자 이름과 `@` 사이의 값 (독립 리뷰 I7)
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://[^\s:/@\"']{1,}:)(?!\[REDACTED)"
                r"[^\s:/@\"']{1,}(@)"),
     r"\1[REDACTED-URI-PASSWORD]\2"),
    # curl 의 `-u` 인자 `사용자:값` 에서 값
    (re.compile(r"(\bcurl\b[^\n;&|]{0,80}?\s-u\s+[^\s:\"']{1,}:)(?!\[REDACTED)"
                r"(?!\\?[\"']?\$)[^\s\"']{1,}"),
     r"\1[REDACTED-CLI-PASSWORD]"),

    # ── 25회차 제출본에서 샌 세 형태 (2026-09-17, 이슈 #637) ──
    # 위 대입·키 패턴은 이름에 password/pwd/pw 가 있고 그 바로 뒤에 = 나 : 가 온다고
    # 가정했다. 그 가정 밖의 세 자리로 평가자가 평문을 찾았다.
    #
    # SSHPASS=<값> — sshpass -e 가 읽는 환경변수(80건). *_PASS 대입도 같은 자리다.
    # 대문자 환경변수 이름만 보고, BYPASS 는 비밀번호가 아니라 뺀다.
    (re.compile(r"\b([A-Z0-9_]*(?<!BY)PASS)=(?!/)" + _PW_VALUE),
     r"\1=[REDACTED-CLI-PASSWORD]"),
    # --pass <값> · --db-pass <값> · --pw '<값>' — 사내 도구(install-report.sh·
    # bin/ddl-sync·tools/webtop-sample) 인자. 다음 옵션(-h)과 자리표시(<password>)는
    # 값이 아니다. --password-file 은 이름이 달라 안 걸린다.
    (re.compile(r"((?<![\w-])--(?:[a-z0-9]+-)*(?:pass|password|passwd|pwd|pw)(?:[ \t]+|=))"
                r"(?!-)(?!\\?[\"']?<)" + _PW_VALUE),
     r"\1[REDACTED-CLI-PASSWORD]"),
    # JSON 키 `"pwd":` 의 값 — 키와 : 사이에 따옴표가 낀다. harness 는 셸 명령을 JSON
    # 문자열로 싣기 때문에 curl -d 본문·sed 치환문 안에서는 키와 값의 따옴표가 모두 `\"` 로
    # 이스케이프된다(8건). 따옴표 짝은 두고 값만 바꿔 JSON 을 깨지 않는다. 닫는 `\"` 를
    # 요구하지 않는다 — agmon 이 긴 명령을 잘라 실어 값 바로 뒤에서 문자열이 끝나는
    # 판이 있었다. 값 글자에서 " 와 \ 를 빼 경계는 넘지 않는다.
    (re.compile(r'(\\"[A-Za-z_]*(?:password|passwd|pwd|pw)\\"[ \t]*:[ \t]*\\")'
                r'(?!\[REDACTED)(?!\$)[^"\\\n]{1,}', re.IGNORECASE),
     r"\1[REDACTED-CLI-PASSWORD]"),
    (re.compile(r'("[A-Za-z_]*(?:password|passwd|pwd|pw)"[ \t]*:[ \t]*")'
                r'(?!\[REDACTED)(?!\$)[^"\\\n]{1,}(?=")', re.IGNORECASE),
     r"\1[REDACTED-CLI-PASSWORD]"),
    # SQL CREATE USER 의 `IDENTIFIED BY` 뒤 값 — 고객 설치 안내문(db/readme.txt)을
    # 고치는 세션 대화에 실렸다(26회차 zip 재검사, 2026-09-17).
    (re.compile(r"(\bIDENTIFIED[ \t]+BY[ \t]+)(?!PASSWORD\b)" + _PW_VALUE, re.IGNORECASE),
     r"\1[REDACTED-CLI-PASSWORD]"),
]

# 커밋 규칙 — 커밋본(scrub_staged)·push 검사·작업 트리 정착·발행 게이트(pubgate·teampromote·migrate 가
# 이 이름을 읽는다)가 같은 잣대를 쓴다. 코드 꼴 값(_CODE_VALUE)은 가리지 않는다.
PATTERNS: list[tuple[re.Pattern, str]] = _TOKEN_PATTERNS + _PW_PATTERNS
# 기록 규칙 — 대입·키 두 규칙만 옛 꼴이다. scrub_text 의 기본값이고 find_password_values 가 쓴다.
_STRICT_OF = {_ASSIGN_EQ: _ASSIGN_EQ_STRICT, _ASSIGN_COLON: _ASSIGN_COLON_STRICT}
_PW_PATTERNS_STRICT: list[tuple[re.Pattern, str]] = [(_STRICT_OF.get(p, p), r) for p, r in _PW_PATTERNS]
STRICT_PATTERNS: list[tuple[re.Pattern, str]] = _TOKEN_PATTERNS + _PW_PATTERNS_STRICT

# 커밋 마스킹(scrub_staged·unscrubbed_in_push)이 건너뛰는 저장소 경로.
# - 자기 디렉터리(새 자리 tools/watchdog/secret-scrub, 옛 자리 tools/secret-scrub — 지금은 심링크):
#   견본은 조각을 이어 짓지만, 정리 전 blob 이 이력에 남아 있다. 옛 접두는 그 blob 몫이라 지우지 않는다.
#   `secret-scrub/` 은 관제소 작업 레포(관제소 트리가 뿌리) 자리다(이슈 #2294 판 A, spec 3.10) — 없으면 그 옛
#   blob 이 작업 레포 커밋에서 가려진다. claude-home 뿌리에는 그 디렉터리가 없어 면제가 늘지 않는다.
# - TRACKED_SECRETS: 일부러 추적하는 비밀. 동기화로 받는 다른 머신이 그 값을 그대로 써야 하므로
#   커밋본을 가리면 그 머신의 발송이 끊긴다(이미 private 이력에 있는 값이다). 발행 트리 밖이다.
SELF_PREFIXES: "tuple[str, ...]" = ("tools/watchdog/secret-scrub/", "tools/secret-scrub/", "secret-scrub/")
TRACKED_SECRETS: "tuple[str, ...]" = ("tools/discord/webhook.txt",)


def masking_exempt(path: str) -> bool:
    """커밋 마스킹이 이 저장소 경로를 건너뛰는가 — 자기 디렉터리이거나 일부러 추적하는 비밀."""
    return path.startswith(SELF_PREFIXES) or path in TRACKED_SECRETS

_SEP_HEAD = re.compile(r"^[ \t]*[=:][ \t]*")


def find_password_values(text: str) -> "set[str]":
    """비밀번호 자리에서 *값*만 꺼낸다(마스킹 전 원문에 쓴다).

    게이트가 같은 값이 다른 자리 — 에코·heredoc·다른 명령 — 에 평문으로 남았는지
    값으로 다시 찾는 데 쓴다. 참조($VAR)와 이미 가린 자리는 패턴이 이미 거른다.
    """
    vals: set[str] = set()
    for pat, _ in _PW_PATTERNS_STRICT:
        for m in pat.finditer(text):
            v = _SEP_HEAD.sub("", m.group(0)[len(m.group(1)):])
            if pat.groups >= 2 and m.group(2):
                v = v[: -len(m.group(2))]
            v = v.strip("\\'\"")
            if v:
                vals.add(v)
    return vals


# 실제값 매칭 최소 길이. `.env` 처럼 비밀이 아닌 값(host·port·mode)도 섞인 출처는 16 —
# 흔한 짧은 값 오탐 회피. 파일 전체가 비밀 하나인 전용 파일(`~/.watchdog/iptime_pw` 9자 등)은
# 8 — 그 값이 비밀이라는 것은 파일 이름이 이미 말한다. load_secret_values 가 출처별로 거른다.
_MIN_VALUE_LEN = 16
_MIN_DEDICATED_LEN = 8


class CommitValues(tuple):
    """커밋 규칙(PATTERNS)으로 가리라는 표지가 붙은 실제 값 묶음 — 맨 tuple 이면 기록 규칙이다.

    규칙 선택을 키워드가 아니라 값 묶음에 싣는 까닭: scrub_text 를 (text, values) 두 인자로 감싸
    바꿔 끼우는 호출자가 있다(claude-home 훅 시험이 push 검사 도중 죽이려고 그렇게 한다). 키워드면
    그 감싼 함수가 TypeError 로 죽고, 감싼 함수가 values 만 넘기면 표지는 그대로 따라간다."""


def commit_values(values: "tuple[str, ...]" = ()) -> CommitValues:
    return values if isinstance(values, CommitValues) else CommitValues(values)


def scrub_text(text: str, extra_values: "tuple[str, ...]" = ()) -> "tuple[str, int]":
    """text 에서 시크릿을 마스킹. (마스킹된 텍스트, 마스킹 건수) 반환.

    extra_values 가 CommitValues 면 커밋 규칙(PATTERNS) — 이 파일의 커밋·push·정착·점검 경로가
    쓴다. 맨 tuple(기본값)이면 기록 규칙(STRICT_PATTERNS)이라 이 파일 밖 호출자(harness 게이트·
    대화 보관)는 옛 동작 그대로다."""
    commit = isinstance(extra_values, CommitValues)
    n = 0
    # 1) 실제값 매칭 — 긴 값부터 (부분 겹침 방지). 출처별 길이 하한은 load_secret_values 가
    #    이미 걸었고, 여기 하한은 호출자가 맨 값을 넘길 때의 마지막 그물이다.
    for val in sorted({v for v in extra_values if len(v) >= _MIN_DEDICATED_LEN}, key=len, reverse=True):
        if val in text:
            cnt = text.count(val)
            text = text.replace(val, "[REDACTED-SECRET]")
            n += cnt
    # 2) 패턴 매칭
    for pat, repl in (PATTERNS if commit else STRICT_PATTERNS):
        text, cnt = pat.subn(repl, text)
        n += cnt
    return text, n


_ASSIGN_LINE = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)")


def _assign_values(path: Path, key_filter: "re.Pattern | None" = None) -> "set[str]":
    """`K=V` / `export K='V'` 꼴 파일에서 값만. key_filter 가 있으면 그 이름의 키만."""
    vals: set[str] = set()
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return vals
    for line in lines:
        m = _ASSIGN_LINE.match(line)
        if m and (key_filter is None or key_filter.search(m.group(1))):
            vals.add(m.group(2).strip().strip("'\""))
    return vals


def _oauth_values(path: Path) -> "set[str]":
    """Claude Code `.credentials.json` — claudeAiOauth 의 accessToken·refreshToken."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return set()
    o = d.get("claudeAiOauth") if isinstance(d, dict) else None
    if not isinstance(o, dict):
        return set()
    return {o[k] for k in ("accessToken", "refreshToken") if isinstance(o.get(k), str)}


def _watchdog_values(wd: Path) -> "set[str]":
    """`~/.watchdog/` 의 비밀 파일 — 파일마다 값이 하나씩이라 이름이 곧 비밀 표시다.

    - `token` 관제소 토큰, 그리고 교체 뒤 남겨 둔 옛 값 `token.old*` — 옛 값도 계속 가린다.
      교체 전에 적힌 세션 기록이 나중에 커밋되면 옛 값이 또 나간다(무효라도 소음이다).
    - `iptime_pw` 공유기 비밀번호(9자 — 전용 파일 하한 8 로 잡는다)
    - `jira-cred`·`ttyd-cred` 셸 대입 한 줄. ttyd 는 `user:password` 꼴이라 뒷부분도 따로 넣는다.
    - `claude-accounts/*/.credentials.json` 보조 계정 OAuth(모양 패턴 `sk-ant-` 가 이미
      잡지만, 모양이 바뀌어도 값으로 잡히게 둔다).
    - `discord-webhook` 관제소가 쓰는 Discord 웹훅 URL(모양 패턴도 잡는다 — 값은 모양이 바뀐 때의 그물).
    """
    vals: set[str] = set()
    for p in sorted(wd.glob("token*")) + [wd / "iptime_pw", wd / "discord-webhook"]:
        if p.is_file():
            try:
                vals.add(p.read_text(encoding="utf-8", errors="ignore").strip())
            except OSError:
                pass
    for name in ("jira-cred", "ttyd-cred"):
        for v in _assign_values(wd / name):
            vals.add(v)
            if ":" in v:
                vals.add(v.split(":", 1)[1])
    for p in sorted(wd.glob("claude-accounts/*/.credentials.json")):
        vals |= _oauth_values(p)
    return vals


def _watchdog_dirs(home: Path) -> "list[Path]":
    """관제소 상태 뿌리들 — 기본 뿌리와, `WATCHDOG_HOME` 이 다른 자리를 가리키면 그 뿌리(이슈 #20204)."""
    dirs = [home / ".watchdog"]  # 기본 뿌리 — WATCHDOG_HOME 뿌리는 아래에서 더한다
    v = os.environ.get("WATCHDOG_HOME", "").strip()
    if v:
        p = Path(os.path.abspath(os.path.expanduser(v)))
        if os.path.realpath(p) != os.path.realpath(dirs[0]):
            dirs.append(p)
    return dirs


def load_secret_values(home: Path) -> "tuple[str, ...]":
    """gitignored 시크릿 저장처에서 마스킹할 실제 값 수집 (스크립트에 비저장).

    출처마다 길이 하한이 다르다 — 비밀 아닌 값이 섞이는 `.env` 류는 `_MIN_VALUE_LEN`,
    파일 자체가 비밀인 `~/.watchdog/` 류는 `_MIN_DEDICATED_LEN`."""
    generic: set[str] = set()
    # ~/.claude/.env  (export K='V' / K=V)
    generic |= _assign_values(home / ".claude" / ".env")
    # atlassian credentials.json — token 만
    cred = home / ".claude" / "tools" / "atlassian" / "credentials.json"
    if cred.exists():
        try:
            d = json.loads(cred.read_text(encoding="utf-8"))
            if isinstance(d.get("token"), str):
                generic.add(d["token"])
        except (ValueError, OSError):
            pass
    # channels/discord/.env — TOKEN/SECRET/KEY 류만
    generic |= _assign_values(home / ".claude" / "channels" / "discord" / ".env",
                              re.compile(r"TOKEN|SECRET|KEY|PASS", re.I))
    # 전용 비밀 파일 — ~/.watchdog/ 와 Claude Code 본 계정 OAuth
    dedicated: set[str] = set()
    for wd in _watchdog_dirs(home):
        dedicated |= _watchdog_values(wd)
    dedicated |= _oauth_values(home / ".claude" / ".credentials.json")
    # claude-home 이 추적하는 Discord 웹훅 URL — 이 파일 자체는 가리지 않는다(TRACKED_SECRETS),
    # 같은 값이 다른 파일(세션 기록·메모리)에 적히면 가린다.
    for rel in TRACKED_SECRETS:
        p = home / ".claude" / rel
        if p.is_file():
            try:
                dedicated |= {ln.strip() for ln in
                              p.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()}
            except OSError:
                pass
    vals = {v for v in generic if len(v) >= _MIN_VALUE_LEN}
    vals |= {v for v in dedicated if len(v) >= _MIN_DEDICATED_LEN}
    return tuple(v for v in vals if v)


def _git(args: "list[str]", **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, **kw)


def _decode(raw: bytes) -> "str | None":
    """blob 을 문자열로. NUL 이 든 바이너리만 None — 가리면 파일이 깨진다.

    UTF-8 이 아닌 글(쓰는 도중 잘린 transcript 꼬리 등)을 통째로 건너뛰면 그 안의
    값이 그대로 나간다. surrogateescape 로 읽고 같은 방식으로 되써서 바이트를 보존한다."""
    if b"\0" in raw:
        return None
    return raw.decode("utf-8", "surrogateescape")


def _encode(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")


class ScrubError(RuntimeError):
    """가림이 제자리에 닿지 못했다 — 호출자는 커밋·push 를 막아야 한다."""


_CACHE_KEEP = 200_000  # 줄 수 상한 — 넘으면 뒤쪽만 남긴다


def _cache_path() -> "Path | None":
    """이 규칙으로 *패턴* 검사를 통과한 blob sha 목록 — git 공통 디렉터리(추적 안 됨, 워크트리 공유).

    pre-push 가 저장소 이력 전부를 다시 재면 밀린 push 한 번에 수 분이 든다(09-25 실측:
    미push 208 커밋 = blob 1.38GB, scrub 0.3초/MB). 훅을 거친 blob 은 여기 적히므로
    pre-push 는 이 목록에 없는 blob 만 패턴으로 다시 잰다.

    **지문은 규칙(scrub.py 바이트)만이다 — 비밀값을 섞지 않는다**(이슈 #1823). 값을 섞었을 때는
    OAuth 토큰이 갱신될 때마다(하루 여러 번) 지문이 바뀌어 목록이 통째로 버려졌고, 그때마다
    미push 구간 전부(11-16 실측 5.3GB, 0.1초/MB)를 다시 재다 머지 뒤 push 120초 상한에 사흘 내내
    걸렸다. 값 대조는 목록과 무관하게 나가는 blob 마다 늘 다시 한다(`_value_hits` — 글자 대조라
    빠르다). 그래서 `.env` 에 값을 넣으면 이미 잰 blob 도 push 에서 막힌다(독립 리뷰 I1 그대로)."""
    import hashlib
    r = _git(["rev-parse", "--git-common-dir"])
    if r.returncode != 0:
        return None
    h = hashlib.sha256(Path(__file__).read_bytes())
    return Path(r.stdout.decode().strip()).resolve() / f"secret-scrub-rules-{h.hexdigest()[:16]}"


def _cache_load() -> "set[str]":
    p = _cache_path()
    try:
        return set(p.read_text().split()) if p else set()
    except OSError:
        return set()


def _cache_add(shas: "list[str]") -> None:
    p = _cache_path()
    if not p or not shas:
        return
    try:
        if not p.exists():  # 새 지문 — 7일 넘게 안 쓴 다른 지문의 목록만 치운다
            import time  # (워크트리마다 scrub.py 가 달라 지문이 여럿 공존한다)
            for old in p.parent.glob("secret-scrub-*"):
                if old.name.startswith(("secret-scrub-clean", "secret-scrub-rules-")) \
                        and time.time() - old.stat().st_mtime > 7 * 86400:
                    old.unlink(missing_ok=True)
        with open(p, "a") as fh:
            fh.write("".join(f"{s}\n" for s in shas))
        if p.stat().st_size > _CACHE_KEEP * 41 * 2:
            lines = p.read_text().split()
            p.write_text("".join(f"{s}\n" for s in lines[-_CACHE_KEEP:]))
    except OSError:
        pass  # 목록은 속도용이다 — 못 적으면 다음 push 가 다시 잴 뿐


def _value_hits(text: str, extra_values: "tuple[str, ...]") -> int:
    """실제 값 대조만 — `scrub_text` 의 1) 과 같은 기준으로 센 건수."""
    n = 0
    for val in sorted({v for v in extra_values if len(v) >= _MIN_DEDICATED_LEN}, key=len, reverse=True):
        if val in text:
            n += text.count(val)
            text = text.replace(val, "[REDACTED-SECRET]")
    return n


def _iter_blobs(shas: "list[str]"):
    """(sha, bytes) — `git cat-file --batch` 한 프로세스로 흘려 읽는다.

    blob 마다 `git cat-file blob` 을 띄우면 수천 번 프로세스를 만든다. 입력은 따로 쓰는 스레드로
    넣는다 — 출력을 안 읽는 동안 입력 파이프가 차면 둘 다 멈춘다."""
    import threading
    p = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def feed():
        try:
            p.stdin.write("".join(f"{s}\n" for s in shas).encode())
        finally:
            p.stdin.close()
    t = threading.Thread(target=feed, daemon=True)
    t.start()
    try:
        for want in shas:
            head = p.stdout.readline().decode().split()
            if len(head) != 3 or head[0] != want:
                raise ScrubError(f"blob {want} 를 못 읽었다({' '.join(head)[:80]})")
            size = int(head[2])
            body = p.stdout.read(size)
            p.stdout.read(1)  # 꼬리 개행
            if len(body) != size:
                raise ScrubError(f"blob {want} 를 끝까지 못 읽었다")
            yield want, body
    finally:
        p.stdout.close()
        p.wait()
        t.join(timeout=5)


def scrub_staged(home: Path) -> int:
    """staged blob 만 마스킹하고 index 갱신 (작업트리 미변경). 마스킹된 총 건수 반환.

    가려야 하는데 못 가린 경우(blob 을 못 읽음·새 blob 을 못 씀·index 갱신 실패)는
    ScrubError 로 올린다. 조용히 넘기면 가림 전 값이 그대로 커밋된다(이슈 #741)."""
    extra = commit_values(load_secret_values(home))
    # --no-renames: 세션 기록이 프로젝트 디렉터리 사이를 옮겨 다니면 rename(R) 으로 짝지어져
    # ACM 에서 빠진다 — 옮겨진 기록이 가림 없이 커밋됐다(이슈 #821). 짝짓기를 끄면 새 경로는 A 다.
    out = _git(["diff", "--cached", "--name-only", "-z", "--no-renames", "--diff-filter=ACM"])
    if out.returncode != 0:
        raise ScrubError(f"staged 목록을 못 읽었다: {out.stderr.decode(errors='replace').strip()}")
    names = [n for n in out.stdout.decode("utf-8", "replace").split("\0") if n]
    total = 0
    clean: "list[str]" = []
    for name in names:
        if masking_exempt(name):
            continue
        ls = _git(["ls-files", "--stage", "-z", "--", f":(literal){name}"])
        parts = ls.stdout.decode("utf-8", "replace").split("\t", 1)[0].split()
        if ls.returncode != 0 or len(parts) < 2:
            raise ScrubError(f"{name}: index 항목을 못 읽었다")
        mode, sha = parts[0], parts[1]
        if mode == "160000":  # gitlink — blob 이 아니다
            continue
        blob = _git(["cat-file", "blob", sha])
        if blob.returncode != 0:
            raise ScrubError(f"{name}: blob {sha} 를 못 읽었다")
        text = _decode(blob.stdout)
        if text is None:
            continue  # 바이너리 skip
        scrubbed, n = scrub_text(text, extra)
        if n == 0:
            clean.append(sha)
            continue
        wrote = _git(["hash-object", "-w", "--stdin"], input=_encode(scrubbed))
        if wrote.returncode != 0:
            raise ScrubError(f"{name}: 가린 blob 을 못 썼다")
        new_sha = wrote.stdout.decode().strip()
        upd = _git(["update-index", "--cacheinfo", f"{mode},{new_sha},{name}"])
        if upd.returncode != 0:
            raise ScrubError(f"{name}: index 를 못 고쳤다({upd.stderr.decode(errors='replace').strip()})")
        total += n
        if scrub_text(scrubbed, extra)[1] == 0:  # 한 번에 다 안 가려진 blob 은 믿지 않는다
            clean.append(new_sha)
        sys.stderr.write(f"[secret-scrub] {name}: {n}건 마스킹(커밋본)\n")
    _cache_add(clean)
    return total


_ZERO = "0" * 40
_FLUSH_EVERY = 32  # 패턴 검사를 새로 통과한 blob 을 이만큼마다 목록에 적는다


def unscrubbed_in_push(home: Path, ref_lines: "list[str]") -> "list[tuple[str, int]]":
    """push 로 나갈 blob 중 아직 가릴 것이 남은 것 — [(경로, 건수)].

    pre-commit 은 인덱스만 가린다. 커밋이 그 인덱스를 다시 읽기 전에 다른 쓰기가
    끼거나(09-21 088decb60 실측: 훅은 돌았고 그 blob 을 같은 scrub 가 6건 가리는데
    커밋본은 가림 전이었다), 훅을 안 거친 커밋이면 값이 나간다. 그래서 경로와
    무관하게 나가는 쪽에서 한 번 더 잰다. 원격에 이미 있는 blob 은 세지 않는다.

    두 겹으로 잰다(이슈 #1823). 값 대조는 나가는 blob 마다 늘 한다 — 글자 대조라 빠르다.
    패턴 검사는 이 규칙으로 이미 잰 blob(_cache_path)을 건너뛴다 — 정규식이라 느리다.
    새로 통과한 blob 은 `_FLUSH_EVERY` 개마다 목록에 적는다 — 시간 상한에 끊긴 push 도
    잰 만큼은 남겨, 다음 push 가 이어서 잰다(끝에 한 번만 적으면 끊길 때마다 0 부터다)."""
    extra = commit_values(load_secret_values(home))
    hits: "list[tuple[str, int]]" = []
    seen: "set[str]" = _cache_load()
    done: "set[str]" = set()
    newly_clean: "list[str]" = []
    try:
        for line in ref_lines:
            f = line.split()
            if len(f) < 4 or f[1] == _ZERO:
                continue  # 삭제 push
            local, remote = f[1], f[3]
            rng = [local, "--not", "--remotes"] if remote == _ZERO else [local, "--not", remote]
            objs = _git(["rev-list", "--objects", *rng])
            if objs.returncode != 0:
                raise ScrubError(f"나갈 객체를 못 셌다: {objs.stderr.decode(errors='replace').strip()}")
            cands: "dict[str, str]" = {}
            for row in objs.stdout.decode("utf-8", "replace").splitlines():
                sha, _, path = row.partition(" ")
                if path and sha not in done and not masking_exempt(path):
                    cands[sha] = path
            if not cands:
                continue
            kinds = _git(["cat-file", "--batch-check=%(objectname) %(objecttype)"],
                         input="\n".join(cands).encode())
            if kinds.returncode != 0:
                raise ScrubError("나갈 객체의 종류를 못 읽었다")
            blobs = [r.split()[0] for r in kinds.stdout.decode().splitlines()
                     if r.endswith(" blob")]
            for sha, raw in _iter_blobs(blobs):
                done.add(sha)
                text = _decode(raw)
                if text is None:
                    continue
                if sha in seen:
                    n = _value_hits(text, extra)
                else:
                    _, n = scrub_text(text, extra)
                    if n == 0:
                        newly_clean.append(sha)
                        if len(newly_clean) >= _FLUSH_EVERY:
                            _cache_add(newly_clean)
                            newly_clean = []
                if n:
                    hits.append((cands[sha], n))
    finally:
        _cache_add(newly_clean)
    return hits


def _open_elsewhere(paths: "set[str]") -> "set[str]":
    """다른 프로세스가 열어 둔 파일(읽을 수 있는 /proc/*/fd 만 본다)."""
    found: "set[str]" = set()
    for fd_dir in Path("/proc").glob("[0-9]*/fd"):
        try:
            for fd in fd_dir.iterdir():
                try:
                    target = str(fd.resolve())
                except OSError:
                    continue
                if target in paths:
                    found.add(target)
        except OSError:
            continue
    return found


def settle_worktree(home: Path, min_idle_sec: int = 3600) -> "list[str]":
    """오래 멈춘 세션 기록의 작업 트리도 가린다 — 가린 결과가 HEAD 와 바이트까지 같을 때만.

    훅은 인덱스만 가리니 가릴 것이 있는 파일은 커밋 뒤에도 작업 트리가 가림 전으로
    남아 메인 체크아웃에서 영구히 ` M` 이 되고, 머지 큐 겹침 검사를 막는다(이슈 #741).
    가린 결과가 HEAD 와 같다는 것은 새로 쓴 내용이 없다는 뜻이라 잃을 것이 없다.

    대상은 projects/ 아래 *.jsonl(세션 기록)뿐이다. 메모리·스킬 파일은 로컬 사본에
    실제 값이 들어 있어야 쓰이는 것이 있어 건드리지 않는다. 아직 쓰이는 기록을 피하려고
    min_idle_sec 동안 안 바뀌었고 다른 프로세스가 열어 두지 않은 것만 고친다. 바꾼 경로를 돌려준다."""
    import os
    import time

    extra = commit_values(load_secret_values(home))
    top = _git(["rev-parse", "--show-toplevel"]).stdout.decode().strip()
    st = _git(["status", "--porcelain", "-z", "--untracked-files=no"])
    if st.returncode != 0:
        raise ScrubError("git status 실패")
    cands = []
    for row in st.stdout.decode("utf-8", "replace").split("\0"):
        if row.startswith(" M ") and row[3:].startswith("projects/") and row.endswith(".jsonl"):
            cands.append(row[3:])
    now = time.time()
    idle = {}
    for rel in cands:
        full = os.path.join(top, rel)
        try:
            s = os.stat(full)
        except OSError:
            continue
        if now - s.st_mtime >= min_idle_sec:
            idle[os.path.realpath(full)] = (rel, s)
    busy = _open_elsewhere(set(idle))
    done = []
    for full, (rel, s) in idle.items():
        if full in busy:
            continue
        raw = Path(full).read_bytes()
        text = _decode(raw)
        if text is None:
            continue
        scrubbed, n = scrub_text(text, extra)
        head = _git(["cat-file", "blob", f"HEAD:{rel}"])
        new = _encode(scrubbed)
        if n == 0 or head.returncode != 0 or head.stdout != new:
            continue
        with open(full, "r+b") as fh:
            now_st = os.fstat(fh.fileno())
            if (now_st.st_size, now_st.st_mtime_ns) != (s.st_size, s.st_mtime_ns):
                continue  # 읽는 사이 누가 썼다 — 다음 판에
            fh.seek(0)
            fh.write(new)
            fh.truncate()
        done.append(rel)
        sys.stderr.write(f"[secret-scrub] {rel}: 작업 트리도 가렸다({n}건, HEAD 와 같아짐)\n")
    return done


def main(argv: "list[str]") -> int:
    home = Path.home()
    if "--staged" in argv:
        try:
            scrub_staged(home)
        except ScrubError as e:
            sys.stderr.write(f"[secret-scrub] 가림 실패 — {e}\n")
            return 1
        return 0
    if "--pre-push" in argv:  # stdin = pre-push 훅 입력. 남은 값이 있으면 1
        try:
            hits = unscrubbed_in_push(home, sys.stdin.read().splitlines())
        except ScrubError as e:
            sys.stderr.write(f"[secret-scrub] push 검사 실패 — {e}\n")
            return 1
        for path, n in hits:
            sys.stderr.write(f"[secret-scrub] 가리지 않은 값이 나가려 한다: {path} ({n}건)\n")
        return 1 if hits else 0
    if "--settle" in argv:
        idle = 3600
        if "--min-idle" in argv:
            idle = int(argv[argv.index("--min-idle") + 1])
        settle_worktree(home, idle)
        return 0
    if "--check" in argv:  # 파일 인자에서 시크릿 발견 시 1
        files = [a for a in argv if not a.startswith("--")]
        extra = commit_values(load_secret_values(home))
        hit = 0
        for f in files:
            _, n = scrub_text(Path(f).read_text(encoding="utf-8", errors="ignore"), extra)
            hit += n
        return 1 if hit else 0
    if "--files" in argv:  # 지정 파일 in-place 마스킹
        extra = commit_values(load_secret_values(home))
        for f in [a for a in argv if not a.startswith("--")]:
            p = Path(f)
            s, n = scrub_text(p.read_text(encoding="utf-8", errors="ignore"), extra)
            if n:
                p.write_text(s, encoding="utf-8")
                sys.stderr.write(f"[secret-scrub] {f}: {n}건 마스킹\n")
        return 0
    sys.stderr.write("usage: scrub.py --staged | --pre-push | --settle [--min-idle SEC]"
                     " | --check FILE... | --files FILE...\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
