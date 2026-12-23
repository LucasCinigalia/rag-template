# CLAUDE.md — rag-template

Projeto 1 de uma série de boilerplates de estudo para vagas de AI Engineer / AI Software Engineer /
Forward Deployed Engineer: um template de **RAG de produção** (ingestão, busca híbrida, reranking e
respostas com citações). Nasceu do template `llm-service-core` (Projeto 0) com o Copier.

**Contexto central:** plano, status e decisões globais estão no repositório
[`LucasCinigalia/ai-engineering-roadmap`](https://github.com/LucasCinigalia/ai-engineering-roadmap)
(`CLAUDE.md`, `ROADMAP.md`, `DECISIONS.md`) e o contrato da fundação em
`projects/00-llm-service-core.md`. Anexe-o à sessão e leia esses arquivos antes de começar.

## Modo de trabalho (obrigatório)

- **O objetivo é aprendizado.** O usuário quer entender cada linha, não só receber código pronto.
- Trabalhar em **commits pequenos**, um conceito por commit, seguindo o plano abaixo.
- Depois de **cada** commit: parar e explicar em português, de forma didática e aprofundada —
  o que foi feito, **por que** (alternativas e trade-offs), como cada arquivo/trecho funciona e
  como isso aparece em entrevistas/vagas. Esperar o usuário revisar antes do próximo commit.
- Verificar antes de escrever: inspecionar a biblioteca instalada e a documentação atual (D-018), e
  rodar o sistema de verdade, não só os testes.
- **Branch de trabalho: `develop`** (integrado à `main` por PR). Nenhum nome de branch, mensagem de
  commit, título ou descrição de PR deve citar a ferramenta de IA usada: se a sessão começar em um
  branch gerado automaticamente, trocar para `develop` antes do primeiro push.
- Mensagens de commit em inglês, no padrão Conventional Commits (`feat:`, `chore:`, `docs:`...).
- Commits **somente no perfil do usuário**: autor e committer = usuário (git config local do repo),
  **sem** trailers `Co-Authored-By`, `Claude-Session` ou qualquer outra atribuição, e sem assinatura
  com a chave do ambiente (`commit.gpgsign=false` no repo). A config local não vem no clone.
- Ao concluir etapas: atualizar o checklist abaixo e, no repositório central, o `ROADMAP.md` (e o
  `DECISIONS.md` quando a decisão afetar outros projetos).
- Ao concluir o projeto: escrever `projects/01-rag-template.md` no repositório central com o
  contrato de integração (ports, erros, configuração, pontos de extensão).

## Código herdado do template

- Os arquivos do commit 1a vêm do `llm-service-core`. Evite editá-los sem necessidade: melhorias
  que valem para todos os projetos vão para o template e chegam aqui com `uvx copier update`.
- Nunca edite `.copier-answers.yml` à mão (é a base do merge de três vias).

## Arquitetura

Hexagonal (ports & adapters), src layout, pacote importável `app`:

```
src/app/
  api/        # rotas, schemas HTTP, middlewares, dependências
  core/       # config, logging, erros
  domain/     # modelos e interfaces (ports) — só stdlib + Pydantic
  services/   # casos de uso: chat (herdado); ingestão, busca e resposta com citações (plano)
  infra/      # adapters: llm/, cache/, ratelimit/ (herdados); banco, parsers, chunkers,
              # embeddings, busca e reranker (plano)
  prompts/    # prompts versionados como arquivos
```

Regra: `domain/` não importa `infra/`, `api/` nem bibliotecas de terceiros (exceto Pydantic) —
verificado por `tests/unit/domain/test_architecture.py`.

Fluxos planejados:

```
ingestão:  arquivo → parser → chunker → embeddings → Postgres     (worker Celery)
pergunta:  texto → [vetorial + full-text] → RRF → reranker → LLM → resposta com citações
```

## Decisões do projeto (aprovadas com o plano)

- **Um banco só:** Postgres com pgvector + full-text; é dependência **crítica** (readiness 503).
- **Embeddings com 1024 dimensões** (a coluna tem tamanho fixo). Local: `Qwen3-Embedding-0.6B-Q`
  via fastembed (Apache-2.0, multilíngue); por API: OpenAI.
- **Reranker:** `bge-reranker-v2-m3-int8` via fastembed (Apache-2.0, multilíngue). Sem Cohere.
- **Parsing:** Docling (MIT), só na imagem do worker, com torch de CPU. **Sem PyMuPDF** (AGPL).
- **Broker do Celery em Redis separado, com `noeviction`:** o Redis do cache usa `allkeys-lru`, que
  descartaria jobs quando a memória enchesse.
- **Fora do escopo:** Ragas e LLM-as-judge (Projeto 2), multi-tenant (Projeto 6), LangChain.

## Plano de commits do Projeto 1

- [x] 1. base do projeto
  - [x] 1a. chore: gerar o projeto a partir do `llm-service-core` v1.0.1
  - [x] 1b. docs: memória do projeto (este arquivo)
- [ ] 2. persistência
  - [x] 2a. feat(infra): Postgres + pgvector (SQLAlchemy 2.1 async, compose, CI, readiness 503)
  - [ ] 2b. feat(infra): migrações com Alembic
- [ ] 3. documentos
  - [ ] 3a. feat(domain): modelos de documento e chunk + port `DocumentStore`
  - [ ] 3b. feat(infra): tabelas + adapters memória/Postgres + contrato
- [ ] 4. parsing
  - [ ] 4a. feat(infra): port `DocumentParser` + texto e Markdown
  - [ ] 4b. feat(infra): Docling (PDF, DOCX, HTML), preservando página e seção
- [ ] 5. chunking
  - [ ] 5a. feat: port `Chunker` + tamanho fixo com overlap, em tokens
  - [ ] 5b. feat: chunking por estrutura (títulos e seções)
- [ ] 6. embeddings
  - [ ] 6a. feat: port `EmbeddingProvider` + fake determinístico + contrato
  - [ ] 6b. feat(infra): fastembed (local)
  - [ ] 6c. feat(infra): OpenAI (batching, retry, custo)
- [ ] 7. ingestão
  - [ ] 7a. feat(services): parse → chunk → embed → gravação atômica
  - [ ] 7b. feat(services): reindexação incremental (hash do conteúdo + versão do pipeline)
- [ ] 8. processamento assíncrono
  - [ ] 8a. feat(worker): Celery (idempotência, retry, estados do job)
  - [ ] 8b. feat(api): `/v1/documents` (upload 202, status, remoção)
- [ ] 9. busca
  - [ ] 9a. feat(infra): vetorial (HNSW + filtros por metadados)
  - [ ] 9b. feat(infra): full-text em português (`tsvector` + GIN)
  - [ ] 9c. feat(services): híbrida com RRF (função pura)
- [ ] 10. reranking
  - [ ] 10a. feat: port `Reranker` + fake + contrato + fail open
  - [ ] 10b. feat(infra): cross-encoder local (bge-reranker)
- [ ] 11. feat(api): `POST /v1/search`
- [ ] 12. resposta com citações
  - [ ] 12a. feat(services): prompt versionado, citações validadas, "não sei" sem contexto
  - [ ] 12b. feat(api): `/v1/ask` (JSON e SSE)
- [ ] 13. feat: avaliação da busca (Recall@k, MRR): vetorial × híbrida × reranking
- [ ] 14. chore: imagens Docker da API e do worker + stack completa
- [ ] 15. docs: README, diagramas, ADRs, "como adaptar"
- [ ] 16. chore: template Copier + contrato no repositório central

## Comandos

```bash
make install    # uv sync + instala hooks do pre-commit
make dev        # API com auto-reload em http://localhost:8000 (/docs)
make up         # sobe só Postgres e Redis (docker compose)
make stack      # build da imagem + API + Postgres + Redis (docker compose)
make down       # derruba os containers
make lint       # ruff check + ruff format --check
make format     # corrige e formata
make typecheck  # mypy strict
make test       # pytest
make cov        # pytest com cobertura (mínimo de 95%)
make check      # lint + typecheck + test (o mesmo que o CI)
```

Testes `integration` usam serviços reais: Redis em `REDIS_URL` (padrão `redis://localhost:6379/15`) e
Postgres em `TEST_DATABASE_URL` (padrão: o do compose). São pulados sem o serviço — exceto com `REQUIRE_INTEGRATION=1` (usado no CI), em que falham.

Dependências: `uv add <pkg>` (produção) / `uv add --dev <pkg>` (desenvolvimento).
