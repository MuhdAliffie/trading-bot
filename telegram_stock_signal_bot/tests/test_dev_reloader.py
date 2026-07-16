from main import build_parser
from src.dev_reloader import file_snapshot, watched_files


def test_bot_reload_cli_options_are_parsed():
    args = build_parser().parse_args(["bot", "--reload", "--reload-interval", "1.5"])

    assert args.command == "bot"
    assert args.reload is True
    assert args.reload_interval == 1.5


def test_reloader_watches_source_config_and_env(tmp_path):
    (tmp_path / "src").mkdir()
    for relative_path in ("main.py", "config.py", ".env", "src/worker.py"):
        path = tmp_path / relative_path
        path.write_text("# watched\n", encoding="utf-8")

    paths = watched_files(tmp_path)
    snapshot = file_snapshot(tmp_path)

    assert set(paths) == {
        tmp_path / "main.py",
        tmp_path / "config.py",
        tmp_path / ".env",
        tmp_path / "src" / "worker.py",
    }
    assert set(snapshot) == set(paths)
