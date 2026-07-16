import pandas as pd

from src.signal_engine import include_holdings_in_universe


def test_holdings_outside_top_universe_are_always_included():
    universe = pd.DataFrame(
        [{"ticker": "1155.KL", "company_name": "Maybank", "region": "Malaysia", "sector": "Financials"}]
    )
    holdings = [
        {"ticker": "1155.KL", "market": "Malaysia"},
        {"ticker": "2429.KL", "market": "Malaysia"},
        {"ticker": "AAPL", "market": "US"},
    ]

    result = include_holdings_in_universe(universe, holdings, ["Malaysia"])

    assert result["ticker"].tolist() == ["1155.KL", "2429.KL"]
