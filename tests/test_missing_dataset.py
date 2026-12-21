"""A clone without the dataset gets a 503 with the setup command, not an empty Internal Server Error."""
import pytest

from wcf import radar
from wcf.data import DatasetMissing, repo

HINT = "python scripts/setup_data.py <path-to-dataset.zip>"


def _clear():
    import app.server as server
    repo.cache_clear()
    radar._scan.cache_clear()
    server._cached.cache_clear()


@pytest.fixture
def no_dataset(client, tmp_path, monkeypatch):
    empty = tmp_path / "no-dataset-here"
    empty.mkdir()
    monkeypatch.setenv("WCF_DATA_DIR", str(empty))
    _clear()
    yield client, str(empty)
    monkeypatch.undo()  # restore WCF_DATA_DIR before the caches are rebuilt
    _clear()


def test_missing_dataset_error_is_a_file_not_found_error(tmp_path, monkeypatch):
    monkeypatch.setenv("WCF_DATA_DIR", str(tmp_path))
    repo.cache_clear()
    try:
        with pytest.raises(DatasetMissing) as err:
            repo()
        assert isinstance(err.value, FileNotFoundError)
        assert HINT in str(err.value)  # the command line keeps its full message
    finally:
        repo.cache_clear()


def test_page_answers_503_with_setup_command_and_no_server_path(no_dataset):
    client, folder = no_dataset
    r = client.get("/")
    body = r.get_data(as_text=True)
    assert r.status_code == 503
    assert HINT.replace("<", "&lt;").replace(">", "&gt;") in body
    assert folder not in body and "no-dataset-here" not in body


def test_503_page_has_no_back_link(no_dataset):
    client, _ = no_dataset
    assert "Back to the portfolio" not in client.get("/").get_data(as_text=True)


def test_api_answers_json_503_with_error_key(no_dataset):
    client, folder = no_dataset
    r = client.get("/api/radar")
    assert r.status_code == 503
    assert HINT in r.get_json()["error"]
    assert folder not in r.get_data(as_text=True)
