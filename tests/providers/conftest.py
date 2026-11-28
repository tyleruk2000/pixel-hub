from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from pixelhub.providers import ProviderManager
from tests.providers.fakes import FakeAPI, FakeClock


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def api(clock: FakeClock) -> FakeAPI:
    return FakeAPI(clock)


@pytest.fixture
async def manager(clock: FakeClock, api: FakeAPI) -> AsyncIterator[ProviderManager]:
    # rng=1.0 makes jitter a no-op (factor 0.5 + 0.5 * 1.0), so delays are exact.
    providers = ProviderManager(clock=clock, transport=api.transport(), rng=lambda: 1.0)
    providers.start()
    yield providers
    await providers.aclose()
