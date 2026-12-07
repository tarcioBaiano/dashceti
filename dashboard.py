"""Painel CETI - ponto de entrada.

Executar:  streamlit run dashboard.py

Abre por padrão o painel de chamados (app_pages/chamados.py). O inventário de
computadores (app_pages/inventario.py) é aberto pelo botão no topo da barra lateral.
Credenciais do banco GLPI em .streamlit/secrets.toml (seção [connections.glpi]).
"""
import streamlit as st

from comum import aplicar_logo

st.set_page_config(page_title="Painel CETI", page_icon="📊", layout="wide")
aplicar_logo()

pg_chamados = st.Page("app_pages/chamados.py", title="Indicadores de desempenho", icon=":material/monitoring:",
                      default=True,
                      help="Chamados do GLPI: indicadores, SLA, satisfação e rankings de grupos e técnicos.")
pg_inventario = st.Page("app_pages/inventario.py", title="Inventário de ativos", icon=":material/computer:",
                        url_path="inventario",
                        help="Computadores do GLPI por fabricante, tipo, sistema operacional, local e processador.")

# Navegação escondida: a troca de página é feita pelo botão abaixo
pagina = st.navigation([pg_chamados, pg_inventario], position="hidden")

# Botão no topo da barra lateral, acima de "Fonte de dados"
destino = pg_inventario if pagina.url_path != "inventario" else pg_chamados
if st.sidebar.button(destino.title, icon=destino.icon, width="stretch", type="primary"):
    st.switch_page(destino)

pagina.run()
