# Launch readiness and future problems: everything that isn't a problem today but will be

2026-12-15. The owner decided that slaptop **stays private for now** (the owner's own use, on
localhost or an owner-only deployment). The owner asked that every problem affecting a future
public launch on AWS be written down here, and **every problem any agent notices that isn't a
problem now but will be later**: licences, performance, AWS, security, cost, dependencies,
anything. Then, when the time comes, everything needed is already documented.

**This is the one list of future problems. It is permanent, and every agent keeps it current**
(AGENTS.md, "Working rules": "Write down future problems"), during any work: coding, reviews,
research, plans, notes or answering questions. Read it before any work on deployment, AWS,
outside data sources, accounts, performance, or anything visitors other than the owner will
see.

- **Blockers** (section 1) must each be resolved before anyone but the owner can open the site.
  An agent never deploys, shares, or makes public a copy of slaptop while a blocker is open,
  even if asked to "just deploy it". It points the owner here first.
- **Future problems** (section 2): not a problem today, will or could be one later (at launch,
  at scale, when a provider changes, when the next feature comes). Each needs a decision or a
  fix at some point.
- **Moving to a licensed data provider** (section 3) is the guide to the change that resolves
  most blockers: what we need from a provider, choosing and contracting, the code changes, and
  the switch-over.
- How AWS is set up (settings, secrets, alarms, scaling) is in AGENTS.md "Moving to AWS" and
  `cloud/README.md`. This file holds the open *problems*, not the setup steps. Don't copy
  entries between them: link instead.

How to keep this file:
- **Add an entry** whenever you find something that isn't a problem now but will or could be
  later, and you aren't fixing it in the same change. For example: a licence or terms question,
  a limit or slow path that won't hold with many visitors, memory or a table that keeps
  growing, something that only works on one machine, a security or privacy gap, a cost that
  grows with traffic, a dependency or data format that may change, a design that will make
  later features harder. Do it in the same change or task that found it, and say so in your
  reply. When unsure, add it.
- **Blocker or future problem?** A blocker (`L<n>`, section 1) is something that must be fixed
  before anyone but the owner can open the site. Everything else is a future problem (`F<n>`,
  section 2). Number new entries after the highest id ever used (never reuse an id).
- **Each entry has:**
  - an id and a **kind** tag in its title: Licensing, Performance, AWS/deployment, Security,
    Cost, Dependency, Data or Maintainability
  - the date found, and by what work (e.g. "found in the review of branch X")
  - what the problem is, and when and why it will start to matter
  - where it lives in the code
  - the options (with a recommendation)
  - what the owner has decided
  - "done when"

  Write it so an agent can act on it without asking anything.
- **Update an entry** when the owner decides something or part of it is fixed. **Remove it**
  only when it is fully resolved and the resolution lives in the code or a permanent doc. Say
  in the commit what resolved it. Never delete the file. If both sections are empty, write
  "none open".

---

## 1. Blockers: resolve before anyone but the owner can open the site

### L1. Market data licensing: Alpaca forbids showing its data to the public (found 2026-12-15)

**The problem.** Every price, chart, move and algorithm rating on slaptop comes from Alpaca's
market data API, on the free "Basic" plan. Alpaca's terms don't allow showing that data to
other people:
- Alpaca's support article "Can I redistribute Alpaca API data via my platform?" answers, in
  full: *"Unfortunately, you cannot redistribute Alpaca API data."*
  (https://alpaca.markets/support/redistribute-alpaca-api)
- The customer agreement says account holders may not "reproduce, distribute, sell or
  commercially exploit the market data in any manner without written consent from Alpaca."
- Underneath are the exchanges' (NYSE, Nasdaq) non-professional subscriber terms, which allow
  "personal, non-business use" only.

The owner's own use, on localhost, is personal use and fine. **A public website is
redistribution**, whatever we call it: free, delayed, or just "for friends". That includes
derived data (our 1-5 ratings and P/E percentiles are computed from Alpaca prices), which
vendors license separately.

**Where it lives.** `alpaca/data_stream/` (the data layer) and `web/backend/sources/market.py`
(`MarketData`, the only door features use). Every feature shows Alpaca data: stocks (quote,
chart), funds (movers, home-page index row), algorithms (ratings from prices).

**Options:**
1. **Stay private (owner's current decision, 2026-12-15).** Deploy only behind sign-in
   (`features/accounts/`, AGENTS.md "Accounts") for the owner, and nobody else, or don't deploy
   at all. Even for a handful of named friends, get Alpaca's written OK first: it is still
   redistribution.
2. **Switch market data to a provider licensed for public display (recommended when going
   public).** Pick one that also covers company profiles (sector, logo) and ETF holdings, so it
   replaces Alpaca, the logos (L2) and State Street (L3) at once. Keep the SEC for earnings
   (public domain, free, already used well). Candidates found 2026-12-15 (prices come from
   third-party comparisons: verify on each provider's site and get a written quote, because
   display licences are rarely self-serve):

   | Provider | Covers | Public display | Notes |
   |---|---|---|---|
   | Financial Modeling Prep | prices, profiles (sector, logo), ETF holdings, fundamentals | "Data Display and Licensing Agreement" (enterprise, quote only) | broadest single-provider coverage; personal plans ~$22-149/mo |
   | EODHD | EOD + intraday prices, fundamentals (sector, ETF holdings), ~40,000 logos | commercial/display plans custom; business bundle reported ~$299/mo | ETF holdings API is beta (built from SEC N-PORT filings) |
   | Massive (formerly Polygon.io) | best US prices (real-time SIP), ticker details | Business plan needed (~$1,600-2,500/mo reported) | thin on fundamentals and ETF holdings |
   | Intrinio | standardized US fundamentals, prices | startup plans reported to allow display to an app's users | priced per package, no free tier |
   | Tiingo | clean EOD/IEX prices | standard plans internal only; display by quote from sales | cheap for personal use |

   Best fit for slaptop's mix: **FMP or EODHD** on a display licence. Massive only if real-time
   price quality becomes the priority.
3. **Ask Alpaca** (sales, or its Broker API team) whether any display arrangement exists. The
   FAQ offers none, so expect a no.

**Questions to get answered in writing before paying any provider:** public website display
(not just internal use); delayed vs real-time and any exchange fees; the number of visitors or
accounts allowed; derived data (ratings computed from their prices); logos; ETF holdings and
sector classifications (GICS names belong to MSCI and S&P: the vendor's licence must cover
showing them); caching and storing their data (we keep prices in S3 for a day); attribution
wording; and what happens to stored data if the contract ends.

**What a provider switch takes** (choosing, contract, code, cutover): section 3 below.

**Done when:** either the site is confirmed owner-only (sign-in required, nobody else has an
account, and that's in AGENTS.md), or every number shown to visitors comes from a source whose
licence covers public display (contract on file), and AGENTS.md says which.

### L2. Company logos have no licensed source (found 2026-12-15)

**The problem.** Algorithm result tables showed logos hotlinked from
`https://financialmodelingprep.com/image-stock/{symbol}.png`: an undocumented, legacy FMP
endpoint with no key. FMP's terms bar commercial use without a licence, and its FAQ says
public display needs its Data Display and Licensing Agreement. Hotlinking also makes every
visitor's browser contact a third party, which sees their IP address. If FMP turns the
endpoint off or adds a key, the logos silently disappear.

**Owner's decision (2026-12-15):** initials only for now. Logos are a wanted feature, to come
back once there's a licensed source, and only through the solution below.

**Done in code (2026-12-15):** `features/algorithms/config.py` `LOGO_URL = ""`, so result tables
show initials (`algorithms.js` `logo()`), the page CSP allows no outside image host, no visitor's
browser contacts FMP, and FMP is off the Credits page. Tests pin all three
(`test_algorithm_runs.py`, `test_algorithms.py`, `test_infrastructure.py`).

**Where it lives.** `features/algorithms/config.py` `LOGO_URL`, `features/algorithms/__init__.py`
(`img_sources` widens the page CSP), `web/frontend/features/algorithms/static/algorithms.js`
`logo()`, `features/credits/config.py`.

**The solution when logos come back:**
1. **Source:** the licensed provider chosen for L1 (FMP and EODHD both include logos), with
   logo display named in the contract. Not another free hotlink.
2. **Served by us, never hotlinked:** a `logo(symbol)` method on the provider's client in
   `sources/` downloads each logo once through `core/storage.cached_download` (kept in S3 for a
   long time, e.g. 30 days, because logos rarely change), and the app serves it from its own
   origin (a small route, e.g. `/logos/<SYMBOL>.png`, or CloudFront in front of the bucket).
   Visitors never contact the provider, the CSP needs no outside `img-src`, and the provider
   sees one request per logo a month, not one per visitor.
3. Keep the initials fallback for companies without a logo.
4. Limit what a visitor can make the server fetch: only symbols from the symbol list, through
   the same per-visitor limits as other outside work.

**Done when:** logos show, come from our own origin, and the licence covers them, or the owner
decides initials are permanent (then delete `LOGO_URL` and the image code: rule 2).

### L3. Fund holdings and sectors: check the terms of what we show (found 2026-12-15)

**The problem.** The funds page shows each SPDR fund's full holdings list, downloaded from State
Street's public daily spreadsheets (`web/backend/sources/ssga.py`). State Street's site terms
claim copyright in site content and restrict copying and "disseminating" it. Daily holdings are
public disclosures that many sites republish, so the risk is lower than L1, but it hasn't been
checked for a public site. Sectors: State Street stopped sending them, so the funds page takes
GICS sector names from the Select Sector SPDR funds' own files (`features/funds/config.py`
`SECTOR_FUNDS`). GICS is owned by MSCI and S&P, and showing it publicly may need their licence
(vendors usually include it).

**Small companies have no sector (owner accepted this for now, 2026-12-15).** The sector lookup
(`FundsService.sector_lookup`) takes sectors from State Street's 11 sector funds (S&P 500
companies) and from MDY's file (S&P 400 mid caps, `SECTOR_GIVING_FUNDS`). Nothing free covers the ~600 S&P 600
small caps: SPDR has no small-cap sector funds, and the issuers that do block downloads. So:
- On the funds page, SPTM shows an "Other" sector button for its small companies (a few percent
  of the fund by weight).
- SPSM (the small-cap fund, no longer on either page's buttons but still searchable, and the
  closest fund offered for IJR, IWM and VB) shows no sector buttons at all.
- The approximate alternative (SEC industry codes mapped to sectors) was turned down: it isn't
  the official classification and needs a mapping table kept by hand.

The fix is the licensed provider's company profiles (section 3), which give every company a
sector. When that lands, delete the borrowed-sector lookup (`SECTOR_FUNDS`,
`SECTOR_GIVING_FUNDS`, `FundsService.sector_lookup`, `warm_sectors`) in the same change (rule 2).

**Options:** (1) Ask State Street (or read the full US terms at
https://www.ssga.com/footer/terms-and-conditions) whether showing holdings with attribution is
fine. (2) Take holdings and sectors from the L1 provider under its licence (section 3), which
also brings non-SPDR funds (see F2) and small companies' sectors.

**Done when:** holdings and sectors shown publicly are covered by written permission or a
provider licence, and every company in every fund has a real sector (or the owner accepts the
gap for launch).

---

## 2. Future problems: not a problem today, will be later

### F1. Alpaca's free plan won't carry many visitors (found 2026-12-15)

200 REST calls a minute for the whole account (we budget 190), real-time prices from IEX only
(a small share of volume), the full market 15 minutes delayed, one WebSocket. Shared caching
keeps most pages cheap, but each new ticker someone opens costs ~2-7 calls. Upgrading to
Alpaca's paid plan (Algo Trader Plus, reported ~$99/mo: verify) lifts the limit to 10,000 a
minute and gives real-time SIP. **It does not grant display rights (L1).** If L1 is solved by a
new provider, this goes away with Alpaca. If the site stays private, it never matters.

### F2. Most fund issuers block our downloads (found 2026-12-15)

Vanguard, iShares, Invesco and Fidelity block automated downloads, so only SPDR funds have
holdings, and `features/funds/config.py` `STAND_INS` points visitors to SPDR look-alikes. A
public site will get asked for QQQ and VOO. The fix is an ETF-holdings source that covers every
issuer (the L1 provider: FMP and EODHD both list ETF holdings), not scraping each issuer's site.

### F3. Crawlers and scrapers spend our data budgets (found 2026-12-15)

Any page that calls a data provider on a cache miss can be walked by a bot.

**Done in code (2026-12-15):** robots.txt keeps crawlers off `/stock/` (`core/config.py`
`ROBOTS`); new stock quotes and charts are limited per visitor (`features/stocks/config.py`
`NEW_LOOKUPS_PER_MINUTE`, like algorithm runs' `NEW_RUNS_PER_MINUTE`); and a visitor's quick
Alpaca call waits at most `ALPACA_QUICK_MAX_WAIT_SECONDS` for budget, then answers 503 "busy",
so a burst can't hold every request thread.

**Left for launch:** the AWS WAF rate-based rule on `/api/v1/*` **and `/stock/*`** (AGENTS.md
"Before launch", `cloud/README.md` step 6), against floods from many addresses that each stay
under the per-visitor limits. Re-check this whenever a feature adds a page that calls an
outside service: it needs its own per-visitor limit on cache misses.

**Done when:** the WAF rule is in place on the public deployment.

### F4. Contact identity on AWS (found 2026-12-15)

The SEC and State Street are sent a User-Agent with a contact email, from one setting,
`CONTACT_USER_AGENT` (`web/backend/settings.py`; the SEC refuses requests without it, State
Street gets it as a courtesy). On AWS that must be a monitored address that belongs to the
project, not a personal one, because providers use it to warn us before blocking us. Set it as
a deployment setting (Secrets Manager), never in code.

**Done when:** the deployed `CONTACT_USER_AGENT` names a monitored project address.

### F5. Data: the indexes are shown through ETFs, and the index data itself is licensed (found 2026-12-15)

Found while answering the owner's question on replacing the small-cap tab with the Nasdaq.
**Partly done (2026-12-15):** the Nasdaq-100 is now QNDX (State Street SPDR Portfolio Nasdaq 100
ETF, holdings from State Street like every SPDR fund), third from the left on the funds bar and
in the algorithms page's "Funds" buttons, in place of the small-cap fund (SPSM). QQQ and QQQM
lookups suggest QNDX (`STAND_INS`). What's left is below.

**What we do today.** slaptop has no index data. The funds page and the home page's "Today's
markets" row show each index through an ETF that tracks it (`features/funds/config.py`
`FUNDS`, `INDEX_FUNDS`, `FUND_LABELS`), using the ETF's holdings (State Street) and its price
(Alpaca):
- **Close to exact:** SPY holds the S&P 500, DIA the Dow's 30 and QNDX the Nasdaq-100 (the home
  row uses QQQ's price, the more traded Nasdaq-100 fund). Each fully replicates its index, so
  the companies match and the weights are within a fraction of a percent. But an ETF's daily
  move isn't the index's: it trades on its own, and the funds pay out dividends.
- **Not an index:** SPYG ("Large-cap growth") stands in for ONEQ, the Nasdaq Composite fund
  (no SPDR tracks the Composite). SPTM and the sector funds are SPDR's own picks.
- **What the labels claim:** they name the indexes ("S&P 500", "Dow Jones", "Nasdaq-100").

**Why it will matter.** On a public site, a page labelled "S&P 500" should either be the
index or say it shows the fund that tracks it.
- The official constituents, weights and index levels belong to S&P Dow Jones Indices (the S&P
  500, the Dow) and Nasdaq (the Nasdaq-100 and Composite). Showing them needs those owners'
  data licences, which cost far more than a market data plan.
- Using the index names may need a trademark licence or at least an attribution line (both
  publish trademark terms).
- ETF holdings are the usual free stand-in for constituents. Many sites show them, but they
  come under each issuer's terms (L3).

**Options:**
1. **Keep ETFs, say so (recommended to start).** Label them honestly, e.g. "S&P 500 (SPY)",
   with a note that each index is shown through the fund that tracks it. Get every
   issuer's ETF holdings from the licensed provider (section 3: FMP and EODHD list ETF
   holdings for every issuer), so QQQ and the others have their own.
2. **Real index data from the provider.** Index levels (^GSPC, ^DJI, ^NDX) for the home row,
   and constituents where the provider is licensed to redistribute them. Some providers
   include index levels; constituents with weights usually need the index owner's licence.
   Ask in writing (section 3.3 item 3).
3. **License from the index owners directly.** Exact and official, but priced for businesses:
   only if slaptop becomes one.

**Owner's decision (2026-12-15): keep the SPDR funds we use (QNDX for the Nasdaq-100), and fix
the rest when slaptop moves to a licensed provider.** Don't add a provider or an index source
just for this. It is part of the section 3 switch: 3.2 lists what to ask a provider, and 3.4
item 5 lists the code changes.

**Done when:** every index label on the site is either the index's own data (licensed) or
clearly says which fund shows it.

### F6. Dependency: sectors now hang on twelve State Street files whose format keeps changing (found 2026-12-15)

Found in the review of branch `third-part-improvments`. State Street has changed its holdings
files twice that we know of: the download address moved (`sources/ssga.py` `URL`), and the
`Sector` column now says `-` for almost every fund. The branch works around the second by taking
each company's sector from the eleven Select Sector SPDR funds plus MDY
(`features/funds/config.py` `SECTOR_FUNDS`, `SECTOR_GIVING_FUNDS`;
`features/funds/service.py` `FundsService.sector_lookup`). So every fund page's sector buttons
now depend on twelve more State Street downloads.

**Why it will matter.** When a file moves or changes shape again, a page request's
`sector_lookup` logs a warning and the affected companies quietly show as "Other": the page
still works, so a visitor sees a fund page with no (or wrong) sector buttons. Two guards exist
already: the precompute's sector job (`FundsService.warm_sectors`, `jobs=[funds.warm_sectors]`)
fails when any sector fund can't be loaded, so `python -m server.warm` exits 1; and the live
tests (`pytest -m live`) check that every sector fund downloads and that MDY's file still lists
sectors (`test_sector_giving_funds_still_list_sectors`). Neither is watched by anything yet: the
precompute's exit code needs an alarm on AWS, and the live tests only run when someone runs them.
A sector fund whose file still downloads but whose rows stop matching companies is caught by
neither.

**Where:** `sources/ssga.py` (`Ssga.download`, the parser), `features/funds/service.py`
(`sector_lookup`, `warm_sectors`, `_fund_sectors`), `web/tests/test_issuers_live.py`
(`pytest -m live`).

**Options:**
1. **Alarm on it (recommended for launch).** A CloudWatch alarm on the precompute task's failed
   runs (its exit code), a metric filter on the "Sectors from ... unavailable" warning, and
   `pytest -m live` run before each deploy.
2. **Get sectors from the licensed provider** (section 3): GICS sectors per company, every fund
   and small caps included, which also resolves L3's sector part.

**Owner's decision:** none yet.

**Done when:** a broken sector source raises an alarm (or sectors come from the licensed
provider).

### F7. Security: per-visitor limits count an IP address, not a visitor (found 2026-12-15)

Found in the review of branch `third-part-improvments`. The per-visitor limits
(`NEW_RUNS_PER_MINUTE`, and the branch's new `NEW_LOOKUPS_PER_MINUTE` in
`features/stocks/config.py`) count by `core/throttle.client_ip`, one address each.

**Why it will matter.** Publicly, two things break it:
- **Many visitors behind one address** (an office, a university, mobile carriers' shared NAT)
  share one allowance: 30 new stock lookups a minute between all of them, so real visitors get
  "Too many new stock lookups" on a busy day.
- **One visitor with many addresses**: an IPv6 visitor usually controls a whole /64 (2^64
  addresses), so a script can rotate addresses and never hit the limit. Only the WAF rule (F3)
  and the shared Alpaca budget stand behind it.

**Where:** `web/backend/core/throttle.py` (`client_ip`, `limit`), `core/budget.py`.

**Options:**
1. **Count IPv6 by its /64 prefix (recommended now, small):** in `client_ip`, turn an IPv6
   address into its /64 network before it becomes a key.
2. **Count signed-in accounts** once `features/accounts/` exists, with a higher allowance than
   anonymous addresses.
3. Raise the anonymous allowance and rely on the WAF rule and the shared Alpaca budget.

**Owner's decision:** none yet.

**Done when:** IPv6 is counted per /64 and the limits are reviewed with accounts in place.

---

### F8. Data: stored price histories trust Alpaca's corporate-actions list to know when to re-download (found 2026-12-16)

Found in the final review of branch `third-part-improvments`. Earlier days' prices are now
kept in storage and *extended* day by day instead of downloaded again
(`web/backend/features/algorithms/price_service.py`, `PriceService._extendable`). An adjusted
history (splits and dividends) shifts whenever an action takes effect, so a stored copy is
downloaded again in full only when Alpaca's market-wide corporate-actions list
(`sources/market.py` `MarketData.adjustments_since`) names an action for that company since the
copy's last full download, or after `PRICES_APPEND_MAX_DAYS` (10) days at the latest.

**Why it will matter.** If Alpaca records an action late (after the copy's next full
download), records it under another symbol (a ticker change on the same day), or misses one,
the stored history stays adjusted the old way for up to 10 days. Every algorithm then reads a
false jump at the action's date (e.g. a 2:1 split looks like a 50% drop), and ratings shown to
visitors are wrong until the next full download. Today, with one private user, that is a rare
oddity; publicly, wrong ratings on a split day are a visible data-quality bug, and the same
logic must be rebuilt against whatever corporate-actions feed a licensed provider offers
(section 3).

**Where:** `price_service.py` (`Series.adjusted_by`, `_extendable`, `PRICES_FORMAT`),
`sources/market.py` (`adjustments_since`, `ACTION_SYMBOL_FIELDS`, `ACTION_DATE_FIELDS`),
`features/algorithms/config.py` (`PRICES_APPEND_MAX_DAYS`).

**Options:**
1. **Add a cheap consistency check (recommended at launch):** when extending, compare the
   stored copy's last close with the same day's close in the newly fetched bars (ask Alpaca from
   one bar earlier). A mismatch beyond rounding means the history was re-adjusted: download that
   company in full. Catches every case the actions list misses, at no extra call.
2. Lower `PRICES_APPEND_MAX_DAYS` (more full downloads, more Alpaca calls).
3. Accept it, documented.

**Owner's decision:** none yet.

**Done when:** an extended history can't stay wrongly adjusted after an action the list missed
(option 1), or the owner accepts the risk.

### F15. Security: the Alpaca setup wizard writes keys from the browser, guarded by ENVIRONMENT=local (found 2026-12-20)

Found while building the Alpaca setup feature (`web/backend/features/alpaca_setup/`). A copy
without Alpaca keys shows a setup wizard over every page, and its form
(`POST /api/v1/alpaca-setup/keys`) checks the keys with Alpaca and writes them to `alpaca/.env`.
It's allowed only when every one of these holds (`AlpacaSetupService._at_this_computer`,
`_from_our_page`): `ENVIRONMENT` is `local`, the connection comes from loopback, the `Host` is
`localhost` / `127.0.0.1` / `::1`, `Origin` is the site's own, and there are no keys yet.

**Why it will matter.** Today it only runs on the owner's laptop, and other people who clone
the repo. On a server, the whole guard rests on `ENVIRONMENT` not being `local`. The Dockerfile
sets `production`, but a deployment that overrides it (or leaves `ENVIRONMENT` unset, which
means `local`: `backend/settings.py`) and runs behind a reverse proxy on the same machine could
let a visitor set the keys for a keyless copy: that copy would then show data from the visitor's
Alpaca account. Most local proxies are stopped by the loopback check anyway: uvicorn reads proxy
headers by default and trusts them from `127.0.0.1` and `::1` (0.55: `proxy_headers=True`,
`forwarded_allow_ips` from `FORWARDED_ALLOW_IPS`, else `127.0.0.1,::1`), so a proxy that sends
`X-Forwarded-For` (nginx, Caddy and ngrok do by default) makes the visitor's own address the
client, which isn't loopback. Only a proxy that sends no `X-Forwarded-For` *and* forwards
`Host: localhost` gets through. Once there are keys the form refuses everything, so
the risk is only for a copy that starts without keys. Accounts (`features/accounts/`, later)
will also want "who may change settings" to be a signed-in owner, not "whoever is at this
machine".

**Where:** `features/alpaca_setup/service.py`, `features/alpaca_setup/config.py`
(`SETUP_ENVIRONMENT`, `LOCAL_HOSTS`), `alpaca/data_stream/config.py` (`save_keys`).

**Options:**
1. **At launch, turn the feature off on servers (recommended):** set
   `DISABLED_FEATURES=alpaca_setup` in the Dockerfile / App Runner settings, so a server never has
   the route at all, and keys come only from Secrets Manager (AGENTS.md "Moving to AWS").
2. Keep the guards as they are and add an alarm on `/readyz` showing no symbol list (no keys).
3. With accounts: let only the signed-in owner change keys, through Secrets Manager rather than
   a file.

**Owner's decision:** none yet.

**Done when:** no server deployment can reach the key form (option 1), or it's behind owner
sign-in (option 3).

### F16. Dependency: the setup wizard's sign-up steps describe Alpaca's dashboard (found 2026-12-20)

Found while building the Alpaca setup feature. The wizard tells a new user how to get keys:
the sign-up page (`SIGNUP_URL`), "Paper Trading" account menu, "API Keys" panel, "Generate New
Keys" button (`features/alpaca_setup/config.py` `SIGNUP_STEPS`). Alpaca can rename or move any
of these without notice.

**Why it will matter.** Whenever Alpaca redesigns its dashboard, a newcomer following the
wizard gets lost. It costs nothing until then, and the fix is a text edit. If slaptop moves to a
licensed data provider (section 3), the whole feature changes with it: provider keys come from
Secrets Manager, not from visitors.

**Where:** `features/alpaca_setup/config.py` (`SIGNUP_URL`, `SIGNUP_STEPS`, `WIZARD_TEXTS`).

**Options:** check the steps against Alpaca's dashboard whenever someone reports trouble, or
once before sharing the repo with anyone new (recommended); no code change needed.

**Owner's decision:** none yet.

**Done when:** the steps match Alpaca's dashboard when last checked, or the feature is removed
with a move to a licensed provider.

### F17. Security: a malformed JSON body is echoed back in the 422 answer, secrets included (found 2026-12-20)

Found while reviewing the `alpaca-setup` branch. The app has no handler for FastAPI's
`RequestValidationError`, so a POST whose body doesn't match its model gets FastAPI's default
answer, which repeats what was sent in each error's `input`. Checked: posting
`{"secret_key": "MYSECRETVALUE1234"}` to `POST /api/v1/alpaca-setup/keys` answers
`422 {"detail":[{"type":"missing","loc":["body","key_id"],...,"input":{"secret_key":"MYSECRETVALUE1234"}}]}`.
It runs before the route, so before any of the route's own checks.

**Why it will matter.** Today the only thing a visitor sends is their own input, back to
themselves, and the one secret-carrying form (the Alpaca setup wizard) only runs on localhost.
Once accounts arrive (`features/accounts/`: sign-in and sign-up forms, passwords) or any form
takes a secret on a public server, every malformed request puts the secret into a response
body, where a logging proxy, an error tracker, a browser extension or a CloudWatch log of
response bodies can keep it. The default answer also isn't our error shape (`detail` is a list,
not a sentence), so `fetch.js` shows a generic message.

**Where:** `web/backend/main.py` (where the error handlers are registered), `core/errors.py`.

**Options:**
1. **Add one `RequestValidationError` handler (recommended):** answer `422` with our usual
   `{"detail": "<one sentence>"}` (a `core/config.py` text naming the fields, never their
   values), through the same handler that answers JSON for `/api/` and the friendly page for
   browsers.
2. Keep FastAPI's shape but strip `input` from each error.

**Owner's decision:** none yet.

**Done when:** no 422 answer repeats a submitted value.

---

## 3. Moving to a licensed data provider: what it takes

Written 2026-12-15 at the owner's request: everything needed to replace Alpaca (and, with
it, State Street's holdings and the borrowed sectors) by one provider licensed for public
display. It's a guide, not a plan to start now. When the owner says go, copy the build part
into `docs/plans/market-data-provider.md` and work from there. **Keep this section current**:
when code it names moves, or a new feature starts using market data, update it in that change.

### 3.1 What it resolves
| Entry | How |
|---|---|
| L1 market data licensing | prices, charts and ratings come from a source licensed for public display |
| L2 logos | the provider's logos, under the same licence, served from our own origin |
| L3 holdings and sectors | holdings and sectors under the licence; **every** company gets a sector (small caps too) |
| F1 Alpaca free-plan limits | the provider's plan sets the limit instead |
| F2 issuers block downloads | one ETF-holdings source for every issuer (QQQ, VOO, IWM, ...) |
| F5 indexes shown through ETFs | honest labels, and index levels or constituents where the licence allows |
| F6 sectors from twelve State Street files | sectors per company from the provider, not from fund files |

The SEC stays for earnings (public domain, free, already used well). After the switch slaptop
has **two** outside sources instead of four.

### 3.2 What slaptop needs from a provider (the checklist to evaluate one)

Everything the app uses today, with where it's used. A provider must cover every "must" row.

| Data | Today from | Used by | Must / nice |
|---|---|---|---|
| Symbol list: every US stock and ETF, with name, exchange, fund or not | Alpaca assets (`data_stream/symbols.py`, 1 call a day) | search bar (`core/search.py`), every page's ticker lookup (`MarketData.company`), fund search | must |
| Latest snapshot per symbol: price, change since previous close, day open/high/low/volume, price time | Alpaca snapshots (`MarketData.snapshots`) | stock page header, funds "today's move", home-page index row | must, batched (many symbols per request) |
| Intraday bars: 1-minute (1 day), 5-minute (5 days), 30-minute (21 days) | Alpaca bars | stock chart (`stocks/config.py` `RANGES`) | must |
| Daily bars, 5+ years, adjusted for splits **and** dividends | Alpaca bars `adjust="all"` | stock chart (YTD/1Y/5Y), every algorithm | must, batched (~1,600 companies) |
| Weekly bars, split-adjusted only | Alpaca bars `adjust="split"` | P/E history (same shares as filed EPS) | must (or daily split-only bars, resampled by us) |
| Splits and dividends, market-wide, by ex-date | Alpaca corporate actions | P/E (splits), extending stored prices (`PriceService._extendable`) | must |
| Market clock (open now?, next open/close) and trading calendar (early closes, holidays) | Alpaca clock and calendar | stock page, chart sessions, price settling, refresh timing | must (or a calendar we keep ourselves) |
| ETF holdings with weights, every issuer, daily | State Street spreadsheets | funds page, algorithm scans (which companies to scan) | must |
| Sector per company (GICS or equivalent, licensed for display) | borrowed from sector funds | funds page sector buttons | must |
| Company logos, licensed for display | FMP hotlink (now off) | algorithm tables | nice |
| Index levels and daily moves (S&P 500, Dow, Nasdaq-100), licensed for display | none: ETF prices stand in (F5) | home-page "Today's markets" row | nice |
| Index constituents with weights, licensed for display | ETF holdings stand in (F5) | funds page | nice (ETF holdings for every issuer cover it) |
| Earnings per share history | SEC (stays) | P/E | not needed from the provider |

Also check: **limits** against our usage (`/readyz` `rate_limits` shows real call counts; today
~10-20 calls a minute steady; stored prices are extended day by day, so a day's first
SPY-sized scan costs ~4 calls for daily bars and ~3 for weekly instead of ~65 each, measured
2026-12-15), **delayed
vs real-time** (and the exchange fees that real-time display adds), **history depth** (5+
years daily), **data format** (JSON over HTTPS; batching many symbols per request matters
most), **uptime/SLA**, and **price**.

### 3.3 Choosing and contracting (owner's decisions, never an agent's)
1. **Shortlist** from L1's table. FMP and EODHD fit slaptop's mix best (prices + profiles +
   ETF holdings + logos in one). Massive fits only if real-time price quality is the priority.
2. **Evaluate privately.** A personal or trial plan is fine for testing on localhost (that's
   internal use). An agent may write a comparison script in the session scratchpad that pulls the
   same symbols from Alpaca and the candidate and compares prices, bars and holdings. The owner
   creates the account and puts its key in `slaptop/.env`. An agent never signs up, pays or
   accepts terms.
3. **Get the display licence in writing.** Ask the questions listed in L1 ("Questions to get
   answered in writing"): public display, delayed vs real-time and exchange fees, visitor or
   account limits, derived data (our ratings), logos, holdings, sectors (GICS), storing their
   data (we keep prices in S3), attribution wording, and what happens to stored data if the
   contract ends.
4. **Budget.** Display licences are usually priced on request. Reported figures (verify):
   FMP and EODHD business tiers from ~$300/mo, Massive Business ~$1,600-2,500/mo. Personal
   plans for evaluation ~$20-150/mo.

### 3.4 Building it (what changes in the code)

The switch is contained, because features never call Alpaca directly. **Only three backend files
import `data_stream`**: `web/backend/sources/market.py` (`MarketData`), `web/backend/core/budget.py`
(the shared Alpaca budget hook) and `web/backend/core/search.py` (symbol search). Features use
`MarketData`'s methods and sources' fetch methods, so with the same shapes they don't change.

1. **The provider's client**: one file, `web/backend/sources/<provider>.py`, by the sources
   README rules: `http.session()` (pooling, timeouts, retries), key from settings, every request
   paced through `core/budget.reserve("<provider>", [("all", <limit>)], window)` so the whole
   site shares one count through Redis (as the SEC's does), and long-lived downloads kept with
   `core/storage.cached_download`.
2. **`MarketData` keeps its methods and shapes**; only what's behind them changes. Today it wraps
   `data_stream` (`MarketData(client=ds)`). Give it the provider client instead, keeping:
   - `snapshots(symbols, max_age)` → `{symbol: {price, change, change_pct, prev_close, open,
     high, low, close, volume, price_time (ISO, New York), price_source}}`
   - `bars(symbols, timeframe, start, end, adjust)` → a DataFrame indexed by (symbol, timestamp
     in New York time) with open/high/low/close/volume
   - `clock()`, `session_closed()`, `sessions()` (the trading calendar), `last_close()`
   - `splits()`, `adjustments_since()` (corporate actions), `company()`, `search_funds()`,
     `delayed`, `delay_minutes`
   - `bulk()`, the background-work lane, moves to the provider's budget (core/budget lanes)

   Write one shared contract test suite that runs against the fake behind `MarketData`, so the
   shapes are pinned before the switch and stay pinned after.
3. **Symbol search** (`core/search.py`) uses `data_stream`'s ranking (`search_symbols`,
   `resolve_symbol`, aliases in `symbol_aliases.json`) over Alpaca's asset list. Move that
   ranking into the web app (it's app logic: `core/search.py` or a small `core/symbols.py`),
   fed by the provider's symbol list. Keep it kept in storage and refreshed daily, as today.
4. **Rate budget** (`core/budget.py`): replace the Alpaca hook (`install()`, `_alpaca`,
   `ds.use_shared_budget`) with the provider's lanes, including the bulk/quick split and the
   quick-call wait ceiling (`ALPACA_QUICK_MAX_WAIT_SECONDS`). `/readyz` `rate_limits` reports
   the provider.
5. **Fund holdings**: a holdings source on the provider (`sources/holdings.py` protocol:
   `name`, `fetch(fund, max_age)`), listed in `features/funds/config.py` `ISSUER_SOURCES` for
   every issuer it covers. Then:
   - `STAND_INS` shrinks to funds the provider can't cover (maybe none), and the "we can't get
     this fund" messages go with it.
   - Retire `sources/ssga.py` unless the provider lacks some SPDR fund.
   - `SCAN_FUNDS` can add QQQ and friends.
   - **The indexes (F5):** the Nasdaq-100 is already on both pages as QNDX (done
     2026-12-15). Keep SPYG ("Large-cap growth") on both only if the owner still wants it; ask.
     Small-cap funds (IJR, IWM, VB) are stood in for by SPSM (searchable, no button); with the
     provider's holdings they need no stand-in.
   - Label each index as what it is: the index's own data where the licence covers it, or
     the index with its fund, e.g. "S&P 500 (SPY)", plus any attribution the index owners'
     trademark terms ask for. If the provider has licensed index levels, the home page's
     "Today's markets" row (`INDEX_FUNDS`) uses them instead of the funds' prices.
6. **Sectors**: from the provider's company profile (cached long, e.g. a week, in storage).
   Delete the borrowed-sector lookup (`SECTOR_FUNDS`, `SECTOR_GIVING_FUNDS`,
   `FundsService.sector_lookup`, `warm_sectors`) and its tests (rule 2).
7. **Logos**: the L2 design (downloaded by the server, kept in storage, served from our origin).
8. **Words and labels**: the "delayed" note, `price_source` labels ("iex", "delayed_sip" are
   Alpaca feed names: `features/stocks/config.py` `FEED_TEXTS`) and the stock page's price
   status, to match the new plan. The Credits page
   gets the provider's attribution exactly as the contract words it. Remove Alpaca and State
   Street from it if they're no longer used.
9. **Settings and docs:**
   - The provider key goes in as a **secret** (Secrets Manager), with its plan and budget
     settings, in `.env.example` and the AGENTS.md "Moving to AWS" table.
   - Remove `APCA_*`, `ALPACA_PLAN`, `ALPACA_RATE_BUDGET` and `DATA_STREAM_CACHE_DIR` from the
     web deployment (the Dockerfile and the table). They stay in `alpaca/.env` for the owner's
     scripts.
   - Update the outbound-hosts list, the AGENTS.md layout and dependency arrows (`backend ->
     data_stream` goes away), goal 2's "besides Alpaca", and the dependency on `alpaca/` in
     `requirements` and `cloud/requirements.lock`.
10. **Stored data:** prices kept in storage were adjusted by Alpaca. Raise `PRICES_FORMAT`
    (`features/algorithms/price_service.py`) so the new provider's prices go to a new folder
    and nothing mixes the two providers' history. The old
    files expire by the S3 lifecycle rule. Ratings already saved (`algorithm_ratings`) stay
    valid history; note the switch date in that model's docstring.
11. **Tests:**
    - The web tests' Alpaca fakes (`alpaca/data_stream_testing`) give way to a fake provider
      client through constructor arguments.
    - Coverage stays at 100%.
    - Add `pytest -m live` checks against the provider (off by default).
12. **`alpaca/` stays** as the owner's data layer for notebooks and scripts. The web app just
    stops importing it.

### 3.5 Switching over
1. Build behind a setting (`MARKET_SOURCE = "alpaca" | "<provider>"` in `core/config.py`) only for
   the comparison period. Run both locally, compare pages and algorithm results side by side,
   and explain the differences (adjustments, feeds).
2. Switch, run the precompute, and check every page (stock, funds, algorithms, home) in the
   browser.
3. Then **delete the Alpaca path and that setting** (rule 2: never two ways of doing one
   thing), and remove L1, L2, L3, F1, F2 and F5 from this file with what resolved them.
4. Only then can AGENTS.md's launch blocker come down, and only if section 1 is empty.

### 3.6 Size of the job
Roughly: the provider client and `MarketData` behind it, symbol search, budgets, a holdings
source, sectors, logos, settings, docs and tests. About the size of a large feature: several
focused sessions plus the owner's evaluation and contract time. Features themselves
(stocks, funds, algorithms pages) need little or no change if 3.4's shapes are kept, which is
the point of `MarketData` and `sources/`.
