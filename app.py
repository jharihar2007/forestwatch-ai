"""
app.py

ForestWatch — Satellite canopy monitoring and deforestation detection.

Run with:
    streamlit run app.py
"""

from __future__ import annotations

import datetime
import traceback

import streamlit as st

from config.settings import settings
from config.states_districts import STATES_DISTRICTS
from config.constants import (
    APP_TITLE,
    APP_SUBTITLE,
    MIN_ANALYSIS_RADIUS_KM,
    MAX_ANALYSIS_RADIUS_KM,
)
from utils.validation import validate_location_text, validate_date_range, validate_radius_km
from components.style import inject_custom_css
from components.map_component import render_location_map
from components.results_dashboard import render_results
from components.agent_status import render_agent_status
from agent import AgentState, run_forestwatch_agent

st.set_page_config(
    page_title=APP_TITLE,
    page_icon="leaf",
    layout="wide",
    initial_sidebar_state="collapsed",
)

_BRAND_SVG = (
    "<svg width='22' height='22' viewBox='0 0 24 24' fill='none' "
    "stroke='#FFFDF9' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<path d='M12 2L6 11h4l-3 7h10l-3-7h4L12 2z'/>"
    "<line x1='12' y1='18' x2='12' y2='22'/></svg>"
)


def _init_session_state() -> None:
    if "loc_analysis_completed" not in st.session_state:
        st.session_state.loc_analysis_completed = False
    if "loc_analysis_state" not in st.session_state:
        st.session_state.loc_analysis_state = None
    if "preset_location" not in st.session_state:
        st.session_state.preset_location = "Erode — Sathyamangalam Forest, Tamil Nadu"
    if "preset_start_date" not in st.session_state:
        st.session_state.preset_start_date = datetime.date(2022, 1, 15)
    if "preset_end_date" not in st.session_state:
        st.session_state.preset_end_date = datetime.date.today()
    if "preset_radius" not in st.session_state:
        st.session_state.preset_radius = 6.0
    if "selected_state" not in st.session_state:
        st.session_state.selected_state = "Tamil Nadu"
    if "selected_district" not in st.session_state:
        st.session_state.selected_district = "Erode — Sathyamangalam Forest"


def main() -> None:
    _init_session_state()
    inject_custom_css()

    mode_dot = "fw-dot-demo" if settings.demo_mode else "fw-dot-live"
    mode_label = "Demo dataset" if settings.demo_mode else "Sentinel-2 L2A · Live"
    st.markdown(
        f"<div class='fw-hero'>"
        f"<div class='fw-brand'>"
        f"<span class='fw-brand-mark'>{_BRAND_SVG}</span>"
        f"<div>"
        f"<div class='fw-brand-name'>{APP_TITLE}</div>"
        f"<div class='fw-brand-sub'>{APP_SUBTITLE}</div>"
        f"</div>"
        f"</div>"
        f"<span class='fw-status-pill'><span class='fw-dot {mode_dot}'></span>{mode_label}</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    render_location_analysis_tab()


def render_location_analysis_tab() -> None:
    with st.container(border=True):
        # Row 1: State -> District selector
        state_list = list(STATES_DISTRICTS.keys())
        sd1, sd2, sd3 = st.columns([2, 3, 1.1])
        with sd1:
            chosen_state = st.selectbox(
                "State",
                options=state_list,
                index=state_list.index(st.session_state.selected_state)
                if st.session_state.selected_state in state_list
                else 0,
                key="state_select_box",
            )
        district_list = list(STATES_DISTRICTS[chosen_state].keys())
        default_dist_idx = (
            district_list.index(st.session_state.selected_district)
            if st.session_state.selected_district in district_list
            else 0
        )
        with sd2:
            chosen_district = st.selectbox(
                f"District ({len(district_list)})",
                options=district_list,
                index=default_dist_idx,
                key=f"district_select_{chosen_state}",
            )
        with sd3:
            st.markdown("<div style='height:1.58rem'></div>", unsafe_allow_html=True)
            if st.button("Load district", key="apply_district_btn", use_container_width=True):
                st.session_state.selected_state = chosen_state
                st.session_state.selected_district = chosen_district
                target_label = f"{chosen_district}, {chosen_state}"
                st.session_state.preset_location = target_label
                st.session_state.loc_input = target_label
                st.session_state["view_step_idx_location"] = 0
                st.rerun()

        # Row 2: Region input & radius
        col1, col2 = st.columns([3.2, 1.5])
        with col1:
            location = st.text_input(
                "Region or coordinates",
                value=st.session_state.preset_location,
                placeholder="e.g. Sathyamangalam Forest, Tamil Nadu or 11.55, 77.15",
                key="loc_input",
            )
        with col2:
            radius_km = st.slider(
                "Radius (km)",
                min_value=float(MIN_ANALYSIS_RADIUS_KM),
                max_value=float(MAX_ANALYSIS_RADIUS_KM),
                value=float(st.session_state.preset_radius),
                step=0.5,
                key="radius_input",
            )

        # Row 3: Dates & sensitivity
        col3, col4, col5 = st.columns([1.4, 1.4, 1.8])
        with col3:
            start_date = st.date_input(
                "Baseline date",
                value=st.session_state.preset_start_date,
                key="start_date_input",
            )
        with col4:
            use_latest_default = not settings.demo_mode
            end_date = st.date_input(
                "Target date",
                value=datetime.date.today() if st.session_state.get("use_latest_scene_chk", use_latest_default) else st.session_state.preset_end_date,
                disabled=st.session_state.get("use_latest_scene_chk", use_latest_default),
                key="end_date_input",
            )
        with col5:
            ndvi_sensitivity = st.slider(
                "Sensitivity (ΔNDVI threshold)",
                min_value=0.05,
                max_value=0.25,
                value=0.12,
                step=0.01,
                key="ndvi_sens_slider",
            )

        # Row 4: Options & primary action
        op1, op2, op_sp, op_btn = st.columns([2.0, 2.2, 0.5, 1.4])
        with op1:
            use_latest_scene = st.checkbox(
                "Use latest cloud-free capture",
                value=not settings.demo_mode,
                help="Selects the newest low-cloud Sentinel-2 L2A scene; falls back to nearby days (±5d) when cloudy.",
                key="use_latest_scene_chk",
            )
        with op2:
            exclude_agriculture = st.checkbox(
                "Exclude seasonal cropland from risk",
                value=True,
                help="Separates moderate/seasonal vegetation shifts so risk scoring focuses on dense forest canopy.",
                key="exclude_ag_chk",
            )
        with op_btn:
            analyze_clicked = st.button(
                "Run analysis",
                type="primary",
                key="analyze_location_btn",
                use_container_width=True,
            )

    if analyze_clicked:
        effective_end_date = datetime.date.today() if use_latest_scene else end_date

        ok, msg = validate_location_text(location)
        if not ok:
            st.error(msg)
            return
        ok, msg = validate_date_range(start_date, effective_end_date)
        if not ok:
            st.error(msg)
            return
        ok, msg = validate_radius_km(radius_km, MIN_ANALYSIS_RADIUS_KM, MAX_ANALYSIS_RADIUS_KM)
        if not ok:
            st.error(msg)
            return

        try:
            initial_state: AgentState = {
                "input_mode": "location",
                "location": location,
                "start_date": start_date,
                "end_date": effective_end_date,
                "radius_km": radius_km,
                "retry_count": 0,
                "max_retries": 3,
                "search_window_days": settings.satellite_search_window_days,
                "use_latest": bool(use_latest_scene),
                "ndvi_threshold": float(ndvi_sensitivity),
                "exclude_agriculture": bool(exclude_agriculture),
            }

            with st.spinner("Fetching Sentinel-2 imagery and computing canopy change..."):
                final_state = run_forestwatch_agent(initial_state)

            st.session_state.loc_analysis_state = final_state
            st.session_state.loc_analysis_completed = True
            st.session_state["view_step_idx_location"] = 0

        except Exception as exc:  # noqa: BLE001
            st.error("Unable to complete satellite analysis. Verify the region query or date range and try again.")
            with st.expander("Technical details"):
                st.code("".join(traceback.format_exception(exc)))
            return

    if st.session_state.get("loc_analysis_completed") and st.session_state.get("loc_analysis_state"):
        _render_location_agent_results(location, st.session_state.loc_analysis_state)


def _render_location_agent_results(location: str, final_state: AgentState) -> None:
    errors = final_state.get("errors", [])
    if errors:
        st.error(" · ".join(errors))
        return

    output = final_state.get("analysis_output")
    if output:
        def _reset_cb() -> None:
            st.session_state.loc_analysis_completed = False
            st.session_state.loc_analysis_state = None
            st.rerun()

        render_results(
            output,
            final_state.get("report_text", ""),
            final_state.get("report_source", "rule-based"),
            on_reset_callback=_reset_cb,
        )

    coords = final_state.get("coordinates")
    bbox = final_state.get("bounding_box")
    display_name = final_state.get("display_name", location)
    if coords and bbox:
        with st.expander("Analysis region map", expanded=False):
            st.caption(f"{display_name} · {coords[0]:.4f}, {coords[1]:.4f}")
            render_location_map(coords[0], coords[1], bbox, display_name)

    render_agent_status(final_state.get("agent_status", []))


if __name__ == "__main__":
    main()
