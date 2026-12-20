"""
Alpaca setup feature: the wizard that connects a fresh copy of slaptop to its user's own Alpaca
account. While there are no Alpaca keys, it shows over every page (Feature.overlay), says how to
get free keys and takes them in a form; they're checked with Alpaca, saved in alpaca/.env and
used straight away, with no restart.

    backend/features/alpaca_setup/    config.py   <- SETTINGS: the wizard's words and steps
                                      service.py  AlpacaSetupService: when the wizard shows,
                                                  who may set keys, checking and saving them
                                      api.py      POST /api/v1/alpaca-setup/keys
    frontend/features/alpaca_setup/   templates/alpaca_setup/_wizard.html,
                                      static/ (alpaca_setup.css, alpaca_setup.js)
"""
from ...core.features import Feature, Overlay
from . import config
from .api import router as api_router
from .service import alpaca_setup

feature = Feature(
    key="alpaca_setup",
    title=config.WIZARD_TITLE,
    api_router=api_router,
    styles=["alpaca_setup.css"],
    scripts=["alpaca_setup.js"],
    overlay=Overlay("alpaca_setup/_wizard.html", shown=alpaca_setup.shows_wizard),
)
