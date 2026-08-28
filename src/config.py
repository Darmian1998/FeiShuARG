from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class ConfigError(RuntimeError):
    """Raised when required local configuration is missing."""


def _load_local_env(path: Path) -> None:
    """Load a tiny .env subset without adding another dependency."""
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    app_id: str
    app_secret: str
    db_provider: str
    sqlite_path: str
    mysql_host: str
    mysql_port: int
    mysql_user: str
    mysql_password: str
    mysql_database: str
    mysql_ssl: bool
    image_enabled: bool
    scene_image: str
    llm_enabled: bool
    llm_provider: str
    llm_model: str
    llm_intent_model: str
    llm_social_model: str
    social_reply_mode: str
    llm_base_url: str
    llm_api_key: str
    llm_timeout_seconds: float
    llm_max_retries: int
    llm_compile_timeout_seconds: float
    llm_compile_max_retries: int
    llm_compile_max_output_tokens: int
    llm_compile_schema_retries: int
    llm_discovery_timeout_seconds: float
    llm_max_output_tokens: int
    world_creation_token_soft_budget: int
    world_input_token_soft_budget: int
    world_input_model_context_tokens: int
    world_input_context_reserve_tokens: int
    tts_provider: str
    tts_enabled: bool
    tts_api_key: str
    tts_api_base: str
    tts_model: str
    tts_speed: float
    ark_web_search_enabled: bool
    ark_web_search_required_for_existing_works: bool
    ark_web_search_max_sources: int
    ark_web_search_max_retries: int
    ark_web_search_model: str
    ark_web_search_max_tool_calls: int
    ark_image_generation_enabled: bool
    ark_image_model: str
    ark_image_size: str
    ark_image_timeout_seconds: float
    ark_image_watermark: bool
    resource_compile_max_workers: int

    @classmethod
    def load(cls, env_file: Path | None = None) -> "Settings":
        _load_local_env(env_file or Path(".env.local"))
        app_id = os.getenv("FEISHU_APP_ID", "").strip()
        app_secret = os.getenv("FEISHU_APP_SECRET", "").strip()
        db_provider = os.getenv("DB_PROVIDER", "sqlite").strip().lower()
        if db_provider not in {"sqlite", "mysql"}:
            raise ConfigError("DB_PROVIDER 必须是 sqlite 或 mysql")
        sqlite_path = os.getenv("SQLITE_PATH", "data/feishuarg.db").strip()
        if db_provider == "sqlite" and not sqlite_path:
            raise ConfigError("SQLITE_PATH 不能为空")
        mysql_host = os.getenv("MYSQL_HOST", "").strip()
        mysql_user = os.getenv("MYSQL_USER", "").strip()
        mysql_password = os.getenv("MYSQL_PASSWORD", "").strip()
        mysql_database = os.getenv("MYSQL_DATABASE", "").strip()
        missing = [
            name
            for name, value in (
                ("FEISHU_APP_ID", app_id),
                ("FEISHU_APP_SECRET", app_secret),
            )
            if not value
        ]
        if db_provider == "mysql":
            missing.extend(
                name
                for name, value in (
                    ("MYSQL_HOST", mysql_host),
                    ("MYSQL_USER", mysql_user),
                    ("MYSQL_PASSWORD", mysql_password),
                    ("MYSQL_DATABASE", mysql_database),
                )
                if not value
            )
        if missing:
            raise ConfigError(f"缺少配置：{', '.join(missing)}")
        try:
            mysql_port = int(os.getenv("MYSQL_PORT", "3306"))
        except ValueError as exc:
            raise ConfigError("MYSQL_PORT 必须是整数") from exc
        mysql_ssl = os.getenv("MYSQL_SSL", "true").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        image_enabled = os.getenv("ARG_IMAGE_ENABLED", "true").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        scene_image = os.getenv(
            "ARG_SCENE_IMAGE", "assets/images/echo-ship-cockpit-v1.png"
        ).strip()
        llm_enabled = os.getenv("LLM_ENABLED", "true").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        llm_provider = os.getenv("LLM_PROVIDER", "volcengine").strip()
        llm_model = os.getenv(
            "LLM_MODEL", "doubao-seed-2-1-pro-260628"
        ).strip()
        llm_intent_model = os.getenv(
            "LLM_INTENT_MODEL", "doubao-seed-2-0-mini-260428"
        ).strip()
        llm_social_model = os.getenv(
            "LLM_SOCIAL_MODEL", llm_intent_model
        ).strip()
        social_reply_mode = os.getenv("SOCIAL_REPLY_MODE", "model").strip().lower()
        if social_reply_mode not in {"template", "shadow", "model"}:
            raise ConfigError(
                "SOCIAL_REPLY_MODE 必须是 template、shadow 或 model"
            )
        llm_base_url = os.getenv(
            "LLM_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3"
        ).strip()
        llm_api_key = os.getenv("LLM_API_KEY", "").strip()
        try:
            llm_timeout_seconds = float(os.getenv("LLM_TIMEOUT_SECONDS", "20"))
            llm_max_retries = int(os.getenv("LLM_MAX_RETRIES", "2"))
            llm_compile_timeout_seconds = float(
                os.getenv("LLM_COMPILE_TIMEOUT_SECONDS", "180")
            )
            llm_compile_max_retries = int(
                os.getenv("LLM_COMPILE_MAX_RETRIES", "0")
            )
            llm_compile_max_output_tokens = int(
                os.getenv("LLM_COMPILE_MAX_OUTPUT_TOKENS", "8192")
            )
            llm_compile_schema_retries = int(
                os.getenv("LLM_COMPILE_SCHEMA_RETRIES", "1")
            )
            llm_discovery_timeout_seconds = float(
                os.getenv("LLM_DISCOVERY_TIMEOUT_SECONDS", "60")
            )
            llm_max_output_tokens = int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "240"))
            world_creation_token_soft_budget = int(
                os.getenv("WORLD_CREATION_TOKEN_SOFT_BUDGET", "6000")
            )
            world_input_token_soft_budget = int(
                os.getenv("WORLD_INPUT_TOKEN_SOFT_BUDGET", "6000")
            )
            world_input_model_context_tokens = int(
                os.getenv("WORLD_INPUT_MODEL_CONTEXT_TOKENS", "256000")
            )
            world_input_context_reserve_tokens = int(
                os.getenv("WORLD_INPUT_CONTEXT_RESERVE_TOKENS", "32000")
            )
        except ValueError as exc:
            raise ConfigError("LLM 超时、重试和输出上限配置必须是数字") from exc
        if not 32 <= llm_max_output_tokens <= 2000:
            raise ConfigError("LLM_MAX_OUTPUT_TOKENS 必须在 32～2000 之间")
        if llm_compile_timeout_seconds < 20:
            raise ConfigError("LLM_COMPILE_TIMEOUT_SECONDS 不能低于 20")
        if not 0 <= llm_compile_max_retries <= 2:
            raise ConfigError("LLM_COMPILE_MAX_RETRIES 必须在 0～2 之间")
        if not 1024 <= llm_compile_max_output_tokens <= 16000:
            raise ConfigError(
                "LLM_COMPILE_MAX_OUTPUT_TOKENS 必须在 1024～16000 之间"
            )
        if not 0 <= llm_compile_schema_retries <= 3:
            raise ConfigError("LLM_COMPILE_SCHEMA_RETRIES 必须在 0～3 之间")
        if not 20 <= llm_discovery_timeout_seconds <= 180:
            raise ConfigError("LLM_DISCOVERY_TIMEOUT_SECONDS 必须在 20～180 之间")
        if world_creation_token_soft_budget < 1000:
            raise ConfigError("WORLD_CREATION_TOKEN_SOFT_BUDGET 不能低于 1000")
        if world_input_token_soft_budget < 1000:
            raise ConfigError("WORLD_INPUT_TOKEN_SOFT_BUDGET 不能低于 1000")
        if world_input_model_context_tokens < 32000:
            raise ConfigError("WORLD_INPUT_MODEL_CONTEXT_TOKENS 不能低于 32000")
        if not 4000 <= world_input_context_reserve_tokens < world_input_model_context_tokens:
            raise ConfigError(
                "WORLD_INPUT_CONTEXT_RESERVE_TOKENS 必须不低于 4000 且小于模型上下文"
            )
        tts_provider = os.getenv("TTS_PROVIDER", "mimo").strip().lower()
        tts_enabled = os.getenv("TTS_ENABLED", "false").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        tts_api_key = os.getenv("TTS_API_KEY", "").strip()
        tts_api_base = os.getenv(
            "TTS_API_BASE", "https://api.xiaomimimo.com/v1"
        ).strip().rstrip("/")
        tts_model = os.getenv("TTS_MODEL", "mimo-v2.5-tts").strip()
        try:
            tts_speed = float(os.getenv("TTS_SPEED", "1.25"))
        except ValueError as exc:
            raise ConfigError("TTS_SPEED 必须是数字") from exc
        if not 0.5 <= tts_speed <= 2.0:
            raise ConfigError("TTS_SPEED 必须在 0.5～2.0 之间")
        if tts_enabled and tts_provider != "mimo":
            raise ConfigError("当前代码的 TTS_PROVIDER 只支持 mimo")
        if tts_enabled and not tts_api_key:
            raise ConfigError("TTS_ENABLED=true 时必须配置 TTS_API_KEY")
        ark_web_search_enabled = os.getenv(
            "ARK_WEB_SEARCH_ENABLED", "false"
        ).strip().lower() in {"1", "true", "yes", "on"}
        ark_web_search_required_for_existing_works = os.getenv(
            "ARK_WEB_SEARCH_REQUIRED_FOR_EXISTING_WORKS", "false"
        ).strip().lower() in {"1", "true", "yes", "on"}
        try:
            ark_web_search_max_sources = int(
                os.getenv("ARK_WEB_SEARCH_MAX_SOURCES", "3")
            )
            ark_web_search_max_retries = int(
                os.getenv("ARK_WEB_SEARCH_MAX_RETRIES", "2")
            )
        except ValueError as exc:
            raise ConfigError("ARK_WEB_SEARCH_MAX_SOURCES 必须是整数") from exc
        if not 1 <= ark_web_search_max_sources <= 5:
            raise ConfigError("ARK_WEB_SEARCH_MAX_SOURCES 必须在 1～5 之间")
        if not 0 <= ark_web_search_max_retries <= 4:
            raise ConfigError("ARK_WEB_SEARCH_MAX_RETRIES 必须在 0～4 之间")
        ark_web_search_model = os.getenv(
            "ARK_WEB_SEARCH_MODEL",
            llm_model,
        ).strip()
        if not ark_web_search_model:
            raise ConfigError("ARK_WEB_SEARCH_MODEL 不能为空")
        try:
            ark_web_search_max_tool_calls = int(
                os.getenv("ARK_WEB_SEARCH_MAX_TOOL_CALLS", "2")
            )
        except ValueError as exc:
            raise ConfigError("ARK_WEB_SEARCH_MAX_TOOL_CALLS 必须是整数") from exc
        if not 1 <= ark_web_search_max_tool_calls <= 4:
            raise ConfigError("ARK_WEB_SEARCH_MAX_TOOL_CALLS 必须在 1～4 之间")
        ark_image_generation_enabled = os.getenv(
            "ARK_IMAGE_GENERATION_ENABLED", "false"
        ).strip().lower() in {"1", "true", "yes", "on"}
        ark_image_model = os.getenv(
            "ARK_IMAGE_MODEL", "doubao-seedream-5-0-lite-260128"
        ).strip()
        ark_image_size = os.getenv("ARK_IMAGE_SIZE", "2K").strip()
        try:
            ark_image_timeout_seconds = float(
                os.getenv("ARK_IMAGE_TIMEOUT_SECONDS", "180")
            )
        except ValueError as exc:
            raise ConfigError("ARK_IMAGE_TIMEOUT_SECONDS 必须是数字") from exc
        if not 30 <= ark_image_timeout_seconds <= 600:
            raise ConfigError("ARK_IMAGE_TIMEOUT_SECONDS 必须在 30～600 之间")
        if ark_image_size not in {"1K", "2K", "4K"}:
            raise ConfigError("ARK_IMAGE_SIZE 必须是 1K、2K 或 4K")
        if ark_image_generation_enabled and not ark_image_model:
            raise ConfigError("开启火山生图时 ARK_IMAGE_MODEL 不能为空")
        ark_image_watermark = os.getenv(
            "ARK_IMAGE_WATERMARK", "false"
        ).strip().lower() in {"1", "true", "yes", "on"}
        try:
            resource_compile_max_workers = int(
                os.getenv("RESOURCE_COMPILE_MAX_WORKERS", "6")
            )
        except ValueError as exc:
            raise ConfigError("RESOURCE_COMPILE_MAX_WORKERS 必须是整数") from exc
        if not 1 <= resource_compile_max_workers <= 8:
            raise ConfigError("RESOURCE_COMPILE_MAX_WORKERS 必须在 1～8 之间")
        return cls(
            app_id=app_id,
            app_secret=app_secret,
            db_provider=db_provider,
            sqlite_path=sqlite_path,
            mysql_host=mysql_host,
            mysql_port=mysql_port,
            mysql_user=mysql_user,
            mysql_password=mysql_password,
            mysql_database=mysql_database,
            mysql_ssl=mysql_ssl,
            image_enabled=image_enabled,
            scene_image=scene_image,
            llm_enabled=llm_enabled,
            llm_provider=llm_provider,
            llm_model=llm_model,
            llm_intent_model=llm_intent_model,
            llm_social_model=llm_social_model,
            social_reply_mode=social_reply_mode,
            llm_base_url=llm_base_url,
            llm_api_key=llm_api_key,
            llm_timeout_seconds=llm_timeout_seconds,
            llm_max_retries=llm_max_retries,
            llm_compile_timeout_seconds=llm_compile_timeout_seconds,
            llm_compile_max_retries=llm_compile_max_retries,
            llm_compile_max_output_tokens=llm_compile_max_output_tokens,
            llm_compile_schema_retries=llm_compile_schema_retries,
            llm_discovery_timeout_seconds=llm_discovery_timeout_seconds,
            llm_max_output_tokens=llm_max_output_tokens,
            world_creation_token_soft_budget=world_creation_token_soft_budget,
            world_input_token_soft_budget=world_input_token_soft_budget,
            world_input_model_context_tokens=world_input_model_context_tokens,
            world_input_context_reserve_tokens=world_input_context_reserve_tokens,
            tts_provider=tts_provider,
            tts_enabled=tts_enabled,
            tts_api_key=tts_api_key,
            tts_api_base=tts_api_base,
            tts_model=tts_model,
            tts_speed=tts_speed,
            ark_web_search_enabled=ark_web_search_enabled,
            ark_web_search_required_for_existing_works=(
                ark_web_search_required_for_existing_works
            ),
            ark_web_search_max_sources=ark_web_search_max_sources,
            ark_web_search_max_retries=ark_web_search_max_retries,
            ark_web_search_model=ark_web_search_model,
            ark_web_search_max_tool_calls=ark_web_search_max_tool_calls,
            ark_image_generation_enabled=ark_image_generation_enabled,
            ark_image_model=ark_image_model,
            ark_image_size=ark_image_size,
            ark_image_timeout_seconds=ark_image_timeout_seconds,
            ark_image_watermark=ark_image_watermark,
            resource_compile_max_workers=resource_compile_max_workers,
        )
