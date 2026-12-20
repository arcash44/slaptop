"""
Alpaca setup JSON API (mounted under /api/v1).

    POST /api/v1/alpaca-setup/keys    {"key_id": ..., "secret_key": ...} -> {"saved": true}
"""
from fastapi import APIRouter, Request
from pydantic import BaseModel

from .service import alpaca_setup

router = APIRouter(prefix="/alpaca-setup", tags=["alpaca-setup"])


class Keys(BaseModel):
    """The wizard's form."""
    key_id: str
    secret_key: str


@router.post("/keys")
def save_keys(request: Request, keys: Keys):
    return alpaca_setup.save(request, keys.key_id, keys.secret_key)
