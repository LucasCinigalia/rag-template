"""Acesso ao Postgres: um *engine* (pool de conexões) por processo e sessões curtas.

SQLAlchemy 2 async sobre o driver ``asyncpg``. Só ``infra/`` conhece esta classe concreta: o
resto da aplicação vê o port ``Database`` (saúde e encerramento) e os ports de cada repositório.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import DatabaseSettings
from app.core.logging import get_logger

logger = get_logger(__name__)


class PostgresDatabase:
    def __init__(self, engine: AsyncEngine, *, ping_timeout_seconds: float = 1.0) -> None:
        self._engine = engine
        self._ping_timeout_seconds = ping_timeout_seconds
        self._probes: set[asyncio.Task[bool]] = set()
        # expire_on_commit=False: por padrão, ler um atributo depois do commit dispara um SELECT
        # implícito — que em código async falha (MissingGreenlet), por ser I/O sem ``await``.
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    @classmethod
    def from_settings(
        cls, settings: DatabaseSettings, *, application_name: str
    ) -> "PostgresDatabase":
        """Cria o pool SEM conectar: a primeira conexão só acontece na primeira consulta."""
        engine = create_async_engine(
            settings.url.get_secret_value(),
            pool_size=settings.pool_size,
            max_overflow=settings.max_overflow,
            pool_timeout=settings.pool_timeout_seconds,
            # Testa a conexão antes de usá-la: depois de um restart do banco, as conexões mortas
            # do pool são trocadas em silêncio, em vez de cada uma derrubar um request.
            pool_pre_ping=True,
            # Mensagens de erro sem os valores dos parâmetros: eles são o conteúdo dos documentos.
            hide_parameters=True,
            connect_args={
                "timeout": settings.connect_timeout_seconds,
                "command_timeout": settings.command_timeout_seconds,
                # Identifica o serviço em pg_stat_activity ("quem está segurando este lock?").
                "server_settings": {"application_name": application_name},
            },
        )
        return cls(engine)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncSession]:
        """Sessão dentro de uma transação: commit ao sair do bloco, rollback se houver exceção."""
        async with self._sessions.begin() as session:
            yield session

    async def ping(self) -> bool:
        # O prazo é curto porque quem pergunta (load balancer, Kubernetes) também tem um. A
        # consulta roda numa task à parte porque ``asyncio.timeout`` não bastaria: com a rede ou
        # o banco congelados, cancelar inclui fechar a conexão, e o SQLAlchemy espera até 2 s
        # por isso. Aqui respondemos no prazo e a limpeza termina em segundo plano.
        probe = asyncio.create_task(self._select_one())
        self._probes.add(probe)  # o event loop só guarda referência fraca às tasks
        probe.add_done_callback(self._probes.discard)
        try:
            done, _ = await asyncio.wait({probe}, timeout=self._ping_timeout_seconds)
        finally:
            probe.cancel()  # não faz nada se ela já terminou
        if not done:
            logger.warning("database_unavailable", error_type="PingTimeout")
            return False
        return probe.result()

    async def _select_one(self) -> bool:
        try:
            async with self._engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except (SQLAlchemyError, OSError) as exc:
            # OSError não é redundante: conexão recusada, DNS e timeout (TimeoutError é um OSError)
            # chegam crus do asyncpg, sem passar pela hierarquia do SQLAlchemy.
            logger.warning("database_unavailable", error_type=type(exc).__name__)
            return False
        return True

    async def aclose(self) -> None:
        # Espera a limpeza dos pings abandonados antes de fechar o pool.
        await asyncio.gather(*self._probes, return_exceptions=True)
        await self._engine.dispose()
