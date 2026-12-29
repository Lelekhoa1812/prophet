name: data_sources
title: Where public data is and how to fetch it
summary: Published statistics, prices, results, weather, PDFs, pages: the tool for each, and what to do on failure.
aliases: data-sources

# Where public data is and how to fetch it

Pick the tool by what the source is. A figure reaches your analysis only as a file: never retype numbers from a page into a cell.

**Published statistics (jobs, prices, output, trade, population, rates).** search_open_data is the usual route: it lists datasets, then the series inside one with their frequencies and the exact download call. Look a code up, never guess it: a 404 means the code does not exist.
- `ilostat_sdmx`: labour statistics for every country, for example dataflow DF_UNE_DEAP_SEX_AGE_RT, key `<ISO3>.<A, Q or M>.UNE_DEAP_RT.SEX_T.AGE_YTHADULT_YGE15`.
- `world_bank`: annual indicators by country. SL.UEM.TOTL.ZS is a modelled estimate; do not join it to a survey series.
- `dbnomics`: mirrors the IMF, OECD, Eurostat, central banks and national offices. A mirror can be years behind: read the last date before using it.
- `ons_timeseries`: UK statistics from the Office for National Statistics.
- `fred`: US prices, rates, labour and indexes, params {"id": code}: CPIAUCSL, UNRATE, PAYEMS, FEDFUNDS, DGS10, DCOILWTICO, SP500. Omit dates for the full history.
- SDMX sources (`abs_sdmx`, `ecb_sdmx`, `bis_sdmx`, `oecd_sdmx`, `eurostat_sdmx`): one code per dimension, joined by dots, taken from a registry page or a tool result. Australian unemployment, seasonally adjusted, persons: flow ABS,LF,1.0.0, key M13.3.1599.20.AUS.M.
- `aemo_price_demand`: Australian electricity, params {"month": "YYYYMM", "region": "NSW1"}, one call per month. TOTALDEMAND is five-minute demand in MW; a daily figure made from it is derived, so say so.
- `open_meteo_forecast` and its archive: weather, ahead and past.

**Prices of a share, index or currency.** download_market_prices with symbol, start and end. End no later than today. Check the ticker in the file. If an index is refused, use `fred` (SP500, NASDAQCOM, DJIA).

**A file or API address (.csv, JSON, a PDF, a page with tables).** download_web_data puts the whole file or its tables in in/; `table` picks another table. extract_page_tables lists the tables when you need to choose. extract_page_charts reads the data embedded in a chart.

**Figures stated only in sentences.** extract_text_figures on the page, with the measure. It keeps the quote for each figure.

**A page to read.** web_fetch with your questions in `queries`. Set `render` for a page whose text needs JavaScript. find_in_page searches a page you already have. When a page is blocked, web_fetch returns the archived copy if one exists: cite the original address and the snapshot date.

When a source fails:
- Do not send the same request again, and do not try to pass a login, a paywall or a bot check.
- After two failures, take another route to the same fact: a different provider, the publisher's own release, or an archived copy.
- If none works, say what is missing. Offer the person the published alternatives, never an invented series.

Grain and identity:
- Compare the grain asked for with the grain published before searching further. If only a coarser one exists, use it and say so, or offer a proxy or a derived series, labelled as such.
- Compare the last date with today. Data that ends long before today is stale: look for a fresher source first.
- Never save one entity's data under another's name, and never join two definitions of a measure into one series.
- Save each prepared series with `provenance=` on `pl.save_series`: `{'origin': 'retrieved', 'source_name': ..., 'sources': [{'id': 'S2', 'url': ...}]}`, `{'origin': 'user'}` or `{'origin': 'synthetic'}`.
