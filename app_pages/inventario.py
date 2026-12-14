"""Página de inventário de ativos - computadores do GLPI (aberta por dashboard.py)."""
import html
import re
from datetime import datetime

import pandas as pd
import plotly.express as px
import streamlit as st

from comum import CACHE_TTL, COR_ALERTA, COR_BASE, COR_OK, GLPI_URL, fmt_int, plot

FUSO = "America/Bahia"  # o banco grava em UTC
LINK_COMPUTADOR = GLPI_URL + "/front/computer.form.php?id={}"
DIAS_INVENTARIO_ATUAL = 30  # sem inventário há mais tempo que isso = desatualizado
# Sistemas sem suporte do fabricante (Windows 10 encerrou em 14/10/2025)
SO_SEM_SUPORTE = re.compile(r"Windows (?:XP|Vista|7|8|10)\b", re.I)

SQL_COMPUTADORES = """
SELECT
    c.id, c.name AS nome, c.serial, c.otherserial AS patrimonio,
    c.last_inventory_update AS ultimo_inventario,
    m.name AS fabricante, cm.name AS modelo, ct.name AS tipo,
    l.completename AS localizacao, s.name AS estado,
    os.name AS so, osv.name AS so_versao,
    (SELECT GROUP_CONCAT(DISTINCT p.designation SEPARATOR '\\n')
       FROM glpi_items_deviceprocessors ip
       JOIN glpi_deviceprocessors p ON p.id = ip.deviceprocessors_id
      WHERE ip.itemtype = 'Computer' AND ip.items_id = c.id AND ip.is_deleted = 0) AS processador,
    (SELECT SUM(im.size) FROM glpi_items_devicememories im
      WHERE im.itemtype = 'Computer' AND im.items_id = c.id AND im.is_deleted = 0) AS ram_mb
FROM glpi_computers c
LEFT JOIN glpi_manufacturers m    ON m.id = c.manufacturers_id
LEFT JOIN glpi_computermodels cm  ON cm.id = c.computermodels_id
LEFT JOIN glpi_computertypes ct   ON ct.id = c.computertypes_id
LEFT JOIN glpi_locations l        ON l.id = c.locations_id
LEFT JOIN glpi_states s           ON s.id = c.states_id
LEFT JOIN glpi_items_operatingsystems io
       ON io.itemtype = 'Computer' AND io.items_id = c.id AND io.is_deleted = 0
LEFT JOIN glpi_operatingsystems os         ON os.id = io.operatingsystems_id
LEFT JOIN glpi_operatingsystemversions osv ON osv.id = io.operatingsystemversions_id
WHERE c.is_deleted = 0 AND c.is_template = 0
"""


def familia_processador(nome: str) -> str:
    """Agrupa os ~140 modelos de processador em famílias (Intel Core i5, AMD Ryzen 5...)."""
    if not nome or nome == "Não informado":
        return "Não informado"
    n = nome.lower()
    if m := re.search(r"core\(?t?m?\)?\s*(i[3579])", n):
        return f"Intel Core {m.group(1)}"
    if "core ultra" in n:
        return "Intel Core Ultra"
    for marca in ("pentium", "celeron", "xeon", "atom"):
        if marca in n:
            return f"Intel {marca.capitalize()}"
    if m := re.search(r"ryzen\s*(\d)", n):
        return f"AMD Ryzen {m.group(1)}"
    for marca, rotulo in (("athlon", "AMD Athlon"), ("fx-", "AMD FX"), ("a4-", "AMD A-Series"),
                          ("a6-", "AMD A-Series"), ("a8-", "AMD A-Series"), ("a10-", "AMD A-Series")):
        if marca in n:
            return rotulo
    if "core 2" in n or "core2" in n:
        return "Intel Core 2"
    return "Outro"


def limpar(serie: pd.Series, vazio: str) -> pd.Series:
    return (serie.fillna("").astype(str).map(html.unescape).str.replace(r"\s+", " ", regex=True)
            .str.strip().replace("", vazio))


@st.cache_data(ttl=CACHE_TTL, show_spinner="Consultando o inventário no GLPI…")
def carregar() -> pd.DataFrame:
    b = st.connection("glpi", type="sql").query(SQL_COMPUTADORES, ttl=CACHE_TTL)
    df = pd.DataFrame({"ID": b["id"].astype(int)})
    df["Nome"] = limpar(b["nome"], "(sem nome)")
    df["Fabricante"] = limpar(b["fabricante"], "Não informado")
    df["Modelo"] = limpar(b["modelo"], "Não informado")
    df["Tipo"] = limpar(b["tipo"], "Não informado")
    df["Localização"] = limpar(b["localizacao"], "Sem localização")
    df["Secretaria"] = df["Localização"].str.split(" > ").str[0]
    df["Sistema operacional"] = limpar(b["so"], "Não informado")
    df["Versão SO"] = limpar(b["so_versao"], "—")
    df["Processador"] = limpar(b["processador"].fillna("").str.split("\n").str[0], "Não informado")
    df["Família do processador"] = df["Processador"].map(familia_processador)
    df["RAM (GB)"] = (pd.to_numeric(b["ram_mb"], errors="coerce") / 1024).round()
    df["Série"] = limpar(b["serial"], "")
    df["Patrimônio"] = limpar(b["patrimonio"], "")
    df["Último inventário"] = (pd.to_datetime(b["ultimo_inventario"]).dt.tz_localize("UTC")
                               .dt.tz_convert(FUSO).dt.tz_localize(None))
    agora = pd.Timestamp(datetime.now())
    df["Dias sem inventário"] = (agora - df["Último inventário"]).dt.days
    df["SO sem suporte"] = df["Sistema operacional"].str.contains(SO_SEM_SUPORTE)
    return df


try:
    df = carregar()
except Exception as e:  # rede/credenciais
    st.error(f"Não foi possível consultar o banco do GLPI: {e}")
    st.stop()

# --------------------------------------------------------------------------- sidebar
st.sidebar.header("Fonte de dados")
st.sidebar.caption(f"Banco GLPI · {fmt_int(len(df))} computadores · atualiza a cada {CACHE_TTL // 60} min")
if st.sidebar.button("🔄 Atualizar agora", width="stretch", key="inv_atualizar"):
    carregar.clear()
    st.rerun()

st.sidebar.header("Filtros")


def filtro(rotulo: str, coluna: str, base: pd.DataFrame, chave: str) -> list[str]:
    opcoes = base[coluna].value_counts().index.tolist()  # mais frequentes primeiro
    return st.sidebar.multiselect(rotulo, opcoes, placeholder="Todos", key=chave)


f = df
for rotulo, coluna, chave in [("Fabricante", "Fabricante", "inv_fab"), ("Tipo", "Tipo", "inv_tipo"),
                              ("Sistema operacional", "Sistema operacional", "inv_so"),
                              ("Localização (secretaria)", "Secretaria", "inv_sec")]:
    sel = filtro(rotulo, coluna, f, chave)  # opções encadeadas: só o que existe nos filtros anteriores
    if sel:
        f = f[f[coluna].isin(sel)]

st.sidebar.markdown("**Componentes - processador**")
sel = filtro("Família", "Família do processador", f, "inv_cpu_fam")
if sel:
    f = f[f["Família do processador"].isin(sel)]
sel = filtro("Modelo do processador", "Processador", f, "inv_cpu")
if sel:
    f = f[f["Processador"].isin(sel)]

# --------------------------------------------------------------------------- cabeçalho
st.title(":blue[:material/computer:] Inventário de ativos — Computadores")
st.caption(f"{fmt_int(len(f))} de {fmt_int(len(df))} computadores com os filtros selecionados")

if f.empty:
    st.warning("Nenhum computador para os filtros selecionados.")
    st.stop()

# --------------------------------------------------------------------------- KPIs
total = len(f)
sem_suporte = int(f["SO sem suporte"].sum())
win11 = int(f["Sistema operacional"].str.contains("Windows 11").sum())
desatualizados = int((f["Dias sem inventário"] > DIAS_INVENTARIO_ATUAL).sum())
ram = f["RAM (GB)"].dropna()

k = st.columns(5)
k[0].metric("Computadores", fmt_int(total))
k[1].metric("Windows 11", fmt_int(win11), f"{win11 / total * 100:.1f}%", delta_color="off")
k[2].metric("SO sem suporte", fmt_int(sem_suporte), f"{sem_suporte / total * 100:.1f}% do parque",
            delta_color="inverse" if sem_suporte else "off",
            help="Windows 10 ou anterior (o suporte do Windows 10 terminou em 14/10/2025).")
k[3].metric("RAM mediana", f"{ram.median():.0f} GB" if not ram.empty else "—",
            f"{int((ram < 8).sum())} com menos de 8 GB" if not ram.empty else None, delta_color="off")
k[4].metric(f"Inventário com mais de {DIAS_INVENTARIO_ATUAL} dias", fmt_int(desatualizados),
            f"{desatualizados / total * 100:.1f}%", delta_color="inverse" if desatualizados else "off",
            help="Computadores cujo agente não envia inventário ao GLPI há mais de "
                 f"{DIAS_INVENTARIO_ATUAL} dias (podem estar desligados, sem rede ou fora de uso).")

st.divider()


# --------------------------------------------------------------------------- gráficos
def barras(coluna: str, titulo: str, top: int = 10, cor: str = COR_BASE):
    st.markdown(f"**{titulo}**")
    cont = f[coluna].value_counts()
    if len(cont) > top:
        cont = pd.concat([cont.head(top), pd.Series({"Outros": cont.iloc[top:].sum()})])
    dados = cont.reset_index()
    dados.columns = [coluna, "Computadores"]
    fig = px.bar(dados, x="Computadores", y=coluna, orientation="h", text="Computadores",
                 color_discrete_sequence=[cor])
    fig.update_traces(textposition="outside", cliponaxis=False)
    fig.update_yaxes(categoryorder="array", categoryarray=dados[coluna][::-1].tolist(), title=None)
    fig.update_xaxes(title=None, showgrid=False)
    plot(fig, max(300, 30 * len(dados)))


c1, c2 = st.columns(2)
with c1:
    barras("Fabricante", "Por fabricante")
with c2:
    barras("Tipo", "Por tipo", cor=COR_OK)

c3, c4 = st.columns(2)
with c3:
    st.markdown("**Por sistema operacional**")
    so = (f.assign(Suporte=f["SO sem suporte"].map({True: "Sem suporte", False: "Com suporte"}))
          .groupby(["Sistema operacional", "Suporte"]).size().reset_index(name="Computadores"))
    fig = px.bar(so, x="Computadores", y="Sistema operacional", color="Suporte", orientation="h",
                 color_discrete_map={"Com suporte": COR_OK, "Sem suporte": COR_ALERTA})
    fig.update_yaxes(categoryorder="total ascending", title=None)
    plot(fig, max(300, 30 * so["Sistema operacional"].nunique()))
with c4:
    barras("Secretaria", "Por localização (secretaria)", top=15)

c5, c6 = st.columns(2)
with c5:
    barras("Família do processador", "Processador - por família", top=12, cor="#9b5de5")
with c6:
    st.markdown("**Memória RAM**")
    faixa = pd.cut(f["RAM (GB)"], bins=[0, 4, 8, 16, 32, 10_000],
                   labels=["até 4 GB", "5–8 GB", "9–16 GB", "17–32 GB", "acima de 32 GB"])
    dist = faixa.value_counts().reindex(faixa.cat.categories, fill_value=0).reset_index()
    dist.columns = ["Faixa", "Computadores"]
    fig = px.bar(dist, x="Faixa", y="Computadores", text="Computadores", color_discrete_sequence=["#f4a261"])
    fig.update_traces(textposition="outside", cliponaxis=False)
    fig.update_xaxes(title=None)
    plot(fig, 330)

with st.expander("Modelos de processador (top 20)"):
    barras("Processador", "Processador - por modelo", top=20, cor="#9b5de5")

# --------------------------------------------------------------------------- tabela
st.divider()
st.subheader("Computadores")
busca = st.text_input("Buscar por nome, série ou patrimônio", placeholder="Ex.: SEFIN-01, BRJ1234…",
                      key="inv_busca")
tabela = f
if busca:
    termo = busca.strip().lower()
    tabela = f[f[["Nome", "Série", "Patrimônio"]].apply(lambda c: c.str.lower().str.contains(termo, regex=False))
               .any(axis=1)]
st.dataframe(
    # o nome vai no fragmento (#) do link só para ser exibido; o GLPI ignora o fragmento
    tabela.sort_values("Nome").assign(Link=lambda t: t["ID"].map(LINK_COMPUTADOR.format) + "#" + t["Nome"])
    [["Link", "Fabricante", "Modelo", "Tipo", "Sistema operacional", "Versão SO", "Localização",
      "Processador", "RAM (GB)", "Patrimônio", "Último inventário"]],
    hide_index=True, width="stretch", height=500,
    column_config={
        "Link": st.column_config.LinkColumn("Nome", display_text=r"#(.*)$", help="Abrir no GLPI"),
        "RAM (GB)": st.column_config.NumberColumn(format="%d"),
        "Último inventário": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
    },
)
st.download_button("⬇️ Baixar computadores filtrados (CSV)",
                   tabela.drop(columns=["SO sem suporte"]).to_csv(index=False, sep=";").encode("utf-8-sig"),
                   file_name="computadores_filtrados.csv", mime="text/csv")
