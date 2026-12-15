"""What the macro layer tracks, and how each thing is read. The series ids are FRED's; another provider
maps its own ids onto the same `id` values."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class SeriesSpec:
    id: str                 # our name for it
    provider_id: str        # the id at the provider (FRED)
    label: str
    unit: str
    frequency: str          # daily, monthly or quarterly
    max_age_days: int       # older than this and the newest value is "stale"
    role: str               # rates, dollar, policy, risk, inflation, labour, growth
    history: int            # how many of the newest observations to ask for
    note: str = ""


SERIES: Tuple[SeriesSpec, ...] = (
    SeriesSpec("us2y", "DGS2", "US 2-year Treasury yield", "% a year", "daily", 7, "rates", 60),
    SeriesSpec("us10y", "DGS10", "US 10-year Treasury yield", "% a year", "daily", 7, "rates", 60),
    SeriesSpec("real10y", "DFII10", "US 10-year real yield (inflation-indexed Treasury)", "% a year", "daily", 7, "rates", 60),
    SeriesSpec("dollar_broad", "DTWEXBGS", "Broad US dollar index (Federal Reserve, nominal)", "index", "daily", 10, "dollar", 60,
               "This is the Federal Reserve's trade-weighted index. It is not the ICE DXY, which FRED does not carry."),
    SeriesSpec("vix", "VIXCLS", "VIX (CBOE volatility index)", "index", "daily", 7, "risk", 60,
               "Shown for context. It never moves the bias."),
    SeriesSpec("fed_target_upper", "DFEDTARU", "Federal funds target rate, upper limit", "% a year", "daily", 10, "policy", 130),
    SeriesSpec("cpi", "CPIAUCSL", "CPI, all items", "index 1982-84=100", "monthly", 90, "inflation", 16),
    SeriesSpec("core_cpi", "CPILFESL", "Core CPI (without food and energy)", "index 1982-84=100", "monthly", 90, "inflation", 16),
    SeriesSpec("ppi", "PPIFID", "PPI, final demand", "index Nov 2009=100", "monthly", 90, "inflation", 16),
    SeriesSpec("nfp", "PAYEMS", "Nonfarm payrolls", "thousands of jobs", "monthly", 90, "labour", 16),
    SeriesSpec("unemployment", "UNRATE", "Unemployment rate", "%", "monthly", 90, "labour", 16),
    SeriesSpec("gdp", "GDPC1", "Real GDP", "billions of chained 2017 dollars", "quarterly", 220, "growth", 8),
)
BY_ID: Dict[str, SeriesSpec] = {s.id: s for s in SERIES}

# Why each series matters to gold. General background in plain words, not a claim about today's market.
RELEVANCE: Dict[str, str] = {
    "us2y": "Short-term yields follow expectations for the Fed's policy rate. Rising yields make non-interest-paying gold less attractive.",
    "us10y": "A higher long-term yield raises what an investor gives up by holding gold, which pays no interest.",
    "real10y": "The yield after inflation. It is the most-watched rate for gold: a falling real yield has tended to support gold, a rising one to weigh on it.",
    "dollar_broad": "Gold is priced in dollars, so a stronger dollar tends to weigh on it and a weaker dollar to support it.",
    "vix": "A measure of expected stock-market swings. Shown for context: it does not change the bias.",
    "fed_target_upper": "The Fed's policy rate sets the cost of money. Cuts have tended to support gold and hikes to weigh on it.",
    "cpi": "Inflation. A hotter reading than expected can push rate expectations up, which tends to weigh on gold in the short term.",
    "core_cpi": "Inflation without food and energy, which the Fed watches closely for the trend.",
    "ppi": "Prices at the producer level, an early look at inflation pressure.",
    "nfp": "Jobs added. Stronger hiring than expected can raise rate expectations.",
    "unemployment": "A rising rate points to a weaker labour market and can raise the odds of rate cuts.",
    "gdp": "The size of the economy. Faster growth than expected can raise rate expectations.",
}

CATEGORY_RELEVANCE: Dict[str, str] = {
    "fed_rate": "The Fed's rate decision sets the cost of money and is one of the largest movers of gold.",
    "cpi": RELEVANCE["cpi"],
    "core_cpi": RELEVANCE["core_cpi"],
    "ppi": RELEVANCE["ppi"],
    "nfp": RELEVANCE["nfp"],
    "unemployment": RELEVANCE["unemployment"],
    "gdp": RELEVANCE["gdp"],
    "other": "Not one of the releases the bias rules read. It can still move the market.",
}

# Things the brief asks for that no configured provider supplies. They are listed as unavailable, always, so
# the page cannot be read as "nothing to report".
MISSING_TOPICS: Tuple[Tuple[str, str, str], ...] = (
    ("dxy", "DXY (ICE US Dollar Index)", "FRED does not carry the ICE DXY and no other provider is configured."),
    ("geopolitics", "Geopolitical developments", "No news provider is configured. Nothing is written in its place."),
    ("gold_news", "Gold-related news", "No news provider is configured. Nothing is written in its place."),
    ("central_bank_demand", "Central-bank gold demand", "No data provider for it is configured."),
)
