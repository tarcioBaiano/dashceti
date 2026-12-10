"""Itens compartilhados entre as páginas do painel (logo, estilo e gráficos)."""
import base64
from functools import cache
from pathlib import Path

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

BASE = Path(__file__).parent
LOGO = BASE / "assets" / "logo_ceti.png"
FAVICON = BASE / "assets" / "favicon.png"
BRASAO = BASE / "assets" / "brasao_pmvc.png"
CETI_URL = "https://ceti.pmvc.ba.gov.br/"
GLPI_URL = "https://glpi.pmvc.ba.gov.br"  # glpi_configs.url_base
CACHE_TTL = 600  # segundos até reconsultar o banco

pio.templates.default = "plotly_dark"
COR_OK, COR_ALERTA, COR_BASE = "#2a9d8f", "#e76f51", "#4ea8de"


def aplicar_logo():
    if not LOGO.exists():
        return
    st.logo(str(LOGO), size="large")
    # "large" = 2rem de altura (máximo do st.logo); CSS aumenta para 6.8rem na barra lateral.
    # No cabeçalho (barra lateral recolhida) fica em 4rem para caber na altura da barra superior.
    st.html("""<style>
    img[data-testid='stLogo']{height:4rem !important; max-height:4rem !important; max-width:100% !important;}
    [data-testid='stSidebarHeader']{height:auto !important; min-height:7.3rem; align-items:center;
        justify-content:center; position:relative;}
    /* Logo centralizada; botão de recolher a barra fica no canto, fora do fluxo */
    [data-testid='stSidebarHeader'] > *:has(img){margin:0 auto;}
    [data-testid='stSidebarHeader'] [data-testid='stSidebarCollapseButton']{position:absolute; top:0.5rem; right:0.5rem;}
    [data-testid='stSidebarHeader'] img{height:6.8rem !important; max-height:6.8rem !important;
        max-width:100% !important; object-fit:contain; display:block; margin:0 auto;}
    </style>""")
    # Siglas logo abaixo da logo, centralizadas na barra lateral (fonte 1.1rem reduzida a 80% = 0.88rem)
    st.sidebar.html(f"""<div style="width:100%; margin-top:-2rem; text-align:center;
        color:#9aa0a6; font-weight:400; font-size:0.88rem; letter-spacing:0.08em;">SETP - PMVC</div>""")


@cache
def _imagem_base64(caminho: Path) -> str:
    return base64.b64encode(caminho.read_bytes()).decode()


def rodape_sidebar():
    """Rodapé da barra lateral, depois de todo o conteúdo das páginas: brasão da PMVC e crédito ao CETI."""
    # Brasão (7rem reduzido em 60% = 2.8rem), linha separadora e crédito ao CETI
    brasao = (f'<img src="data:image/png;base64,{_imagem_base64(BRASAO)}" alt="Brasão da PMVC" '
              'style="width:2.8rem; height:auto; display:block; margin:0 auto;">') if BRASAO.exists() else ""
    st.sidebar.html(f"""<div style="margin-top:2rem; text-align:center; font-size:0.75rem; color:#9aa0a6;">
        {brasao}
        <div style="margin-top:0.75rem; padding-top:0.75rem; border-top:1px solid rgba(250,250,250,0.15);">
        <div>Secretaria Especial de Transformação Pública</div>
        <div style="margin-bottom:0.5rem;">Central Estratégica de Tecnologia e Inovação</div>
        Desenvolvido por <a href="{CETI_URL}" target="_blank" rel="noopener"
        style="color:{COR_BASE}; font-weight:700; text-decoration:none;">CETI</a></div></div>""")


def plot(fig: go.Figure, altura: int = 360):
    fig.update_layout(height=altura, margin=dict(l=10, r=10, t=30, b=10),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title=None))
    st.plotly_chart(fig, theme=None, width="stretch")


def fmt_int(n) -> str:
    return f"{int(n):,}".replace(",", ".")
