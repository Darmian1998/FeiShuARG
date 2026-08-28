from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .config import ConfigError, Settings

TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"


def check_credentials(settings: Settings) -> int:
    payload = json.dumps(
        {"app_id": settings.app_id, "app_secret": settings.app_secret}
    ).encode("utf-8")
    request = Request(
        TOKEN_URL,
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"无法连接飞书鉴权接口：{exc}") from exc

    if result.get("code") != 0 or not result.get("tenant_access_token"):
        raise RuntimeError(
            f"飞书鉴权失败：code={result.get('code')}, msg={result.get('msg')}"
        )
    return int(result.get("expire", 0))


if __name__ == "__main__":
    try:
        expires_in = check_credentials(Settings.load())
    except (ConfigError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc
    print(f"飞书鉴权成功，tenant_access_token 有效期约 {expires_in} 秒。")
