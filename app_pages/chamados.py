"""Página de indicadores de desempenho - chamados GLPI (aberta por dashboard.py).

Fonte: banco MySQL/MariaDB do GLPI. Credenciais em .streamlit/secrets.toml
(seção [connections.glpi]) - não versionar esse arquivo.

Executar o painel:  streamlit run dashboard.py
"""
import html
import re
from datetime import datetime

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from comum import CACHE_TTL, COR_ALERTA, COR_BASE, COR_OK, GLPI_URL, plot

FUSO = "America/Bahia"  # fuso configurado no GLPI; o banco grava em UTC
LINK_CHAMADO = GLPI_URL + "/front/ticket.form.php?id={}"
STATUS = {1: "Novo", 2: "Em atendimento (atribuído)", 3: "Em atendimento (planejado)",
          4: "Pendente", 5: "Solucionado", 6: "Fechado"}
STATUS_RESOLVIDOS = {"Fechado", "Solucionado"}
TIPOS = {1: "Incidente", 2: "Requisição"}  # glpi_tickets.type

# Grupos do GLPI com nomes diferentes para a mesma equipe
ALIASES_GRUPO = {
    "datacenter": "04 - DATA CENTER",
    "smed - manutenção e suporte": "10 - NÚCLEO SMED > 03 - Manutenção e suporte",
    "núcleo smed": "10 - NÚCLEO SMED",
}

# Logins de contas de serviço/compartilhadas (não são técnicos); ficam fora do ranking por padrão
CONTAS_GENERICAS = {"cti.chamados"}
SUFIXO_GENERICA = " (conta genérica)"

# Pontuação do ranking
PTS_RESOLVIDO, PTS_SLA_PRAZO, PTS_SLA_FORA = 10, 5, -15

# Grupos atribuídos (glpi_groups_tickets.type = 2), reaberturas = soluções recusadas
# (glpi_itilsolutions.status = 4) e tempo até a abertura do plugin Fields CETIZAP.
SQL_CHAMADOS = """
SELECT
    t.id                AS id,
    t.name              AS titulo,
    t.date              AS abertura,
    t.date_mod          AS atualizacao,
    t.time_to_resolve   AS prazo_sla,
    t.solvedate         AS solucao,
    t.closedate         AS fechamento,
    t.status            AS status,
    t.type              AS tipo,
    c.completename      AS categoria,
    (SELECT GROUP_CONCAT(g.completename SEPARATOR '\\n')
       FROM glpi_groups_tickets gt JOIN glpi_groups g ON g.id = gt.groups_id
      WHERE gt.tickets_id = t.id AND gt.type = 2) AS grupos,
    (SELECT GROUP_CONCAT(CONCAT(u.name, '|', TRIM(CONCAT(COALESCE(u.firstname, ''), ' ',
                                                         COALESCE(u.realname, ''))))
                         SEPARATOR '\\n')
       FROM glpi_tickets_users tu JOIN glpi_users u ON u.id = tu.users_id
      WHERE tu.tickets_id = t.id AND tu.type = 2) AS tecnicos,
    (SELECT COUNT(*) FROM glpi_itilsolutions s
      WHERE s.itemtype = 'Ticket' AND s.items_id = t.id AND s.status = 4) AS reaberturas,
    m.tempoataaberturasegundofield AS cetizap_seg,
    ps.name             AS satisfacao
FROM glpi_tickets t
LEFT JOIN glpi_itilcategories c ON c.id = t.itilcategories_id
LEFT JOIN glpi_plugin_fields_ticketmtricasdeatendimentocetizaps m
       ON m.items_id = t.id AND m.itemtype = 'Ticket'
LEFT JOIN glpi_plugin_fields_ticketavaliaos av
       ON av.items_id = t.id AND av.itemtype = 'Ticket'
LEFT JOIN glpi_plugin_fields_pesquisadesatisfaofielddropdowns ps
       ON ps.id = av.plugin_fields_pesquisadesatisfaofielddropdowns_id
WHERE t.is_deleted = 0
"""






def fmt_tempo(seg: float) -> str:
    if pd.isna(seg):
        return "—"
    seg = int(round(seg))
    h, resto = divmod(seg, 3600)
    m, s = divmod(resto, 60)
    return f"{h}h {m:02d}min" if h else f"{m}min {s:02d}s"


def normalizar_grupos(valor) -> list[str]:
    """Vários grupos vêm na mesma célula, um por linha. Decodifica HTML (E&#38;L),
    limpa espaços, unifica grafias (ALIASES_GRUPO) e remove repetidos."""
    grupos = []
    for g in ("" if pd.isna(valor) else str(valor)).split("\n"):
        g = re.sub(r"\s+", " ", html.unescape(g)).strip()
        if not g:
            continue
        g = ALIASES_GRUPO.get(g.lower(), g)
        if g not in grupos:
            grupos.append(g)
    return grupos or ["Sem grupo"]


def normalizar_tecnicos(valor) -> list[str]:
    """Cada linha vem como 'login|Nome Sobrenome'. Usa o nome completo (ou o login)."""
    nomes = []
    for linha in ("" if pd.isna(valor) else str(valor)).split("\n"):
        if not linha.strip():
            continue
        login, _, nome = linha.partition("|")
        login = login.strip()
        nome = re.sub(r"\s+", " ", html.unescape(nome)).strip() or login
        if login.lower() in CONTAS_GENERICAS:
            nome += SUFIXO_GENERICA
        if nome not in nomes:
            nomes.append(nome)
    return nomes or ["Sem técnico"]


def nucleo(grupo: str) -> str:
    """'10 - NÚCLEO SMED > 03 - Manutenção e suporte' -> '10 - NÚCLEO SMED'"""
    return grupo.split(" > ")[0].strip()


def para_local(serie: pd.Series) -> pd.Series:
    return pd.to_datetime(serie).dt.tz_localize("UTC").dt.tz_convert(FUSO).dt.tz_localize(None)


# --------------------------------------------------------------------------- dados
@st.cache_data(ttl=CACHE_TTL, show_spinner="Consultando o banco do GLPI…")
def carregar() -> pd.DataFrame:
    bruto = st.connection("glpi", type="sql").query(SQL_CHAMADOS, ttl=CACHE_TTL)
    df = pd.DataFrame({"ID": bruto["id"].astype(str)})
    df["Título"] = bruto["titulo"].fillna("").map(html.unescape)
    for destino, origem in [("Abertura", "abertura"), ("Atualização", "atualizacao"),
                            ("Prazo SLA", "prazo_sla"), ("Solução", "solucao"), ("Fechamento", "fechamento")]:
        df[destino] = para_local(bruto[origem])
    df["Status"] = bruto["status"].map(STATUS).fillna("Outro")
    df["Tipo"] = pd.to_numeric(bruto["tipo"], errors="coerce").map(TIPOS).fillna("Outro")
    df["Categoria"] = bruto["categoria"].fillna("Sem categoria").map(html.unescape)
    cat = df["Categoria"].str.split(" > ")
    df["Subcategoria"] = cat.str[1].fillna(cat.str[0])
    df["Grupos"] = bruto["grupos"].apply(normalizar_grupos)
    df["Grupo técnico"] = df["Grupos"].str.join(" / ")
    df["Técnicos"] = bruto["tecnicos"].apply(normalizar_tecnicos)
    df["Técnico"] = df["Técnicos"].str.join(" / ")
    df["Reaberturas"] = bruto["reaberturas"].fillna(0).astype(int)
    df["CETIZAP (s)"] = pd.to_numeric(bruto["cetizap_seg"].astype(str).str.replace(r"\D", "", regex=True),
                                      errors="coerce")

    # Pesquisa de satisfação: só notas válidas de 1 a 5 (vazio/sem resposta vira NaN)
    nota = pd.to_numeric(bruto["satisfacao"], errors="coerce")
    df["Satisfação"] = nota.where(nota.between(1, 5)).round()

    df["Resolvido"] = df["Status"].isin(STATUS_RESOLVIDOS)
    agora = pd.Timestamp(datetime.now())
    df["Atrasado"] = (~df["Resolvido"]) & df["Prazo SLA"].notna() & (df["Prazo SLA"] < agora)
    # Resolvido no prazo: data real de solução (ou fechamento, se não houver) <= prazo do SLA
    data_sol = df["Solução"].fillna(df["Fechamento"])
    df["SLA no prazo"] = df["Resolvido"] & df["Prazo SLA"].notna() & (data_sol <= df["Prazo SLA"])
    # Fora do prazo: resolvido depois do prazo ou ainda em aberto com prazo vencido
    df["SLA fora do prazo"] = (df["Resolvido"] & df["Prazo SLA"].notna() & (data_sol > df["Prazo SLA"])) \
        | df["Atrasado"]
    # Progresso do SLA para chamados em aberto (tempo decorrido / tempo total do prazo)
    total_prazo = (df["Prazo SLA"] - df["Abertura"]).dt.total_seconds()
    decorrido = (agora - df["Abertura"]).dt.total_seconds()
    df["Progresso SLA (%)"] = (decorrido / total_prazo * 100).clip(0, 100).where(~df["Resolvido"]).round()
    return df


# --------------------------------------------------------------------------- sidebar
try:
    df = carregar()
except Exception as e:  # rede/credenciais
    st.error(f"Não foi possível consultar o banco do GLPI: {e}")
    st.stop()

st.sidebar.header("Fonte de dados")
st.sidebar.caption(f"Banco GLPI · {len(df):,} chamados · atualiza a cada {CACHE_TTL // 60} min".replace(",", "."))
if st.sidebar.button("🔄 Atualizar agora", width="stretch"):
    carregar.clear()
    st.rerun()

st.sidebar.header("Filtros")
dmin, dmax = df["Abertura"].min().date(), df["Abertura"].max().date()
padrao_ini = max(dmin, (pd.Timestamp(dmax) - pd.DateOffset(months=6)).date())
periodo = st.sidebar.date_input("Período (data de abertura)", value=(padrao_ini, dmax),
                                min_value=dmin, max_value=dmax, format="DD/MM/YYYY")
grupos_disp = sorted(df["Grupos"].explode().unique())
grupos = st.sidebar.multiselect("Grupo técnico", grupos_disp, placeholder="Todos os grupos")

if isinstance(periodo, tuple) and len(periodo) == 2:
    ini, fim = periodo
else:  # usuário ainda escolhendo a data final
    ini = fim = periodo[0] if isinstance(periodo, tuple) else periodo

mascara = (df["Abertura"].dt.date >= ini) & (df["Abertura"].dt.date <= fim)
if grupos:  # chamado entra se qualquer um dos grupos atribuídos estiver selecionado
    sel = set(grupos)
    mascara &= df["Grupos"].apply(lambda g: bool(sel.intersection(g)))
f = df[mascara]

# --------------------------------------------------------------------------- cabeçalho
st.title("Indicadores de Desempenho — Chamados")
st.caption(f"Período: {ini:%d/%m/%Y} a {fim:%d/%m/%Y} · "
           f"Grupos: {', '.join(grupos) if grupos else 'todos'} · {len(f):,} chamados".replace(",", "."))

if f.empty:
    st.warning("Nenhum chamado para os filtros selecionados.")
    st.stop()

# --------------------------------------------------------------------------- KPIs
total = len(f)
resolvidos = int(f["Resolvido"].sum())
abertos = total - resolvidos
atrasados = int(f["Atrasado"].sum())
com_prazo = f.loc[f["Resolvido"], "Prazo SLA"].notna().sum()
pct_sla = f["SLA no prazo"].sum() / com_prazo * 100 if com_prazo else None
cz = f["CETIZAP (s)"].dropna()

# Faixa dos KPIs com o mesmo fundo dos gráficos (plotly_dark: rgb(17,17,17)), como o da pesquisa de satisfação
st.html("""<style>
.st-key-kpis_chamados{background:#111111; border:1px solid rgba(250,250,250,0.08);
    border-radius:0.75rem; padding:1rem 1.25rem;}
/* Hairlines entre os indicadores, no meio do espaço entre colunas (gap padrão 1rem), sem ocupar toda a altura */
.st-key-kpis_chamados [data-testid='stColumn']{position:relative;}
.st-key-kpis_chamados [data-testid='stColumn'] + [data-testid='stColumn']::before{content:""; position:absolute;
    left:calc(-0.5rem - 0.5px); top:20%; bottom:20%; width:1px; background:rgba(250,250,250,0.15);}
</style>""")
k = st.container(key="kpis_chamados").columns(6)
k[0].metric("Total de chamados", f"{total:,}".replace(",", "."))
k[1].metric("Resolvidos", f"{resolvidos:,}".replace(",", "."), f"{resolvidos / total * 100:.1f}%",
            delta_color="off")
k[2].metric("Em aberto (backlog)", abertos)
k[3].metric("Em aberto com SLA vencido", atrasados,
            delta=f"{atrasados / abertos * 100:.0f}% do backlog" if abertos else None,
            delta_color="inverse" if atrasados else "off")
k[4].metric("Resolvidos no prazo (SLA)", f"{pct_sla:.1f}%" if pct_sla is not None else "—",
            help="Entre os chamados resolvidos que têm prazo de SLA definido: "
                 "data de solução ≤ prazo do SLA.")
k[5].metric("Tempo médio até a abertura (CETIZAP)", fmt_tempo(cz.mean()),
            f"mediana {fmt_tempo(cz.median())} · {len(cz)} chamados", delta_color="off",
            help="Média da coluna 'Métricas de atendimento CETIZAP - Tempo até a abertura - segundos'. "
                 "Considera só os chamados que têm esse valor preenchido.")

# --------------------------------------------------------------------------- satisfação
notas = f["Satisfação"].dropna().astype(int)
st.markdown("**Pesquisa de satisfação**")
if notas.empty:
    st.caption("Nenhuma avaliação (nota de 1 a 5) nos filtros selecionados.")
else:
    media = notas.mean()
    s1, s2, s3 = st.columns([1, 1.5, 1.5], vertical_alignment="center")
    with s1:
        pct = media / 5 * 100  # preenchimento parcial das estrelas
        st.html(f"""
        <div style="font-family:sans-serif; background:#111111; height:230px; box-sizing:border-box;
                    padding:0 1rem; display:flex; flex-direction:column; justify-content:center; align-items:flex-start">
          <div style="font-size:3rem;font-weight:700;line-height:1">{f"{media:.2f}".replace(".", ",")}
            <span style="font-size:1.2rem;font-weight:400;opacity:.7">/ 5</span></div>
          <div style="position:relative;display:inline-block;font-size:2.4rem;line-height:1.2;letter-spacing:4px">
            <span style="color:#555">★★★★★</span>
            <span style="position:absolute;left:0;top:0;width:{pct:.1f}%;overflow:hidden;white-space:nowrap;
                         color:#f4c542">★★★★★</span>
          </div>
          <div style="opacity:.7;font-size:.9rem">{f"{len(notas):,}".replace(",", ".")} avaliações ·
            {f"{len(notas) / total * 100:.1f}".replace(".", ",")}% dos chamados</div>
        </div>""")
    with s2:
        dist = notas.value_counts().reindex(range(5, 0, -1), fill_value=0).reset_index()
        dist.columns = ["Nota", "Avaliações"]
        dist["Estrelas"] = dist["Nota"].map(lambda n: "★" * n + "☆" * (5 - n))
        dist["%"] = dist["Avaliações"] / dist["Avaliações"].sum() * 100
        fig = px.bar(dist, x="Avaliações", y="Estrelas", orientation="h",
                     text=dist["%"].map(lambda p: f"{p:.1f}%".replace(".", ",")),
                     color_discrete_sequence=["#f4c542"],
                     custom_data=["Nota"])
        fig.update_traces(textposition="outside", cliponaxis=False,
                          hovertemplate="%{customdata[0]} estrela(s): %{x} avaliações<extra></extra>")
        fig.update_yaxes(categoryorder="array", categoryarray=dist["Estrelas"][::-1].tolist(),
                         title=None, tickfont=dict(size=18, color="#f4c542"), automargin=True)
        # Folga à direita da maior barra para o rótulo de % não ser cortado na coluna mais estreita
        fig.update_xaxes(title=None, showgrid=False, range=[0, dist["Avaliações"].max() * 1.35 or 1])
        plot(fig, 230)
    with s3:
        # Chamados com nota ≤ 3: piores notas primeiro, depois os mais recentes; altura igual à do gráfico, com rolagem
        baixas = (f.loc[f["Satisfação"].notna() & (f["Satisfação"] <= 3)]
                  .sort_values(["Satisfação", "Abertura"], ascending=[True, False]))
        st.caption(f"Chamados com nota ≤ 3 ({len(baixas)})")
        if baixas.empty:
            st.caption("Nenhum chamado com nota 3 ou menor.")
        else:
            st.dataframe(
                baixas.assign(ID=baixas["ID"].map(LINK_CHAMADO.format),
                              Nota=baixas["Satisfação"].astype(int).map(lambda n: "★" * n))[["ID", "Título", "Nota"]],
                hide_index=True, width="stretch", height=200,
                column_config={
                    # Larguras mínimas em px (somam menos que a coluna); o Streamlit distribui a sobra
                    # entre as colunas, então a tabela ocupa a largura sem barra de rolagem horizontal.
                    # Títulos longos ficam truncados (texto completo ao passar o mouse / abrir a célula).
                    "ID": st.column_config.LinkColumn(display_text=r"id=(\d+)$", width=60,
                                                      help="Abrir o chamado no GLPI"),
                    "Título": st.column_config.TextColumn(width=160),
                    "Nota": st.column_config.TextColumn("Avaliação", width=60, alignment="center",
                                                          help="Nota da pesquisa de satisfação (1 a 5)"),
                })

st.divider()

# --------------------------------------------------------------------------- detalhes
st.subheader("Chamados")
so_abertos = st.toggle("Mostrar apenas chamados em aberto")
tabela = f[~f["Resolvido"]] if so_abertos else f
st.dataframe(
    tabela.sort_values("Abertura", ascending=False)
    .assign(ID=lambda t: t["ID"].map(LINK_CHAMADO.format))
    [["ID", "Título", "Status", "Progresso SLA (%)", "Atrasado"]],
    hide_index=True,
    width="stretch",
    column_config={
        "ID": st.column_config.LinkColumn(display_text=r"id=(\d+)$", help="Abrir o chamado no GLPI"),
        "Título": st.column_config.TextColumn(width="large"),
        "Progresso SLA (%)": st.column_config.ProgressColumn(
            "Progresso SLA", min_value=0, max_value=100, format="%d%%",
            help="Só para chamados em aberto: tempo decorrido ÷ prazo do SLA"),
        "Atrasado": st.column_config.CheckboxColumn(help="Em aberto com prazo de SLA vencido"),
    },
)
st.download_button("⬇️ Baixar dados filtrados (CSV)",
                   tabela.drop(columns=["Grupos", "Técnicos"]).to_csv(index=False, sep=";")
                   .encode("utf-8-sig"),
                   file_name="chamados_filtrados.csv", mime="text/csv")

st.divider()

# --------------------------------------------------------------------------- rankings
def mostrar_ranking(dados: pd.DataFrame, col_lista: str, rotulo: str, vazio: str, chave: str,
                    min_padrao: int, com_grupo_principal: bool = False):
    """Ranking proporcional: ordena por pontos por chamado (pontuação ÷ chamados), para que
    o volume de chamados não decida sozinho a posição. `col_lista` tem a lista de
    responsáveis de cada chamado; chamado com N responsáveis vale 1/N para cada um
    (nos pontos e na contagem de chamados usada como divisor)."""
    min_chamados = st.number_input(
        "Mínimo de chamados para entrar no ranking", min_value=1, value=min_padrao, step=1,
        key=f"{chave}_min", help="Com poucos chamados a média por chamado é instável "
                                 "(1 chamado bem resolvido já daria a nota máxima).")
    d = dados.copy()
    d[col_lista] = d[col_lista].apply(lambda xs: [x for x in xs if x != vazio])
    d = d[d[col_lista].str.len() > 0]
    d["Qtd"] = d[col_lista].str.len()
    d["Peso"] = 1 / d["Qtd"]
    exp = d.explode(col_lista).rename(columns={col_lista: rotulo})
    if exp.empty:
        st.warning(f"Nenhum chamado com {rotulo.lower()} atribuído nos filtros selecionados.")
        return
    exp["pts_res"] = exp["Peso"] * exp["Resolvido"] * PTS_RESOLVIDO
    exp["pts_sla"] = exp["Peso"] * exp["SLA no prazo"] * PTS_SLA_PRAZO
    exp["pts_fora"] = exp["Peso"] * exp["SLA fora do prazo"] * PTS_SLA_FORA
    exp["Pts"] = exp["pts_res"] + exp["pts_sla"] + exp["pts_fora"]
    agg = {"Pontuação": ("Pts", "sum"), "Chamados": ("ID", "count"),
           "Chamados ponderados": ("Peso", "sum"),
           "Compartilhados": ("Qtd", lambda s: int((s > 1).sum())),
           "Resolvidos": ("Resolvido", "sum"), "SLA no prazo": ("SLA no prazo", "sum"),
           "SLA fora do prazo": ("SLA fora do prazo", "sum"), "Atrasados": ("Atrasado", "sum"),
           "CETIZAP médio (s)": ("CETIZAP (s)", "mean"),
           "pts_res": ("pts_res", "sum"), "pts_sla": ("pts_sla", "sum"), "pts_fora": ("pts_fora", "sum")}
    if com_grupo_principal:  # grupo em que o técnico mais aparece
        exp["Grupo principal"] = exp["Grupos"].str[0]
        agg["Grupo principal"] = ("Grupo principal", lambda s: s.mode().iat[0] if not s.mode().empty else "—")
    rank = exp.groupby(rotulo).agg(**agg).reset_index()
    rank["Taxa de resolução"] = rank["Resolvidos"] / rank["Chamados"] * 100
    # Proporcional: pontos divididos pela quantidade (ponderada) de chamados
    for c in ["Pontuação", "pts_res", "pts_sla", "pts_fora"]:
        rank[c + "_pc"] = rank[c] / rank["Chamados ponderados"]
    rank = rank.rename(columns={"Pontuação_pc": "Pontos por chamado"})
    rank["Tempo médio CETIZAP"] = rank["CETIZAP médio (s)"].apply(fmt_tempo)
    fora = rank[rank["Chamados"] < min_chamados].sort_values("Chamados", ascending=False)
    rank = (rank[rank["Chamados"] >= min_chamados]
            .sort_values(["Pontos por chamado", "Pontuação"], ascending=False).reset_index(drop=True))
    if rank.empty:
        st.warning(f"Nenhum {rotulo.lower()} com pelo menos {min_chamados} chamados nos filtros selecionados.")
        return
    rank.insert(0, "Posição", [("🥇", "🥈", "🥉")[i] if i < 3 else f"{i + 1}º" for i in range(len(rank))])

    col_e, col_f = st.columns([2, 3])
    with col_e:
        top = rank.head(10).iloc[::-1]
        fig = go.Figure()
        fig.add_bar(y=top[rotulo], x=top["pts_res_pc"], name=f"Resolvidos ({PTS_RESOLVIDO:+d})",
                    orientation="h", marker_color=COR_OK)
        fig.add_bar(y=top[rotulo], x=top["pts_sla_pc"], name=f"SLA no prazo ({PTS_SLA_PRAZO:+d})",
                    orientation="h", marker_color=COR_BASE)
        fig.add_bar(y=top[rotulo], x=top["pts_fora_pc"], name=f"SLA fora do prazo ({PTS_SLA_FORA})",
                    orientation="h", marker_color=COR_ALERTA)
        fig.add_scatter(y=top[rotulo], x=top["Pontos por chamado"], mode="markers", name="Saldo",
                        marker=dict(symbol="diamond", size=11, color="white"))
        fig.update_traces(hovertemplate="%{y}<br>%{x:.2f} pts/chamado<extra></extra>")
        fig.update_layout(barmode="relative", xaxis_title="Pontos por chamado (top 10)", yaxis_title=None)
        plot(fig, 460)
    with col_f:
        colunas = ["Posição", rotulo] + (["Grupo principal"] if com_grupo_principal else []) + [
            "Pontos por chamado", "Pontuação", "Chamados", "Compartilhados", "Resolvidos", "Taxa de resolução",
            "SLA no prazo", "SLA fora do prazo", "Atrasados", "Tempo médio CETIZAP"]
        st.dataframe(
            rank[colunas], hide_index=True, width="stretch", height=460, key=chave,
            column_config={
                "Pontos por chamado": st.column_config.ProgressColumn(
                    min_value=float(min(rank["Pontos por chamado"].min(), 0)),
                    max_value=float(PTS_RESOLVIDO + PTS_SLA_PRAZO), format="%.2f",
                    help=f"Pontuação ÷ chamados (critério do ranking). Máximo {PTS_RESOLVIDO + PTS_SLA_PRAZO}: "
                         "todos resolvidos dentro do SLA."),
                "Pontuação": st.column_config.NumberColumn("Pontos totais", format="%.0f",
                                                           help="Soma dos pontos (informativo)"),
                "SLA fora do prazo": st.column_config.NumberColumn(
                    help=f"Resolvidos após o prazo + em aberto com prazo vencido ({PTS_SLA_FORA} pts cada)"),
                "Tempo médio CETIZAP": st.column_config.TextColumn(
                    help="Informativo: tempo médio até a abertura (não entra na pontuação)"),
                "Taxa de resolução": st.column_config.NumberColumn(format="%.1f%%"),
                "Compartilhados": st.column_config.NumberColumn(
                    help=f"Chamados atribuídos a mais de um {rotulo.lower()}"),
                "Atrasados": st.column_config.NumberColumn(help="Em aberto com prazo de SLA vencido"),
                "Grupo principal": st.column_config.TextColumn(
                    help="Grupo técnico mais frequente nos chamados do técnico"),
            },
        )
    if not fora.empty:
        with st.expander(f"{len(fora)} fora do ranking por terem menos de {min_chamados} chamados"):
            st.dataframe(fora[[rotulo, "Chamados", "Pontos por chamado"]], hide_index=True, width="stretch",
                         column_config={"Pontos por chamado": st.column_config.NumberColumn(format="%.2f")})


CRITERIOS = ("**Ranking proporcional:** a posição é dada pelos **pontos por chamado** "
             "(pontuação total ÷ quantidade de chamados). "
             f"Pontuação por chamado: resolvido **+{PTS_RESOLVIDO}** · SLA no prazo **+{PTS_SLA_PRAZO}** · "
             f"SLA fora do prazo **{PTS_SLA_FORA}** (resolvido após o prazo ou em aberto com prazo vencido). "
             "Chamados sem prazo de SLA definido não pontuam no critério de SLA.")

# Ranking de grupos só faz sentido com todos os grupos; com filtro de grupo técnico ele fica oculto
mostrar_rank_grupos = not grupos
nivel = "Grupo técnico"
if mostrar_rank_grupos:
    st.subheader("🏆 Ranking de grupos técnicos")
    nivel = st.segmented_control("Nível de agrupamento", ["Grupo técnico", "Núcleo"], default="Grupo técnico",
                                 help="Núcleo junta os subgrupos (ex.: '10 - NÚCLEO SMED > 03 - …' vira "
                                      "'10 - NÚCLEO SMED').") or "Grupo técnico"

atrib = f[["ID", "Grupos", "Resolvido", "SLA no prazo", "SLA fora do prazo", "Atrasado", "CETIZAP (s)"]].copy()
if nivel == "Núcleo":
    atrib["Grupos"] = atrib["Grupos"].apply(lambda gs: list(dict.fromkeys(nucleo(g) for g in gs)))
atrib["Qtd grupos"] = atrib["Grupos"].str.len()
# Chamado com N grupos: cada grupo recebe 1/N do chamado (e dos pontos)
atrib["Peso"] = 1 / atrib["Qtd grupos"]
if mostrar_rank_grupos:
    st.caption(CRITERIOS + " Chamado atribuído a N grupos rende 1/N dos pontos para cada um; "
               "chamados sem grupo ficam fora.")
    mostrar_ranking(atrib, "Grupos", nivel, "Sem grupo", "rank_grupos", min_padrao=10)
    st.divider()

st.subheader("🏆 Ranking de técnicos")
st.caption(CRITERIOS + " **Só pontuam chamados do tipo Incidente** (requisições ficam fora). "
           "Chamado atribuído a N técnicos rende 1/N dos pontos para cada um; "
           "chamados sem técnico ficam fora. Respeita os filtros de período e grupo técnico.")
incluir_genericas = st.toggle("Incluir contas genéricas (ex.: CTI Chamados)", value=False,
                              help="Contas de serviço/compartilhadas, que não representam um técnico. "
                                   "Lista em CONTAS_GENERICAS no código.")
tec = f.loc[f["Tipo"] == "Incidente",
            ["ID", "Grupos", "Técnicos", "Resolvido", "SLA no prazo", "SLA fora do prazo", "Atrasado",
             "CETIZAP (s)"]].copy()
if not incluir_genericas:
    tec["Técnicos"] = tec["Técnicos"].apply(lambda xs: [x for x in xs if not x.endswith(SUFIXO_GENERICA)])
mostrar_ranking(tec, "Técnicos", "Técnico", "Sem técnico", "rank_tecnicos", min_padrao=20,
                com_grupo_principal=True)

st.divider()

# --------------------------------------------------------------------------- fluxo de criação
st.subheader("Fluxo de criação de chamados")
diario = (f.set_index("Abertura").resample("D").agg(Criados=("ID", "count"),
                                                    Resolvidos=("Resolvido", "sum")).reset_index())
diario["Média móvel 7 dias"] = diario["Criados"].rolling(7, min_periods=1).mean()

fig = go.Figure()
fig.add_bar(x=diario["Abertura"], y=diario["Criados"], name="Criados no dia", marker_color=COR_BASE,
            opacity=0.55, hovertemplate="%{x|%d/%m/%Y}<br>%{y} criados<extra></extra>")
fig.add_scatter(x=diario["Abertura"], y=diario["Média móvel 7 dias"], name="Média móvel 7 dias",
                mode="lines", line=dict(color="#f4a261", width=3),
                hovertemplate="%{x|%d/%m/%Y}<br>média 7d: %{y:.1f}<extra></extra>")
fig.update_layout(xaxis_title=None, yaxis_title="Chamados", hovermode="x unified")
plot(fig, 380)

col_a, col_b = st.columns([3, 2])
with col_a:
    st.markdown("**Criação por dia da semana e hora**")
    dias = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
    mapa = (f.assign(Dia=f["Abertura"].dt.day_of_week.map(dict(enumerate(dias))), Hora=f["Abertura"].dt.hour)
            .pivot_table(index="Dia", columns="Hora", values="ID", aggfunc="count", fill_value=0)
            .reindex(index=dias, columns=range(24), fill_value=0))
    fig = px.imshow(mapa, color_continuous_scale="Blues", aspect="auto",
                    labels=dict(x="Hora do dia", y="", color="Chamados"))
    fig.update_xaxes(dtick=1)
    plot(fig, 320)
with col_b:
    st.markdown("**Distribuição por status**")
    status = f["Status"].value_counts().reset_index()
    fig = px.bar(status, x="count", y="Status", orientation="h", color_discrete_sequence=[COR_BASE],
                 labels={"count": "Chamados", "Status": ""})
    fig.update_yaxes(categoryorder="total ascending")
    plot(fig, 320)

col_c, col_d = st.columns(2)
with col_c:
    st.markdown("**Criados × resolvidos por mês**")
    mensal = (f.assign(Mês=f["Abertura"].dt.to_period("M").dt.to_timestamp(),
                       Situação=f["Resolvido"].map({True: "Resolvido", False: "Em aberto"}))
              .groupby(["Mês", "Situação"]).size().reset_index(name="Chamados"))
    fig = px.bar(mensal, x="Mês", y="Chamados", color="Situação",
                 color_discrete_map={"Resolvido": COR_OK, "Em aberto": COR_ALERTA})
    fig.update_xaxes(dtick="M1", tickformat="%b/%y", title=None)
    plot(fig)
with col_d:
    st.markdown("**Top 10 subcategorias**")
    sub = f["Subcategoria"].value_counts().head(10).reset_index()
    fig = px.bar(sub, x="count", y="Subcategoria", orientation="h", color_discrete_sequence=[COR_OK],
                 labels={"count": "Chamados", "Subcategoria": ""})
    fig.update_yaxes(categoryorder="total ascending")
    plot(fig)

st.markdown("**Top 10 categorias de incidentes**")
incidentes = f.loc[f["Tipo"] == "Incidente"]
if incidentes.empty:
    st.caption("Nenhum incidente nos filtros selecionados.")
else:
    top_inc = incidentes["Subcategoria"].value_counts().head(10).reset_index()
    top_inc["%"] = top_inc["count"] / len(incidentes) * 100
    fig = px.bar(top_inc, x="count", y="Subcategoria", orientation="h", color_discrete_sequence=[COR_ALERTA],
                 text=top_inc["%"].map(lambda p: f"{p:.1f}%".replace(".", ",")),
                 labels={"count": "Incidentes", "Subcategoria": ""})
    fig.update_traces(textposition="outside", cliponaxis=False)
    fig.update_yaxes(categoryorder="total ascending")
    plot(fig, 400)
    st.caption(f"{len(incidentes):,} incidentes no período; % sobre o total de incidentes.".replace(",", "."))

    # ----------------------------------------------------------------------- incidentes ao longo do tempo
    st.markdown("**Incidentes ao longo do período**")
    granul = st.segmented_control("Agrupar por", ["Dia", "Semana", "Mês", "Ano"], default="Semana",
                                  key="granul_incidentes") or "Semana"
    regra = {"Dia": "D", "Semana": "W-MON", "Mês": "MS", "Ano": "YS"}[granul]
    serie = (incidentes.set_index("Abertura").resample(regra, label="left", closed="left")
             .agg(Abertos=("ID", "count")).reset_index())
    janela, unidade = {"Dia": (7, "dias"), "Semana": (4, "semanas"), "Mês": (3, "meses"), "Ano": (2, "anos")}[granul]
    serie["Média móvel"] = serie["Abertos"].rolling(janela, min_periods=1).mean()
    fmt_x = {"Dia": "%d/%m/%Y", "Semana": "semana de %d/%m/%Y", "Mês": "%b/%Y", "Ano": "%Y"}[granul]

    fig = go.Figure()
    fig.add_bar(x=serie["Abertura"], y=serie["Abertos"], name="Incidentes abertos", marker_color=COR_ALERTA,
                opacity=0.6, hovertemplate=f"%{{x|{fmt_x}}}<br>%{{y}} incidentes<extra></extra>")
    fig.add_scatter(x=serie["Abertura"], y=serie["Média móvel"], name=f"Média móvel ({janela} {unidade})",
                    mode="lines", line=dict(color="#f4a261", width=3),
                    hovertemplate="média: %{y:.1f}<extra></extra>")
    fig.update_layout(xaxis_title=None, yaxis_title="Incidentes", hovermode="x unified")
    if granul == "Ano":  # um rótulo por ano no eixo, sem marcas intermediárias de meses
        fig.update_xaxes(dtick="M12", tickformat="%Y")
    plot(fig, 380)
    st.caption("Incidentes contados pela data de abertura. "
               f"{'Semanas começam na segunda-feira. ' if granul == 'Semana' else ''}"
               "A primeira e a última barra podem estar incompletas se o período não cobrir o intervalo inteiro.")

# --------------------------------------------------------------------------- análise do atribuído
st.divider()
st.subheader("Análise da coluna Atribuído - Grupo técnico")
if mostrar_rank_grupos:
    st.caption(f"Nível de agrupamento: **{nivel}** (escolhido no ranking de grupos técnicos).")

exp = atrib.explode("Grupos").rename(columns={"Grupos": nivel})

sem_grupo = int((exp[nivel] == "Sem grupo").sum())
multi = int((atrib["Qtd grupos"] > 1).sum())
a1, a2, a3, a4 = st.columns(4)
a1.metric(f"{'Grupos técnicos' if nivel == 'Grupo técnico' else 'Núcleos'} distintos", exp.loc[exp[nivel] != "Sem grupo", nivel].nunique())
a2.metric("Chamados sem grupo", sem_grupo, f"{sem_grupo / len(f) * 100:.1f}% do total", delta_color="off")
a3.metric("Chamados com 2+ grupos", multi, f"{multi / len(f) * 100:.1f}% do total", delta_color="off")
a4.metric("Máx. de grupos num chamado", int(atrib["Qtd grupos"].max()))

dist = (exp.assign(Atribuição=exp["Qtd grupos"].map(lambda n: "Exclusivo" if n == 1 else "Compartilhado"))
        .groupby([nivel, "Atribuição"]).size().reset_index(name="Chamados"))
fig = px.bar(dist, x="Chamados", y=nivel, color="Atribuição", orientation="h",
             color_discrete_map={"Exclusivo": COR_BASE, "Compartilhado": "#f4a261"},
             category_orders={"Atribuição": ["Exclusivo", "Compartilhado"]})
fig.update_layout(barmode="stack", yaxis_title=None)
fig.update_yaxes(categoryorder="total ascending")
plot(fig, max(320, 28 * dist[nivel].nunique()))
