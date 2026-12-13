"""Interactive screen-region selector for capturing Discord remote participant video."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import cv2
import mss
import numpy as np

from .video_source import CaptureRegion

logger = logging.getLogger(__name__)


def select_screen_region_interactive(
    save_path: Optional[str | Path] = "capture_region.json",
    monitor_index: int = 1,
) -> Optional[CaptureRegion]:
    """Take a screenshot and let the user drag an ROI box with OpenCV."""
    with mss.mss() as sct:
        monitors = sct.monitors
        idx = monitor_index if 0 <= monitor_index < len(monitors) else 1
        mon = monitors[idx]
        raw = sct.grab(mon)
        img = cv2.cvtColor(np.asarray(raw), cv2.COLOR_BGRA2BGR)

    # Downscale preview if monitor is large so the selector window fits comfortably
    h, w = img.shape[:2]
    max_preview_w = 1440
    scale = min(1.0, max_preview_w / max(1, w))
    preview = cv2.resize(img, (int(w * scale), int(h * scale))) if scale < 1.0 else img.copy()

    title = "Select Discord Video Region (Drag + ENTER/SPACE, C to cancel)"
    cv2.namedWindow(title, cv2.WINDOW_NORMAL)
    roi = cv2.selectROI(title, preview, fromCenter=False, showCrosshair=True)
    cv2.destroyWindow(title)

    rx, ry, rw, rh = roi
    if rw < 16 or rh < 16:
        logger.info("Region selection cancelled")
        return None

    region = CaptureRegion(
        left=mon["left"] + int(round(rx / scale)),
        top=mon["top"] + int(round(ry / scale)),
        width=int(round(rw / scale)),
        height=int(round(rh / scale)),
    )
    if save_path:
        region.save(save_path)
        logger.info("Saved capture region %s -> %s", region, save_path)
    return region
