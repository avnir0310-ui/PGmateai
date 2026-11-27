"""Shared SaaS UI styling and reusable visual components for PGmate AI."""

from __future__ import annotations

import html
import inspect
import streamlit as st

from config import APP_NAME, APP_TAGLINE


def _clean_html(snippet: str) -> str:
    """Remove leading indentation from each line so Markdown never parses HTML as a code block."""
    return "\n".join(line.lstrip() for line in snippet.strip().splitlines())


def _supports_width_param(fn: object) -> bool:
    """Return True if a Streamlit display function supports the modern `width` parameter."""
    try:
        return "width" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def render_dataframe(data: object, hide_index: bool = True) -> None:
    """Render a full-width dataframe across both modern (>=1.50) and older Streamlit versions."""
    if _supports_width_param(st.dataframe):
        st.dataframe(data, width="stretch", hide_index=hide_index)
    else:
        st.dataframe(data, use_container_width=True, hide_index=hide_index)


def render_plotly_chart(fig: object) -> None:
    """Render a full-width Plotly chart across both modern (>=1.50) and older Streamlit versions."""
    if _supports_width_param(st.plotly_chart):
        st.plotly_chart(fig, width="stretch")
    else:
        st.plotly_chart(fig, use_container_width=True)


def inject_custom_css() -> None:
    """Inject clean, modern SaaS styling across all PGmate AI pages."""
    css = _clean_html(
        """
        <style>
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2.5rem;
            max-width: 1360px;
        }

        section[data-testid="stSidebar"] {
            background-color: #0F2942;
            border-right: 1px solid #1E3A5F;
        }
        section[data-testid="stSidebar"] * {
            color: #E2E8F0;
        }
        section[data-testid="stSidebar"] hr {
            border-color: rgba(226, 232, 240, 0.16);
            margin: 0.75rem 0;
        }

        .pg-brand {
            padding: 0.35rem 0.25rem 0.65rem 0.25rem;
        }
        .pg-brand-title {
            font-size: 1.38rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            color: #FFFFFF !important;
            display: flex;
            align-items: center;
            gap: 0.5rem;
            margin: 0;
        }
        .pg-brand-badge {
            display: inline-block;
            background: linear-gradient(135deg, #0D9488, #10B981);
            color: #FFFFFF !important;
            font-size: 0.72rem;
            font-weight: 700;
            padding: 0.16rem 0.45rem;
            border-radius: 999px;
            letter-spacing: 0.03em;
        }
        .pg-brand-sub {
            font-size: 0.78rem;
            color: #94A3B8 !important;
            margin-top: 0.25rem;
        }

        section[data-testid="stSidebar"] div[role="radiogroup"] {
            gap: 0.22rem;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label {
            border-radius: 10px;
            padding: 0.46rem 0.7rem;
            transition: background-color 0.15s ease;
            margin: 0;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label:hover {
            background-color: rgba(255, 255, 255, 0.09);
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label[data-checked="true"],
        section[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {
            background-color: #0D9488;
            color: #FFFFFF !important;
            font-weight: 600;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label > div:first-child {
            display: none;
        }

        .pg-page-header {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 14px;
            padding: 1.2rem 1.45rem;
            margin-bottom: 1.2rem;
            box-shadow: 0 1px 3px rgba(15, 41, 66, 0.05);
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.75rem;
        }
        .pg-page-title {
            font-size: 1.55rem;
            font-weight: 750;
            color: #0F2942;
            margin: 0;
            letter-spacing: -0.02em;
        }
        .pg-page-subtitle {
            font-size: 0.92rem;
            color: #64748B;
            margin: 0.2rem 0 0 0;
        }
        .pg-header-pill {
            background-color: #F0FDFA;
            color: #0F766E;
            border: 1px solid #99F6E4;
            border-radius: 999px;
            padding: 0.3rem 0.8rem;
            font-size: 0.8rem;
            font-weight: 600;
        }

        .pg-kpi-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-top: 3px solid #0F2942;
            border-radius: 12px;
            padding: 1rem 1.1rem;
            box-shadow: 0 1px 3px rgba(15, 41, 66, 0.05);
            margin-bottom: 0.75rem;
            min-height: 112px;
        }
        .pg-kpi-card.teal { border-top-color: #0D9488; }
        .pg-kpi-card.green { border-top-color: #10B981; }
        .pg-kpi-card.amber { border-top-color: #D97706; }
        .pg-kpi-card.red { border-top-color: #DC2626; }
        .pg-kpi-card.blue { border-top-color: #2563EB; }

        .pg-kpi-label {
            font-size: 0.78rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: #64748B;
            margin-bottom: 0.35rem;
        }
        .pg-kpi-value {
            font-size: 1.65rem;
            font-weight: 750;
            color: #0F172A;
            line-height: 1.15;
        }
        .pg-kpi-sub {
            font-size: 0.8rem;
            color: #64748B;
            margin-top: 0.3rem;
        }

        .pg-section-title {
            font-size: 1.05rem;
            font-weight: 700;
            color: #0F2942;
            margin: 0.4rem 0 0.7rem 0;
        }
        .pg-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 14px;
            padding: 1.2rem 1.35rem;
            box-shadow: 0 1px 3px rgba(15, 41, 66, 0.05);
            margin-bottom: 1rem;
        }
        .pg-empty-state {
            background: #F8FAFC;
            border: 1px dashed #CBD5E1;
            border-radius: 12px;
            padding: 1.5rem 1.25rem;
            text-align: center;
            color: #475569;
            margin: 0.35rem 0 0.75rem 0;
        }
        .pg-empty-title {
            font-size: 0.96rem;
            font-weight: 650;
            color: #0F2942;
            margin-bottom: 0.25rem;
        }
        .pg-empty-desc {
            font-size: 0.86rem;
            color: #64748B;
            margin: 0;
        }
        .pg-alert {
            border-radius: 10px;
            padding: 0.75rem 0.95rem;
            margin-bottom: 0.6rem;
            font-size: 0.88rem;
            border-left: 4px solid #0D9488;
            background: #F0FDFA;
            color: #134E4A;
        }
        .pg-alert.warning {
            border-left-color: #D97706;
            background: #FFFBEB;
            color: #78350F;
        }
        .pg-alert.danger {
            border-left-color: #DC2626;
            background: #FEF2F2;
            color: #7F1D1D;
        }
        .pg-alert.info {
            border-left-color: #2563EB;
            background: #EFF6FF;
            color: #1E3A8A;
        }
        </style>
        """
    )
    st.markdown(css, unsafe_allow_html=True)


def render_sidebar_brand() -> None:
    """Render the prominent PGmate AI logo header in the sidebar."""
    markup = _clean_html(
        f"""
        <div class="pg-brand">
        <div class="pg-brand-title">
        <span>🏢 {html.escape(APP_NAME)}</span>
        <span class="pg-brand-badge">AI</span>
        </div>
        <div class="pg-brand-sub">{html.escape(APP_TAGLINE)}</div>
        </div>
        """
    )
    st.sidebar.markdown(markup, unsafe_allow_html=True)


def render_page_header(title: str, subtitle: str, badge: str | None = None) -> None:
    """Render a clean, consistent SaaS page header."""
    badge_html = (
        f'<span class="pg-header-pill">{html.escape(badge)}</span>' if badge else ""
    )
    markup = _clean_html(
        f"""
        <div class="pg-page-header">
        <div>
        <h1 class="pg-page-title">{html.escape(title)}</h1>
        <p class="pg-page-subtitle">{html.escape(subtitle)}</p>
        </div>
        {badge_html}
        </div>
        """
    )
    st.markdown(markup, unsafe_allow_html=True)


def render_kpi_card(
    label: str,
    value: str | int,
    subtitle: str = "",
    accent: str = "navy",
) -> None:
    """Render a styled KPI metric card."""
    accent_class = accent if accent in {"teal", "green", "amber", "red", "blue"} else ""
    sub_html = (
        f'<div class="pg-kpi-sub">{html.escape(subtitle)}</div>' if subtitle else ""
    )
    markup = _clean_html(
        f"""
        <div class="pg-kpi-card {accent_class}">
        <div class="pg-kpi-label">{html.escape(label)}</div>
        <div class="pg-kpi-value">{html.escape(str(value))}</div>
        {sub_html}
        </div>
        """
    )
    st.markdown(markup, unsafe_allow_html=True)


def render_empty_state(title: str, description: str) -> None:
    """Render a clean empty-state panel."""
    markup = _clean_html(
        f"""
        <div class="pg-empty-state">
        <div class="pg-empty-title">{html.escape(title)}</div>
        <p class="pg-empty-desc">{html.escape(description)}</p>
        </div>
        """
    )
    st.markdown(markup, unsafe_allow_html=True)


def render_alert_item(message: str, level: str = "info") -> None:
    """Render a styled dashboard alert banner."""
    level_class = level if level in {"info", "warning", "danger"} else ""
    st.markdown(
        f'<div class="pg-alert {level_class}">{html.escape(message)}</div>',
        unsafe_allow_html=True,
    )


def render_upcoming_module(
    title: str,
    subtitle: str,
    phase_label: str,
    planned_capabilities: list[str],
    record_label: str | None = None,
    record_count: int | None = None,
) -> None:
    """Render an honest, clean status view for modules scheduled in upcoming phases."""
    render_page_header(title, subtitle, badge=phase_label)
    items_html = "".join(
        f"<li>{html.escape(item)}</li>" for item in planned_capabilities
    )

    if record_label is not None and record_count is not None:
        col1, col2 = st.columns([1, 3])
        with col1:
            render_kpi_card(
                label=record_label,
                value=record_count,
                subtitle="Live count from SQLite",
                accent="teal",
            )
        with col2:
            card_html = _clean_html(
                f"""
                <div class="pg-card">
                <div class="pg-section-title">Scheduled for {html.escape(phase_label)}</div>
                <p style="color:#475569;font-size:0.9rem;margin-bottom:0.5rem;">
                The database schema for this module is initialized and ready. Full workflows will be enabled in {html.escape(phase_label)}:
                </p>
                <ul style="color:#334155;font-size:0.9rem;margin:0;padding-left:1.2rem;">
                {items_html}
                </ul>
                </div>
                """
            )
            st.markdown(card_html, unsafe_allow_html=True)
    else:
        card_html = _clean_html(
            f"""
            <div class="pg-card">
            <div class="pg-section-title">Scheduled for {html.escape(phase_label)}</div>
            <p style="color:#475569;font-size:0.9rem;margin-bottom:0.5rem;">
            This section is wired into navigation and ready for implementation in {html.escape(phase_label)}:
            </p>
            <ul style="color:#334155;font-size:0.9rem;margin:0;padding-left:1.2rem;">
            {items_html}
            </ul>
            </div>
            """
        )
        st.markdown(card_html, unsafe_allow_html=True)
