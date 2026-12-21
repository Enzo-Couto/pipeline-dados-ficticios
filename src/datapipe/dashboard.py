"""Dashboard Streamlit sobre o warehouse DuckDB. Rode com: datapipe dashboard"""

from __future__ import annotations

import duckdb
import pandas as pd
import plotly.express as px
import streamlit as st

from datapipe.config import Paths

st.set_page_config(page_title="Painel de Vendas · dados fictícios", layout="wide")

# Slots 1 e 2 da paleta categórica validada (passos próprios para tema claro e escuro)
_tema = getattr(getattr(st.context, "theme", None), "type", None) or "light"
AZUL, LARANJA = ("#338ced", "#e76624") if _tema == "dark" else ("#257de0", "#f47230")
GRADE = "rgba(128,128,128,0.18)"


def brl(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def brl_curto(v: float) -> str:
    for limite, sufixo in ((1e6, "mi"), (1e3, "mil")):
        if abs(v) >= limite:
            return f"R$ {v / limite:,.2f} {sufixo}".replace(".", ",")
    return brl(v)


def estilo(fig, altura: int = 360):
    fig.update_layout(
        height=altura, margin={"l": 8, "r": 8, "t": 8, "b": 8},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        legend={"orientation": "h", "y": 1.08, "x": 0, "title": None},
    )
    fig.update_xaxes(showgrid=False, linecolor=GRADE, title=None)
    fig.update_yaxes(gridcolor=GRADE, zeroline=False, title=None)
    return fig


@st.cache_data(ttl=300)
def carregar(warehouse: str, versao: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`versao` (mtime do arquivo) entra na chave do cache: um novo ETL invalida os dados na hora."""
    with duckdb.connect(warehouse, read_only=True) as con:
        vendas = con.execute("SELECT * FROM vw_vendas_validas").df()
        log = con.execute("SELECT * FROM etl_log").df()
    vendas["data"] = pd.to_datetime(vendas["data"])
    return vendas, log


paths = Paths.from_env()
if not paths.warehouse.exists():
    st.error("Warehouse não encontrado. Rode `datapipe run` antes de abrir o dashboard.")
    st.stop()

df, etl_log = carregar(str(paths.warehouse), paths.warehouse.stat().st_mtime_ns)

st.title("Painel de Vendas")
st.caption(
    f"Dados 100% fictícios · dump `{etl_log['dump'][0]}` · "
    f"ETL em {pd.Timestamp(etl_log['executado_em'][0]):%d/%m/%Y %H:%M} · pedidos cancelados excluídos"
)

# ---- Filtros (uma linha acima dos gráficos)
c1, c2, c3, c4 = st.columns([2, 2, 2, 2])
dmin, dmax = df["data"].min().date(), df["data"].max().date()
periodo = c1.date_input("Período", (dmin, dmax), min_value=dmin, max_value=dmax, format="DD/MM/YYYY")
estados = c2.multiselect("Estado", sorted(df["estado"].unique()))
categorias = c3.multiselect("Categoria", sorted(df["categoria"].unique()))
canais = c4.multiselect("Canal", sorted(df["canal"].unique()))

f = df
if isinstance(periodo, tuple) and len(periodo) == 2:
    f = f[(f["data"].dt.date >= periodo[0]) & (f["data"].dt.date <= periodo[1])]
for col, sel in (("estado", estados), ("categoria", categorias), ("canal", canais)):
    if sel:
        f = f[f[col].isin(sel)]

if f.empty:
    st.warning("Nenhuma venda com esses filtros.")
    st.stop()

# ---- KPIs
receita, lucro, pedidos = f["receita"].sum(), f["lucro"].sum(), f["pedido_id"].nunique()
k = st.columns(5)
k[0].metric("Receita", brl_curto(receita), help=brl(receita))
k[1].metric("Lucro bruto", brl_curto(lucro), help=brl(lucro))
k[2].metric("Margem", f"{lucro / receita:.1%}".replace(".", ","))
k[3].metric("Pedidos", f"{pedidos:,}".replace(",", "."))
k[4].metric("Ticket médio", brl(receita / pedidos))

# ---- Evolução mensal
mensal = (
    f.groupby(pd.Grouper(key="data", freq="MS"))[["receita", "lucro"]].sum().reset_index()
    .rename(columns={"receita": "Receita", "lucro": "Lucro"})
)
st.subheader("Receita e lucro por mês")
fig = px.line(
    mensal, x="data", y=["Receita", "Lucro"], markers=True,
    color_discrete_map={"Receita": AZUL, "Lucro": LARANJA},
)
fig.update_traces(line={"width": 2}, marker={"size": 8}, hovertemplate="%{x|%b/%Y}: R$ %{y:,.2f}")
fig.update_layout(hovermode="x unified")
st.plotly_chart(estilo(fig), use_container_width=True)


def barras(dados: pd.Series, altura: int = 340):
    d = dados.sort_values().reset_index()
    d.columns = ["item", "receita"]
    fig = px.bar(d, x="receita", y="item", orientation="h", color_discrete_sequence=[AZUL])
    fig.update_traces(hovertemplate="%{y}: R$ %{x:,.2f}<extra></extra>", marker_cornerradius=4)
    fig.update_layout(bargap=0.35)
    return estilo(fig, altura)


g1, g2 = st.columns(2)
with g1:
    st.subheader("Receita por categoria")
    st.plotly_chart(barras(f.groupby("categoria")["receita"].sum()), use_container_width=True)
with g2:
    st.subheader("Top 10 estados")
    st.plotly_chart(barras(f.groupby("estado")["receita"].sum().nlargest(10)), use_container_width=True)

g3, g4 = st.columns(2)
with g3:
    st.subheader("Receita por canal")
    st.plotly_chart(barras(f.groupby("canal")["receita"].sum(), 260), use_container_width=True)
with g4:
    st.subheader("Top 10 produtos")
    top = (
        f.groupby(["produto", "categoria"])
        .agg(receita=("receita", "sum"), unidades=("quantidade", "sum"))
        .nlargest(10, "receita").reset_index()
    )
    top["receita"] = top["receita"].map(brl)
    st.dataframe(top, hide_index=True, use_container_width=True)

with st.expander("Ver tabela mensal"):
    tabela = mensal.assign(Mês=mensal["data"].dt.strftime("%m/%Y"))[["Mês", "Receita", "Lucro"]]
    st.dataframe(tabela, hide_index=True, use_container_width=True)
