"""
Alpaca setup logic: when the wizard shows, who may set keys, and checking and saving them.
The keys go through sources/market.py (the only door to Alpaca), which checks them with one
Alpaca call and keeps them in alpaca/.env.

Setting keys from the browser writes a file on the computer running slaptop, so it's allowed
only from that computer, on a local copy, from slaptop's own page, and only while there are no
keys (changing them means editing the file). Every request is checked the same way, so the
wizard never shows anywhere it couldn't save.
"""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

from ...core.errors import Forbidden, InvalidParam
from ...settings import get_settings
from ...sources import market
from . import config


def _is_loopback(address: str) -> bool:
    """Is this network address this computer's own (127.0.0.1, ::1)?"""
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:                              # not an address (e.g. a test client's name)
        return False


class AlpacaSetupService:
    """Takes its market data, settings and config as arguments, so tests pass fakes."""

    def __init__(self, market=market, settings=get_settings, cfg=config):
        self.market = market
        self.settings = settings
        self.cfg = cfg

    def shows_wizard(self, request) -> bool:
        """Should the wizard show over this page? While there are no keys, to someone at the
        computer running a local copy. Asked on every page: no Alpaca call."""
        return self._at_this_computer(request) and not self.market.has_keys()

    def save(self, request, key_id: str, secret_key: str) -> dict:
        """Check the keys with Alpaca, then keep them for this copy. Raises Forbidden from
        anywhere but slaptop's own page at the computer running a local copy, or once there are
        keys; InvalidParam for keys that don't look like Alpaca's or that Alpaca refuses."""
        if not (self._at_this_computer(request) and self._from_our_page(request)):
            raise Forbidden(self.cfg.SAVE_ERROR_TEXTS["not_here"])
        if self.market.has_keys():
            raise Forbidden(self.cfg.SAVE_ERROR_TEXTS["already_set"])
        key_id, secret_key = key_id.strip(), secret_key.strip()
        if not all(re.fullmatch(self.cfg.KEY_PATTERN, k) for k in (key_id, secret_key)):
            raise InvalidParam(self.cfg.SAVE_ERROR_TEXTS["format"])
        if not self.market.keys_work(key_id, secret_key):
            raise InvalidParam(self.cfg.SAVE_ERROR_TEXTS["refused"])
        self.market.save_keys(key_id, secret_key)
        return {"saved": True}

    def _at_this_computer(self, request) -> bool:
        """Is this request from someone at the computer running a local copy? Each check:
        - ENVIRONMENT is SETUP_ENVIRONMENT: never on AWS, whatever else the request says;
        - the connection comes from this computer (loopback): not from another one on the network
          (HOST=0.0.0.0);
        - the browser asked for this computer by name (LOCAL_HOSTS): a page on another site that
          points its own domain at 127.0.0.1 (DNS rebinding) is turned away."""
        if self.settings().environment != self.cfg.SETUP_ENVIRONMENT:
            return False
        address = request.client.host if request.client else ""
        host_name = urlsplit(f"//{request.headers.get('host', '')}").hostname
        return _is_loopback(address) and host_name in self.cfg.LOCAL_HOSTS

    @staticmethod
    def _from_our_page(request) -> bool:
        """Was this sent by slaptop's own page? A browser names the page behind every POST in
        Origin, so another site's page (a form posting here) can't pass as ours."""
        return request.headers.get("origin") == f"{request.url.scheme}://{request.headers.get('host')}"


alpaca_setup = AlpacaSetupService()
