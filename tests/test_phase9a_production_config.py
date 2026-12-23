"""Phase 9A production configuration safety tests."""

from pathlib import Path

import pytest
from app.core.config import Settings
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[1]


def _base_prod_kwargs() -> dict:
    return {
        "app_env": "production",
        "debug": False,
        "database_url": "postgresql+asyncpg://tg_api:realpw@db.internal:5432/twiggy_genie",
        "jwt_secret_key": "a" * 48,
        "cors_origins": "https://app.twiggy.internal",
        "mcp_allowed_hosts": "api.twiggy.internal,api.twiggy.internal:443",
        "mcp_allowed_origins": "https://app.twiggy.internal",
        "rate_limit_enabled": True,
    }


def test_production_config_accepts_valid_https_settings() -> None:
    s = Settings(_env_file=None, **_base_prod_kwargs())
    assert s.app_env == "production"
    assert s.debug is False
    assert s.rate_limit_enabled is True


@pytest.mark.parametrize(
    "override",
    [
        {"debug": True},
        {"rate_limit_enabled": False},
        {"cors_origins": "*"},
        {"cors_origins": "http://insecure.twiggy.internal"},
        {"mcp_allowed_origins": "http://insecure.twiggy.internal"},
    ],
)
def test_production_config_rejects_unsafe_overrides(override: dict) -> None:
    kwargs = _base_prod_kwargs() | override
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)


def test_production_deployment_artifacts_present_and_safe() -> None:
    for rel in (
        ".env.production.example",
        "render.yaml",
        "ops/Caddyfile",
        "ops/RUNBOOK.md",
        "ops/backup.sh",
        "scripts/verify_deployment.py",
    ):
        assert (REPO_ROOT / rel).is_file(), f"Missing {rel}"

    next_cfg = (REPO_ROOT / "frontend" / "next.config.ts").read_text(encoding="utf-8")
    assert "microphone=(self)" in next_cfg
    assert "Strict-Transport-Security" in next_cfg
    assert "fonts.gstatic.com" not in next_cfg

    env_prod = (REPO_ROOT / ".env.production.example").read_text(encoding="utf-8")
    assert "ALLOW_HTTP_COOKIES=false" in env_prod
    assert "COOKIE_SECURE=true" in env_prod
    assert "gsk_" not in env_prod
