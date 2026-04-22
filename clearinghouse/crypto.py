import base64
import hashlib
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePublicKey

_DATA_DIR = Path(os.environ.get("DATA_DIR", "."))
_KEY_FILE = _DATA_DIR / "clearinghouse.key"
_PUB_FILE = _DATA_DIR / "clearinghouse.pub"

_private_key = None
_public_key_pem: str = ""
_kid: str = ""           # stable key ID derived from public key fingerprint
_jwks_cache: dict = {}   # pre-built JWKS document


def init_keys() -> None:
    """Load keys from disk or generate a fresh P-256 pair and persist them."""
    global _private_key, _public_key_pem, _kid, _jwks_cache

    if _KEY_FILE.exists():
        pem = _KEY_FILE.read_bytes()
        _private_key = serialization.load_pem_private_key(pem, password=None)
        print("[clearinghouse] Loaded existing key pair from disk.")
    else:
        _private_key = ec.generate_private_key(ec.SECP256R1())
        priv_pem = _private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        pub_pem = _private_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        _KEY_FILE.write_bytes(priv_pem)
        _KEY_FILE.chmod(0o600)
        _PUB_FILE.write_bytes(pub_pem)
        print("[clearinghouse] Generated new ECDSA P-256 key pair.")

    pub_pem_bytes = _private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    _public_key_pem = pub_pem_bytes.decode()

    # Stable kid: first 16 hex chars of SHA-256 over DER-encoded public key
    der = _private_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    _kid = hashlib.sha256(der).hexdigest()[:16]
    _jwks_cache = _build_jwks(_private_key.public_key(), _kid)

    print(f"[clearinghouse] Public key fingerprint / kid: {_kid}")


def _b64url(b: bytes) -> str:
    """URL-safe base64 without padding."""
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _build_jwks(pub: EllipticCurvePublicKey, kid: str) -> dict:
    nums = pub.public_numbers()
    key_size = (nums.curve.key_size + 7) // 8
    return {
        "keys": [
            {
                "kty": "EC",
                "crv": "P-256",
                "use": "sig",
                "alg": "ES256",
                "kid": kid,
                "x": _b64url(nums.x.to_bytes(key_size, "big")),
                "y": _b64url(nums.y.to_bytes(key_size, "big")),
            }
        ]
    }


def get_jwks() -> dict:
    if not _jwks_cache:
        raise RuntimeError("Keys not initialised — call init_keys() first")
    return _jwks_cache


def get_kid() -> str:
    return _kid


def get_private_key():
    if _private_key is None:
        raise RuntimeError("Keys not initialised — call init_keys() first")
    return _private_key


def get_public_key_pem() -> str:
    if not _public_key_pem:
        raise RuntimeError("Keys not initialised — call init_keys() first")
    return _public_key_pem


def issue_jwt(client_id: str, tier: str, billing_email: str) -> tuple[str, datetime]:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(days=30)
    payload = {
        "sub": client_id,
        "iss": "mltp-clearinghouse",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "tier": tier,
        "billing_account": billing_email,
    }
    token = jwt.encode(payload, get_private_key(), algorithm="ES256", headers={"kid": _kid})
    return token, exp


def verify_jwt(token: str) -> dict:
    """Verify signature and expiry; return decoded payload. Raises jwt exceptions on failure."""
    public_key = get_private_key().public_key()
    return jwt.decode(token, public_key, algorithms=["ES256"])
