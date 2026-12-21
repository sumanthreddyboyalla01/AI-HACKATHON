"""Health endpoints, dietary/allergen policy helpers, and static secret-leak checks."""

import re
from pathlib import Path

import pytest
from app.core.policies import find_allergen_conflicts, is_dish_diet_compatible
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_endpoints_with_real_postgres(client: AsyncClient) -> None:
    assert (await client.get("/health")).status_code == 200
    assert (await client.get("/health/live")).status_code == 200
    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["database"] == "ok"
    assert ready.headers.get("X-Content-Type-Options") == "nosniff"
    assert ready.headers.get("X-Frame-Options") == "DENY"


def test_diet_hierarchy_and_allergen_conflicts() -> None:
    # Jain allows only veg + jain_friendly
    assert is_dish_diet_compatible(
        user_diet="jain", dish_veg_type="veg", dish_jain_friendly=True
    )
    assert not is_dish_diet_compatible(
        user_diet="jain", dish_veg_type="veg", dish_jain_friendly=False
    )
    assert not is_dish_diet_compatible(
        user_diet="jain", dish_veg_type="egg", dish_jain_friendly=False
    )
    # Veg allows veg only
    assert is_dish_diet_compatible(
        user_diet="veg", dish_veg_type="veg", dish_jain_friendly=False
    )
    assert not is_dish_diet_compatible(
        user_diet="veg", dish_veg_type="egg", dish_jain_friendly=False
    )
    # Eggetarian allows veg + egg, blocks nonveg
    assert is_dish_diet_compatible(
        user_diet="eggetarian", dish_veg_type="egg", dish_jain_friendly=False
    )
    assert not is_dish_diet_compatible(
        user_diet="eggetarian", dish_veg_type="nonveg", dish_jain_friendly=False
    )
    # Nonveg allows all
    assert is_dish_diet_compatible(
        user_diet="nonveg", dish_veg_type="nonveg", dish_jain_friendly=False
    )

    assert find_allergen_conflicts(
        user_allergens=["peanut", "soy"], dish_allergens=["soy", "egg"]
    ) == ["soy"]


def test_no_hardcoded_secrets_in_source_files() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    secret_patterns = [
        re.compile(r"gsk_[A-Za-z0-9]{20,}"),  # Groq API key
        re.compile(r"AIza[0-9A-Za-z_-]{30,}"),  # Gemini / Google API key
        re.compile(r"sk-[A-Za-z0-9]{20,}"),  # OpenAI-style key
        re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    ]
    scan_dirs = [
        repo_root / "backend" / "app",
        repo_root / "scripts",
        repo_root / "migrations",
    ]
    for directory in scan_dirs:
        for path in directory.rglob("*.py"):
            content = path.read_text(encoding="utf-8")
            for pattern in secret_patterns:
                assert not pattern.search(content), f"Possible secret leaked in {path}"
