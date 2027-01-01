import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def collect(agen):
    return [x async for x in agen]
