"""비밀값 가리기(이슈 #20726) — `secretmask`. 값은 모두 `FAKE-` 로 시작하는 가짜다."""
import base64
import html
import json
import random
import urllib.parse

import pytest

import secretmask

VALUE = 'FAKE-Zq8/가짜+Tok&en=77"x'
TRICKY = """FAKE-a@b!c$d'e"f<g&h/i+j%k 가*(;=,)>l"""


def _mask(name):
    return f"[가림: {name}]".encode()


def _run(items, msg, rng=None):
    """조각(1~7바이트)으로 흘려 넣은 결과. 붙든 꼬리의 상한도 매번 잰다."""
    m = secretmask.Masker(items)
    top = max(len(f) for v in items.values() for f in secretmask.forms(v))
    rng = rng or random.Random(0)
    out, i = b"", 0
    while i < len(msg):
        n = rng.randint(1, 7)
        out += m.feed(msg[i:i + n])
        i += n
        assert len(m._buf) <= top - 1
    return out + m.close()


def test_forms_longest_first():
    fs = secretmask.forms(VALUE)
    assert fs == sorted(fs, key=len, reverse=True) and len(set(fs)) == len(fs)
    assert min(map(len, fs)) >= 4
    b = VALUE.encode()
    for f in (b, b.hex().encode(), b.hex().upper().encode(),
              urllib.parse.quote(VALUE, safe="").encode(), urllib.parse.quote(VALUE).encode(),
              json.dumps(VALUE)[1:-1].encode(), json.dumps(VALUE, ensure_ascii=False)[1:-1].encode()):
        assert f in fs
    assert secretmask.forms("abc") != [] and b"abc" not in secretmask.forms("abc")


def _pct(value, keep="", lower=False):
    """주소 인코딩의 대조본 — 구현(`urllib.parse.quote`)과 따로 센다."""
    esc = "%%%02x" if lower else "%%%02X"
    return "".join(c if c.isascii() and (c.isalnum() or c in "-_.~" + keep) else
                   "".join(esc % x for x in c.encode("utf-8")) for c in value)


def _html(value, quot, apos):
    out = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return out.replace('"', quot).replace("'", apos)


def _rewritten(value):
    """흔한 도구가 바꿔 찍는 꼴 → {어디서: 글}."""
    out = {}
    # encodeURIComponent, RFC 3986 userinfo, Go 의 userinfo
    for label, keep in (("js", "!'()*"), ("rfc", "$&+,;=!'()*"), ("go", "$&'+,;=")):
        for slash in ("", "/"):
            for lower in (False, True):
                out[f"url-{label}{slash}{lower}"] = _pct(value, keep + slash, lower)
    for lower in (False, True):
        out[f"url-plus{lower}"] = _pct(value, " ", lower).replace(" ", "+")
    for ascii_only in (True, False):
        plain = json.dumps(value, ensure_ascii=ascii_only)[1:-1]
        out[f"json-go{ascii_only}"] = plain.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
        out[f"json-php{ascii_only}"] = plain.replace("/", "\\/")
    out["html-py"] = html.escape(value)
    out["html-py-noquote"] = html.escape(value, quote=False)
    out["html-go"] = _html(value, "&#34;", "&#39;")
    out["html-php"] = _html(value, "&quot;", "&#039;")
    out["html-39"] = _html(value, "&quot;", "&#39;")
    out["shell"] = value.replace("'", "'\\''")
    return out


@pytest.mark.parametrize("kind", sorted(_rewritten(TRICKY)))
def test_rewritten_forms_are_masked(kind):
    body = _rewritten(TRICKY)[kind].encode()
    assert _run({"PW": TRICKY}, b"<" + body + b">") == b"<" + _mask("PW") + b">", body


@pytest.mark.parametrize("value", [VALUE, TRICKY])
def test_random_chunks(value):
    fs = secretmask.forms(value)
    b = value.encode()
    bodies = [b, *(t.encode() for t in _rewritten(value).values()),
              base64.b64encode(b"user:" + b),
              base64.b64encode(b"us:" + b + b":z"),
              base64.urlsafe_b64encode(b"u" + b),
              urllib.parse.quote(value, safe="").encode(),
              urllib.parse.quote(value).encode(),
              json.dumps(value).encode(),
              json.dumps(value, ensure_ascii=False).encode(),
              b.hex().upper().encode()]
    rng = random.Random(1)
    for _ in range(2000):
        head = b"a" * rng.randint(0, 9) + b" "
        msg = head + rng.choice(bodies) + b" tail"
        out = _run({"PW": value}, msg, rng)
        assert not any(f in out for f in fs), out
        assert _mask("PW") in out
        assert out.startswith(head) and out.endswith(b" tail"), out


def test_no_delay_for_plain_output():
    m = secretmask.Masker({"PW": VALUE})
    assert m.feed(b"hello\n") == b"hello\n"
    assert m.close() == b""


def test_held_tail_is_flushed_on_close():
    m = secretmask.Masker({"PW": VALUE})
    assert m.feed(b"x FAKE-Zq") == b"x "
    assert m.close() == b"FAKE-Zq"


def test_no_names_passes_through():
    m = secretmask.Masker({})
    assert m.feed(b"FAKE-anything") + m.close() == b"FAKE-anything"


def test_two_names():
    items = {"DB": "FAKE-db-pass-111", "API": "FAKE-api-key-222"}
    out = _run(items, b"a=FAKE-db-pass-111 b=FAKE-api-key-222 end")
    assert out == b"a=" + _mask("DB") + b" b=" + _mask("API") + b" end"


def test_same_value_uses_first_name():
    out = _run({"ONE": "FAKE-same", "TWO": "FAKE-same"}, b"<FAKE-same>")
    assert out == b"<" + _mask("ONE") + b">"


def test_pem_lines():
    lines = ["-----BEGIN FAKE KEY-----", "FAKEkeyLine0001abcdefgh", "FAKEkeyLine0002ijklmnop",
             "-----END FAKE KEY-----"]
    items = {"KEY": "\n".join(lines) + "\n"}
    out = _run(items, b"  " + lines[2].encode() + b"\n" + lines[0].encode() + b"\n")
    assert out == b"  " + _mask("KEY") + b"\n" + lines[0].encode() + b"\n"
    whole = _run(items, items["KEY"].encode())
    assert whole == _mask("KEY")


def test_multiline_without_final_newline():
    """`$(cat 열쇠)` 는 끝 줄바꿈을 뗀다 — 줄이 짧아도 가린다."""
    items = {"KEY": "FAKEab\ncdef\n"}
    assert _run(items, b"<FAKEab\ncdef>") == b"<" + _mask("KEY") + b">"
    enc = base64.b64encode(b"FAKEab\ncdef")
    assert enc[:12] not in _run(items, enc)


def test_overlapping_values():
    short, long = "FAKE-abcd", "FAKE-abcd-EFGH-ijkl"
    for items in ({"S": short, "L": long}, {"L": long, "S": short}):
        for seed in range(200):
            out = _run(items, b"<" + long.encode() + b"|" + short.encode() + b">", random.Random(seed))
            assert out == b"<" + _mask("L") + b"|" + _mask("S") + b">", out


def test_partly_overlapping_values_leave_nothing():
    """한 값의 끝이 다른 값의 앞과 겹쳐 나와도 어느 조각도 남지 않는다."""
    items = {"A": "FAKE-aaaa-XY", "B": "XY-FAKE-bbbb-cccc"}
    for seed in range(200):
        out = _run(items, b"<FAKE-aaaa-XY-FAKE-bbbb-cccc>", random.Random(seed))
        assert out.startswith(b"<[") and out.endswith(b"]>"), out
        for piece in (b"aaaa", b"bbbb", b"cccc", b"XY"):
            assert piece not in out, out


def test_repeating_value_does_not_stall():
    """제 꼬리와 겹치는 값이 끝없이 나와도 붙들지 않고 낸다(상한은 `_run` 이 잰다)."""
    for seed in range(20):
        out = _run({"R": "abababab"}, b"ab" * 200 + b"!", random.Random(seed))
        assert b"ab" not in out and out.endswith(b"!") and _mask("R") in out


def test_wrapped_base64_of_a_long_value():
    """`base64` 명령은 76자에서 줄을 바꾼다 — `echo "$TOKEN" | base64`."""
    value = "FAKE-" + "0123456789abcdefghij" * 6
    for tail in (b"\n", b""):
        out = _run({"T": value}, base64.encodebytes(value.encode() + tail))
        assert out.startswith(_mask("T")), out
        assert len(out) <= len(_mask("T")) + 8, out      # 값만으로 안 정해지는 끝 글자와 `=`·줄바꿈만 남는다


def test_whole_url_forms_are_masked():
    """주소를 통째로 읽어 고쳐 적은 글 — node `URL` 이 낸 것을 옮겨 적었다(대조는 구현과 따로 센 글자표다)."""
    value = "FAKE @!%27'<x>#^|{`"
    for url in ("k=FAKE%20@!%27%27%3Cx%3E%23^|{`&z=1",                  # 쿼리
                "u:FAKE%20%40!%27'%3Cx%3E%23%5E%7C%7B%60@h",            # userinfo
                "#FAKE%20@!%27'%3Cx%3E#^|{%60",                         # 조각
                "/FAKE%20@!%27'%3Cx%3E%23%5E|%7B%60/q",                 # 경로
                "FAKE%20@!%2527'%3Cx%3E#%5E%7C%7B%60"):                 # encodeURI
        m = secretmask.Masker({"X": value})
        out = (m.feed(url.encode()) + m.close()).decode()
        assert "[가림: X]" in out and "FAKE" not in out, url


def test_repr_forms_are_masked():
    value = """FAKE'가"\\x z"""
    for s in (repr({"k": value}), repr([value.encode()]), "{ k: 'FAKE\\'가\"\\\\x z' }"):
        m = secretmask.Masker({"X": value})
        out = (m.feed(s.encode()) + m.close()).decode()
        assert "[가림: X]" in out and "FAKE" not in out, s
