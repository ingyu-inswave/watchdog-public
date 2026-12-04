"""bin/deploy-console 의 TLS 두 자리(이슈 #732 spec 3.8) — 재시작 전 인증서 게이트,
재시작 뒤 옛 링크 308·미리보기 TLS 확인. 셸이라 소스의 배치를 잰다(test_pwa 의
static_assets 그물과 같은 방식). 판정 로직은 tlsserve.cert_problem 의 단위
테스트가 잰다.

**앵커는 실행줄이다, 주석이 아니다**(리뷰 1라운드 I-1 — 리뷰어 뮤테이션 실증):
게이트 위 설명 주석이 `tlsserve.cert_problem`라는 글자를 그대로 담고 있어서,
`SRC.index("tlsserve.cert_problem")`로 첫 등장을 찾으면 그 주석 줄의 위치·
들여쓰기를 재는 꼴이 된다 — 실행줄을 `cp`/`systemctl restart` 뒤로 옮기거나
`run_ssh` 분기 안으로 들여써도(주석은 원래 자리에 둔 채) 옛 그물은 그대로
초록이었다. `_gate_call_lines()`가 주석이 아닌 실행줄만 골라서 이 함정을 막는다.

**⑤·⑥ 도 부분 문자열이 아니라 정확한 비교식을 잰다**(리뷰 1라운드 I-2b·c):
`"308 $base/infra"`·`"404"`가 소스 어딘가에 있다는 사실만으로는, 그 값을
`case … in 3??)` 류로 느슨하게 받아주는 회귀를 못 잡는다(그 문자열이 에러
메시지 안에 그대로 남을 수 있어서다) — `[ "$x" = … ]` 정확한 등호 비교식
자체가 있는지를 잰다."""
import os
import subprocess

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(WD, "bin", "deploy-console"), encoding="utf-8") as _f:
    SRC = _f.read()


def _gate_call_lines(src):
    """주석이 아니면서 실제로 `tlsserve.cert_problem(`을 호출하는 줄만.

    단순 부분 문자열 검색은 게이트 위 설명 주석도 함께 집는다(주석이 같은
    글자를 언급하기 때문) — `#`로 시작하는 줄을 걸러야 실행줄 하나만 남는다."""
    return [l for l in src.splitlines()
            if "tlsserve.cert_problem(" in l and not l.lstrip().startswith("#")]


def test_cert_gate_runs_after_the_unit_gate_and_before_any_copy_or_restart():
    calls = _gate_call_lines(SRC)
    assert len(calls) == 1, calls   # 실행줄은 정확히 하나 — 둘 이상이면 그물이 어느 쪽을 잰지 모른다
    gate = SRC.index(calls[0])
    assert SRC.index('WATCHDOG_PLUGIN_PATH="$PERSONAL_SRC" python3 bin/units check') < gate
    assert gate < SRC.index('if [ "$changed" -eq 0 ]')
    assert gate < SRC.index('cp -- "${files[@]}"')
    assert gate < SRC.index('systemctl --user restart "${SERVICES[@]}"')


def test_cert_gate_is_not_inside_a_run_ssh_branch():
    """콘솔 재시작은 발사 타깃과 무관하게 늘 로컬이다 — 게이트 줄은 최상위다."""
    calls = _gate_call_lines(SRC)
    assert len(calls) == 1, calls
    assert not calls[0].startswith((" ", "\t")), calls[0]


def test_cert_gate_python_failure_exits_with_a_specific_message():
    """python 자체가 죽으면(import 오류 등) `|| true` 로 삼키면 안 된다 — 특정
    사유(`실패: 인증서 게이트를 못 돌렸다`)로 exit 1 이어야 "게이트가 안
    돌았다"와 "게이트를 통과했다"가 안 섞인다(리뷰 1라운드 I-2a)."""
    calls = _gate_call_lines(SRC)
    assert len(calls) == 1, calls
    lines = SRC.splitlines()
    i = lines.index(calls[0])
    assert calls[0].rstrip().endswith("\\"), calls[0]   # 다음 줄로 이어지는 명령 치환
    nxt = lines[i + 1]
    assert "|| {" in nxt, nxt
    assert "실패: 인증서 게이트를 못 돌렸다" in nxt, nxt
    assert "exit 1" in nxt, nxt


def test_plain_redirect_check_is_an_exact_equality_that_exits_on_mismatch():
    """⑤ — "308 $base/infra"가 소스 어딘가에 있다는 사실만으로는 부족하다.
    `[ "$x" = "308 $base/infra" ]` 정확한 등호 비교식 자체가 있어야, 그 값을
    `case` 문 등으로 느슨하게 받아주는 회귀(문자열은 에러 메시지 안에 남아
    있을 수 있다)를 잡는다(리뷰 1라운드 I-2b)."""
    after = SRC[SRC.index('systemctl --user restart "${SERVICES[@]}"'):]
    lines = after.splitlines()
    hits = [i for i, l in enumerate(lines) if l.strip() == '[ "$x" = "308 $base/infra" ] \\']
    assert len(hits) == 1, lines
    assert "exit 1" in lines[hits[0] + 1], lines[hits[0] + 1]


def test_cert_gate_verdict_branch_blocks_a_bad_pair_and_passes_a_good_one(tls_pki):
    """게이트의 **판정** 갈래(`if [ -n "$reason" ]; then … exit 1; fi`)는 위 테스트
    어느 것도 안 잰다 — 전부 호출줄의 위치·형식만 본다. 리뷰 뮤테이션 둘이 그 상태로
    26/26 초록에서 살아남았다: 분기 안 `exit 1`→`true`(경고만 하고 배포를 계속한다),
    145행 `-n`→`-z`(조건이 뒤집혀 멀쩡한 인증서만 막고 깨진 것을 통과시킨다). 그중
    하나라도 실 배포에 실리면 깨진 인증서가 그대로 복사·재시작돼
    `tlsserve.load_context_or_exit` 가 기동을 거부하고 `Restart=always` 재시작
    고리에 빠지거나(전자), 멀쩡한 배포가 매번 막힌다(후자).

    게이트 호출줄부터 그걸 닫는 첫 `fi` 까지만 잘라 `bash -c`로 직접 돌린다 —
    `set -euo pipefail` 아래서 진짜 인증서 짝으로 판정 갈래만 재고, 그 뒤의
    `cp`/`systemctl restart` 에는 닿지 않는다는 것도 함께 확인한다."""
    lines = SRC.splitlines()
    calls = _gate_call_lines(SRC)
    assert len(calls) == 1, calls
    i = lines.index(calls[0])
    j = i
    while lines[j].strip() != "fi":
        j += 1
    block = "\n".join(lines[i:j + 1])
    # 이 조각이 실행되면 **판정만** 돈다는 것을 소스 자체로 확인한다 — 복사·재시작
    # 줄이 실수로 섞여 들어오면 아래 bash 실행이 실제로 systemctl 을 부를 수 있다.
    assert "systemctl" not in block and "cp" not in block and "rsync" not in block, block
    script = "set -euo pipefail\n" + block + "\necho PASSED"

    def run(key):
        env = dict(os.environ, WATCHDOG_TLS_CERT=tls_pki["cert"], WATCHDOG_TLS_KEY=key)
        return subprocess.run(["bash", "-c", script], cwd=WD, env=env,
                              capture_output=True, text=True)

    bad = run(tls_pki["other_key"])          # 짝이 안 맞는 키
    assert bad.returncode == 1, bad
    assert "실패: TLS 인증서" in bad.stderr, bad.stderr
    assert "PASSED" not in bad.stdout, bad.stdout

    good = run(tls_pki["key"])               # 짝이 맞는 키
    assert good.returncode == 0, good
    assert "PASSED" in good.stdout, good.stdout


def test_preview_tls_check_is_an_exact_equality_that_exits_on_mismatch():
    """⑥ — 상태코드가 **정확히** 404 와 같아야 한다. "아무 코드나 받아준다"로
    느슨해지는 회귀를 잡으려면 부분 문자열이 아니라 이 등호 비교식 자체가
    있는지를 재야 한다(리뷰 1라운드 I-2c). 포트는 여전히 config 에서 읽어야
    한다(8100 하드코딩 금지, 원 브리프 계약)."""
    after = SRC[SRC.index('systemctl --user restart "${SERVICES[@]}"'):]
    lines = after.splitlines()
    hits = [i for i, l in enumerate(lines) if l.strip() == '[ "$x" = "404" ] \\']
    assert len(hits) == 1, lines
    assert "exit 1" in lines[hits[0] + 1], lines[hits[0] + 1]
    assert "PREVIEW_PORT" in after
