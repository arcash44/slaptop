"""
Feature packages: one folder per page/tile, discovered automatically at startup.

    stocks/       the per-ticker page (reached from search, no bubble)
    funds/        biggest ETFs and their holdings (home bubble)
    algorithms/   signals run across a fund's companies, e.g. Fibonacci (home bubble)

Every feature keeps its settings in config.py at its root and its logic in service.py
(bigger pure logic in a clearly named subfolder, e.g. algorithms/). Outside services are
shared clients in backend/sources/, which a service calls.
Each feature's HTML/CSS/JS lives in the matching folder under web/frontend/features/.
Create a new one (both halves) with:   python web/scripts/new_feature.py <name>
See backend/core/features.py for the full anatomy.
"""
