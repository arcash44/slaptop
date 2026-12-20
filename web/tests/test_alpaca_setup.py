"""
Alpaca setup: the wizard over every page while there are no Alpaca keys, who may set keys, and
checking and saving them (with a fake market: nothing here touches alpaca/.env or Alpaca).
"""
import types

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from backend.core.errors import Forbidden, InvalidParam
from backend.features.alpaca_setup import config
from backend.features.alpaca_setup.service import AlpacaSetupService, alpaca_setup
from fakes import data_texts

LOCAL = types.SimpleNamespace(environment="local")
KEY_ID, SECRET = "PK" + "TESTKEY1" * 3, "s3cret" * 7 + "S3"      # real keys' lengths: 26 and 44
ORIGIN = "http://localhost:8000"


class FakeKeys:
    """The market's key methods: has_keys, keys_work (Alpaca accepts `accepts`), save_keys."""

    def __init__(self, has=False, accepts=True):
        self.has, self.accepts, self.checked, self.saved = has, accepts, None, None

    def has_keys(self):
        return self.has

    def keys_work(self, key, secret):
        self.checked = (key, secret)
        return self.accepts

    def save_keys(self, key, secret):
        self.saved, self.has = (key, secret), True


def request(client="127.0.0.1", host="localhost:8000", origin=ORIGIN):
    """A request to the API from `client` (an address; None: the server doesn't know it) for
    `host`, sent by the page at `origin`."""
    headers = [(b"host", host.encode())] + ([(b"origin", origin.encode())] if origin else [])
    scope = {"type": "http", "method": "POST", "scheme": "http", "path": "/api/v1/alpaca-setup/keys",
             "root_path": "", "query_string": b"", "headers": headers, "server": ("localhost", 8000)}
    if client is not None:
        scope["client"] = (client, 50000)
    return Request(scope)


def service(market=None, environment="local"):
    return AlpacaSetupService(market=market or FakeKeys(),
                              settings=lambda: types.SimpleNamespace(environment=environment))


# ---------------------------------------------------------------- when the wizard shows
def test_the_wizard_shows_at_the_computer_running_a_local_copy_without_keys():
    assert service().shows_wizard(request())
    assert service().shows_wizard(request(client="::1", host="[::1]:8000"))
    assert service().shows_wizard(request(host="127.0.0.1"))


@pytest.mark.parametrize("why,setup,req", [
    ("keys are set", service(FakeKeys(has=True)), request()),
    ("not a local copy", service(environment="production"), request()),
    ("another computer", service(), request(client="192.168.1.20")),
    ("a client that isn't an address", service(), request(client="testclient")),
    ("no client address", service(), request(client=None)),
    ("another site's name for 127.0.0.1", service(), request(host="evil.example:8000")),
])
def test_the_wizard_shows_nowhere_else(why, setup, req):
    assert not setup.shows_wizard(req), why


# ---------------------------------------------------------------- saving keys
def test_saving_checks_the_keys_with_alpaca_then_keeps_them():
    market = FakeKeys()
    assert service(market).save(request(), f"  {KEY_ID}\n", SECRET) == {"saved": True}
    assert market.checked == market.saved == (KEY_ID, SECRET)               # trimmed


@pytest.mark.parametrize("why,setup,req", [
    ("not a local copy", service(environment="production"), request()),
    ("another computer", service(), request(client="10.0.0.5")),
    ("another site's name for 127.0.0.1", service(), request(host="evil.example:8000", origin="http://evil.example:8000")),
    ("another site's page", service(), request(origin="https://evil.example")),
    ("no Origin", service(), request(origin=None)),
])
def test_keys_are_saved_only_from_our_page_at_this_computer(why, setup, req):
    with pytest.raises(Forbidden, match="only be set from the computer that runs it"):
        setup.save(req, KEY_ID, SECRET)
    assert setup.market.checked is None and setup.market.saved is None, why


def test_keys_already_set_are_never_replaced_from_the_browser():
    market = FakeKeys(has=True)
    with pytest.raises(Forbidden, match="already connected.*edit alpaca/.env"):
        service(market).save(request(), KEY_ID, SECRET)
    assert market.checked is None and market.saved is None


@pytest.mark.parametrize("key_id,secret", [
    ("", SECRET), (KEY_ID, ""), ("short", SECRET),
    (KEY_ID + "\nAPCA_API_SECRET_KEY=x", SECRET),          # nothing can add a line to alpaca/.env
    (KEY_ID, SECRET + "'"), ("PK" + "A" * 200, SECRET),
])
def test_text_that_isnt_an_alpaca_key_is_refused_without_asking_alpaca(key_id, secret):
    market = FakeKeys()
    with pytest.raises(InvalidParam, match="don't look like Alpaca keys"):
        service(market).save(request(), key_id, secret)
    assert market.checked is None


def test_keys_alpaca_refuses_are_not_saved():
    market = FakeKeys(accepts=False)
    with pytest.raises(InvalidParam, match="Alpaca didn't accept those keys"):
        service(market).save(request(), KEY_ID, SECRET)
    assert market.checked == (KEY_ID, SECRET) and market.saved is None


# ---------------------------------------------------------------- in the app
@pytest.fixture
def local(app, monkeypatch):
    """The app as the computer running a local copy without keys sees it."""
    market = FakeKeys()
    monkeypatch.setattr(alpaca_setup, "market", market)
    monkeypatch.setattr(alpaca_setup, "settings", lambda: LOCAL)
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50000)) as c:
        c.market = market
        yield c


def test_the_wizard_opens_over_every_page(local):
    for path in ("/", "/funds", "/credits", "/no-such-page"):
        html = local.get(path).text
        assert f'<dialog class="dialog" id="{config.WIZARD_ID}"' in html and "data-dialog-open-on-load" in html, path
        assert html.count("/static/features/alpaca_setup/alpaca_setup.css") == 1, path
        assert html.count("/static/features/alpaca_setup/alpaca_setup.js") == 1, path
    html = local.get("/credits").text
    assert all(step.replace("'", "&#39;") in html for step in config.SIGNUP_STEPS)
    assert f'href="{config.SIGNUP_URL}" target="_blank" rel="noopener noreferrer"' in html
    assert 'data-api="/api/v1/alpaca-setup/keys"' in html and data_texts(html) == config.WIZARD_TEXTS
    assert 'name="secret_key" type="password"' in html and "/js/dialog.js" in html


def test_the_wizard_stays_hidden_once_there_are_keys_and_from_elsewhere(local, client):
    local.market.has = True
    assert "<dialog" not in local.get("/").text
    local.market.has = False
    assert "<dialog" not in client.get("/").text              # testserver: not this computer
    assert "alpaca_setup.js" not in client.get("/").text


def test_the_api_saves_keys_sent_by_our_page(local):
    sent = {"key_id": KEY_ID, "secret_key": SECRET}
    assert local.post("/api/v1/alpaca-setup/keys", json=sent).status_code == 403     # no Origin
    r = local.post("/api/v1/alpaca-setup/keys", json=sent, headers={"Origin": ORIGIN})
    assert r.status_code == 200 and r.json() == {"saved": True} and local.market.saved == (KEY_ID, SECRET)
    again = local.post("/api/v1/alpaca-setup/keys", json=sent, headers={"Origin": ORIGIN})
    assert again.status_code == 403 and "already connected" in again.json()["detail"]


def test_the_api_explains_keys_it_wont_save(local):
    r = local.post("/api/v1/alpaca-setup/keys", json={"key_id": "nope", "secret_key": SECRET},
                   headers={"Origin": ORIGIN})
    assert r.status_code == 422 and r.json() == {"detail": config.SAVE_ERROR_TEXTS["format"]}
    assert local.post("/api/v1/alpaca-setup/keys", json={}, headers={"Origin": ORIGIN}).status_code == 422
