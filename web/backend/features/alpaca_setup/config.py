"""
Alpaca setup settings: the wizard's words and steps, and who may set keys. Plain values only.

If Alpaca changes its sign-up pages, SIGNUP_URL and SIGNUP_STEPS are what to update.
"""
from __future__ import annotations

# ---------------------------------------------------------------- the wizard
# The wizard's title (also the Feature's). It has no page and is in no banner or footer list:
# it shows over every page by itself while it's needed.
WIZARD_TITLE = "Connect market data"
WIZARD_ID = "alpaca-setup"      # the wizard's element id (its <dialog>)
SIGNUP_URL = "https://app.alpaca.markets/signup"    # its "Open Alpaca" button (a new tab)

# Its first step: how to get keys, one list item each, in order.
SIGNUP_STEPS = [
    "Open Alpaca and sign up for a free account with your email address. You don't need to add "
    "money or verify your identity: the free paper trading account is all slaptop uses.",
    "Confirm your email address, then log in.",
    "Check that your Paper Trading account is the one selected (the account menu at the top left).",
    "On the Home page, find API Keys on the right and click Generate New Keys.",
    "Copy the API key ID and the secret key. Alpaca shows the secret only once: if you lose it, "
    "generate new keys.",
]

# Everything else it says, by step.
WIZARD_TEXTS = {
    # 1. getting keys (before SIGNUP_STEPS)
    "intro": "slaptop's prices, charts and ratings come from Alpaca, and it needs your own free "
             "Alpaca API keys to get them. It takes about two minutes.",
    "own_keys": "Everyone who runs slaptop uses their own keys: Alpaca's data is only for the "
                "account holder, and its limit of 200 calls a minute is per account.",
    "open_alpaca": "Open Alpaca",
    "have_keys": "I have my keys",
    # 2. pasting them
    "key_id": "API key ID",
    "secret_key": "Secret key",
    "stored": "slaptop checks them with Alpaca, then saves them on this computer only, in "
              "alpaca/.env (git ignores that file).",
    "back": "Back",
    "save": "Save keys",
    "saving": "Checking with Alpaca…",      # the save button while it waits
    # 3. done
    "done": "Market data is connected. slaptop is already using your keys: no restart needed.",
    "reload": "Reload the page",
}

# ---------------------------------------------------------------- saving keys
# What the form says when keys can't be saved (an API error's message).
SAVE_ERROR_TEXTS = {
    "not_here": "This copy of slaptop has no Alpaca keys yet. They can only be set from the "
                "computer that runs it (open the site there), or on a server as the "
                "APCA_API_KEY_ID and APCA_API_SECRET_KEY environment variables.",
    "already_set": "Market data is already connected. To use other keys, edit alpaca/.env, then "
                   "restart ./run.sh.",
    "format": "Those don't look like Alpaca keys. Paste the API key ID and the secret key: "
              "letters and digits only.",
    "refused": "Alpaca didn't accept those keys. Check that you copied both from your Paper "
               "Trading account's API Keys panel.",
}

# Who may set keys from the browser: only someone at the computer running a local copy
# (service.py AlpacaSetupService._at_this_computer says why each check is there).
SETUP_ENVIRONMENT = "local"     # the ENVIRONMENT setting where keys may be set (never on AWS)
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")     # the site's address in the browser there
KEY_PATTERN = r"[A-Za-z0-9]{10,128}"    # an Alpaca key ID or secret key (26 and 44 characters today)
