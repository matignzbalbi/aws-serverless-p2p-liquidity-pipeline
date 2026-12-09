"""Generate and render Light & Dark AWS Serverless Architecture diagrams (HTML/SVG -> 2x PNG).

Usage:
    python scripts/render_architecture_diagrams.py

Update the METRICS_24H dict below once the 24-hour AWS report is ready, then re-run
this script to regenerate both high-resolution (3200x2000) PNG diagrams in seconds.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = PROJECT_ROOT / "docs" / "diagrams"

# ---------------------------------------------------------------------------
# Editable 24-hour metrics (update once 24h report is complete and re-run)
# ---------------------------------------------------------------------------
METRICS_24H = {
    "runs_value": "[96 / 96]",
    "runs_sub": "Corridas OK cada 15 min • 0 errores",
    "records_value": "[XX.XXX]",
    "records_sub": "Anuncios P2P + cotizaciones exchanges",
    "storage_value": "[XX.X MB]",
    "storage_sub": "raw/ JSON + processed/ Parquet Snappy",
    "cost_value": "< USD 0.20",
    "cost_sub": "Lambda Always Free + $0 Glue Crawlers",
    "footer_right": "Valores entre [ ] listos para completar con el reporte real de 24hs",
}


@dataclass(frozen=True)
class Theme:
    name: str
    bg_page: str
    dot_color: str
    bg_glow: str
    text_primary: str
    text_secondary: str
    text_muted: str
    card_bg: str
    card_shadow: str
    aws_bg: str
    aws_border: str
    aws_label_bg: str
    external_border: str
    external_tint: str
    orange_accent: str
    orange_bg: str
    orange_border: str
    green_accent: str
    green_bg: str
    green_border: str
    green_sub_bg: str
    purple_accent: str
    purple_bg: str
    purple_border: str
    blue_accent: str
    blue_bg: str
    blue_border: str
    amber_text: str
    amber_bg: str
    amber_border: str
    red_text: str
    red_bg: str
    red_border: str
    arrow_solid: str
    arrow_dashed: str
    arrow_label_bg: str
    arrow_label_border: str
    arrow_label_text: str
    kpi_bg: str
    kpi_border: str
    kpi_cost_accent: str
    pill_neutral_bg: str
    pill_neutral_border: str
    pill_neutral_text: str


LIGHT_THEME = Theme(
    name="light",
    bg_page="#F8FAFC",
    dot_color="#CBD5E1",
    bg_glow="none",
    text_primary="#0F172A",
    text_secondary="#334155",
    text_muted="#64748B",
    card_bg="#FFFFFF",
    card_shadow="0 4px 16px rgba(15, 23, 42, 0.06), 0 1px 3px rgba(15, 23, 42, 0.04)",
    aws_bg="rgba(255, 255, 255, 0.72)",
    aws_border="#94A3B8",
    aws_label_bg="#0F172A",
    external_border="#94A3B8",
    external_tint="#F1F5F9",
    orange_accent="#EA580C",
    orange_bg="#FFF7ED",
    orange_border="#FB923C",
    green_accent="#15803D",
    green_bg="#F0FDF4",
    green_border="#4ADE80",
    green_sub_bg="#FFFFFF",
    purple_accent="#6D28D9",
    purple_bg="#F5F3FF",
    purple_border="#A78BFA",
    blue_accent="#1D4ED8",
    blue_bg="#EFF6FF",
    blue_border="#60A5FA",
    amber_text="#B45309",
    amber_bg="#FEF3C7",
    amber_border="#F59E0B",
    red_text="#BE123C",
    red_bg="#FFE4E6",
    red_border="#FDA4AF",
    arrow_solid="#334155",
    arrow_dashed="#64748B",
    arrow_label_bg="#FFFFFF",
    arrow_label_border="#CBD5E1",
    arrow_label_text="#334155",
    kpi_bg="#FFFFFF",
    kpi_border="#E2E8F0",
    kpi_cost_accent="#15803D",
    pill_neutral_bg="#F1F5F9",
    pill_neutral_border="#CBD5E1",
    pill_neutral_text="#334155",
)

DARK_THEME = Theme(
    name="dark",
    bg_page="#090E1A",
    dot_color="rgba(148, 163, 184, 0.16)",
    bg_glow=(
        "radial-gradient(ellipse 680px 420px at 42% 38%, rgba(249, 115, 22, 0.09), transparent 70%), "
        "radial-gradient(ellipse 620px 420px at 84% 55%, rgba(139, 92, 246, 0.11), transparent 70%), "
        "radial-gradient(ellipse 520px 380px at 62% 52%, rgba(16, 185, 129, 0.07), transparent 70%)"
    ),
    text_primary="#F8FAFC",
    text_secondary="#CBD5E1",
    text_muted="#94A3B8",
    card_bg="#111827",
    card_shadow="0 10px 30px rgba(0, 0, 0, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.05)",
    aws_bg="rgba(15, 23, 42, 0.62)",
    aws_border="#334155",
    aws_label_bg="#1E293B",
    external_border="#475569",
    external_tint="rgba(51, 65, 85, 0.35)",
    orange_accent="#FB923C",
    orange_bg="rgba(249, 115, 22, 0.12)",
    orange_border="rgba(251, 146, 60, 0.55)",
    green_accent="#34D399",
    green_bg="rgba(16, 185, 129, 0.09)",
    green_border="rgba(52, 211, 153, 0.50)",
    green_sub_bg="#0C1425",
    purple_accent="#A78BFA",
    purple_bg="rgba(139, 92, 246, 0.12)",
    purple_border="rgba(167, 139, 250, 0.55)",
    blue_accent="#38BDF8",
    blue_bg="rgba(14, 165, 233, 0.12)",
    blue_border="rgba(56, 189, 248, 0.50)",
    amber_text="#FCD34D",
    amber_bg="rgba(245, 158, 11, 0.14)",
    amber_border="rgba(251, 191, 36, 0.45)",
    red_text="#FDA4AF",
    red_bg="rgba(244, 63, 94, 0.14)",
    red_border="rgba(251, 113, 133, 0.45)",
    arrow_solid="#CBD5E1",
    arrow_dashed="#64748B",
    arrow_label_bg="#0F172A",
    arrow_label_border="#334155",
    arrow_label_text="#E2E8F0",
    kpi_bg="#111827",
    kpi_border="#1E293B",
    kpi_cost_accent="#34D399",
    pill_neutral_bg="#1E293B",
    pill_neutral_border="#334155",
    pill_neutral_text="#E2E8F0",
)


def build_html(t: Theme, m: dict[str, str]) -> str:
    aws_label_text = "#F8FAFC"
    bg_layers = (
        f"radial-gradient({t.dot_color} 1.2px, transparent 1.2px)"
        if t.bg_glow == "none"
        else f"radial-gradient({t.dot_color} 1.2px, transparent 1.2px), {t.bg_glow}"
    )
    bg_sizes = "22px 22px" if t.bg_glow == "none" else "22px 22px, 100% 100%, 100% 100%, 100% 100%"

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=1600, initial-scale=1.0" />
<title>AWS Serverless Architecture ({t.name})</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet" />
<style>
  * {{
    box-sizing: border-box;
    margin: 0;
    padding: 0;
  }}

  html, body {{
    width: 1600px;
    height: 1000px;
    overflow: hidden;
    background-color: {t.bg_page};
    background-image: {bg_layers};
    background-size: {bg_sizes};
    font-family: 'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif;
    color: {t.text_primary};
    -webkit-font-smoothing: antialiased;
  }}

  .canvas {{
    position: relative;
    width: 1600px;
    height: 1000px;
  }}

  .mono {{
    font-family: 'JetBrains Mono', 'Cascadia Code', 'Consolas', monospace;
  }}

  /* ---------------- HEADER ---------------- */
  .header {{
    position: absolute;
    top: 28px;
    left: 48px;
    right: 48px;
    height: 92px;
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
  }}

  .eyebrow {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 11.5px;
    font-weight: 700;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: {t.orange_accent};
    margin-bottom: 6px;
  }}

  .eyebrow-dot {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: {t.orange_accent};
    box-shadow: 0 0 0 3px {t.orange_bg};
  }}

  .title {{
    font-size: 31px;
    font-weight: 800;
    letter-spacing: -0.025em;
    line-height: 1.15;
    color: {t.text_primary};
  }}

  .subtitle {{
    margin-top: 6px;
    font-size: 15px;
    font-weight: 500;
    color: {t.text_muted};
  }}

  .header-badges {{
    display: flex;
    gap: 10px;
    padding-top: 12px;
  }}

  .h-badge {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 8px 14px;
    border-radius: 999px;
    font-size: 13px;
    font-weight: 600;
    border: 1.5px solid {t.pill_neutral_border};
    background: {t.card_bg};
    color: {t.text_primary};
    box-shadow: {t.card_shadow};
  }}

  .h-badge.region {{
    border-color: {t.red_border};
    background: {t.red_bg};
    color: {t.red_text};
  }}

  .h-badge.iac {{
    border-color: {t.purple_border};
    background: {t.purple_bg};
    color: {t.purple_accent};
  }}

  /* ---------------- SECTION LABELS ---------------- */
  .zone-label {{
    position: absolute;
    font-size: 11.5px;
    font-weight: 700;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    color: {t.text_muted};
  }}

  /* ---------------- AWS CONTAINER ---------------- */
  .aws-container {{
    position: absolute;
    left: 356px;
    top: 138px;
    width: 1196px;
    height: 652px;
    border-radius: 20px;
    border: 2px dashed {t.aws_border};
    background: {t.aws_bg};
  }}

  .aws-header {{
    position: absolute;
    top: -17px;
    left: 24px;
    display: inline-flex;
    align-items: center;
    gap: 10px;
    padding: 6px 16px;
    border-radius: 10px;
    background: {t.aws_label_bg};
    color: {aws_label_text};
    font-size: 13.5px;
    font-weight: 700;
    letter-spacing: 0.01em;
    border: 1px solid {t.aws_border};
  }}

  .aws-header .tag {{
    color: #FB923C;
    font-weight: 700;
  }}

  .aws-guardrails {{
    position: absolute;
    top: 14px;
    right: 22px;
    display: flex;
    gap: 10px;
  }}

  .guard-pill {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 5px 11px;
    border-radius: 8px;
    font-size: 11.5px;
    font-weight: 600;
    border: 1px solid {t.pill_neutral_border};
    background: {t.pill_neutral_bg};
    color: {t.pill_neutral_text};
  }}

  .guard-pill.red {{
    background: {t.red_bg};
    border-color: {t.red_border};
    color: {t.red_text};
  }}

  .guard-pill.amber {{
    background: {t.amber_bg};
    border-color: {t.amber_border};
    color: {t.amber_text};
  }}

  .aws-footer-bar {{
    position: absolute;
    left: 22px;
    right: 22px;
    bottom: 14px;
    height: 40px;
    border-radius: 10px;
    background: {t.pill_neutral_bg};
    border: 1px solid {t.pill_neutral_border};
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 16px;
    font-size: 12px;
    color: {t.text_secondary};
  }}

  .legend {{
    display: flex;
    align-items: center;
    gap: 18px;
    font-weight: 600;
  }}

  .legend-item {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
  }}

  .line-sample {{
    width: 22px;
    height: 0;
    border-top: 2.5px solid {t.arrow_solid};
  }}

  .line-sample.dashed {{
    border-top: 2.5px dashed {t.arrow_dashed};
  }}

  .tf-files {{
    font-size: 11.5px;
    color: {t.text_muted};
  }}

  .tf-files strong {{
    color: {t.purple_accent};
    font-weight: 700;
  }}

  /* ---------------- NODES / CARDS ---------------- */
  .node {{
    position: absolute;
    border-radius: 14px;
    background: {t.card_bg};
    border: 1.8px solid {t.external_border};
    box-shadow: {t.card_shadow};
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    justify-content: flex-start;
  }}

  .node.orange {{ border-color: {t.orange_border}; }}
  .node.green  {{ border-color: {t.green_border}; background: {t.green_bg}; }}
  .node.purple {{ border-color: {t.purple_border}; }}
  .node.blue   {{ border-color: {t.blue_border}; }}
  .node.note   {{
    border-style: dashed;
    border-color: {t.amber_border};
    background: {t.amber_bg};
    box-shadow: none;
  }}

  .node-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 8px;
  }}

  .node-title-wrap {{
    display: flex;
    align-items: center;
    gap: 9px;
  }}

  .icon-box {{
    width: 30px;
    height: 30px;
    border-radius: 8px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }}

  .icon-box.neutral {{ background: {t.external_tint}; color: {t.text_primary}; }}
  .icon-box.orange  {{ background: {t.orange_bg}; color: {t.orange_accent}; }}
  .icon-box.green   {{ background: {t.card_bg}; color: {t.green_accent}; border: 1px solid {t.green_border}; }}
  .icon-box.purple  {{ background: {t.purple_bg}; color: {t.purple_accent}; }}
  .icon-box.blue    {{ background: {t.blue_bg}; color: {t.blue_accent}; }}

  .node-title {{
    font-size: 15.5px;
    font-weight: 700;
    letter-spacing: -0.01em;
    color: {t.text_primary};
    line-height: 1.2;
  }}

  .pill {{
    font-size: 11px;
    font-weight: 700;
    padding: 3px 8px;
    border-radius: 6px;
    white-space: nowrap;
  }}

  .pill.neutral {{ background: {t.pill_neutral_bg}; color: {t.pill_neutral_text}; border: 1px solid {t.pill_neutral_border}; }}
  .pill.orange  {{ background: {t.orange_bg}; color: {t.orange_accent}; border: 1px solid {t.orange_border}; }}
  .pill.green   {{ background: {t.green_bg}; color: {t.green_accent}; border: 1px solid {t.green_border}; }}
  .pill.purple  {{ background: {t.purple_bg}; color: {t.purple_accent}; border: 1px solid {t.purple_border}; }}
  .pill.blue    {{ background: {t.blue_bg}; color: {t.blue_accent}; border: 1px solid {t.blue_border}; }}

  .node-list {{
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 5px;
    font-size: 12.8px;
    line-height: 1.35;
    color: {t.text_secondary};
  }}

  .node-list li {{
    display: flex;
    align-items: baseline;
    gap: 7px;
  }}

  .bullet {{
    font-weight: 800;
    color: {t.text_muted};
  }}
  .node.orange .bullet {{ color: {t.orange_accent}; }}
  .node.purple .bullet {{ color: {t.purple_accent}; }}
  .node.blue   .bullet {{ color: {t.blue_accent}; }}

  .inline-callout {{
    margin-top: auto;
    padding: 7px 10px;
    border-radius: 9px;
    font-size: 11.8px;
    font-weight: 600;
    line-height: 1.3;
    display: flex;
    align-items: center;
    gap: 7px;
  }}

  .inline-callout.blue {{
    background: {t.blue_bg};
    border: 1px solid {t.blue_border};
    color: {t.blue_accent};
  }}

  .inline-callout.amber {{
    background: {t.amber_bg};
    border: 1px solid {t.amber_border};
    color: {t.amber_text};
  }}

  .inline-callout.red {{
    background: {t.red_bg};
    border: 1px solid {t.red_border};
    color: {t.red_text};
  }}

  /* ---------------- S3 SUB-CARDS ---------------- */
  .s3-sec-row {{
    display: flex;
    gap: 8px;
    margin-bottom: 12px;
  }}

  .s3-sec-tag {{
    font-size: 11px;
    font-weight: 600;
    padding: 3px 8px;
    border-radius: 6px;
    background: {t.green_sub_bg};
    border: 1px solid {t.green_border};
    color: {t.green_accent};
  }}

  .s3-layer {{
    border-radius: 11px;
    background: {t.green_sub_bg};
    border: 1.5px solid {t.green_border};
    padding: 12px 13px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }}

  .s3-layer + .s3-layer {{
    margin-top: 14px;
  }}

  .s3-layer-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
  }}

  .s3-layer-name {{
    font-size: 13.5px;
    font-weight: 700;
    color: {t.green_accent};
  }}

  .s3-path {{
    font-size: 10px;
    color: {t.text_primary};
    background: {t.pill_neutral_bg};
    padding: 4.5px 7px;
    border-radius: 6px;
    border: 1px solid {t.pill_neutral_border};
    white-space: nowrap;
    overflow: hidden;
  }}

  .s3-desc {{
    font-size: 12.2px;
    line-height: 1.38;
    color: {t.text_secondary};
  }}

  .s3-bottom-note {{
    margin-top: auto;
    padding-top: 8px;
    font-size: 10.6px;
    font-weight: 600;
    color: {t.green_accent};
    text-align: center;
    white-space: nowrap;
  }}

  /* ---------------- KPI BAR (24 HOURS) ---------------- */
  .kpi-strip {{
    position: absolute;
    left: 48px;
    right: 48px;
    top: 814px;
    height: 130px;
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 18px;
  }}

  .kpi-card {{
    border-radius: 14px;
    background: {t.kpi_bg};
    border: 1.6px solid {t.kpi_border};
    box-shadow: {t.card_shadow};
    padding: 15px 20px;
    display: flex;
    flex-direction: column;
    justify-content: center;
    position: relative;
    overflow: hidden;
  }}

  .kpi-card::before {{
    content: "";
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    height: 3.5px;
    background: {t.orange_accent};
  }}

  .kpi-card.k2::before {{ background: {t.blue_accent}; }}
  .kpi-card.k3::before {{ background: {t.purple_accent}; }}
  .kpi-card.k4::before {{ background: {t.kpi_cost_accent}; }}

  .kpi-label {{
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.09em;
    text-transform: uppercase;
    color: {t.text_muted};
    margin-bottom: 5px;
  }}

  .kpi-value {{
    font-size: 29px;
    font-weight: 800;
    letter-spacing: -0.02em;
    color: {t.text_primary};
    line-height: 1.1;
  }}

  .kpi-card.k4 .kpi-value {{
    color: {t.kpi_cost_accent};
  }}

  .kpi-sub {{
    margin-top: 6px;
    font-size: 12.5px;
    font-weight: 500;
    color: {t.text_secondary};
  }}

  /* ---------------- FOOTER ---------------- */
  .footer {{
    position: absolute;
    left: 48px;
    right: 48px;
    bottom: 18px;
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    font-weight: 500;
    color: {t.text_muted};
  }}

  /* ---------------- SVG OVERLAY ---------------- */
  .arrows-layer {{
    position: absolute;
    inset: 0;
    width: 1600px;
    height: 1000px;
    pointer-events: none;
    z-index: 10;
  }}

  .edge-pill {{
    position: absolute;
    z-index: 12;
    transform: translate(-50%, -50%);
    padding: 2.5px 8px;
    border-radius: 999px;
    font-size: 10.5px;
    font-weight: 700;
    background: {t.arrow_label_bg};
    border: 1px solid {t.arrow_label_border};
    color: {t.arrow_label_text};
    white-space: nowrap;
  }}
</style>
</head>
<body>
<div class="canvas">

  <!-- HEADER -->
  <header class="header">
    <div>
      <div class="eyebrow mono"><span class="eyebrow-dot"></span>AWS Serverless Data Engineering</div>
      <h1 class="title">Serverless Data Lake en AWS — Liquidez y Spreads USDT/ARS</h1>
      <p class="subtitle">Pipeline automatizado cada 15 min • Arquitectura orientada a FinOps, Calidad de Datos e IaC (DEA-C01)</p>
    </div>
    <div class="header-badges">
      <div class="h-badge iac mono">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
        100% Terraform
      </div>
      <div class="h-badge region mono">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
        sa-east-1 (São Paulo)
      </div>
    </div>
  </header>

  <!-- LEFT ZONE: EXTERNAL SOURCES -->
  <div class="zone-label mono" style="left: 50px; top: 222px;">Fuentes Externas (APIs)</div>

  <!-- Node: Binance P2P -->
  <div class="node" style="left: 48px; top: 252px; width: 266px; height: 136px;">
    <div class="node-head">
      <div class="node-title-wrap">
        <span class="icon-box neutral">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/></svg>
        </span>
        <span class="node-title">Binance P2P</span>
      </div>
      <span class="pill neutral mono">POST</span>
    </div>
    <ul class="node-list">
      <li><span class="bullet">›</span><span>Orderbook real <strong>USDT/ARS</strong></span></li>
      <li><span class="bullet">›</span><span>Top 100 BUY + Top 100 SELL</span></li>
      <li><span class="bullet">›</span><span>Flag <span class="mono">is_promoted</span> + pagos</span></li>
    </ul>
  </div>

  <!-- Node: CriptoYa -->
  <div class="node" style="left: 48px; top: 432px; width: 266px; height: 136px;">
    <div class="node-head">
      <div class="node-title-wrap">
        <span class="icon-box neutral">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>
        </span>
        <span class="node-title">CriptoYa API</span>
      </div>
      <span class="pill neutral mono">GET</span>
    </div>
    <ul class="node-list">
      <li><span class="bullet">›</span><span><strong>36 exchanges</strong> locales + Spot</span></li>
      <li><span class="bullet">›</span><span>Spreads netos + brechas P2P</span></li>
      <li><span class="bullet">›</span><span>Validación <span class="mono">ask/bid &gt; 0</span></span></li>
    </ul>
  </div>

  <!-- Resilience Note -->
  <div class="node note" style="left: 48px; top: 604px; width: 266px; height: 102px; padding: 12px 14px;">
    <div style="font-size: 12px; font-weight: 700; color: {t.amber_text}; margin-bottom: 5px; display:flex; align-items:center; gap:6px;">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
      Tolerancia a fallos parciales
    </div>
    <p style="font-size: 11.6px; line-height: 1.4; color: {t.text_secondary};">
      Fuentes aisladas con backoff: si una API falla, la otra igual persiste (<span class="mono" style="font-size:10.5px;">PARTIAL_SUCCESS</span>).
    </p>
  </div>

  <!-- RIGHT ZONE: AWS CLOUD CONTAINER -->
  <section class="aws-container">
    <div class="aws-header mono">
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#FB923C" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"/></svg>
      <span>AWS Cloud</span>
      <span style="opacity:0.45;">|</span>
      <span class="tag">sa-east-1</span>
    </div>

    <div class="aws-guardrails">
      <div class="guard-pill red">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3"><circle cx="12" cy="12" r="10"/><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/></svg>
        Terraform bloquea <span class="mono">us-*</span> (evita HTTP 451)
      </div>
      <div class="guard-pill amber">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3"><path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>
        AWS Budgets + Billing Alarm (USD 2)
      </div>
    </div>

    <div class="aws-footer-bar">
      <div class="legend">
        <span class="legend-item"><span class="line-sample"></span>Flujo de datos / ejecución</span>
        <span class="legend-item"><span class="line-sample dashed"></span>Metadatos / logs / schema-on-read</span>
      </div>
      <div class="tf-files mono">
        <strong>IaC:</strong> s3.tf • iam.tf • lambda.tf • glue_athena.tf • eventbridge.tf
      </div>
    </div>
  </section>

  <!-- AWS COL 1: EventBridge -->
  <div class="node orange" style="left: 392px; top: 194px; width: 320px; height: 100px;">
    <div class="node-head">
      <div class="node-title-wrap">
        <span class="icon-box orange">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
        </span>
        <span class="node-title">Amazon EventBridge</span>
      </div>
      <span class="pill orange mono">15 min</span>
    </div>
    <ul class="node-list">
      <li><span class="bullet">›</span><span>Schedule <span class="mono" style="font-size:11.5px;">rate(15 minutes)</span> + kill-switch</span></li>
      <li><span class="bullet">›</span><span>Resource-based policy acotada a Lambda</span></li>
    </ul>
  </div>

  <!-- AWS COL 1: AWS Lambda -->
  <div class="node orange" style="left: 392px; top: 344px; width: 320px; height: 214px;">
    <div class="node-head">
      <div class="node-title-wrap">
        <span class="icon-box orange">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
        </span>
        <span class="node-title">AWS Lambda</span>
      </div>
      <span class="pill orange mono">Python 3.12</span>
    </div>
    <ul class="node-list">
      <li><span class="bullet">›</span><span>Layer oficial <span class="mono" style="font-size:11.5px;">AWSSDKPandas</span> (pyarrow)</span></li>
      <li><span class="bullet">›</span><span>Contratos <strong>Pydantic</strong> + schema drift</span></li>
      <li><span class="bullet">›</span><span>Parquet <strong>in-memory</strong> (sin usar <span class="mono" style="font-size:11.5px;">/tmp</span>)</span></li>
      <li><span class="bullet">›</span><span>Zip Linux x86_64 liviano (<span class="mono" style="font-size:11.5px;">3.47 MB</span>)</span></li>
    </ul>
    <div class="inline-callout blue">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
      <span>IAM mínimo privilegio: solo <span class="mono" style="font-size:10.8px;">s3:PutObject</span></span>
    </div>
  </div>

  <!-- AWS COL 1: CloudWatch Logs -->
  <div class="node blue" style="left: 392px; top: 612px; width: 320px; height: 94px;">
    <div class="node-head">
      <div class="node-title-wrap">
        <span class="icon-box blue">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
        </span>
        <span class="node-title">CloudWatch Logs</span>
      </div>
      <span class="pill blue mono">14d TTL</span>
    </div>
    <ul class="node-list">
      <li><span class="bullet">›</span><span>Logs estructurados en <strong>JSON</strong> (Logs Insights)</span></li>
      <li><span class="bullet">›</span><span>Retención explícita de 14 días (FinOps)</span></li>
    </ul>
  </div>

  <!-- AWS COL 2: Amazon S3 Data Lake -->
  <div class="node green" style="left: 786px; top: 194px; width: 344px; height: 512px;">
    <div class="node-head" style="margin-bottom: 10px;">
      <div class="node-title-wrap">
        <span class="icon-box green">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/></svg>
        </span>
        <span class="node-title">Amazon S3 Data Lake</span>
      </div>
      <span class="pill green mono">2 Capas</span>
    </div>

    <div class="s3-sec-row mono">
      <span class="s3-sec-tag">Block Public Access</span>
      <span class="s3-sec-tag">SSE-S3 AES256</span>
    </div>

    <!-- S3 Sub-card: raw/ -->
    <div class="s3-layer" style="height: 170px;">
      <div class="s3-layer-top">
        <span class="s3-layer-name mono">1. raw/ (JSON inmutable)</span>
        <span class="pill neutral mono">TTL 90d</span>
      </div>
      <div class="s3-path mono">raw/source=*/year=YYYY/month=MM/day=DD/</div>
      <p class="s3-desc">
        Respaldo exacto por corrida (<span class="mono" style="font-size:11px;">run_id</span>). Permite <strong>reprocesar el histórico</strong> sin volver a consultar APIs ante un <em>schema drift</em>.
      </p>
    </div>

    <!-- S3 Sub-card: processed/ -->
    <div class="s3-layer" style="height: 186px;">
      <div class="s3-layer-top">
        <span class="s3-layer-name mono">2. processed/ (Parquet)</span>
        <span class="pill green mono">Snappy</span>
      </div>
      <div class="s3-path mono">processed/dataset=*/year=YYYY/month=MM/day=DD/</div>
      <p class="s3-desc">
        Schemas PyArrow explícitos (UTC) listos para analítica columnar:
        <strong>p2p_orderbook</strong> (40 cols) y <strong>exchange_quotes</strong> (26 cols).
      </p>
    </div>

    <div class="s3-bottom-note mono">
      Lifecycle: athena-results/ TTL 7d • multipart 7d
    </div>
  </div>

  <!-- AWS COL 3: AWS Glue Data Catalog -->
  <div class="node purple" style="left: 1204px; top: 194px; width: 318px; height: 214px;">
    <div class="node-head">
      <div class="node-title-wrap">
        <span class="icon-box purple">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>
        </span>
        <span class="node-title">Glue Data Catalog</span>
      </div>
      <span class="pill purple mono">Metastore</span>
    </div>
    <ul class="node-list">
      <li><span class="bullet">›</span><span>Tablas externas declaradas en <strong>Terraform</strong></span></li>
      <li><span class="bullet">›</span><span><strong>Partition Projection</strong> (<span class="mono" style="font-size:11.2px;">year/month/day</span>)</span></li>
      <li><span class="bullet">›</span><span>Sin <span class="mono" style="font-size:11.2px;">MSCK REPAIR TABLE</span> manual</span></li>
    </ul>
    <div class="inline-callout amber">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3"><circle cx="12" cy="12" r="10"/><path d="M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8"/><path d="M12 18V6"/></svg>
      <span><strong>$0 en Glue Crawlers</strong> (en memoria)</span>
    </div>
  </div>

  <!-- AWS COL 3: Amazon Athena -->
  <div class="node purple" style="left: 1204px; top: 472px; width: 318px; height: 234px;">
    <div class="node-head">
      <div class="node-title-wrap">
        <span class="icon-box purple">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        </span>
        <span class="node-title">Amazon Athena</span>
      </div>
      <span class="pill purple mono">SQL</span>
    </div>
    <ul class="node-list">
      <li><span class="bullet">›</span><span>Motor <strong>Trino/Presto</strong> 100% serverless</span></li>
      <li><span class="bullet">›</span><span>Escaneo columnar directo sobre Parquet</span></li>
      <li><span class="bullet">›</span><span><span class="mono" style="font-size:11px;">UNNEST(payment_methods)</span> + spreads</span></li>
      <li><span class="bullet">›</span><span>Resultados encriptados (SSE-S3)</span></li>
    </ul>
    <div class="inline-callout red">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
      <span>Guardrail FinOps: <strong>máx. 100 MB / query</strong></span>
    </div>
  </div>

  <!-- SVG ARROWS LAYER (ZERO CROSSINGS) -->
  <svg class="arrows-layer" viewBox="0 0 1600 1000" fill="none" xmlns="http://www.w3.org/2000/svg">
    <defs>
      <marker id="arrow-solid" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 1 1.5 L 9 5 L 1 8.5 z" fill="{t.arrow_solid}" />
      </marker>
      <marker id="arrow-dashed" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 1 1.5 L 9 5 L 1 8.5 z" fill="{t.arrow_dashed}" />
      </marker>
    </defs>

    <!-- 1. Binance P2P (314, 320) -> Lambda (392, 412) -->
    <path d="M 314 320 L 348 320 Q 358 320 358 330 L 358 402 Q 358 412 368 412 L 389 412"
          stroke="{t.arrow_solid}" stroke-width="2.3" stroke-linecap="round" marker-end="url(#arrow-solid)" />

    <!-- 2. CriptoYa (314, 500) -> Lambda (392, 486) -->
    <path d="M 314 500 L 348 500 Q 358 500 358 493 L 358 493 Q 358 486 368 486 L 389 486"
          stroke="{t.arrow_solid}" stroke-width="2.3" stroke-linecap="round" marker-end="url(#arrow-solid)" />

    <!-- 3. EventBridge (552, 294) -> Lambda (552, 344) -->
    <path d="M 552 294 L 552 340"
          stroke="{t.arrow_solid}" stroke-width="2.3" marker-end="url(#arrow-solid)" />

    <!-- 4. Lambda (552, 558) -> CloudWatch (552, 612) [dashed] -->
    <path d="M 552 558 L 552 608"
          stroke="{t.arrow_dashed}" stroke-width="2.2" stroke-dasharray="6 5" marker-end="url(#arrow-dashed)" />

    <!-- 5. Lambda (712, 405) -> S3 raw/ (802, 358) -->
    <path d="M 712 405 L 740 405 Q 750 405 750 395 L 750 368 Q 750 358 760 358 L 799 358"
          stroke="{t.arrow_solid}" stroke-width="2.3" stroke-linecap="round" marker-end="url(#arrow-solid)" />

    <!-- 6. Lambda (712, 492) -> S3 processed/ (802, 558) -->
    <path d="M 712 492 L 740 492 Q 750 492 750 502 L 750 548 Q 750 558 760 558 L 799 558"
          stroke="{t.arrow_solid}" stroke-width="2.3" stroke-linecap="round" marker-end="url(#arrow-solid)" />

    <!-- 7. Glue Catalog (1204, 326) -> S3 processed/ (1114, 514) [dashed, stays above Athena arrow] -->
    <path d="M 1204 326 L 1176 326 Q 1166 326 1166 336 L 1166 504 Q 1166 514 1156 514 L 1117 514"
          stroke="{t.arrow_dashed}" stroke-width="2.2" stroke-dasharray="6 5" stroke-linecap="round" marker-end="url(#arrow-dashed)" />

    <!-- 8. S3 processed/ (1114, 598) -> Athena (1204, 598) [solid read] -->
    <path d="M 1114 598 L 1200 598"
          stroke="{t.arrow_solid}" stroke-width="2.3" marker-end="url(#arrow-solid)" />

    <!-- 9. Athena (1363, 472) -> Glue Catalog (1363, 408) [dashed metadata lookup] -->
    <path d="M 1363 472 L 1363 412"
          stroke="{t.arrow_dashed}" stroke-width="2.2" stroke-dasharray="6 5" marker-end="url(#arrow-dashed)" />
  </svg>

  <!-- EDGE LABELS -->
  <div class="edge-pill mono" style="left: 552px; top: 318px;">invoke</div>
  <div class="edge-pill mono" style="left: 552px; top: 584px;">JSON logs</div>
  <div class="edge-pill mono" style="left: 749px; top: 332px;">PutObject</div>
  <div class="edge-pill mono" style="left: 749px; top: 584px;">Parquet</div>
  <div class="edge-pill mono" style="left: 1166px; top: 414px;">schema</div>
  <div class="edge-pill mono" style="left: 1166px; top: 576px;">SQL read</div>
  <div class="edge-pill mono" style="left: 1363px; top: 441px;">metadatos</div>

  <!-- BOTTOM KPI BAR (FIRST 24 HOURS) -->
  <section class="kpi-strip">
    <div class="kpi-card k1">
      <div class="kpi-label mono">Salud Operativa (24 hs)</div>
      <div class="kpi-value mono">{m["runs_value"]}</div>
      <div class="kpi-sub">{m["runs_sub"]}</div>
    </div>
    <div class="kpi-card k2">
      <div class="kpi-label mono">Registros Validados</div>
      <div class="kpi-value mono">{m["records_value"]}</div>
      <div class="kpi-sub">{m["records_sub"]}</div>
    </div>
    <div class="kpi-card k3">
      <div class="kpi-label mono">Almacenamiento S3</div>
      <div class="kpi-value mono">{m["storage_value"]}</div>
      <div class="kpi-sub">{m["storage_sub"]}</div>
    </div>
    <div class="kpi-card k4">
      <div class="kpi-label mono">Costo Estimado Mensual</div>
      <div class="kpi-value mono">{m["cost_value"]}</div>
      <div class="kpi-sub">{m["cost_sub"]}</div>
    </div>
  </section>

  <!-- FOOTER -->
  <footer class="footer mono">
    <span>Serverless P2P Liquidity &amp; Spread Analytics Pipeline • AWS + Python + Terraform</span>
    <span>{m["footer_right"]}</span>
  </footer>

</div>
</body>
</html>
"""


def find_browser() -> str:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    for name in ("chrome", "msedge", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError("No headless Chrome or Edge binary found.")


def render_png(browser: str, html_path: Path, png_path: Path) -> None:
    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        "--force-device-scale-factor=2",
        "--window-size=1600,1000",
        "--virtual-time-budget=4000",
        f"--screenshot={png_path}",
        html_path.resolve().as_uri(),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def build_english_html(t: Theme) -> str:
    """Render clean English Light/Dark architecture diagram for GitHub README."""
    es_html = build_html(
        t,
        {
            "runs_value": "Every 15m",
            "runs_sub": "96 runs/day • 200 P2P ads + 36 exchanges",
            "records_value": "2-Layer Lake",
            "records_sub": "Immutable raw/ JSON + Snappy Parquet",
            "storage_value": "100% IaC",
            "storage_sub": "Terraform stack • 21/21 unit tests",
            "cost_value": "< USD 0.20",
            "cost_sub": "Lambda Always Free + $0 Glue Crawlers",
            "footer_right": "github.com/matignzbalbi • AWS Certified Data Engineer (DEA-C01) aligned",
        },
    )
    replacements = [
        ('<html lang="es">', '<html lang="en">'),
        ("Serverless Data Lake en AWS — Liquidez y Spreads USDT/ARS", "AWS Serverless Data Lake — USDT/ARS Liquidity &amp; Spreads"),
        ("Pipeline automatizado cada 15 min • Arquitectura orientada a FinOps, Calidad de Datos e IaC (DEA-C01)", "Automated 15-min ingestion • Engineered for FinOps, Data Quality &amp; IaC (DEA-C01 aligned)"),
        ("Fuentes Externas (APIs)", "External Data Sources"),
        ("Orderbook real <strong>USDT/ARS</strong>", "Live <strong>USDT/ARS</strong> orderbook"),
        ("Flag <span class=\"mono\">is_promoted</span> + pagos", "<span class=\"mono\">is_promoted</span> flag + pay methods"),
        ("<strong>36 exchanges</strong> locales + Spot", "<strong>36 local exchanges</strong> + Spot"),
        ("Spreads netos + brechas P2P", "Net spreads + P2P arb gaps"),
        ("Validación <span class=\"mono\">ask/bid &gt; 0</span>", "Two-sided <span class=\"mono\">ask/bid &gt; 0</span> check"),
        ("Tolerancia a fallos parciales", "Partial-Failure Isolation"),
        ("Fuentes aisladas con backoff: si una API falla, la otra igual persiste", "Isolated sources with backoff: if one API fails, the other persists"),
        ("Terraform bloquea <span class=\"mono\">us-*</span> (evita HTTP 451)", "Terraform blocks <span class=\"mono\">us-*</span> (anti HTTP 451)"),
        ("Flujo de datos / ejecución", "Data &amp; execution flow"),
        ("Metadatos / logs / schema-on-read", "Metadata / logs / schema-on-read"),
        ("Resource-based policy acotada a Lambda", "Scoped resource-based Lambda policy"),
        ("Layer oficial <span class=\"mono\" style=\"font-size:11.5px;\">AWSSDKPandas</span> (pyarrow)", "Official <span class=\"mono\" style=\"font-size:11.5px;\">AWSSDKPandas</span> layer (pyarrow)"),
        ("Contratos <strong>Pydantic</strong> + schema drift", "<strong>Pydantic</strong> contracts + schema drift"),
        ("Parquet <strong>in-memory</strong> (sin usar <span class=\"mono\" style=\"font-size:11.5px;\">/tmp</span>)", "<strong>In-memory</strong> Parquet (zero <span class=\"mono\" style=\"font-size:11.5px;\">/tmp</span>)"),
        ("Zip Linux x86_64 liviano", "Lightweight Linux x86_64 zip"),
        ("IAM mínimo privilegio: solo", "Least-privilege IAM: only"),
        ("Logs estructurados en <strong>JSON</strong> (Logs Insights)", "Structured <strong>JSON</strong> logs (Logs Insights)"),
        ("Retención explícita de 14 días (FinOps)", "Explicit 14-day retention (FinOps)"),
        ("2 Capas", "2 Layers"),
        ("1. raw/ (JSON inmutable)", "1. raw/ (Immutable JSON)"),
        ("Respaldo exacto por corrida (<span class=\"mono\" style=\"font-size:11px;\">run_id</span>). Permite <strong>reprocesar el histórico</strong> sin volver a consultar APIs ante un <em>schema drift</em>.", "Exact payload per run (<span class=\"mono\" style=\"font-size:11px;\">run_id</span>). Enables <strong>full historical reprocessing</strong> without re-hitting APIs on <em>schema drift</em>."),
        ("Schemas PyArrow explícitos (UTC) listos para analítica columnar:\n        <strong>p2p_orderbook</strong> (40 cols) y <strong>exchange_quotes</strong> (26 cols).", "Explicit PyArrow schemas (UTC) optimized for columnar SQL:\n        <strong>p2p_orderbook</strong> (40 cols) &amp; <strong>exchange_quotes</strong> (26 cols)."),
        ("Tablas externas declaradas en <strong>Terraform</strong>", "External tables declared in <strong>Terraform</strong>"),
        ("Sin <span class=\"mono\" style=\"font-size:11.2px;\">MSCK REPAIR TABLE</span> manual", "Zero manual <span class=\"mono\" style=\"font-size:11.2px;\">MSCK REPAIR TABLE</span>"),
        ("<strong>$0 en Glue Crawlers</strong> (en memoria)", "<strong>$0 Glue Crawlers</strong> (in-memory)"),
        ("Motor <strong>Trino/Presto</strong> 100% serverless", "100% serverless <strong>Trino/Presto</strong> engine"),
        ("Escaneo columnar directo sobre Parquet", "Direct columnar scan over Parquet"),
        ("Resultados encriptados (SSE-S3)", "Encrypted query output (SSE-S3)"),
        ("Guardrail FinOps: <strong>máx. 100 MB / query</strong>", "FinOps Guardrail: <strong>100 MB / query cap</strong>"),
        (">metadatos<", ">metadata<"),
        ("Salud Operativa (24 hs)", "Ingestion Cadence"),
        ("Registros Validados", "Storage Pattern"),
        ("Almacenamiento S3", "Deployment &amp; Quality"),
        ("Costo Estimado Mensual", "Est. Monthly AWS Cost"),
    ]
    for src, dst in replacements:
        es_html = es_html.replace(src, dst)
    return es_html


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    browser = find_browser()
    print(f"Using browser: {browser}")

    for theme in (LIGHT_THEME, DARK_THEME):
        html_path = OUT_DIR / f"architecture_{theme.name}.html"
        png_path = OUT_DIR / f"architecture_{theme.name}.png"
        html_path.write_text(build_html(theme, METRICS_24H), encoding="utf-8")
        render_png(browser, html_path, png_path)
        size_kb = png_path.stat().st_size / 1024
        print(f"Rendered {png_path} ({size_kb:.1f} KB)")

    en_html = OUT_DIR / "architecture_en.html"
    en_png = OUT_DIR / "architecture_en.png"
    en_html.write_text(build_english_html(LIGHT_THEME), encoding="utf-8")
    render_png(browser, en_html, en_png)
    print(f"Rendered {en_png} ({en_png.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
