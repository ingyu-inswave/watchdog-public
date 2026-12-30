"""API 모델 구동기 플러그인(이슈 #20637) — OpenCode 를 상자에 넣어 세션으로 돌린다. 기본은 꺼짐이다(`OFF_BY_DEFAULT`).

켜는 법: 사이트 설정에 `[plugins.apirun] enabled = true` 와 곳(`ar_conf` 머리말)을 적고 `bin/apirun-opencode install` 로 OpenCode 를
받은 뒤, 설정 화면의 「구동기」에서 API 를 고른다.

화면(`ar_page`, 이슈 #20686)은 계정 화면의 「API 모델」 카드와 자세히 `/infra/api` 다. 계정 화면(`/infra/claude`)이 메뉴에 없는 관제소에서는
자세히가 그 자리와 글쇠를 받는다. 설정 `api.*`(`ar_set`)는 설정 화면의 카드 「API 모델」에 선다. 감독 프로세스(`ar_super`)도 이 파일을 실으므로 `ar_page` 는 부를 때 import 한다."""


def _late(name):
    """`ar_page.<name>` 을 부를 때 찾는 함수."""
    def call(*args, **kw):
        import ar_page
        return getattr(ar_page, name)(*args, **kw)
    return call


def _sweep_job():
    import ar_super
    return ar_super.sweep_job()


def _box_root():
    import ar_conf
    return ar_conf.root("box")


def register(reg):
    import ar_driver
    import ar_follow
    import ar_ledger
    import ar_set
    reg.driver(ar_driver.ApiDriver())
    reg.schema(ar_ledger.SQL)        # 모델 부름의 금액 장부. 이슈 삭제 훅은 없다 — 이슈를 지워도 나간 돈은 남는다
    for spec in ar_set.SPECS:
        reg.setting(spec, group=(ar_set.GROUP, ar_set.TITLE))
    reg.batch("api-box-sweep", {"name": "끝난 API 상자 치우기", "action": "command", "where": "console", "run": "api_box_sweep",
                                "seed": [("*", "05:10")]}, run=_sweep_job)
    reg.retention("api-boxes", {"label": "API 세션 상자", "path": _box_root, "owner": "apirun", "disposal": "비우기",
                                "runner": "batch:api-box-sweep"})
    reg.fragment("settings.card", _late("settings_card"))
    reg.get("/infra/api", _late("page"))
    reg.get("/fragment/api-models", _late("fragment"))
    # 새벽의 다른 하루 한 번 잡(03:50, 04:10, 04:30, 05:00)과 겹치지 않는 때. `run` 은 묻기만 하고 받기는 제 유닛이 한다
    reg.batch(ar_follow.KEY, {"name": ar_follow.NAME, "action": "command", "where": "console", "run": "apirun_follow",
                              "seed": [("*", "04:20")]}, run=ar_follow.run)
    reg.menu("/infra", "/infra/api", "API 모델", "memory", after="/batch", hotkey="q", tab="API", instead="/infra/claude")
    reg.fragment("accounts.section", _late("accounts_section"))
    reg.fragment("usage.real", _late("usage_real"))
    reg.fragment("usage.told", _late("usage_told"))
