"""The driver families a forecast of each kind of target has to account for, and what counts as covering them.

Motivation vs Logic
Motivation (owner review, 2026-11-27): the panel forecasts were built from each series' own history with, at most, one
covariate tried. The owner asked for the political, geopolitical, economic and other fundamental factors that drive the
outcome to be searched broadly and then measured, so a forecast reads as the work of an analyst desk and not a single model
fit. The EPL mission rated Brighton the title favourite from eleven matches of goals because nothing else entered the model.
Logic: a target is matched to a domain (policy rate, labour market, precious metal, equity index, currency, commodity, sports
league, or general). Each domain lists its driver families: what the family is, the data that measures it (named series or
sites to fetch), and search queries for the news and official commentary that move it. It also lists the benchmarks a
forecast is compared with (official projections, market-implied paths, consensus) and the minimum coverage: families
researched, families tested against the target, benchmarks quoted, and scenarios applied. ``runtime.prediction_quality``
holds a finish until the coverage is met, with every finding traced to a call in the ledger.
"""
from __future__ import annotations

import re
from typing import Any


def _f(key: str, what: str, data: list[str], queries: list[str]) -> dict:
    return {"key": key, "what": what, "data": data, "queries": queries}


# Families shared by the macro domains. Data hints name series ids or sites the open-data and market tools reach.
_MONETARY = _f("monetary_policy", "central bank stance, decisions, guidance, minutes and the board's own projections",
               ["policy rate history (RBA F1, FRED FEDFUNDS, ECB MRO)", "meeting calendar and statements"],
               ["{place} central bank statement latest decision guidance", "{place} central bank minutes outlook risks"])
_INFLATION = _f("inflation", "headline and underlying inflation, expectations and wages",
                ["CPI and trimmed mean (ABS, RBA G1; FRED CPIAUCSL, PCEPILFE)", "inflation expectations (FRED T5YIE, T10YIE)",
                 "wage price index"],
                ["{place} inflation latest release trimmed mean", "{place} inflation expectations survey"])
_LABOUR = _f("labour_market", "unemployment, employment growth, hours, participation, vacancies and job ads",
             ["unemployment rate (ABS 6202, RBA H5, FRED UNRATE, ILOSTAT)", "job vacancies and job ads", "hours worked"],
             ["{place} labour force survey latest unemployment", "{place} job vacancies hiring intentions"])
_ACTIVITY = _f("activity", "output growth, business and consumer surveys, retail spending, PMIs",
               ["GDP growth (ABS, World Bank, FRED GDPC1)", "PMI and business confidence", "retail sales"],
               ["{place} GDP growth latest quarter", "{place} PMI business conditions latest"])
_FISCAL = _f("fiscal_policy", "budget stance, public spending, tax changes, stimulus, election promises",
             ["budget balance and spending plans", "government bond issuance"],
             ["{place} budget fiscal stimulus spending plans", "{place} election economic policy platform"])
_EXTERNAL = _f("external_trade", "exports, terms of trade, tariffs, trading partners' demand (China, US), FDI",
               ["exports and terms of trade", "trading partner growth", "tariff schedules"],
               ["{place} exports tariffs trade outlook", "{place} China demand exports latest"])
_GEOPOLITICS = _f("geopolitics", "wars, sanctions, trade disputes, elections and policy shocks that move risk and prices",
                  ["geopolitical risk index (Caldara-Iacoviello GPR)", "dated event timeline from news"],
                  ["{place} geopolitical risk outlook {year}", "tariffs sanctions conflict impact {target}"])
_COMMODITIES = _f("commodities_energy", "oil, gas, metals and food prices feeding costs, incomes and inflation",
                  ["Brent and WTI (FRED DCOILBRENTEU, market CL=F)", "iron ore, copper, gas prices"],
                  ["oil price outlook {year}", "commodity prices impact {place}"])
_FINANCIAL = _f("financial_conditions", "bond yields, credit spreads, equity and housing prices, bank lending",
                ["10-year yield (FRED DGS10, RBA F2)", "credit spreads (FRED BAMLH0A0HYM2)", "house prices and credit growth"],
                ["{place} financial conditions credit growth mortgage", "{place} bond yields outlook"])
_MARKET_PATH = _f("market_pricing", "what traders price for the target: futures, swaps, options-implied ranges",
                  ["rate futures or OIS implied path (ASX rate tracker, CME FedWatch)", "futures curve for the target"],
                  ["{target} market implied path futures pricing", "{place} cash rate futures expectations"])
_GLOBAL = _f("global_spillover", "the Fed, ECB, China and global growth acting through rates, currency and demand",
             ["Fed funds and US 10-year (FRED)", "USD index (FRED DTWEXBGS)", "global PMI"],
             ["Fed outlook rate path {year}", "global growth outlook IMF {year}"])
_STRUCTURAL = _f("structural", "population, migration, participation trends, productivity, sector mix and reforms",
                 ["population and migration (ABS, World Bank)", "participation rate", "productivity"],
                 ["{place} migration population growth labour supply", "{place} structural reform productivity"])
_SENTIMENT = _f("sentiment", "consumer and business confidence, surveys of expectations, news tone",
                ["consumer confidence", "business confidence", "expectations surveys"],
                ["{place} consumer confidence latest", "{place} business confidence survey latest"])

_SOCIAL = _f("social_conditions", "households and society: real-income squeeze and cost of living, household debt stress, migration and "
             "population shifts, strikes and industrial action, public opinion and unrest",
             ["household debt service ratio and arrears (central bank, FRED TDSP)", "net migration and population growth (statistics office)",
              "industrial action and strikes (days lost)", "public opinion polls and cost-of-living surveys"],
             ["{place} cost of living household stress mortgage arrears latest", "{place} migration population strikes public opinion {year}"])
_POLICY_RISK = _f("political_regulatory", "export controls, sanctions, subsidies, licensing, environmental rules and elections that "
                  "change supply or demand",
                  ["export bans, quotas and tariffs", "government subsidy and licensing decisions", "election calendar"],
                  ["{target} export ban tariff subsidy policy change latest", "{target} regulation election impact {year}"])

DOMAINS: dict[str, dict[str, Any]] = {
    "sports_league": {
        "match": r"premier league|\bepl\b|la liga|bundesliga|serie a|ligue 1|\bnba\b|\bnfl\b|\bnhl\b|\bafl\b|\bnrl\b|"
                 r"\b(?:regular|football|league|nba|nfl|nhl|afl|nrl|mlb|premier league) season\b|\b20\d\d[/-]\d{2,4} season\b|\bseason (?:standings|table|ladder|record|finish)s?\b|\bleague\b|\bclubs?\b|title race|relegation|\bfixtures?\b",
        "families": [
            _f("multi_season_strength", "club strength over earlier seasons, so a hot start is not read as strength",
               ["earlier seasons' results (football-data.co.uk/mmz4281/<YYZZ>/E0.csv, fixturedownload, openfootball)"],
               ["{target} last season final table points"]),
            _f("chance_quality", "expected goals and shots: how good the chances were, not how many went in",
               ["HxG, AxG, shots and shots on target per match (football-data.co.uk results files)"],
               ["{target} expected goals xG table this season"]),
            _f("market_prices", "bookmaker match prices and outright odds: everything the market knows, priced",
               ["closing prices per match (AvgCH, AvgCD, AvgCA), over/under 2.5", "outright title and top-four odds"],
               ["{target} title odds outright betting latest", "{target} top four relegation odds"]),
            _f("squad_and_transfers", "squad value, signings and sales, depth for the fixture load",
               ["squad market values (Transfermarkt)", "transfer window ins and outs"],
               ["{target} squad value transfers summer window", "{target} January transfer window rumours"]),
            _f("availability", "injuries, suspensions and international duty of key players",
               ["injury and suspension lists"], ["{target} injury news latest key players out"]),
            _f("management", "manager changes, tactics, form under the current manager",
               ["manager tenure and record"], ["{target} manager sacked appointed latest"]),
            _f("fixture_load", "remaining schedule strength, European games, congestion",
               ["remaining fixtures with opponent strength", "European competition calendar"],
               ["{target} fixture difficulty remaining schedule", "{target} Champions League fixture congestion"]),
            _f("regulation_finance", "squad cost rules, ownership and financial sanctions, broadcast income: what limits a club's "
                                     "squad and can cost points",
               ["Premier League squad cost ratio and compliance dates", "published club accounts and open sanction cases"],
               ["Premier League squad cost ratio rules 2026/27 clubs at risk", "{target} points deduction financial rules"]),
        ],
        "benchmarks": ["bookmaker outright odds (title, top four, relegation), overround removed",
                       "published model projections (Opta supercomputer, FiveThirtyEight-style ratings, ClubElo)"],
        "minimum": {"researched": 4, "tested": 0, "benchmarks": 1, "scenarios": 0},
    },
    "crypto": {
        "match": r"bitcoin|\bbtc\b|ethereum|\beth\b|crypto|stablecoin|\bsolana\b",
        "families": [
            _f("etf_flows", "spot ETF creations and redemptions, exchange balances and treasury-company buying",
               ["spot bitcoin ETF net flows", "exchange reserves"], ["{target} spot ETF flows latest week"]),
            _f("supply_schedule", "issuance, halving cycle, miner selling and long-term holder supply",
               ["halving schedule", "miner reserves", "long-term holder supply"], ["{target} miner selling halving supply latest"]),
            _f("leverage_positioning", "perpetual futures funding, open interest and options skew; liquidation cascades",
               ["futures open interest and funding rate", "options implied volatility (DVOL)"],
               ["{target} futures open interest funding liquidation latest"]),
            _f("regulation_finance", "securities and stablecoin rules, enforcement, exchange and custody law",
               ["SEC and CFTC actions", "stablecoin legislation"], ["{target} regulation SEC stablecoin law latest {year}"]),
            _f("liquidity", "global dollar liquidity, Fed balance sheet and real yields that fund risk assets",
               ["Fed balance sheet (FRED WALCL)", "US 10-year real yield (FRED DFII10)", "dollar index"],
               ["global liquidity risk assets {target} outlook {year}"]),
            _MONETARY | {"what": "the Fed's path and the market's pricing of cuts or hikes"},
            _FINANCIAL | {"what": "equity risk appetite (Nasdaq), credit spreads and funding stress"},
            _f("risk_appetite", "equity drawdowns, volatility and correlation with technology shares", ["VIX (FRED VIXCLS)", "Nasdaq"],
               ["{target} correlation Nasdaq risk off"]),
            _GEOPOLITICS | {"what": "wars, sanctions and capital controls that raise haven or settlement demand"},
            _f("adoption", "wallet and stablecoin use, payment adoption, institutional custody and corporate treasuries",
               ["active addresses", "stablecoin supply (DefiLlama)"], ["{target} institutional adoption stablecoin supply latest"]),
            _SOCIAL,
        ],
        "benchmarks": ["futures curve and options-implied range", "bank and research-house price targets", "prediction-market odds"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "housing": {
        "match": r"giá nhà|bất động sản|house price|home price|housing|dwelling|property price|real estate|property market|\brents?\b|mortgage|home value",
        "families": [
            _f("affordability_credit", "mortgage rates, borrowing capacity, lending standards and household debt service",
               ["mortgage rates (FRED MORTGAGE30US, RBA F5)", "housing credit growth", "serviceability buffers"],
               ["{place} mortgage rates lending standards affordability latest"]),
            _f("supply_pipeline", "approvals, completions, construction costs, land release and the build backlog",
               ["building approvals (ABS 8731, FRED PERMIT)", "housing starts and completions", "construction costs"],
               ["{place} dwelling approvals completions shortfall latest"]),
            _f("population_demand", "net migration, household formation, vacancy rates and rents",
               ["net overseas migration", "rental vacancy rate", "rents index"], ["{place} migration household formation rents vacancy"]),
            _MONETARY | {"what": "the policy rate path and the market's pricing of cuts or hikes"},
            _LABOUR | {"what": "unemployment and wages: the income that services a mortgage"},
            _INFLATION | {"what": "inflation, construction-cost inflation and rent inflation"},
            _FINANCIAL | {"what": "bond yields, bank funding costs and credit growth"},
            _f("housing_policy", "first-home buyer grants, stamp duty and tax settings, foreign-buyer rules, zoning reform",
               ["housing policy announcements", "tax settings on investors"], ["{place} housing policy stamp duty grants {year}"]),
            _f("regulation_finance", "prudential limits on high-LVR and investor lending", ["APRA and central bank macroprudential decisions"],
               ["{place} macroprudential housing lending limits"]),
            _EXTERNAL | {"what": "foreign demand, trade-linked incomes and capital inflows into property"},
            _SENTIMENT, _GEOPOLITICS,
            _SOCIAL,
        ],
        "benchmarks": ["bank and agency house-price forecasts", "central bank financial-stability review", "listings and auction clearance data"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "policy_rate": {
        "match": r"lãi suất|cash rate|policy rate|interest rate|official rate|\bocr\b|fed funds|federal funds|bank rate|"
                 r"\brba\b|\bfomc\b|\becb\b|refinancing rate|rate (?:move|decision|hike|cut)s?|(?:cut|raise|hike|lower) rates|\bthe fed\b|\bfed's\b|"
                 r"bank of england|\bboe\b|bank of japan|\bboj\b|reserve bank|\bsnb\b",
        "families": [_MONETARY, _INFLATION, _LABOUR, _ACTIVITY, _MARKET_PATH, _GLOBAL, _FINANCIAL, _FISCAL, _EXTERNAL,
                     _GEOPOLITICS, _COMMODITIES, _SENTIMENT, _SOCIAL],
        "benchmarks": ["the central bank's own forecasts (Statement on Monetary Policy, dot plot)",
                       "market-implied path from rate futures or OIS (market_benchmark kind au_cash_rate for the RBA: the bank bill curve's implied path, keyless)", "economists' consensus (major banks' rate calls)"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "labour_market": {
        "match": r"thất nghiệp|unemploy|jobless|employment|labou?r (?:market|force)|payrolls|participation rate",
        "families": [_ACTIVITY, _LABOUR, _MONETARY, _INFLATION, _FISCAL, _EXTERNAL, _GEOPOLITICS, _STRUCTURAL,
                     _SENTIMENT, _FINANCIAL, _GLOBAL, _SOCIAL],
        "benchmarks": ["official projections (central bank forecasts, treasury budget forecasts)",
                       "international projections (IMF World Economic Outlook, World Bank, ADB, OECD)",
                       "economists' consensus"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "inflation": {
        "match": r"lạm phát|weekly earnings|average earnings|hourly earnings|inflation|\bcpi\b|\bpce\b|consumer prices?|price index|wage growth|wages? price|cost of living|trimmed mean",
        "families": [_MONETARY, _LABOUR, _COMMODITIES, _ACTIVITY, _EXTERNAL, _FISCAL, _GEOPOLITICS, _STRUCTURAL, _GLOBAL, _SENTIMENT,
                     _FINANCIAL, _SOCIAL,
                     _f("expectations", "household, business and market inflation expectations; wage-setting and pricing intentions",
                        ["inflation expectations survey", "breakeven rates (FRED T5YIE)", "business pricing intentions"],
                        ["{place} inflation expectations survey wage setting latest"])],
        "benchmarks": ["the central bank's own inflation projection", "market-implied inflation (breakevens, swaps)", "economists' consensus"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "growth": {
        "match": r"tăng trưởng|\bgdp\b|economic growth|\brecession\b|output growth|gross domestic|\bgnp\b|business cycle",
        "families": [_ACTIVITY, _LABOUR, _MONETARY, _FISCAL, _EXTERNAL, _FINANCIAL, _COMMODITIES, _GEOPOLITICS, _STRUCTURAL, _GLOBAL,
                     _INFLATION, _SENTIMENT, _SOCIAL],
        "benchmarks": ["official projections (treasury, central bank)", "international projections (IMF WEO, OECD, World Bank)",
                       "economists' consensus and nowcasts"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "bond_yield": {
        "match": r"bond yield|treasur|\bgilt\b|\bbund\b|government bond|\d+-?year yield|yield curve|term premium|\bjgb\b",
        "families": [_MONETARY, _INFLATION, _MARKET_PATH, _FISCAL, _ACTIVITY, _GLOBAL, _FINANCIAL, _GEOPOLITICS, _SENTIMENT, _STRUCTURAL,
                     _f("term_premium", "supply of government debt, auction demand, central bank balance sheet runoff and foreign holdings",
                        ["term premium (NY Fed ACM, FRED THREEFYTP10)", "auction tails and bid-to-cover", "foreign holdings (TIC)"],
                        ["{place} government bond supply auction demand term premium latest"]), _SOCIAL],
        "benchmarks": ["forward rates and the curve", "central bank projections of the policy path", "bank strategists' yield forecasts"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "precious_metal": {
        "match": r"giá vàng|\bgold\b|silver|platinum|palladium|bullion|xau",
        "families": [
            _f("real_rates", "US real yields: the opportunity cost of holding a metal that pays nothing",
               ["US 10-year TIPS yield (FRED DFII10)", "US 10-year nominal (FRED DGS10)"],
               ["real yields gold outlook {year}"]),
            _f("us_dollar", "the dollar's strength, since metals are priced in dollars",
               ["broad dollar index (FRED DTWEXBGS, market DX-Y.NYB)"], ["dollar outlook {year} gold"]),
            _f("central_bank_buying", "official sector purchases (PBoC, RBI, Poland, Turkey) and reserve diversification",
               ["World Gold Council central bank statistics"], ["central bank gold buying latest World Gold Council"]),
            _f("investment_flows", "ETF holdings, futures positioning (CFTC COT), physical demand from China and India",
               ["gold ETF holdings", "CFTC commitments of traders"], ["gold ETF flows latest month", "gold positioning COT"]),
            _MONETARY | {"what": "the Fed's path and the market's pricing of cuts or hikes"},
            _INFLATION | {"what": "inflation and inflation expectations: the hedge demand"},
            _GEOPOLITICS | {"what": "wars, sanctions, reserve freezes and elections that raise safe-haven demand"},
            _f("risk_appetite", "equity drawdowns and volatility that send money to havens",
               ["VIX (FRED VIXCLS)", "S&P 500 (market ^GSPC)"], ["gold safe haven equities selloff"]),
            _FISCAL | {"what": "US deficits, debt ceiling and debasement worries"},
            _f("supply", "mine output, recycling and costs", ["mine production"], ["gold mine supply outlook"]),
        ],
        "benchmarks": ["bank forecasts (Goldman Sachs, JPMorgan, UBS price targets)", "futures curve",
                       "options-implied range (market_benchmark kind gvz with the last price; the finish check compares the band with it)",
                       "World Gold Council outlook"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "single_stock": {
        "match": r"\b(?:stock|share) price\b|\bshare of\b|\bticker\b|\b(?:tsla|aapl|nvda|msft|amzn|googl|goog|bhp|cba)\b|tesla|nvidia|"
                 r"microsoft|alphabet|apple inc|meta platforms|amazon\.com|amazon stock|commonwealth bank|woolworths|telstra|\bcsl\b|"
                 r"rio tinto|fortescue|\bprice of [\w ]{1,30}? (?:stock|shares)\b|\bstock (?:price|value)\b|\b(?:amazon|apple|google|meta) (?:stock|share price)",
        "families": [
            _f("company_earnings", "revenue, margins, guidance and the next reporting dates for the company",
               ["quarterly results and guidance (company filings, investor relations)", "consensus EPS and revenue (FactSet)"],
               ["{target} latest quarterly results guidance", "{target} earnings date consensus expectations"]),
            _f("analyst_revisions", "direction of analyst estimate and price-target revisions, short interest and ratings changes",
               ["estimate revisions", "short interest"], ["{target} analyst price target revisions latest"]),
            _f("valuation", "multiples against the company's own history, peers and the rate environment",
               ["forward P/E against peers", "free-cash-flow yield"], ["{target} valuation forward PE versus peers"]),
            _f("industry_cycle", "the demand, pricing and capacity cycle of the company's industry and its supply chain",
               ["industry sales and orders data", "input prices and supply chain constraints"],
               ["{target} industry demand cycle outlook {year}"]),
            _f("competition", "market share, competitor launches, pricing pressure and technology shifts",
               ["market share data", "competitor results"], ["{target} market share competition pricing pressure"]),
            _f("balance_sheet", "debt, refinancing needs, cash, buybacks and dividend cover",
               ["net debt and maturity profile", "buyback and dividend announcements"], ["{target} debt refinancing buyback dividend"]),
            _f("regulation_finance", "antitrust, tax, licensing, product safety and environmental rules that bind the company",
               ["regulatory actions and court cases", "tax and tariff changes"], ["{target} regulation antitrust lawsuit tax {year}"]),
            _GEOPOLITICS | {"what": "sanctions, export controls, tariffs and conflicts that hit its supply chain or its markets"},
            _MONETARY | {"what": "the policy rate and liquidity that set the discount rate and funding costs"},
            _FINANCIAL | {"what": "yields, credit spreads and equity market risk appetite"},
            _f("flows_positioning", "fund flows, index inclusion, insider trades and crowding", ["insider transactions", "index changes"],
               ["{target} institutional ownership insider selling index inclusion"]),
            _SENTIMENT | {"what": "consumer and brand sentiment, employee and customer news tone"},
            _SOCIAL,
        ],
        "benchmarks": ["analyst consensus price targets", "options-implied move and range", "company guidance"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "equity_index": {
        "match": r"chứng khoán|s&p|sp ?500|\bspx\b|nasdaq|dow jones|asx ?200|ftse|nikkei|stock index|equit|stock market|shares|\bdax\b|hang seng|"
                 r"vn-?index|\bkospi\b|\bnifty\b|\bsensex\b|russell ?2000|\bcac ?40\b|euro ?stoxx|\btsx\b|bovespa|straits times",
        "families": [
            _f("earnings", "earnings growth, revisions and guidance", ["forward EPS and revisions (FactSet)"],
               ["S&P 500 earnings growth forecast {year}", "earnings revisions latest quarter"]),
            _f("valuation", "forward P/E, equity risk premium against bond yields", ["forward P/E", "ERP"],
               ["S&P 500 forward PE valuation latest"]),
            _MONETARY | {"what": "the Fed's path, liquidity and balance sheet"},
            _FINANCIAL | {"what": "yields, credit spreads and liquidity"},
            _ACTIVITY | {"what": "growth, PMIs and recession odds"},
            _INFLATION,
            _f("volatility", "VIX, realised volatility and drawdown regimes", ["VIX (FRED VIXCLS, market ^VIX)"],
               ["VIX volatility outlook"]),
            _f("concentration_themes", "mega-cap and AI capital spending concentration", ["top-10 and top-5 weight: download_open_data source spy_holdings (the SPY fund's daily holdings, Weight in per cent, "
                "largest first; add the first 10 in sandbox_python and cite the fetch date)", "capex plans"],
               ["AI capex mega cap concentration S&P 500 risk"]),
            _FISCAL | {"what": "tax, tariffs, deficits and elections"},
            _GEOPOLITICS,
            _f("flows_positioning", "buybacks, fund flows, positioning and sentiment surveys", ["AAII, fund flows"],
               ["equity fund flows positioning latest", "stock buybacks {year}"]),
            _SOCIAL,
        ],
        "benchmarks": ["strategists' year-end targets (Goldman, Morgan Stanley, JPMorgan)", "futures and options-implied range (market_benchmark kind vix with the last close; the finish check compares the band with it)"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "currency": {
        "match": r"tỷ giá|\b(?:aud|usd|eur|jpy|gbp|nzd|cad|cny|vnd|chf)\b|exchange rate|aud/?usd|eur/?usd|usd/?jpy|\bforex\b|\bfx\b|currency|\b(?:australian|canadian|new zealand|hong kong|singapore|us|u\.s\.) dollar\b(?! (?:sales|revenue|spend|spending|budget|costs?|profit|turnover|takings))|"
                 r"dollar index|\byen\b|\byuan\b|renminbi|\bbaht\b|\brupee\b|korean won|\blira\b|\bpeso\b|\brand\b|\brupiah\b|\bfranc\b|"
                 r"\bsterling\b|brazilian real|vietnamese dong|\bdong\b",
        "families": [_MONETARY, _f("rate_differential", "interest rate gap between the two economies",
                                   ["2-year yield spread"], ["{target} rate differential outlook"]),
                     _COMMODITIES, _EXTERNAL, _GLOBAL, _GEOPOLITICS, _FINANCIAL, _INFLATION, _FISCAL, _SENTIMENT, _SOCIAL],
        "benchmarks": ["bank forecasts", "forward rates"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "commodity": {
        "match": r"\boil\b|brent|\bwti\b|copper|iron ore|natural gas|\blng\b|wheat|coal|lithium|coffee|cocoa|\bsugar\b|cotton|uranium|"
                 r"\beggs?\b|\bmilk\b|dairy|\brice\b|\bbutter\b|petrol|gasoline|diesel|\bopec\b|nickel|\bzinc\b|alumin|\bsteel\b|soybean|\bcorn\b|palm oil|cattle|\bbeef\b|canola|barley|freight|container shipping|baltic dry|shipping rates",
        "families": [_f("supply", "production, OPEC+ decisions, outages, inventories", ["inventories (EIA)"],
                        ["{target} supply OPEC inventories latest"]),
                     _f("demand", "global and Chinese demand", ["China imports", "global PMI"],
                        ["{target} demand China outlook"]),
                     _GEOPOLITICS, _POLICY_RISK, _GLOBAL, _FINANCIAL, _MONETARY, _MARKET_PATH, _SENTIMENT],
        "benchmarks": ["futures curve", "agency outlooks (EIA, IEA, OPEC)", "bank forecasts"],
        "minimum": {"researched": 5, "tested": 2, "benchmarks": 1, "scenarios": 2},
    },
    "awards": {
        "match": r"\boscars?\b|academy awards?|\bgrammys?\b|\bemmys?\b|golden globes?|\bbafta\b|\bnobel\b|ballon d.or|booker prize|pulitzer|"
                 r"eurovision|\bbest (?:picture|actor|actress|director|album|film)\b|player of the year|\bmvp\b",
        "families": [
            _f("precursor_results", "earlier awards, guild and festival results that the final voters have followed in past years",
               ["guild and critics' awards results", "festival prizes", "past years' precursor-to-winner record"],
               ["{target} precursor awards results guild frontrunner", "{target} previous winners precursor correlation"]),
            _f("voting_body_rules", "who votes, how (preferential, jury, public vote, committee), eligibility and the rules that change results",
               ["voting rules and electorate size", "eligibility and campaign rules"], ["{target} voting rules voters preferential ballot jury"]),
            _f("critics_reception", "reviews, scores, audience reception and word of mouth", ["critic and audience scores", "review aggregates"],
               ["{target} critics reviews reception buzz"]),
            _f("campaign_publicity", "studio, label or national campaigns, screenings, lobbying and publicity spend", ["campaign reports"],
               ["{target} awards campaign studio lobbying publicity"]),
            _f("market_odds", "bookmaker and prediction-market odds, and how well they called past winners",
               ["bookmaker odds", "prediction market prices"], ["{target} odds betting favourite prediction market"]),
            _f("field_strength", "the nominees and their credentials, momentum and head-to-head standing", ["nominee list"],
               ["{target} nominees frontrunners momentum"]),
            _f("eligibility_geopolitics", "national and political currents behind the vote: diaspora and bloc voting, boycotts, controversies and sanctions",
               ["controversy and boycott news", "national bloc voting patterns"], ["{target} politics controversy bloc voting boycott"]),
            _SENTIMENT | {"what": "public mood and cultural conversation around the nominees"},
            _SOCIAL,
        ],
        "benchmarks": ["bookmaker odds", "prediction markets", "published expert predictions"],
        "minimum": {"researched": 5, "tested": 1, "benchmarks": 1, "scenarios": 2},
    },
    "election": {
        "match": r"\belections?\b|presidential|\bprime minister\b|referendum|\bmidterms?\b|\bsenate\b|\bballot\b|\bpolling (?:average|lead)s?\b|"
                 r"\bvote share\b|general election|\bcoalition\b|\bwin the (?:presidency|premiership|leadership)\b",
        "families": [
            _f("polling", "poll averages, house effects, undecided share, trend and the track record of the pollsters",
               ["poll averages (national and by district)", "pollster ratings and house effects"],
               ["{target} latest polls polling average", "{target} pollster accuracy house effects undecided"]),
            _f("incumbency_economy", "incumbent approval, the economy (growth, inflation, unemployment, living costs) and how they feed the vote",
               ["approval ratings", "economic conditions before the vote", "right-track and wrong-track polling"],
               ["{target} approval rating economy incumbent effect", "{target} cost of living voters economy"]),
            _f("electoral_system", "voting rules, district boundaries, preferences, thresholds, the electoral college and seat conversion",
               ["seat conversion of vote share", "district maps and swing seats", "voting rules"],
               ["{target} electoral system seats swing districts", "{target} preference flows seat projection"]),
            _f("turnout_demographics", "turnout, age, education, migration and regional shifts, and how groups have voted before",
               ["turnout history", "demographic breakdown of past votes", "enrolment and registration data"],
               ["{target} turnout demographics young voters shift", "{target} voter registration enrolment {year}"]),
            _f("campaign_events", "candidate quality, debates, scandals, endorsements, party unity and legal challenges",
               ["debate schedule", "scandals and court cases", "endorsements"], ["{target} campaign debate scandal endorsement latest"]),
            _f("prediction_markets", "what betting and prediction markets and forecasting models price for each outcome",
               ["prediction market prices", "bookmaker odds", "published forecasting models"],
               ["{target} prediction market odds betting", "{target} forecast model probability"]),
            _f("sector_interests", "unions, business groups, donors, industry lobbying and strikes that back or oppose a side",
               ["donations and campaign finance filings", "union and industry positions"],
               ["{target} campaign donations business unions industry position"]),
            _GEOPOLITICS | {"what": "wars, trade disputes, security events and foreign interference that change what voters weigh"},
            _SENTIMENT | {"what": "direction of the country, trust in institutions and the mood of voters"},
            _SOCIAL,
        ],
        "benchmarks": ["poll averages", "prediction market prices", "published forecasting models and expert ratings"],
        "minimum": {"researched": 5, "tested": 1, "benchmarks": 1, "scenarios": 2},
    },
    "tournament_sport": {
        "match": r"\bcricket\b|\bashes\b|\btest series\b|\bipl\b|wimbledon|grand slam|australian open|french open|roland garros|us open|"
                 r"\btennis\b|\bformula (?:1|one)\b|\bf1\b|grand prix|\bgolf\b|\bthe masters\b|ryder cup|olympic|\bworld cup\b|"
                 r"tour de france|\bsuper bowl\b|\bufc\b|\bboxing\b|\brugby\b|\bmarathon\b|\btournament\b|\bworld champion|horse race|melbourne cup|kentucky derby|grand national",
        "families": [
            _f("competitor_strength", "rankings and ratings (Elo, official rankings, handicaps, points tables) over several years, not one event",
               ["official rankings and ratings", "results over the last two to three years"],
               ["{target} rankings ratings favourites", "{target} previous editions results winners"]),
            _f("recent_form", "results and performance over the last months, adjusted for opposition",
               ["recent results", "performance statistics"], ["{target} recent form results top contenders"]),
            _f("head_to_head", "head-to-head records and style match-ups between the likely finalists",
               ["head-to-head records"], ["{target} head to head record rivals"]),
            _f("conditions", "venue, surface, pitch, course, weather, altitude, equipment and technology that favour some competitors",
               ["venue and surface history", "weather forecast", "equipment and technical regulation"],
               ["{target} venue conditions surface weather favour"]),
            _f("availability", "injuries, fitness, age, workload and illness among the leading competitors",
               ["injury reports", "withdrawals and entry lists"], ["{target} injury news withdrawals fitness"]),
            _f("draw_path", "the bracket, groupings, schedule, format and qualification route to the title",
               ["draw and fixtures", "format and seeding rules"], ["{target} draw bracket path schedule format"]),
            _f("market_prices", "bookmaker odds and prediction markets: everything the market knows, priced",
               ["outright odds", "match prices"], ["{target} outright odds betting favourite"]),
            _f("governance_rules", "federation rules, bans, doping cases, eligibility, appeals and prize-money or funding decisions",
               ["rule changes and sanction announcements", "doping and eligibility decisions"],
               ["{target} rules ban eligibility doping federation decision"]),
            _f("host_geopolitics", "boycotts, sanctions, visas, security and host-country events that change who competes",
               ["sanctions and boycott announcements", "entry lists by nation"], ["{target} sanctions boycott visa security host"]),
            _f("crowd_support", "home advantage, crowd, travel and fan sentiment", ["home-advantage statistics"],
               ["{target} home advantage crowd travel fatigue"]),
        ],
        "benchmarks": ["bookmaker outright odds", "published rating-based projections", "expert previews"],
        "minimum": {"researched": 5, "tested": 1, "benchmarks": 1, "scenarios": 2},
    },
    "public_finance": {
        "match": r"budget (?:deficit|surplus|balance)|fiscal (?:deficit|balance|position)|national debt|government debt|public debt|"
                 r"debt[- ]to[- ]gdp|tax revenues?|tax receipts|government (?:spending|expenditure)|sovereign (?:debt|credit|rating)|"
                 r"\bdeficit\b",
        "families": [
            _f("receipts_tax_base", "tax receipts by type, the base they fall on (incomes, profits, consumption, resources) and compliance",
               ["tax receipts by type (treasury, FRED)", "company profits and wages growth"],
               ["{place} tax receipts outlook budget revenue forecast", "{place} corporate tax profits receipts {year}"]),
            _f("spending_commitments", "programme spending, entitlements, defence, health, ageing and legislated increases",
               ["spending by function", "forward estimates", "legislated commitments"],
               ["{place} government spending forward estimates commitments", "{place} ageing health spending pressure"]),
            _f("debt_service_yields", "interest costs, bond yields, maturity profile, auction demand and the central bank's balance sheet",
               ["government bond yields", "debt maturity profile", "interest bill"], ["{place} government bond yields debt interest costs outlook"]),
            _f("fiscal_rules_politics", "fiscal rules, budget timetable, elections, coalition deals, shutdown and debt-ceiling risk",
               ["budget calendar", "legislative votes", "fiscal rules"], ["{place} budget politics fiscal rules election {year}"]),
            _ACTIVITY | {"what": "growth and the output gap: the largest swing factor in receipts and welfare spending"},
            _INFLATION | {"what": "inflation that lifts nominal receipts and spending and indexed payments"},
            _MONETARY | {"what": "the policy rate and central bank bond holdings that set financing costs"},
            _f("structural", "ageing, migration, productivity and resource dependence that set the long-run balance",
               ["population projections", "productivity growth"], ["{place} intergenerational report ageing fiscal sustainability"]),
            _GEOPOLITICS | {"what": "wars, defence build-ups, sanctions and trade shocks that change spending and receipts"},
            _f("rating_investor_sentiment", "credit rating agencies, investor demand for the debt and market confidence", ["rating actions", "CDS spreads"],
               ["{place} sovereign credit rating outlook investor demand"]),
            _SOCIAL,
        ],
        "benchmarks": ["the treasury's own budget forecasts", "independent fiscal bodies and IMF Fiscal Monitor", "economists' consensus"],
        "minimum": {"researched": 5, "tested": 1, "benchmarks": 1, "scenarios": 2},
    },
    "nature_health": {
        "match": r"rainfall|\bdrought\b|\bflood|bushfire|wildfire|cyclone|hurricane|heatwave|el ni[nñ]o|la ni[nñ]a|climate|"
                 r"temperature anomal|global warming|\bcovid|coronavirus|\binfluenza\b|\bflu\b|pandemic|epidemic|outbreak|\bdengue\b|measles|"
                 r"\bsnowfall\b|sea level|air quality|earthquake",
        "families": [
            _f("physical_drivers", "the climate and disease drivers: ocean and atmosphere indices, pathogen variants, immunity and the wave cycle",
               ["ENSO, IOD and SAM indices (Bureau of Meteorology, NOAA)", "variant and immunity surveillance"],
               ["{target} seasonal outlook climate drivers", "{target} outlook drivers variant immunity {year}"]),
            _f("historical_analogues", "past episodes and their size: the closest years, return periods and how far the record runs",
               ["long-run record", "past peak sizes and timing"], ["{target} historical record previous years comparison"]),
            _f("monitoring_data", "the official surveillance or gauge series, how fast it is published and how often it is revised",
               ["official surveillance (health department, Bureau of Meteorology, WHO)", "reporting delays"],
               ["{target} latest official data surveillance"]),
            _f("seasonality_calendar", "the seasonal cycle and the calendar of school terms, travel and events", ["seasonal profile"],
               ["{target} seasonal timing peak"]),
            _f("intervention_policy", "public health rules, emergency declarations, vaccination, water and land management that bend the outcome",
               ["policy announcements", "vaccination or mitigation coverage"], ["{target} government response policy vaccination mitigation {year}"]),
            _f("exposure_behaviour", "mobility, density, travel, gatherings, land use and behaviour that set exposure",
               ["mobility and travel data", "population density"], ["{target} mobility travel behaviour exposure"]),
            _f("system_capacity", "hospital, emergency, power, water and fire-fighting capacity that decide how severe the impact is",
               ["capacity and occupancy data"], ["{target} hospital emergency capacity strain"]),
            _f("economic_costs", "costs, insurance claims, lost output and supply chain effects", ["insurance claims", "lost output"],
               ["{target} economic cost insurance impact"]),
            _GEOPOLITICS | {"what": "cross-border spread, conflict, displacement and international agreements that change exposure"},
            _SOCIAL,
        ],
        "benchmarks": ["official seasonal or epidemic outlooks (Bureau of Meteorology, health agencies, WHO)", "model ensembles"],
        "minimum": {"researched": 5, "tested": 1, "benchmarks": 1, "scenarios": 2},
    },
    "business_ops": {
        "match": r"\bsales\b|\brevenue\b|\bdemand\b|\borders\b|inventory|\bsku\b|footfall|\btraffic\b|call (?:centre|center) volumes?|\bmrr\b|"
                 r"recurring revenue|\bchurn\b|\bsubscribers?\b|\bbookings?\b|passenger|enrol?ments?|admissions|attendance|arrivals|"
                 r"\bshipments\b|installations|\bvolumes?\b|\bqueues?\b|utili[sz]ation|\belectricity\b|\bsold\b|\bsignups?\b|"
                 r"\bheadcount\b|\bretail trade\b|box office|market size|cloud (?:computing )?spend|\b(?:delivery|lead|wait|response) times?\b",
        "families": [
            _f("demand_drivers", "what moves demand for the measured thing: price, product mix, marketing, income, customer base size",
               ["own history by product, channel and region", "marketing and pricing calendar"],
               ["{target} demand drivers what moves it", "{target} industry demand trend {year}"]),
            _f("seasonality_calendar", "trading days, holidays, paydays, school terms, events and the day-of-week and month pattern",
               ["calendar of holidays and events", "own seasonal profile"], ["{target} seasonal pattern holidays events calendar"]),
            _f("pricing_promotions", "price changes, discounts, promotions, launches and their lift and pull-forward",
               ["price and promotion history"], ["{target} price change promotion effect on volume"]),
            _f("macro_consumer", "consumer confidence, real incomes, cost of living and credit that set how much customers spend",
               ["consumer confidence", "retail spending", "wages and household budgets"],
               ["{place} consumer spending confidence cost of living latest"]),
            _f("capacity_supply", "stock-outs, capacity, lead times, staffing and supply chain limits that cap what can be sold or served",
               ["stock and capacity records", "lead times and supplier delays"], ["{target} capacity constraint supply chain lead times"]),
            _f("competition", "competitor launches, pricing, entry and exit, and shifts in market share",
               ["competitor announcements", "market share data"], ["{target} competitors market share pricing"]),
            _f("regulation_policy", "rules, taxes, licensing, subsidies and standards that change demand or cost",
               ["regulatory announcements", "tax and subsidy changes"], ["{target} regulation tax subsidy change {year}"]),
            _GEOPOLITICS | {"what": "tariffs, shipping disruption, sanctions and border rules that move input costs or demand"},
            _f("customer_behaviour", "shifts in how customers buy: channels, demographics, trends, reviews and habits",
               ["customer segments", "channel mix", "reviews and search interest"], ["{target} customer behaviour trend demographics"]),
            _f("weather_conditions", "temperature, rain and extreme events that move foot traffic, energy use and delivery",
               ["weather history and seasonal outlook (Bureau of Meteorology, NOAA)"], ["{place} seasonal weather outlook {year}"]),
            _SOCIAL,
        ],
        "benchmarks": ["the plan, budget or last year's actuals", "industry or regulator outlooks for the same measure"],
        "minimum": {"researched": 4, "tested": 1, "benchmarks": 1, "scenarios": 2},
    },
    "general": {
        "match": r"",
        "families": [_f("demand", "what drives demand for the measured thing", ["related series"],
                        ["{target} demand drivers"]),
                     _f("price_and_supply", "prices, capacity and supply constraints", ["prices"],
                        ["{target} supply price outlook"]),
                     _f("calendar", "season, holidays, events", ["calendar"], ["{target} seasonal pattern events"]),
                     _ACTIVITY, _MONETARY, _FISCAL, _GEOPOLITICS, _SENTIMENT, _SOCIAL],
        "benchmarks": ["published outlooks or industry forecasts for the same measure"],
        "minimum": {"researched": 4, "tested": 1, "benchmarks": 1, "scenarios": 2},
    },
}

# Which kind of driver each family is (Mission 18, owner 2026-12-06: "predictions still haven't deeply accounted for the
# indirect factors: political and geopolitical, economic, industrial, social"). The family minimum alone could be met
# with five direct economic families; a forecast now also covers every dimension its domain has families for: economic,
# political and geopolitical, industrial and social. A sports table has its own families and no dimension rule.
# Depth audit (round 20261207-120912, GOLD 676956b6): the answer covered economic, political, geopolitical and industrial,
# and had no social row at all, because one of industrial or social was enough. The owner asked for social factors explicitly
# (2026-12-07), so each dimension that has families in the domain is now required on its own.
DIMENSION = {
    "monetary_policy": "economic", "inflation": "economic", "labour_market": "economic", "activity": "economic",
    "financial_conditions": "economic", "rate_differential": "economic", "real_rates": "economic", "earnings": "economic",
    "valuation": "economic", "demand": "economic", "global_spillover": "economic", "external_trade": "economic",
    "us_dollar": "economic", "calendar": "economic",
    "fiscal_policy": "political",
    "geopolitics": "geopolitical",
    "supply": "industrial", "structural": "industrial", "concentration_themes": "industrial",
    "commodities_energy": "industrial", "central_bank_buying": "industrial", "price_and_supply": "industrial",
    "sentiment": "social", "risk_appetite": "social", "flows_positioning": "social", "investment_flows": "social",
    "volatility": "social", "market_pricing": "economic", "precursor_results": "economic", "voting_body_rules": "political",
    "critics_reception": "social", "campaign_publicity": "industrial", "market_odds": "economic", "field_strength": "economic",
    "eligibility_geopolitics": "geopolitical", "receipts_tax_base": "economic", "spending_commitments": "political", "debt_service_yields": "economic",
    "fiscal_rules_politics": "political", "rating_investor_sentiment": "social", "physical_drivers": "industrial", "historical_analogues": "economic",
    "monitoring_data": "economic", "intervention_policy": "political", "exposure_behaviour": "social", "system_capacity": "industrial",
    "economic_costs": "economic", "demand_drivers": "economic", "seasonality_calendar": "economic", "pricing_promotions": "economic",
    "macro_consumer": "economic", "capacity_supply": "industrial", "customer_behaviour": "social", "weather_conditions": "industrial", "polling": "social", "incumbency_economy": "economic", "electoral_system": "political",
    "turnout_demographics": "social", "campaign_events": "political", "prediction_markets": "economic", "sector_interests": "industrial",
    "competitor_strength": "economic", "recent_form": "economic", "head_to_head": "economic", "conditions": "industrial",
    "availability": "social", "draw_path": "economic", "market_prices": "economic", "governance_rules": "political",
    "host_geopolitics": "geopolitical", "crowd_support": "social", "company_earnings": "economic", "analyst_revisions": "social", "industry_cycle": "industrial",
    "competition": "industrial", "balance_sheet": "economic", "social_conditions": "social", "political_regulatory": "political",
    "etf_flows": "social", "supply_schedule": "industrial", "leverage_positioning": "social", "liquidity": "economic",
    "adoption": "industrial", "affordability_credit": "economic", "supply_pipeline": "industrial", "population_demand": "social",
    "housing_policy": "political", "expectations": "social", "term_premium": "economic",
    # Mission 19: a risk_regime reading of the policy-uncertainty index is the political dimension's own first data hint; the
    # Premier League's squad cost rules, ownership and sanctions are the regulatory (political) driver of a league table.
    "policy_uncertainty": "political", "regulation_finance": "political",
    # 2026-12-22: business_ops' rules, taxes and licensing family; dimension_gaps reads this table with no word-match fallback.
    "regulation_policy": "political",
}
_OTHER_DIMENSION = (("geopolit", "geopolitical"), ("sanction", "geopolitical"), ("tariff", "geopolitical"), ("war", "geopolitical"),
                    ("fiscal", "political"), ("budget", "political"), ("election", "political"), ("regulat", "political"),
                    ("policy_uncert", "political"), ("supply", "industrial"), ("commodit", "industrial"), ("industr", "industrial"),
                    ("central_bank_b", "industrial"), ("structur", "industrial"), ("sentiment", "social"), ("confidence", "social"),
                    ("flow", "social"), ("position", "social"), ("demograph", "social"))


def dimension_of(family: str) -> str:
    """The dimension of a family key; an 'other:<name>' key is read by the words in its name, economic when none matches."""
    if family in DIMENSION:
        return DIMENSION[family]
    name = family.split(":", 1)[-1].lower()
    if name in DIMENSION:
        return DIMENSION[name]
    for word, dim in _OTHER_DIMENSION:
        if word in name:
            return dim
    return "economic"


# Families a finished answer must have quantified (a traced reading with a figure and a date, a scan row, or a reading a data
# tool took from its source), by domain. Mission 11's ship gate asks for four; a league table is held to three.
QUANTIFIED_MINIMUM = {"policy_rate": 4, "labour_market": 4, "precious_metal": 4, "equity_index": 4, "currency": 4, "commodity": 4,
                      "sports_league": 3, "general": 3}
REQUIRED_DIMENSIONS = ("economic", "political", "geopolitical", "industrial", "social")
# Mission 20 (round 20261209-072935, measured live on 2664800): 6 of 113 recorded findings carried a magnitude, none a lag and
# none counter-evidence, although composer.v13 asked for all three. Families whose push on the target is sized (a figure with its
# basis, traced to the page cited) and timed, and families with the strongest evidence against them, per domain.
TRANSMISSION_MINIMUM = {"sports_league": {"sized": 2, "countered": 1}, "general": {"sized": 3, "countered": 2}}
DEPTH_FIELDS = ("magnitude: the size of the push on the target with its basis, read from the source (for example '+25 to 50 bp of "
                "cash rate per 1 pp of trimmed-mean inflation above target, RBA SMP Nov 2026'), lag: when it lands (for example "
                "'within 2 to 3 quarters'), counter: the strongest reading or source that argues the other way, and trigger: the "
                "dated observable and level that would change the view")


def dimension_gaps(domain: str, researched: list[str] | set[str]) -> list[tuple[str, list[str]]]:
    """The driver dimensions a forecast in ``domain`` has not covered yet, each with the domain's families that would cover
    it. Empty when every dimension the domain has families for is covered. A sports table has no dimensions, so each of its
    uncovered families is its own gap (the fundamentals check asks for every family, and the harness sends a lane per gap).
    Live (EPL b0949248, round 20261207-193654): the check named four sports families as uncovered, and no lane was sent for
    any of them, because a sports table gave no gaps here."""
    if domain not in DOMAINS:
        return []
    if domain == "sports_league":
        have = set(researched)
        return [(f["key"], [f["key"]]) for f in DOMAINS[domain]["families"] if f["key"] not in have]
    keys = [f["key"] for f in DOMAINS[domain]["families"]]
    have = {dimension_of(k) for k in researched}
    gaps: list[tuple[str, list[str]]] = []
    for dim in REQUIRED_DIMENSIONS:
        fams = [k for k in keys if DIMENSION.get(k) == dim]
        if fams and dim not in have:
            gaps.append((dim, fams))
    return gaps


# Tools a researcher sent to one dimension gets: the web and open-data readers, the market reads, and driver_map so the lane
# records its own findings (a researcher type has no driver_map, and a finding counts only when its record call is in the mission).
DIMENSION_TOOLS = ("web_research", "web_search", "web_fetch", "find_in_page", "download_web_data", "search_open_data",
                   "download_open_data", "event_calendar", "prediction_markets", "market_benchmark", "official_outlook",
                   "driver_map")


def gap_families(goal: str, domain: str, dim: str) -> list[dict]:
    """The families of ``plan(goal)`` that cover one dimension gap, with their queries filled in for the goal's place and target
    (``dimension_gaps`` names the gap). Empty when the domain has no family for it."""
    if domain not in DOMAINS:
        return []
    if domain == "sports_league":
        return [f for f in plan(goal, domain)["families"] if f["family"] == dim]
    return [f for f in plan(goal, domain)["families"] if DIMENSION.get(f["family"]) == dim]


# Round 20261210-085241 (SPX 586122d2): three dimension researchers ran at once and one downloaded five Geopolitical Risk CSVs; the
# mission holds ten files for every agent (the request allows ten), so the lead's own download, a later dimension's and the pack's
# own files were refused and the run ended partial. A researcher reads a table with web_fetch or find_in_page and downloads only a
# file whose rows it must keep.
FILE_BUDGET = ("Download at most two files in all: the mission holds ten files for every researcher and the lead together, and a "
               "file added here can stop another dimension, the chart or the pack from being saved. Read a table with web_fetch or "
               "find_in_page, and download a file only when its rows must be kept.")


def dimension_brief(goal: str, domain: str, dim: str) -> dict | None:
    """The task, deliverable and constraints of a researcher that covers one uncovered dimension. Each family is named with
    its what, data and first queries (the same material the lanes get), and the record call it must make, in the words the
    driver_map tool takes. None when the domain has no family for the dimension."""
    fams = gap_families(goal, domain, dim)
    if not fams:
        return None
    target = re.sub(r"\s+", " ", (goal or "").strip())[:80] or "the target"
    covers = " ".join(f"{f['family']}: {f['what']} Data: {'; '.join(f['data'][:3])}. Start with: "
                      f"{'; '.join(repr(q) for q in f['queries'][:3])}." for f in fams)
    return {"task": (f"Driver research for {target}, the {dim} dimension only. Cover these families and no others: {covers} "
                     f"Then record each family you read with the driver_map tool, action record, domain '{domain}', the target, "
                     "and findings, one per family: family (the key above), signal (the series or fact read), kind ('researched' "
                     "when read in a source; 'benchmark' for an official or market forecast of the target), direction (up, down or "
                     "none), effect (how it acts on the target, through what channel), evidence (the URL you read it from), "
                     f"and {DEPTH_FIELDS}."),
            "deliverable": "for each family: its dated facts and figures, each with the URL it came from; the driver_map record's "
                           "run id; and the families you could not find, with what you searched",
            "constraints": "Do not forecast and do not analyse data files. Record only figures a fetched passage contains. Stop "
                           "when each family has two dated findings or its sources are exhausted. " + FILE_BUDGET}



def size_brief(goal: str, domain: str, families: list[str]) -> dict | None:
    """The task of a researcher that finds a published size of each named family's push on the target: the size search for the
    family (SIZE_QUERIES), the page that prints it, and the driver_map record with magnitude, lag, counter and the page's URL.
    None when no named family has a size search.

    Round 20261212-084019 (SPX 2c365f82): coverage was complete and two families were sized; earnings, geopolitics and fiscal
    policy were recorded as "not quantified", the lead tried to finish five times, and the run ended partial on
    driver_transmission. No researcher was ever sent after a size."""
    place, target = place_of(goal), re.sub(r"\s+", " ", (goal or "").strip())[:80] or "the target"
    import datetime as dt
    queries = size_queries(domain)
    fams = [f for f in families if f in queries]
    if not fams:
        return None
    each = " ".join(f"{f}: search {queries[f].format(place=place, target=target, year=dt.date.today().year)!r}." for f in fams)
    return {"task": (f"Driver sizes for {target}. For each of these families, find a page that prints the size of its push on "
                     f"the target (an estimate, an elasticity, a regression, or the move in a past episode): {each} Read the "
                     "page, then call driver_map with action record, domain "
                     f"'{domain}', the target, and one finding per family you sized: family, signal (what the page measured), "
                     "kind 'researched', direction, effect, evidence (the URL of the page that prints the size), and "
                     f"{DEPTH_FIELDS}. The magnitude must be a figure that page prints, with its unit. A central bank research paper, a "
                     "staff working paper or an IMF or BIS note prints sizes; a news article or a speech rarely does. Give a "
                     "family at most two pages, then report it not sized and go on to the next."),
            "deliverable": "for each family: the size, its unit and timing, the URL that prints it, and the driver_map record's "
                           "run id; and the families no page sized, with what you searched",
            "constraints": "Do not forecast and do not analyse data files. Record only a size a fetched passage prints; a family "
                           "no page sizes is reported as not sized, never given a figure from memory. " + FILE_BUDGET}

# Mission 20: a search that surfaces a published size of each family's push on the target, per family. The phrasings are those
# that surfaced sourced sizes in the research note research_notes/driver_magnitudes_2026-12-09.md (for example RBA RDP 2026-06 on
# the perceived policy rule, PIMCO on gold and real yields, the WGC on gold and the GPR index, Understat on xG and points). They are
# search phrasings only; no figure from the note is used by the system.
SIZE_QUERIES = {
    "inflation": "{place} central bank policy rule response to inflation basis points per percentage point",
    "labour_market": "{place} policy rate response to unemployment gap basis points Taylor rule estimate",
    "global_spillover": "US Federal Reserve spillover to {place} policy rate estimate share of variation",
    "commodities_energy": "{place} terms of trade shock effect on inflation and interest rates estimate",
    "real_rates": "gold price sensitivity to real yields per 100 basis points regression",
    "us_dollar": "gold price elasticity to US dollar index estimate",
    "central_bank_buying": "central bank gold purchases tonnes effect on gold price estimate",
    "investment_flows": "gold ETF flows effect on gold price model World Gold Council",
    "geopolitics": "{target} response to geopolitical risk index increase estimate",
    "valuation": "CAPE forward 10-year return R-squared regression",
    "earnings": "S&P 500 earnings growth and index returns relationship estimate",
    "risk_appetite": "S&P 500 median drawdown recession bear market",
    "chance_quality": "expected goal difference xG final league points R-squared season",
    "management": "manager change effect points per match study Premier League",
    "squad_and_transfers": "wage bill league position points relationship Premier League study",
    "availability": "injuries days lost effect on league points study",
}


# Round 20261214-095259 (AURATE, third driver_transmission partial in nine rounds): the policy_rate size searches for geopolitics
# used the goal's own words ("Find Australia's official interest rate (the Reserve Bank of Australia cash rate response to
# geopolitical risk index increase estimate"), and sentiment, fiscal policy, activity and financial conditions had no size
# search, so no researcher was ever sent after their size. A rate's own searches name the place and the policy rate.
SIZE_QUERIES_BY_DOMAIN = {
    "policy_rate": {
        "geopolitics": "central bank policy rate response to geopolitical risk shock estimate {place} OR advanced economies",
        "sentiment": "{place} consumer confidence business confidence effect on policy rate or inflation estimate",
        "fiscal_policy": "{place} fiscal stimulus effect on inflation and policy rate estimate central bank research",
        "activity": "{place} output gap response of policy rate Taylor rule estimate central bank research discussion paper",
        "financial_conditions": "{place} financial conditions index effect on policy rate or GDP growth estimate",
    },
}


def size_queries(domain: str) -> dict[str, str]:
    """The size search of each family in ``domain``: the shared searches, with the domain's own where it has them."""
    return {**SIZE_QUERIES, **SIZE_QUERIES_BY_DOMAIN.get(domain, {})}


ORDER = ("sports_league", "tournament_sport", "crypto", "housing", "single_stock", "policy_rate", "labour_market", "inflation", "public_finance", "growth", "bond_yield", "precious_metal", "equity_index", "currency", "commodity", "nature_health", "business_ops", "awards", "election")


def detect(goal: str) -> str:
    """The domain whose words appear in the goal, in a fixed order (a league before a rate, a rate before a labour market);
    'general' when none does."""
    text = goal or ""
    for name in ORDER:
        if re.search(DOMAINS[name]["match"], text, re.I):
            return name
    return "general"


_PLACES = (("Australia", r"australia|\brba\b|\basx\b|\bau(?:d|s)?\b|\bnsw\b|\bvictoria\b|queensland|sydney|melbourne|brisbane|perth"), ("Vietnam", r"viet ?nam|việt nam|\bvn\b|\bvnd\b|vn-?index|hà nội|hồ chí minh"),
           ("United States", r"united states|\bus\b|\bfed\b|s&p|nasdaq|dow"), ("United Kingdom", r"\buk\b|britain|england"),
           ("euro area", r"euro area|eurozone|\becb\b|\beur\b|\beuro\b"), ("China", r"china"), ("Japan", r"japan|\bboj\b"),
           ("Germany", r"german|bundesbank|\bdax\b"), ("Canada", r"canad|\bboc\b"), ("New Zealand", r"new zealand|\brbnz\b|\bnz\b"),
           ("India", r"\bindia|\brbi\b|\bnifty\b|\bsensex\b"), ("South Korea", r"south korea|\bkorea|\bbok\b|\bkospi\b"), ("Brazil", r"brazil|\bbcb\b"),
           ("Indonesia", r"indonesia"),
           ("Thailand", r"thai"), ("Turkey", r"turkey|turkish|\blira\b"), ("Argentina", r"argentin"), ("Mexico", r"mexic"),
           ("South Africa", r"south africa|\brand\b"), ("Nigeria", r"nigeria"), ("Hong Kong", r"hong kong|hang seng"),
           ("Singapore", r"singapore|straits times"), ("Switzerland", r"switzerland|swiss|\bsnb\b"),
           ("France", r"france|french|\bcac ?40\b"), ("Italy", r"ital(?:y|ian)"), ("Spain", r"spain|spanish"), ("Russia", r"russia"),
           ("Ukraine", r"ukrain"), ("Israel", r"israel"), ("Iran", r"\biran\b"), ("Philippines", r"philippine"),
           ("Malaysia", r"malaysia"), ("Pakistan", r"pakistan"), ("Poland", r"poland|polish"), ("Netherlands", r"netherlands|dutch"),
           ("Sweden", r"sweden|swedish"), ("Egypt", r"egypt"), ("Saudi Arabia", r"saudi"))


def detect_all(goal: str) -> list[str]:
    """Every domain whose words appear in the goal, in ORDER; 'general' alone when none does. ``detect`` is the first."""
    text = goal or ""
    found = [name for name in ORDER if re.search(DOMAINS[name]["match"], text, re.I)]
    return found or ["general"]


def place_of(goal: str) -> str:
    for name, rx in _PLACES:
        if re.search(rx, goal or "", re.I):
            return name
    return "the economy"


# Data hints and queries written for Australia and the United States name ABS, RBA, FRED and "trimmed mean". Round 20261130-221938
# (VNUNEMP) sent a researcher after "Vietnam inflation latest release trimmed mean" and "ABS 6202" for a Vietnamese target. For
# a place named here, the family's data and queries are the place's own: its statistics office, central bank and trade ties.
PLACE_FAMILIES: dict[str, dict[str, tuple[list[str], list[str]]]] = {
    "Vietnam": {
        "labour_market": (["quarterly Labour Force Survey press release (General Statistics Office, nso.gov.vn)",
                           "ILOSTAT Vietnam unemployment and underemployment", "World Bank SL.UEM.TOTL.ZS Vietnam",
                           "labour ministry (MOLISA) job-seeker registrations"],
                          ["Vietnam labour force survey latest quarter unemployment rate GSO",
                           "Vietnam underemployment informal employment youth unemployment"]),
        "inflation": (["monthly CPI and core inflation (GSO)", "State Bank of Vietnam inflation target of 4.5 per cent",
                       "IMF WEO PCPIPCH Vietnam"],
                      ["Vietnam CPI core inflation latest month GSO", "Vietnam inflation target State Bank statement"]),
        "monetary_policy": (["State Bank of Vietnam refinancing and discount rate", "interbank rates and VND exchange rate"],
                            ["State Bank of Vietnam policy rate refinancing rate latest", "Vietnam dong exchange rate pressure"]),
        "activity": (["quarterly GDP growth (GSO)", "industrial production index", "S&P Global Vietnam manufacturing PMI",
                      "retail sales and services"],
                     ["Vietnam GDP growth latest quarter GSO", "Vietnam manufacturing PMI employment latest"]),
        "fiscal_policy": (["Ministry of Finance state budget and public investment disbursement", "VAT reduction and stimulus"],
                          ["Vietnam public investment disbursement target latest", "Vietnam VAT cut stimulus package"]),
        "external_trade": (["exports, imports and trade surplus (GSO)", "FDI registered and disbursed (Ministry of Finance)",
                            "US tariff on Vietnamese goods"],
                           ["Vietnam exports to United States tariff latest", "Vietnam FDI disbursed latest month"]),
        "geopolitics": (["US reciprocal tariff and trade agreement with Vietnam", "supply-chain relocation from China"],
                        ["Vietnam United States trade agreement tariff latest", "Vietnam supply chain relocation risk {year}"]),
        "structural": (["working-age population and urbanisation (GSO)", "shift out of agriculture, informal work share",
                        "skills shortage in manufacturing"],
                       ["Vietnam labour shortage skills manufacturing workers", "Vietnam informal employment share structural change"]),
        "sentiment": (["S&P Global Vietnam PMI new orders and employment", "VCCI business survey"],
                      ["Vietnam business confidence survey latest", "Vietnam consumer confidence latest"]),
        "financial_conditions": (["credit growth target (State Bank of Vietnam)", "10-year government bond yield"],
                                 ["Vietnam credit growth target State Bank latest", "Vietnam government bond yield outlook"]),
        "global_spillover": (["Fed funds rate and US dollar index against the dong", "China growth"],
                             ["Fed outlook rate path {year}", "China growth outlook impact on Vietnam exports"]),
    },
}


def plan(goal: str, domain: str | None = None, year: int | None = None) -> dict:
    """The families, benchmarks and minimums for one goal, with the search queries filled in for its place and target."""
    import datetime as dt
    explicit = domain in DOMAINS
    name = domain if explicit else detect(goal)
    spec = DOMAINS[name]
    place = place_of(goal)
    target = re.sub(r"\s+", " ", (goal or "").strip())[:80] or "the target"
    yr = year or dt.date.today().year
    fams = []
    own = PLACE_FAMILIES.get(place, {})
    for f in spec["families"]:
        data, queries = own.get(f["key"], (f["data"], f["queries"]))
        size = SIZE_QUERIES.get(f["key"])
        fams.append({"family": f["key"], "what": f["what"], "data": list(data),
                     "queries": [q.format(place=place, target=target, year=yr) for q in queries]
                     + ([size.format(place=place, target=target, year=yr)] if size else [])})
    benchmarks = list(spec["benchmarks"])
    secondary: list[str] = []
    if not explicit:
        # A goal that names two domains is researched through both (audit 2026-12-20: only the first in ORDER was). The second
        # domain adds up to four families the first does not have, and its first benchmark; the minimums stay the first domain's.
        have = {f["family"] for f in fams}
        for other in [n for n in detect_all(goal) if n not in (name, "general")][:2]:
            added = 0
            for f in DOMAINS[other]["families"]:
                if f["key"] in have or added >= 4:
                    continue
                size = SIZE_QUERIES.get(f["key"])
                fams.append({"family": f["key"], "what": f["what"], "data": list(f["data"]),
                             "queries": [q.format(place=place, target=target, year=yr) for q in f["queries"]]
                             + ([size.format(place=place, target=target, year=yr)] if size else [])})
                have.add(f["key"])
                added += 1
            if added:
                secondary.append(other)
                benchmarks.extend(b for b in DOMAINS[other]["benchmarks"][:1] if b not in benchmarks)
    return {"domain": name, "place": place, "families": fams, "benchmarks": benchmarks, "secondary": secondary,
            "minimum": dict(spec["minimum"]), "lanes": lane_briefs(target, fams, benchmarks)}


def lane_briefs(target: str, fams: list[dict], benchmarks: list[str], per_lane: int = 2) -> list[dict]:
    """Ready research-lane briefs for the families, two per lane, plus one lane for the benchmarks and the market-priced
    scenario probabilities, in the shape the planner's ``lanes`` action takes.

    Owner review (2026-11-27): search broadly, then surgically. Each lane covers its families only, is told what the others
    cover, returns dated figures with their source URLs, and stops when its families are covered."""
    groups = [fams[i:i + per_lane] for i in range(0, len(fams), per_lane)]
    names_all = [", ".join(f["family"] for f in g) for g in groups] + ["benchmarks and market-priced scenarios"]
    out = []
    for k, g in enumerate(groups):
        others = "; ".join(n for j, n in enumerate(names_all) if j != k)
        fam_text = " ".join(f"{f['family']}: {f['what']} Data: {'; '.join(f['data'][:3])}. Start with: "
                            f"{'; '.join(repr(q) for q in f['queries'][:2])}."
                            + (f" For its size: {f['queries'][-1]!r}." if f["family"] in SIZE_QUERIES and len(f["queries"]) > 2 else "")
                            for f in g)
        word = lambda key: max(key.split("_"), key=len)
        out.append({"name": " and ".join(word(f["family"]) for f in g).capitalize() + " research",
                    "agent_type": "researcher",
                    "task": f"Driver research for {target}. Cover only these families. {fam_text} The other lanes cover: "
                            f"{others}.",
                    "deliverable": "for each family: the newest dated facts and figures that push the target up or down, "
                                   "each with its date and source URL; the series that measures it (where to download it); "
                                   "the direction of its effect and, read from a source and cited, its " + DEPTH_FIELDS,
                    "constraints": "newest first, nothing older than three years unless it is the long-run series; no figure "
                                   "without its source URL; stop when each family has two solid dated findings"})
    out.append({"name": "benchmarks and scenario odds", "agent_type": "researcher",
                "task": f"Benchmarks for {target}: " + "; ".join(benchmarks[:4]) + ". Also find market pricing for the "
                        "events that could move the target (rate futures or a rate tracker, outright odds, prediction "
                        f"markets), so scenario probabilities come from markets where a market exists. Other lanes cover: "
                        + "; ".join(names_all[:-1]) + ".",
                "deliverable": "each benchmark's forecast value of the target with its date and URL; each priced event "
                               "with its market probability, date and URL",
                "constraints": "official and market sources first; say where no market prices an event"})
    return out


def family_keys(domain: str) -> list[str]:
    return [f["key"] for f in DOMAINS.get(domain, DOMAINS["general"])["families"]]
