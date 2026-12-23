class FakeDatabase:
    """Banco de mentira: saudável por padrão, para os testes HTTP não dependerem do Postgres."""

    def __init__(self, *, healthy: bool = True) -> None:
        self.healthy = healthy
        self.closed = False

    async def ping(self) -> bool:
        return self.healthy

    async def aclose(self) -> None:
        self.closed = True
