"""API 모델 구동기 플러그인(이슈 #20637) — OpenCode 를 상자에 넣어 세션으로 돌린다. 기본은 꺼짐이다(`OFF_BY_DEFAULT`).

켜는 법: 사이트 설정에 `[plugins.apirun] enabled = true` 와 곳(`ar_conf` 머리말)을 적고 `bin/apirun-opencode install` 로 OpenCode 를
받은 뒤, 설정 화면의 「구동기」에서 API 를 고른다. 화면은 없다."""


def register(reg):
    import ar_driver
    reg.driver(ar_driver.ApiDriver())
