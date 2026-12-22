import os
from uuid import uuid4

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from reader_station.__main__ import migrate
from reader_station.app import app
from reader_station.auth import Viewer, viewer_session
from reader_station.config import settings
from reader_station.db import engine


@pytest.fixture(scope="session")
def database_client():
    database_url = os.getenv("READER_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Requires an empty PostgreSQL test database via READER_TEST_DATABASE_URL")

    def viewer(request: Request):
        return request.headers["x-test-account"], Viewer(name="Test reader", mode="single-user")

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", database_url)
        settings.cache_clear()
        engine.cache_clear()
        migrate()
        patch.setitem(app.dependency_overrides, viewer_session, viewer)
        try:
            with TestClient(app) as test_client:
                yield test_client
        finally:
            engine().dispose()
            engine.cache_clear()
            settings.cache_clear()


@pytest.fixture
def account_client(database_client):
    database_client.headers.update({"Origin": settings().public_url, "x-test-account": uuid4().hex})
    return database_client
