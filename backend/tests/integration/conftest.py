"""Shared fixtures for the Zoho People integration tests (fake Zoho; no network)."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.zoho_fake import ZOHO_SETTINGS, FakeZoho
from verifyai.core.config import Settings
from verifyai.main import create_app


@pytest.fixture
def fake() -> FakeZoho:
    return FakeZoho()


@pytest.fixture
def zapp(settings: Settings, fake: FakeZoho) -> FastAPI:
    """The app configured for Zoho, with every Zoho call answered by the fake."""
    app = create_app(settings.model_copy(update=ZOHO_SETTINGS))
    app.state.zoho_transport = fake.transport
    return app


@pytest.fixture
def zclient(zapp: FastAPI) -> Iterator[Callable[[], TestClient]]:
    clients: list[TestClient] = []

    def _make() -> TestClient:
        c = TestClient(zapp)
        c.__enter__()
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.__exit__(None, None, None)
