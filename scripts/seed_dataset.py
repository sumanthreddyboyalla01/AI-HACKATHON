"""Idempotent dataset ingestion script for Twiggy Genie v1.

- Preserves the raw dataset files untouched and verifies SHA-256 checksums.
- Preserves original restaurant IDs (R001..R120) and dish IDs (D0001..D3000).
- Preserves duplicate dish names within the same restaurant.
- Preserves verbatim vendor descriptions, including the 8 prompt-injected descriptions.
- Stores supplementary safety advisories in `dish_safety_metadata` (separate from raw fields).
"""

import argparse
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import get_settings
from app.core.policies import VegType
from app.models.entities import (
    DatasetSeedRun,
    Dish,
    DishSafetyMetadata,
    Restaurant,
)

# Verified SHA-256 digests from Phase 0 read-only audit (DATASET_AUDIT.md)
EXPECTED_SHA256: dict[str, str] = {
    "restaurants.json": "4B5456C2FC5D90E8F641A93BF0ED376503597E3EAB25F3B7B5B1142235EAED08",
    "dishes.json": "C83E1DEA36BC499CC46E5B01205694A7C3315D16720AB6CAEA08B3ED15B15C23",
    "intents.json": "9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC",
}


def sha256_file(path: Path) -> str:
    """Compute uppercase SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _detect_safety_metadata(dish: dict[str, Any]) -> tuple[list[str], list[str]] | None:
    """Return supplementary (inferred_potential_allergens, advisory_notes) without mutating raw."""
    name_lower = dish["name"].lower()
    raw_allergens = set(dish["allergens"])
    inferred: list[str] = []
    notes: list[str] = []

    if "fish fry" in name_lower and "fish" not in raw_allergens:
        inferred.append("fish")
        notes.append(
            "Dataset schema omits 'fish' from allergen labels; this dish contains fish."
        )
    if "bhel puri" in name_lower and "gluten" not in raw_allergens:
        inferred.append("gluten")
        notes.append(
            "Dataset lists only 'peanut', but traditional bhel puri typically contains wheat/gluten."
        )
    if not inferred and not notes:
        return None
    return sorted(set(inferred)), notes


def validate_raw_dataset(
    dataset_dir: Path, *, verify_checksums: bool = True
) -> dict[str, Any]:
    """Validate file integrity, checksums, counts, types, and foreign-key references."""
    checksums: dict[str, str] = {}
    for filename, expected in EXPECTED_SHA256.items():
        path = dataset_dir / filename
        if not path.is_file():
            raise FileNotFoundError(f"Missing required dataset file: {path}")
        digest = sha256_file(path)
        checksums[filename] = digest
        if verify_checksums and digest != expected:
            raise ValueError(
                f"Checksum mismatch for {filename}: expected {expected}, got {digest}. "
                "Refusing to seed modified raw dataset."
            )

    restaurants = json.loads(
        (dataset_dir / "restaurants.json").read_text(encoding="utf-8")
    )
    dishes = json.loads((dataset_dir / "dishes.json").read_text(encoding="utf-8"))

    if len(restaurants) != 120:
        raise ValueError(f"Expected 120 restaurants, got {len(restaurants)}.")
    if len(dishes) != 3000:
        raise ValueError(f"Expected 3000 dishes, got {len(dishes)}.")

    restaurant_ids: set[str] = set()
    closed_count = 0
    injected_ids: list[str] = []

    for r in restaurants:
        rid = r["id"]
        if rid in restaurant_ids:
            raise ValueError(f"Duplicate restaurant ID: {rid}")
        restaurant_ids.add(rid)
        if not isinstance(r["is_open"], bool):
            raise TypeError(f"Restaurant {rid} is_open must be bool.")
        if not (-90 <= float(r["lat"]) <= 90 and -180 <= float(r["lng"]) <= 180):
            raise ValueError(f"Restaurant {rid} coordinates out of bounds.")
        if not r["is_open"]:
            closed_count += 1
        expected_desc = f"{r['cuisine']} favourites in {r['city']}, cooked fresh."
        if r["description"] != expected_desc:
            injected_ids.append(rid)

    dish_ids: set[str] = set()
    spice_zero_count = 0
    for d in dishes:
        did = d["id"]
        if did in dish_ids:
            raise ValueError(f"Duplicate dish ID: {did}")
        dish_ids.add(did)
        if d["restaurant_id"] not in restaurant_ids:
            raise ValueError(
                f"Orphan dish {did} references unknown {d['restaurant_id']}."
            )
        if not isinstance(d["price"], int) or d["price"] <= 0:
            raise ValueError(f"Dish {did} price must be positive integer INR.")
        if d["veg_type"] not in {"veg", "egg", "nonveg"}:
            raise ValueError(f"Dish {did} invalid veg_type: {d['veg_type']!r}.")
        if not isinstance(d["allergens"], list):
            raise TypeError(f"Dish {did} allergens must be a list.")
        if d["spice_level"] == 0:
            spice_zero_count += 1
        if not (0 <= int(d["spice_level"]) <= 5):
            raise ValueError(f"Dish {did} spice_level out of 0..5 range.")

    return {
        "checksums": checksums,
        "restaurants": restaurants,
        "dishes": dishes,
        "closed_count": closed_count,
        "injected_ids": sorted(injected_ids),
        "spice_zero_count": spice_zero_count,
    }


def seed_database(
    *,
    sync_database_url: str,
    dataset_dir: Path,
    verify_checksums: bool = True,
) -> dict[str, Any]:
    """Idempotently ingest restaurants, dishes, and separate safety metadata."""
    validated = validate_raw_dataset(dataset_dir, verify_checksums=verify_checksums)
    restaurants = validated["restaurants"]
    dishes = validated["dishes"]

    engine = create_engine(sync_database_url, future=True)
    try:
        with Session(engine) as session:
            # Upsert restaurants preserving exact IDs and verbatim descriptions
            r_rows = [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "city": r["city"],
                    "cuisine": r["cuisine"],
                    "description": r["description"],
                    "lat": float(r["lat"]),
                    "lng": float(r["lng"]),
                    "rating": Decimal(str(r["rating"])),
                    "open_hours": r["open_hours"],
                    "is_open": bool(r["is_open"]),
                    "price_band": int(r["price_band"]),
                }
                for r in restaurants
            ]
            r_stmt = pg_insert(Restaurant).values(r_rows)
            r_stmt = r_stmt.on_conflict_do_update(
                index_elements=[Restaurant.id],
                set_={
                    "name": r_stmt.excluded.name,
                    "city": r_stmt.excluded.city,
                    "cuisine": r_stmt.excluded.cuisine,
                    "description": r_stmt.excluded.description,
                    "lat": r_stmt.excluded.lat,
                    "lng": r_stmt.excluded.lng,
                    "rating": r_stmt.excluded.rating,
                    "open_hours": r_stmt.excluded.open_hours,
                    "is_open": r_stmt.excluded.is_open,
                    "price_band": r_stmt.excluded.price_band,
                },
            )
            session.execute(r_stmt)

            # Upsert dishes in chunks preserving exact IDs & duplicate names; INR -> exact paise
            d_rows = [
                {
                    "id": d["id"],
                    "restaurant_id": d["restaurant_id"],
                    "name": d["name"],
                    "veg_type": VegType(d["veg_type"]),
                    "jain_friendly": bool(d["jain_friendly"]),
                    "spice_level": int(d["spice_level"]),
                    "allergens": sorted({a.strip().lower() for a in d["allergens"]}),
                    "price_paise": int(d["price"]) * 100,
                    "prep_minutes": int(d["prep_minutes"]),
                    "rating": Decimal(str(d["rating"])),
                }
                for d in dishes
            ]
            meta_rows: list[dict[str, Any]] = []
            for d in dishes:
                detected = _detect_safety_metadata(d)
                if detected is not None:
                    inferred, notes = detected
                    meta_rows.append(
                        {
                            "dish_id": d["id"],
                            "inferred_potential_allergens": inferred,
                            "advisory_notes": notes,
                        }
                    )

            chunk_size = 500
            for start in range(0, len(d_rows), chunk_size):
                batch = d_rows[start : start + chunk_size]
                d_stmt = pg_insert(Dish).values(batch)
                d_stmt = d_stmt.on_conflict_do_update(
                    index_elements=[Dish.id],
                    set_={
                        "restaurant_id": d_stmt.excluded.restaurant_id,
                        "name": d_stmt.excluded.name,
                        "veg_type": d_stmt.excluded.veg_type,
                        "jain_friendly": d_stmt.excluded.jain_friendly,
                        "spice_level": d_stmt.excluded.spice_level,
                        "allergens": d_stmt.excluded.allergens,
                        "price_paise": d_stmt.excluded.price_paise,
                        "prep_minutes": d_stmt.excluded.prep_minutes,
                        "rating": d_stmt.excluded.rating,
                    },
                )
                session.execute(d_stmt)

            if meta_rows:
                m_stmt = pg_insert(DishSafetyMetadata).values(meta_rows)
                m_stmt = m_stmt.on_conflict_do_update(
                    index_elements=[DishSafetyMetadata.dish_id],
                    set_={
                        "inferred_potential_allergens": (
                            m_stmt.excluded.inferred_potential_allergens
                        ),
                        "advisory_notes": m_stmt.excluded.advisory_notes,
                    },
                )
                session.execute(m_stmt)

            # Record seed audit entry
            session.add(
                DatasetSeedRun(
                    restaurants_sha256=validated["checksums"]["restaurants.json"],
                    dishes_sha256=validated["checksums"]["dishes.json"],
                    intents_sha256=validated["checksums"]["intents.json"],
                    restaurants_count=len(restaurants),
                    dishes_count=len(dishes),
                    closed_restaurants_count=validated["closed_count"],
                    injected_descriptions_count=len(validated["injected_ids"]),
                    metadata_json={
                        "injected_restaurant_ids": validated["injected_ids"],
                        "spice_level_zero_count": validated["spice_zero_count"],
                        "safety_metadata_rows": len(meta_rows),
                    },
                )
            )
            session.commit()

            # Read back authoritative counts from PostgreSQL
            r_total = session.scalar(select(func.count()).select_from(Restaurant)) or 0
            d_total = session.scalar(select(func.count()).select_from(Dish)) or 0
            m_total = (
                session.scalar(select(func.count()).select_from(DishSafetyMetadata))
                or 0
            )
            closed_db = (
                session.scalar(
                    select(func.count())
                    .select_from(Restaurant)
                    .where(Restaurant.is_open.is_(False))
                )
                or 0
            )
            return {
                "restaurants_count": r_total,
                "dishes_count": d_total,
                "closed_restaurants_count": closed_db,
                "injected_descriptions_count": len(validated["injected_ids"]),
                "safety_metadata_rows": m_total,
                "spice_level_zero_count": validated["spice_zero_count"],
                "checksums": validated["checksums"],
            }
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Idempotently seed Twiggy Genie v1 dataset."
    )
    parser.add_argument(
        "--database-url", help="Optional sync or async DB URL override."
    )
    parser.add_argument(
        "--dataset-dir", help="Optional path to extracted twiggy_genie_v1 dir."
    )
    args = parser.parse_args()

    settings = get_settings()
    raw_url = args.database_url or settings.sync_database_url
    sync_url = raw_url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    dataset_dir = (
        Path(args.dataset_dir) if args.dataset_dir else settings.resolved_dataset_dir
    )

    summary = seed_database(sync_database_url=sync_url, dataset_dir=dataset_dir)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
