"""Setup shared by every test of the repo."""

import pytest


@pytest.fixture(autouse=True)
def _own_mod_historic(tmp_path, monkeypatch):
    """No test reads or writes the user's saved mod selections
    (mod_historic.json in Rose's data folder): each gets a file of its own.
    A test that selects a mod through the real code would otherwise replace
    what the user had selected."""
    from utils.core import mod_historic

    monkeypatch.setattr(mod_historic, "_mod_historic_file_path", lambda: tmp_path / "mod_historic.json")


@pytest.fixture(autouse=True)
def _own_config(tmp_path, monkeypatch):
    """No test reads the user's config.ini: each starts from the defaults.
    A setting the user changed (skins = off) would otherwise change what the
    tests see."""
    import config

    monkeypatch.setattr(config, "get_config_file_path", lambda: tmp_path / "config.ini")
