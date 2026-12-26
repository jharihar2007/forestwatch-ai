"""
server.py

Flagship web server for ForestWatch AI using Starlette + Uvicorn (zero extra installs).
Serves the custom Warm Espresso Brown & Ivory White SPA frontend from web/ and exposes
clean JSON endpoints backed by the existing agent/, services/, analysis/, and config/ modules.

Run with:
    python server.py
"""

from __future__ import annotations

import base64
import datetime
import io
import json
import traceback
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
from PIL import Image
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from agent import AgentState, run_forestwatch_agent
from config.constants import (
    CLASS_GAIN,
    CLASS_LOSS,
    MAX_ANALYSIS_RADIUS_KM,
    MIN_ANALYSIS_RADIUS_KM,
)
from config.settings import settings
from config.states_districts import STATES_DISTRICTS
from utils.validation import validate_date_range, validate_location_text, validate_radius_km

WEB_DIR = Path(__file__).resolve().parent / "web"


def _arr_to_data_url(arr: Optional[np.ndarray], fmt: str = "JPEG", quality: int = 88) -> Optional[str]:
    """Encode an RGB uint8 numpy array into a compact base64 data URL."""
    if arr is None or arr.size == 0:
        return None
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    if fmt.upper() == "PNG":
        img.save(buf, format="PNG", optimize=True)
        mime = "image/png"
    else:
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        mime = "image/jpeg"
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:{mime};base64,{b64}"


async def index(request: Request) -> Response:
    return FileResponse(WEB_DIR / "index.html")


async def api_meta(request: Request) -> JSONResponse:
    """Return states/districts directory, runtime mode, and default parameters."""
    districts_map = {
        state: list(dists.keys()) for state, dists in STATES_DISTRICTS.items()
    }
    total_districts = sum(len(v) for v in districts_map.values())
    return JSONResponse(
        {
            "app_name": "ForestWatch AI",
            "mode": "demo" if settings.demo_mode else "live",
            "source_label": "Demo Dataset" if settings.demo_mode else "Sentinel-2 L2A · Live",
            "states": districts_map,
            "total_districts": total_districts,
            "defaults": {
                "state": "Tamil Nadu",
                "district": "Erode — Sathyamangalam Forest",
                "location": "Erode — Sathyamangalam Forest, Tamil Nadu",
                "radius_km": 6.0,
                "min_radius_km": float(MIN_ANALYSIS_RADIUS_KM),
                "max_radius_km": float(MAX_ANALYSIS_RADIUS_KM),
                "start_date": "2022-01-15",
                "end_date": datetime.date.today().isoformat(),
                "sensitivity": 0.12,
                "use_latest": False,
                "exclude_agriculture": True,
            },
        }
    )


def _run_analysis_sync(payload: Dict[str, Any]) -> Dict[str, Any]:
    location = str(payload.get("location", "")).strip()
    radius_km = float(payload.get("radius_km", 6.0))
    use_latest = bool(payload.get("use_latest", True))
    exclude_ag = bool(payload.get("exclude_agriculture", True))
    sensitivity = float(payload.get("sensitivity", 0.12))

    start_raw = str(payload.get("start_date", "2022-01-15"))
    end_raw = str(payload.get("end_date", datetime.date.today().isoformat()))
    start_date = datetime.date.fromisoformat(start_raw)
    end_date = datetime.date.today() if use_latest else datetime.date.fromisoformat(end_raw)

    ok, msg = validate_location_text(location)
    if not ok:
        raise ValueError(msg)
    ok, msg = validate_date_range(start_date, end_date)
    if not ok:
        raise ValueError(msg)
    ok, msg = validate_radius_km(radius_km, MIN_ANALYSIS_RADIUS_KM, MAX_ANALYSIS_RADIUS_KM)
    if not ok:
        raise ValueError(msg)

    initial_state: AgentState = {
        "input_mode": "location",
        "location": location,
        "start_date": start_date,
        "end_date": end_date,
        "radius_km": radius_km,
        "retry_count": 0,
        "max_retries": 3,
        "search_window_days": settings.satellite_search_window_days,
        "use_latest": use_latest,
        "ndvi_threshold": max(0.05, min(0.25, sensitivity)),
        "exclude_agriculture": exclude_ag,
    }

    final_state = run_forestwatch_agent(initial_state)
    errors = final_state.get("errors", [])
    if errors:
        raise RuntimeError(" · ".join(errors))

    out = final_state["analysis_output"]
    loss_zones = [z for z in (out.change_zones or []) if z.get("class_code") == CLASS_LOSS]
    gain_zones = [z for z in (out.change_zones or []) if z.get("class_code") == CLASS_GAIN]

    coords = final_state.get("coordinates")
    bbox = final_state.get("bounding_box")

    shift_notes = [
        info["cloud_note"]
        for info in (out.before_scene_info, out.after_scene_info)
        if info.get("day_shift", 0) != 0 and info.get("cloud_note")
    ]

    return {
        "title": out.title,
        "is_demo_data": out.is_demo_data,
        "exclude_agriculture": out.exclude_agriculture,
        "start_date": out.start_date,
        "end_date": out.end_date,
        "coordinates": {"lat": coords[0], "lon": coords[1]} if coords else None,
        "bbox": list(bbox) if bbox else None,
        "source": out.before_scene_info.get("source", "Sentinel-2 L2A"),
        "before_scene": out.before_scene_info,
        "after_scene": out.after_scene_info,
        "cloud_shift_notes": shift_notes,
        "metrics": {
            "loss_pct": round(out.loss_pct, 2),
            "gain_pct": round(out.gain_pct, 2),
            "crop_change_pct": round(out.crop_change_pct, 2),
            "unchanged_pct": round(out.unchanged_pct, 2),
            "loss_area_ha": round(out.loss_area_ha, 2) if out.loss_area_ha is not None else None,
            "gain_area_ha": round(out.gain_area_ha, 2) if out.gain_area_ha is not None else None,
            "crop_change_area_ha": round(out.crop_change_area_ha, 2) if out.crop_change_area_ha is not None else None,
            "total_area_ha": round(out.total_area_ha, 1) if out.total_area_ha is not None else None,
            "loss_pixels": out.loss_pixels,
            "gain_pixels": out.gain_pixels,
            "crop_change_pixels": out.crop_change_pixels,
            "total_pixels": out.total_pixels,
            "num_loss_patches": out.num_loss_patches,
            "num_gain_patches": out.num_gain_patches,
            "before_ndvi_mean": round(out.before_ndvi_mean, 3) if out.before_ndvi_mean is not None else None,
            "after_ndvi_mean": round(out.after_ndvi_mean, 3) if out.after_ndvi_mean is not None else None,
            "ndvi_delta_mean": round(out.ndvi_delta_mean, 3) if out.ndvi_delta_mean is not None else None,
        },
        "risk": {
            "level": out.risk_level,
            "score": out.risk_score,
            "summary": out.risk_summary,
        },
        "loss_zones": loss_zones,
        "gain_zones": gain_zones,
        "images": {
            "before_annotated": _arr_to_data_url(out.before_annotated if out.before_annotated is not None else out.before_visual),
            "before_raw": _arr_to_data_url(out.before_visual),
            "after_annotated": _arr_to_data_url(out.after_annotated if out.after_annotated is not None else out.after_visual),
            "after_raw": _arr_to_data_url(out.after_visual),
            "change_overlay": _arr_to_data_url(out.change_overlay, fmt="PNG"),
            "ndvi_before": _arr_to_data_url(out.before_index_visual),
            "ndvi_after": _arr_to_data_url(out.after_index_visual),
            "ndvi_diff": _arr_to_data_url(out.ndvi_diff_visual),
        },
        "report_text": final_state.get("report_text", ""),
        "report_source": final_state.get("report_source", "rule-based"),
        "summary_json": out.to_summary_dict(),
        "pipeline_log": final_state.get("agent_status", []),
    }


async def api_analyze(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
        result = await run_in_threadpool(_run_analysis_sync, payload)
        return JSONResponse(result)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            {
                "error": f"Analysis failed: {exc}",
                "trace": traceback.format_exc(limit=4),
            },
            status_code=500,
        )


routes = [
    Route("/", index),
    Route("/api/meta", api_meta, methods=["GET"]),
    Route("/api/analyze", api_analyze, methods=["POST"]),
    Mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static"),
]

app = Starlette(debug=False, routes=routes)

if __name__ == "__main__":
    import os
    import uvicorn

    port = int(os.getenv("PORT", "8502"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
