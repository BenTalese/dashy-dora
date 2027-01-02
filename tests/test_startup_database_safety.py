"""What start-up may do to a database, and how SQLite is configured."""
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from dora_api import startup
from dora_api.infrastructure.profile import validate_production_requirements


@pytest.mark.parametrize("url", [
    "postgresql+psycopg://dora:dora@localhost:5432/dora",
    "sqlite:////home/someone/data/dora.data.db",
])
def test__test_startup__refuses_a_database_not_named_as_a_test_one(monkeypatch, url):
    monkeypatch.setattr(startup, "db", SimpleNamespace(engine=SimpleNamespace(url=make_url(url))))
    with pytest.raises(RuntimeError, match="Refusing"):
        startup.init_db(is_test_env=True)


def test__unknown_profile__refuses_to_start(monkeypatch):
    monkeypatch.setenv("DORA_ENV", "prodution")
    with pytest.raises(SystemExit):
        validate_production_requirements()


def test__sqlite_lower__handles_accented_letters():
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT lower('Émile'), lower(NULL)")).one() == ("émile", None)
    engine.dispose()
