"""Itens compartilhados entre as páginas do painel (logo, estilo e gráficos)."""
from pathlib import Path

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

BASE = Path(__file__).parent
LOGO = BASE / "assets" / "logo_ceti.png"
GLPI_URL = "https://glpi.pmvc.ba.gov.br"  # glpi_configs.url_base
CACHE_TTL = 600  # segundos até reconsultar o banco

pio.templates.default = "plotly_dark"
COR_OK, COR_ALERTA, COR_BASE = "#2a9d8f", "#e76f51", "#4ea8de"


def aplicar_logo():
    if not LOGO.exists():
        return
    st.logo(str(LOGO), size="large")
    # "large" = 2rem de altura (máximo do st.logo); CSS aumenta para 8rem na barra lateral.
    # No cabeçalho (barra lateral recolhida) fica em 4rem para caber na altura da barra superior.
    st.html("""<style>
    img[data-testid='stLogo']{height:4rem !important; max-height:4rem !important; max-width:100% !important;}
    [data-testid='stSidebarHeader']{height:auto !important; min-height:8.5rem; align-items:center;}
    [data-testid='stSidebarHeader'] img{height:8rem !important; max-height:8rem !important;
        max-width:100% !important; object-fit:contain;}
    </style>""")


def plot(fig: go.Figure, altura: int = 360):
    fig.update_layout(height=altura, margin=dict(l=10, r=10, t=30, b=10),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title=None))
    st.plotly_chart(fig, theme=None, width="stretch")


def fmt_int(n) -> str:
    return f"{int(n):,}".replace(",", ".")
