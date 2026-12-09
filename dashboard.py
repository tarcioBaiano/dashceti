"""Painel CETI - ponto de entrada.

Executar:  streamlit run dashboard.py

Abre por padrão o painel de chamados (app_pages/chamados.py). O inventário de
computadores (app_pages/inventario.py) é aberto pelo botão no topo da barra lateral.
Credenciais do banco GLPI em .streamlit/secrets.toml (seção [connections.glpi]).
"""
import streamlit as st

from comum import FAVICON, aplicar_logo, rodape_sidebar

st.set_page_config(page_title="Painel CETI", page_icon=str(FAVICON), layout="wide")
aplicar_logo()

pg_chamados = st.Page("app_pages/chamados.py", title="Indicadores de desempenho", icon=":material/monitoring:",
                      default=True,
                      help="Chamados do GLPI: indicadores, SLA, satisfação e rankings de grupos e técnicos.")
pg_inventario = st.Page("app_pages/inventario.py", title="Inventário de ativos", icon=":material/computer:",
                        url_path="inventario",
                        help="Computadores do GLPI por fabricante, tipo, sistema operacional, local e processador.")

# Navegação escondida: a troca de página é feita pelo botão abaixo
pagina = st.navigation([pg_chamados, pg_inventario], position="hidden")
# O ícone de cada st.Page substituiria o favicon; reaplica o logo do CETI em todas as páginas
st.set_page_config(page_icon=str(FAVICON))

# Botão no topo da barra lateral, acima de "Fonte de dados"
destino = pg_inventario if pagina.url_path != "inventario" else pg_chamados
if st.sidebar.button(destino.title, icon=destino.icon, width="stretch", type="primary"):
    st.switch_page(destino)

try:
    pagina.run()
finally:
    rodape_sidebar()  # no finally para aparecer mesmo se a página parar com st.stop()
