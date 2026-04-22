import jwt as pyjwt
from jwt import PyJWKClient, exceptions as jwt_exc

_client: PyJWKClient | None = None


def init(clearinghouse_url: str) -> None:
    global _client
    jwks_url = f"{clearinghouse_url.rstrip('/')}/.well-known/jwks.json"
    _client = PyJWKClient(jwks_url, cache_keys=True)
    print(f"[demo-publisher] JWKS endpoint: {jwks_url}")


def verify(token: str) -> dict:
    """
    Verify an ES256 JWT against the clearinghouse JWKS.
    Returns decoded payload on success.
    Raises jwt.exceptions.* on failure (expired, invalid sig, etc.).
    """
    if _client is None:
        raise RuntimeError("jwt_verify not initialised — call init() first")
    signing_key = _client.get_signing_key_from_jwt(token)
    return pyjwt.decode(token, signing_key.key, algorithms=["ES256"])
