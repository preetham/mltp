from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, EmailStr, field_validator


class Tier(str, Enum):
    free = "free"
    basic = "basic"
    premium = "premium"
    training = "training"


# ── /register ────────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    client_name: str
    billing_email: str
    tier: Tier


class RegisterResponse(BaseModel):
    client_id: str
    jwt: str
    expires_at: str  # ISO8601


# ── /settle ───────────────────────────────────────────────────────────────────

class SettleLog(BaseModel):
    timestamp: str
    client_id: str
    publisher_id: str
    content_hash: str
    token_count: int

    @field_validator("content_hash")
    @classmethod
    def hash_must_be_prefixed(cls, v: str) -> str:
        if not v.startswith("sha256:"):
            raise ValueError("content_hash must start with 'sha256:'")
        return v

    @field_validator("token_count")
    @classmethod
    def token_count_positive(cls, v: int) -> int:
        if v < 0:
            raise ValueError("token_count must be non-negative")
        return v


class SettleRequest(BaseModel):
    logs: list[SettleLog]


class SettleResponse(BaseModel):
    accepted: int
    rejected: int
    settlement_id: str


# ── /pubkey ───────────────────────────────────────────────────────────────────

class PubkeyResponse(BaseModel):
    algorithm: str
    public_key: str  # PEM


# ── /.well-known/jwks.json ────────────────────────────────────────────────────

class JWK(BaseModel):
    kty: str
    crv: str
    use: str
    alg: str
    kid: str
    x: str
    y: str


class JWKSResponse(BaseModel):
    keys: list[JWK]


# ── /health ───────────────────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    status: str
    registered_clients: int
