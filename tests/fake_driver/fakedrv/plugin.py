"""가짜 구동기 플러그인(이슈 #20632) — 시험과 사본 콘솔이 함께 쓴다. 몸통은 `fakedrv_core`."""


def register(reg):
    import fakedrv_core
    reg.driver(fakedrv_core.FakeDriver())
