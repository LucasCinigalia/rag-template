"""``PostgresDatabase``: falhas de conexão (sem banco) e comportamento num Postgres de verdade."""

import asyncio
import time
from collections.abc import AsyncIterator

import pytest
from pydantic import SecretStr
from sqlalchemy import make_url, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import DatabaseSettings
from app.infra.db.postgres import PostgresDatabase
from integration_support import TEST_DATABASE_URL, service_unavailable


def make_database(url: str = TEST_DATABASE_URL, **overrides: float) -> PostgresDatabase:
    settings = DatabaseSettings.model_validate({"url": SecretStr(url), **overrides})
    return PostgresDatabase.from_settings(settings, application_name="rag-tests")


# --- Sem banco ----------------------------------------------------------------------------------


async def test_ping_is_false_when_the_connection_is_refused() -> None:
    # Porta 1: ninguém escuta. O erro é um OSError cru, não um SQLAlchemyError.
    database = make_database("postgresql+asyncpg://rag:rag@127.0.0.1:1/rag")

    assert await database.ping() is False
    await database.aclose()


async def test_ping_gives_up_on_a_server_that_never_answers() -> None:
    async def accept_and_say_nothing(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        await reader.read()  # até o cliente desistir
        writer.close()

    server = await asyncio.start_server(accept_and_say_nothing, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    healthy = make_database(f"postgresql+asyncpg://rag:rag@127.0.0.1:{port}/rag")
    database = PostgresDatabase(healthy._engine, ping_timeout_seconds=0.1)

    async with asyncio.timeout(2), server:
        assert await database.ping() is False
    await database.aclose()


# --- Postgres real --------------------------------------------------------------------------------


@pytest.fixture
async def database() -> AsyncIterator[PostgresDatabase]:
    database = make_database(pool_size=1, max_overflow=0)
    if not await database.ping():
        await database.aclose()
        service_unavailable("no Postgres reachable at TEST_DATABASE_URL")
    yield database
    await database.aclose()


@pytest.mark.integration
async def test_ping_is_false_with_a_wrong_password(database: PostgresDatabase) -> None:
    wrong = make_database(TEST_DATABASE_URL.replace(":rag@", ":wrong@"))

    assert await wrong.ping() is False
    await wrong.aclose()


@pytest.mark.integration
async def test_pgvector_is_available(database: PostgresDatabase) -> None:
    async with database.transaction() as session:
        version = await session.scalar(
            text("SELECT default_version FROM pg_available_extensions WHERE name = 'vector'")
        )

    assert version is not None


@pytest.mark.integration
async def test_transaction_commits_on_success_and_rolls_back_on_error(
    database: PostgresDatabase,
) -> None:
    # Tabela TEMP: existe só nesta conexão (o pool do teste tem uma só) e some sozinha.
    async with database.transaction() as session:
        await session.execute(text("CREATE TEMP TABLE notes (body text)"))
        await session.execute(text("INSERT INTO notes VALUES ('kept')"))

    async def fail_halfway() -> None:
        async with database.transaction() as session:
            await session.execute(text("INSERT INTO notes VALUES ('lost')"))
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await fail_halfway()

    async with database.transaction() as session:
        assert (await session.scalars(text("SELECT body FROM notes"))).all() == ["kept"]


@pytest.mark.integration
async def test_recovers_after_the_server_drops_the_connection(database: PostgresDatabase) -> None:
    async def backend_pid() -> int:
        async with database.transaction() as session:
            pid: int = await session.scalar(text("SELECT pg_backend_pid()"))
            return pid

    first = await backend_pid()
    admin = make_database()
    async with admin.transaction() as session:
        await session.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": first})
    await admin.aclose()

    # Sem pool_pre_ping, esta consulta usaria a conexão morta e falharia.
    assert await backend_pid() != first


@pytest.mark.integration
async def test_errors_do_not_leak_parameter_values(database: PostgresDatabase) -> None:
    with pytest.raises(DBAPIError) as error:
        async with database.transaction() as session:
            await session.execute(
                text("SELECT CAST(:content AS text) FROM missing_table"),
                {"content": "conteúdo confidencial"},
            )

    assert "confidencial" not in str(error.value)


@pytest.mark.integration
async def test_ping_answers_on_time_when_the_server_freezes(database: PostgresDatabase) -> None:
    """Conexão já aberta e o banco para de responder (ex.: rede descartando pacotes).

    Um proxy TCP no meio do caminho simula o congelamento: a partir de certo ponto, ele deixa de
    repassar os bytes, sem fechar a conexão.
    """
    target = make_url(TEST_DATABASE_URL)
    flowing = asyncio.Event()
    flowing.set()

    async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while data := await reader.read(65536):
            await flowing.wait()
            writer.write(data)
        writer.close()

    async def forward(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        upstream = await asyncio.open_connection(target.host, target.port or 5432)
        await asyncio.gather(pipe(reader, upstream[1]), pipe(upstream[0], writer))

    proxy = await asyncio.start_server(forward, "127.0.0.1", 0)
    url = target.set(host="127.0.0.1", port=proxy.sockets[0].getsockname()[1])
    frozen = PostgresDatabase(create_async_engine(url), ping_timeout_seconds=0.2)
    assert await frozen.ping() is True

    flowing.clear()
    started = time.monotonic()
    assert await frozen.ping() is False
    assert time.monotonic() - started < 1  # sem a task à parte: 0,2 s + 2 s da limpeza

    flowing.set()
    assert await frozen.ping() is True
    await frozen.aclose()
    proxy.close()
