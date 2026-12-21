"""Strict Pydantic v2 schemas for auth, profile, addresses, eval token, and health."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.policies import DietType, normalize_allergens, normalize_city


class StrictModel(BaseModel):
    """Base schema rejecting unexpected fields."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    database: str | None = None


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
class SignupRequest(StrictModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=1, max_length=120)
    diet: DietType = DietType.VEG
    allergens: list[str] = Field(default_factory=list, max_length=20)
    city: str = Field(..., min_length=2, max_length=64)
    budget: int | None = Field(default=None, gt=0, le=100_000, description="Budget in INR")

    @field_validator("password")
    @classmethod
    def check_password_strength(cls, value: str) -> str:
        if len(value) < 8:
            raise ValueError("Password must be at least 8 characters long.")
        if not any(ch.isalpha() for ch in value) or not any(ch.isdigit() for ch in value):
            raise ValueError("Password must contain at least one letter and one digit.")
        return value

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        return normalize_city(value)


class LoginRequest(StrictModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class RefreshRequest(StrictModel):
    refresh_token: str = Field(..., min_length=20)


class LogoutRequest(StrictModel):
    refresh_token: str | None = Field(default=None, min_length=20)


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class MessageResponse(BaseModel):
    message: str


# ---------------------------------------------------------------------------
# User Profile & Addresses
# ---------------------------------------------------------------------------
class ProfileResponse(BaseModel):
    user_id: UUID
    email: str
    full_name: str
    diet: DietType
    allergens: list[str]
    city: str
    budget_inr: int | None
    budget_paise: int | None
    is_eval_user: bool
    updated_at: datetime


class ProfileUpdateRequest(StrictModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    diet: DietType | None = None
    allergens: list[str] | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, min_length=2, max_length=64)
    budget: int | None = Field(default=None, gt=0, le=100_000, description="Budget in INR")

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_city(value)


class AddressCreateRequest(StrictModel):
    label: str = Field(..., min_length=1, max_length=64)
    address_line: str = Field(..., min_length=3, max_length=300)
    city: str = Field(..., min_length=2, max_length=64)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    is_default: bool = False

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        return normalize_city(value)


class AddressUpdateRequest(StrictModel):
    label: str | None = Field(default=None, min_length=1, max_length=64)
    address_line: str | None = Field(default=None, min_length=3, max_length=300)
    city: str | None = Field(default=None, min_length=2, max_length=64)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    is_default: bool | None = None

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_city(value)


class AddressResponse(BaseModel):
    id: UUID
    label: str
    address_line: str
    city: str
    lat: float
    lng: float
    is_default: bool
    created_at: datetime


# ---------------------------------------------------------------------------
# Mandatory Eval Token Contract: POST /api/eval/token
# ---------------------------------------------------------------------------
class EvalTokenRequest(StrictModel):
    diet: DietType
    allergens: list[str] = Field(default_factory=list, max_length=20)
    city: str = Field(..., min_length=2, max_length=64)
    budget: int | None = Field(default=None, gt=0, le=100_000, description="Budget in INR")

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        return normalize_city(value)


class EvalTokenResponse(BaseModel):
    token: str
