"""Apoio aos testes ``integration`` (serviços reais: Redis e Postgres).

Localmente, sem o serviço, esses testes são PULADOS (``skip``) — ninguém precisa deles para
rodar a suíte. No CI o serviço existe, e um skip ali esconderia um problema (ex.: o container do
Redis não subiu) atrás de um pipeline verde. Com ``REQUIRE_INTEGRATION=1``, o skip vira FALHA.
"""

import os
from typing import NoReturn

import pytest

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/15")
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://rag:rag@localhost:5432/rag"
)
REQUIRE_INTEGRATION = os.environ.get("REQUIRE_INTEGRATION", "").lower() in {"1", "true", "yes"}


def service_unavailable(reason: str) -> NoReturn:
    """Pula o teste ou, se ``REQUIRE_INTEGRATION`` estiver ligado, falha."""
    if REQUIRE_INTEGRATION:
        pytest.fail(f"{reason} (REQUIRE_INTEGRATION is set)", pytrace=False)
    pytest.skip(reason)
