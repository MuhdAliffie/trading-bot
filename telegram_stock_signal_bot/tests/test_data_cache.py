from src.data_loader import (
    cache_file_path,
    generate_synthetic_ohlcv,
    load_price_cache,
    save_price_cache,
)
from src.signal_engine import analyze_single_ticker


def test_cache_load_save_round_trip(tmp_path):
    frame = generate_synthetic_ohlcv("AAPL", "2021-01-01", "2026-07-03", periods=20)
    path = cache_file_path("AAPL", "2021-01-01", "2026-07-03", cache_dir=tmp_path)
    save_price_cache(frame, path)
    loaded = load_price_cache(path)
    assert len(loaded) == len(frame)
    assert list(loaded.columns) == ["Open", "High", "Low", "Close", "Volume"]


def test_failed_ticker_does_not_crash(monkeypatch):
    def broken_loader(*args, **kwargs):
        raise RuntimeError("download exploded")

    monkeypatch.setattr("src.signal_engine.load_price_data", broken_loader)
    rows, warnings = analyze_single_ticker(
        {"ticker": "FAIL", "company_name": "Broken", "region": "US", "sector": "Test"},
        ["MACD"],
        {},
    )
    assert rows == []
    assert "analysis failed" in warnings[0]

