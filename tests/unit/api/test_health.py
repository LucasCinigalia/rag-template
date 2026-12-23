from fastapi.testclient import TestClient

from app import __version__
from app.core.config import Settings
from app.infra.cache.memory import InMemoryCache
from app.main import create_app
from fake_database import FakeDatabase


def test_health_reports_status_version_and_environment(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "environment": "test"}


def test_docs_are_available_outside_production(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_docs_are_disabled_in_production() -> None:
    settings = Settings(_env_file=None, environment="production")

    with TestClient(create_app(settings)) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


# --- Readiness --------------------------------------------------------------------------------


class DownCache(InMemoryCache):
    async def ping(self) -> bool:
        return False


def test_readiness_without_cache(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "cache": "disabled"}}


def test_readiness_with_healthy_cache(settings: Settings, database: FakeDatabase) -> None:
    app = create_app(settings, cache=InMemoryCache(), database=database)
    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.json() == {"status": "ok", "checks": {"database": "ok", "cache": "ok"}}


def test_cache_down_is_degraded_not_unavailable(settings: Settings, database: FakeDatabase) -> None:
    # Cache é opcional: tirar TODAS as réplicas do load balancer por causa dele seria um apagão.
    with TestClient(create_app(settings, cache=DownCache(), database=database)) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "degraded",
        "checks": {"database": "ok", "cache": "unavailable"},
    }


def test_database_down_is_503_and_recovers(client: TestClient, database: FakeDatabase) -> None:
    database.healthy = False
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "checks": {"database": "unavailable", "cache": "disabled"},
    }

    database.healthy = True
    assert client.get("/health/ready").status_code == 200


def test_database_down_wins_over_cache_down(settings: Settings) -> None:
    app = create_app(settings, cache=DownCache(), database=FakeDatabase(healthy=False))
    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


def test_liveness_ignores_the_database(client: TestClient, database: FakeDatabase) -> None:
    # Liveness com falha REINICIA o container — e reiniciar a API não conserta o banco.
    database.healthy = False

    assert client.get("/health").status_code == 200
