import threading
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class ClientRecord:
    client_id: str
    client_name: str
    billing_email: str
    tier: str
    registered_at: datetime
    expires_at: datetime
    jwt: str


_store: dict[str, ClientRecord] = {}
_lock = threading.Lock()


def register_client(
    client_id: str,
    client_name: str,
    billing_email: str,
    tier: str,
    registered_at: datetime,
    expires_at: datetime,
    jwt: str,
) -> ClientRecord:
    record = ClientRecord(
        client_id=client_id,
        client_name=client_name,
        billing_email=billing_email,
        tier=tier,
        registered_at=registered_at,
        expires_at=expires_at,
        jwt=jwt,
    )
    with _lock:
        _store[client_id] = record
    return record


def get_client(client_id: str) -> ClientRecord | None:
    with _lock:
        return _store.get(client_id)


def client_exists(client_id: str) -> bool:
    with _lock:
        return client_id in _store


def client_count() -> int:
    with _lock:
        return len(_store)
