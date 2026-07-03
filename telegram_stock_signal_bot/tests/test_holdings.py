from src.holdings import add_holding, clear_holdings, list_holdings, remove_holding, update_holding


def test_holdings_add_update_remove(tmp_path):
    db_path = tmp_path / "bot_state.sqlite"
    add_holding("aapl", "US", 10, 190.50, db_path=db_path)
    rows = list_holdings(db_path)
    assert rows[0]["ticker"] == "AAPL"
    assert rows[0]["quantity"] == 10

    assert update_holding("AAPL", 12, 188.25, db_path=db_path)
    rows = list_holdings(db_path)
    assert rows[0]["quantity"] == 12
    assert rows[0]["average_price"] == 188.25

    assert remove_holding("AAPL", db_path=db_path)
    assert list_holdings(db_path) == []


def test_clear_holdings(tmp_path):
    db_path = tmp_path / "bot_state.sqlite"
    add_holding("MSFT", "US", 1, 400, db_path=db_path)
    clear_holdings(db_path)
    assert list_holdings(db_path) == []

