# Pipeline de Dados Fictícios

Projeto em Python de **automação e engenharia de dados** ponta a ponta. Ele gera um banco
transacional fictício de e-commerce, faz **dumps versionados**, roda um **ETL com
checagens de qualidade** para um data warehouse em **DuckDB** e serve um **dashboard
interativo** em Streamlit.

> Todos os dados são gerados com [Faker](https://faker.readthedocs.io/) (`pt_BR`).
> Nenhum dado real é usado.

```
┌────────────┐   generate   ┌──────────────┐    dump     ┌──────────────────────────┐
│  Faker +   │ ───────────► │ SQLite       │ ──────────► │ data/dumps/<timestamp>/  │
│  sementes  │              │ (origem/OLTP)│             │  loja.sql  *.parquet     │
└────────────┘              └──────────────┘             │  manifest.json (sha256)  │
                                                         └────────────┬─────────────┘
                                                                      │ transform
                                                                      ▼
┌────────────────────┐    lê (read-only)    ┌──────────────────────────────────────┐
│ Dashboard          │ ◄─────────────────── │ DuckDB (warehouse)                   │
│ Streamlit + Plotly │                      │  staging → checagens de qualidade →  │
└────────────────────┘                      │  dim_cliente, dim_produto, dim_data, │
                                            │  fato_vendas, views analíticas       │
                                            └──────────────────────────────────────┘
```

## O que o projeto mostra

| Etapa | Detalhes |
|---|---|
| **Geração** | 4 tabelas relacionais (`clientes`, `produtos`, `pedidos`, `itens_pedido`) com tendência de crescimento, sazonalidade de fim de ano e de fim de semana. Reprodutível via `--seed`. |
| **Dump** | Dump SQL completo (`iterdump`) + Parquet por tabela + `manifest.json` com contagem de linhas e SHA-256. Ponteiro `LATEST` e **política de retenção** (`--keep`). |
| **ETL** | Verifica checksums do dump, carrega em staging, roda checagens de qualidade (unicidade, nulos, integridade referencial, regras de negócio) e monta um **modelo estrela**. |
| **Publicação atômica** | O warehouse é construído num arquivo temporário e só substitui o anterior se tudo passar; se uma checagem falhar, o dashboard continua com os dados antigos. |
| **Dashboard** | KPIs (receita, lucro, margem, pedidos, ticket médio), evolução mensal, receita por categoria/estado/canal, top produtos e filtros por período, estado, categoria e canal. |
| **Automação** | CLI única (`datapipe`), testes com pytest, lint com ruff e GitHub Actions que testa a cada push e roda o pipeline completo toda semana, publicando o warehouse como artefato. |

## Como rodar

Requer Python 3.10+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    |    Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"

datapipe run          # generate -> dump -> transform
datapipe dashboard    # abre http://localhost:8501
```

### Comandos

```bash
datapipe generate --clientes 800 --produtos 150 --pedidos 8000 --seed 42
datapipe dump --keep 5                 # novo dump, mantém os 5 mais recentes
datapipe transform                     # ETL do dump mais recente
datapipe transform --dump data/dumps/20261217T111304
datapipe run --pedidos 20000           # tudo de uma vez
datapipe --data-dir /outro/lugar run   # ou use a variável DATAPIPE_DATA_DIR
```

### Testes e lint

```bash
pytest -q
ruff check .
```

## Estrutura

```
src/datapipe/
├── cli.py          # linha de comando
├── config.py       # caminhos (DATAPIPE_DATA_DIR)
├── generator.py    # banco fictício em SQLite
├── dump.py         # dumps versionados, manifesto, retenção, verificação
├── quality.py      # checagens de qualidade de dados
├── transform.py    # ETL para o modelo estrela em DuckDB
└── dashboard.py    # app Streamlit
tests/              # testes de ponta a ponta do pipeline
.github/workflows/  # CI + execução agendada
```

## Modelo do warehouse

- `dim_cliente(cliente_id, nome, email, cidade, estado, data_cadastro)`
- `dim_produto(produto_id, produto, categoria, preco, custo)`
- `dim_data(data, ano, trimestre, mes, dia_semana)`
- `fato_vendas(item_id, pedido_id, data, cliente_id, produto_id, status, canal, quantidade, preco_unitario, receita, custo_total, lucro)`
- `vw_vendas_validas`: fato + dimensões, sem pedidos cancelados
- `vw_vendas_mensais`: agregado mensal de pedidos, receita e lucro
- `etl_log`: metadados da última execução

Consulta rápida:

```bash
python -c "import duckdb; print(duckdb.connect('data/warehouse/dw.duckdb', read_only=True).sql('SELECT * FROM vw_vendas_mensais'))"
```

## Licença

MIT
