"""Searchable, provider-neutral multi-market instrument reference directory.

Metadata only: this catalogue is not an exchange master, quote feed, or claim of
complete venue coverage. Provider identifiers and entitlements must be mapped
separately before ingesting market observations.
"""
from copy import deepcopy

# market_group partitions the five requested coverage domains. market remains
# the asset-class taxonomy used by existing callers.
_RAW_INSTRUMENTS = [
    ("AAPL", "Apple Inc.", "equities", "us", "NASDAQ", "USD", "equity"),
    ("MSFT", "Microsoft Corporation", "equities", "us", "NASDAQ", "USD", "equity"),
    ("NVDA", "NVIDIA Corporation", "equities", "us", "NASDAQ", "USD", "equity"),
    ("GOOGL", "Alphabet Inc.", "equities", "us", "NASDAQ", "USD", "equity"),
    ("AMZN", "Amazon.com Inc.", "equities", "us", "NASDAQ", "USD", "equity"),
    ("SPY", "SPDR S&P 500 ETF Trust", "funds", "us", "NYSE Arca", "USD", "etf"),
    ("QQQ", "Invesco QQQ Trust", "funds", "us", "NASDAQ", "USD", "etf"),
    ("SPX", "S&P 500 Index", "indices", "us", "Cboe", "USD", "equity_index"),
    ("NDX", "Nasdaq-100 Index", "indices", "us", "NASDAQ", "USD", "equity_index"),
    ("US10Y", "US 10-Year Treasury Yield", "rates_credit", "us", "US Treasury", "USD", "government_yield"),
    ("RELIANCE", "Reliance Industries Ltd.", "equities", "india", "NSE", "INR", "equity"),
    ("TCS", "Tata Consultancy Services Ltd.", "equities", "india", "NSE", "INR", "equity"),
    ("INFY", "Infosys Ltd.", "equities", "india", "NSE", "INR", "equity"),
    ("HDFCBANK", "HDFC Bank Ltd.", "equities", "india", "NSE", "INR", "equity"),
    ("NIFTY50", "NIFTY 50", "indices", "india", "NSE", "INR", "equity_index"),
    ("NIFTYBANK", "NIFTY Bank", "indices", "india", "NSE", "INR", "equity_index"),
    ("SENSEX", "BSE SENSEX", "indices", "india", "BSE", "INR", "equity_index"),
    ("USDINR", "US Dollar / Indian Rupee", "fx", "forex", "OTC", "INR", "spot_fx"),
    ("EURUSD", "Euro / US Dollar", "fx", "forex", "OTC", "USD", "spot_fx"),
    ("USDJPY", "US Dollar / Japanese Yen", "fx", "forex", "OTC", "JPY", "spot_fx"),
    ("GBPUSD", "British Pound / US Dollar", "fx", "forex", "OTC", "USD", "spot_fx"),
    ("AUDUSD", "Australian Dollar / US Dollar", "fx", "forex", "OTC", "USD", "spot_fx"),
    ("USDCAD", "US Dollar / Canadian Dollar", "fx", "forex", "OTC", "CAD", "spot_fx"),
    ("USDCHF", "US Dollar / Swiss Franc", "fx", "forex", "OTC", "CHF", "spot_fx"),
    ("NZDUSD", "New Zealand Dollar / US Dollar", "fx", "forex", "OTC", "USD", "spot_fx"),
    ("BTCUSD", "Bitcoin / US Dollar", "digital_assets", "crypto", "Multi-venue", "USD", "spot_crypto"),
    ("BTCUSDT", "Bitcoin / Tether", "digital_assets", "crypto", "Multi-venue", "USDT", "spot_crypto"),
    ("ETHUSD", "Ether / US Dollar", "digital_assets", "crypto", "Multi-venue", "USD", "spot_crypto"),
    ("ETHUSDT", "Ether / Tether", "digital_assets", "crypto", "Multi-venue", "USDT", "spot_crypto"),
    ("SOLUSD", "Solana / US Dollar", "digital_assets", "crypto", "Multi-venue", "USD", "spot_crypto"),
    ("XAUUSD", "Gold Spot / US Dollar", "commodities", "commodities", "OTC", "USD", "spot_metal"),
    # Seven-market commodity reference identities. Curated metadata only; no
    # quote, entitlement or ingestion is implied by these rows.
    # market_group is a first-class terminal group; the seven-market taxonomy
    # is reported separately in markets.py.
    ("XAGUSD", "Silver Spot / US Dollar", "commodities", "commodities", "OTC", "USD", "spot_metal"),
    ("MCXGOLD", "MCX Gold Futures", "commodities", "commodities", "MCX", "INR", "future"),
    ("MCXSILVER", "MCX Silver Futures", "commodities", "commodities", "MCX", "INR", "future"),
    ("MCXCRUDE", "MCX Crude Oil Futures", "commodities", "commodities", "MCX", "INR", "future"),
    # EXTENSION: venue-native derivative and tokenized-gold contracts from the
    # Tredye research reference. These are reference identities only — they do
    # not imply a connected provider, a live feed, or a tradable quote.
    ("BTC-USDT-SWAP", "Bitcoin / Tether Perpetual Swap", "digital_assets", "crypto", "OKX", "USDT", "perpetual_swap"),
    ("BTC-USDT", "Bitcoin / Tether Spot", "digital_assets", "crypto", "OKX", "USDT", "spot_crypto"),
    ("ETH-USDT-SWAP", "Ether / Tether Perpetual Swap", "digital_assets", "crypto", "OKX", "USDT", "perpetual_swap"),
    ("ETH-USDT", "Ether / Tether Spot", "digital_assets", "crypto", "OKX", "USDT", "spot_crypto"),
    ("XAU-USDT-SWAP", "Gold / Tether Perpetual Swap", "commodities", "crypto", "OKX", "USDT", "commodity_swap"),
    ("XAUT-USDT", "Tether Gold / Tether Spot", "commodities", "crypto", "OKX", "USDT", "tokenized_gold"),
    ("PAXG-USDT", "Pax Gold / Tether Spot", "commodities", "crypto", "OKX", "USDT", "tokenized_gold"),
    ("WTI", "WTI Crude Oil Reference", "commodities", "commodities", "OTC", "USD", "commodity_reference"),
    ("BRENT", "Brent Crude Oil Reference", "commodities", "commodities", "OTC", "USD", "commodity_reference"),
]

# Derivatives, tokenized instruments and spot metals must never be treated as
# interchangeable. This explicit map is displayed with any observation.
_CONTRACT_CLASSES = {
    "perpetual_swap": "exchange-traded perpetual derivative; not spot",
    "commodity_swap": "exchange-traded commodity derivative; not spot metal",
    "tokenized_gold": "exchange-traded token representing gold; not spot or futures",
    "spot_metal": "spot/reference metal quotation, not an exchange contract",
    "commodity_future": "exchange-traded commodity futures contract; contract month required",
    "commodity_reference": "provider benchmark reference series; not an exchange-traded futures contract",
    "future": "exchange-traded futures contract; contract month required",
    "spot_crypto": "spot reference pair, not a derivative",
}


def _make_instrument(row):
    symbol, name, asset_class, group, venue, currency, instrument_type = row
    return {
        "instrument_id": f"{group}:{venue.lower().replace(' ', '-')}:{symbol}",
        "symbol": symbol,
        "name": name,
        "market": asset_class,
        "market_group": group,
        "instrument_type": instrument_type,
        "venue": venue,
        "currency": currency,
        "contract_class": _CONTRACT_CLASSES.get(instrument_type, "reference"),
        "metadata_status": "reference_only",
        "quotes_included": False,
    }

_COMMODITY_UNITS = {
    "XAUUSD": {"price_unit": "USD per troy ounce", "benchmark": "spot gold reference"},
    "XAGUSD": {"price_unit": "USD per troy ounce", "benchmark": "spot silver reference"},
    "MCXGOLD": {"price_unit": "INR per 10 grams", "benchmark": "MCX gold futures; contract month required"},
    "MCXSILVER": {"price_unit": "INR per kilogram", "benchmark": "MCX silver futures; contract month required"},
    "MCXCRUDE": {"price_unit": "INR per barrel", "benchmark": "MCX crude oil futures; contract month required"},
    "WTI": {"price_unit": "USD per barrel", "benchmark": "WTI crude oil reference series; not a dated futures contract"},
    "BRENT": {"price_unit": "USD per barrel", "benchmark": "Brent crude oil reference series; not a dated futures contract"},
}

INSTRUMENTS = [_make_instrument(row) for row in _RAW_INSTRUMENTS]
for _item in INSTRUMENTS:
    if _item["symbol"] in _COMMODITY_UNITS:
        _item.update(_COMMODITY_UNITS[_item["symbol"]])

def search_instruments(query="", market=None, limit=30, market_group=None):
    """Search reference metadata; never implies quote availability."""
    q = query.strip().casefold()
    rows = [
        item for item in INSTRUMENTS
        if (not market or item["market"] == market)
        and (not market_group or item["market_group"] == market_group)
        and (not q or q in item["symbol"].casefold()
             or q in item["name"].casefold()
             or q in item["venue"].casefold())
    ]
    safe_limit = max(1, min(int(limit), 100))
    return {
        "count": len(rows[:safe_limit]),
        "instruments": deepcopy(rows[:safe_limit]),
        "data_type": "reference_metadata_only",
        "quotes_included": False,
        "coverage_note": "Curated reference examples only; not a complete exchange instrument master.",
    }
