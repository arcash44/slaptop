"""
Feature packages: one folder per page (or set of pages, or a popup over every page), discovered
automatically at startup.

    stocks/       the per-ticker page (reached from search)
    funds/        biggest ETFs and their holdings (banner tab, home panel)
    algorithms/   signals run across a fund's companies, e.g. Fibonacci (banner tab, home panel)
    credits/      the software and data the site uses, and their licenses (footer link)
    alpaca_setup/ the wizard over every page while there are no Alpaca keys (local copies only)

Every feature keeps its settings in config.py at its root and its logic in a service class
in service.py (a big feature adds <topic>_service.py files; bigger pure logic goes in a
clearly named subfolder, e.g. algorithms/). Features use each other only through service.py.
Outside services are shared clients in backend/sources/, which only services call.
Each feature's HTML/CSS/JS lives in the matching folder under web/frontend/features/.
Create a new one (both halves and its tests) with:   python web/scripts/new_feature.py <name>
See backend/core/features.py for the full anatomy.
"""
