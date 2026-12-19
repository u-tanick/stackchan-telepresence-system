"""Interactive screen-region selector for capturing remote participant video."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Mapping, Optional, Tuple

import cv2
import mss
import numpy as np

from .video_source import CaptureRegion

logger = logging.getLogger(__name__)

DEFAULT_MAX_PREVIEW_W = 1200
DEFAULT_MAX_PREVIEW_H = 720
DEFAULT_MAX_MONITOR_FRACTION = 0.80


def compute_preview_size(
    src_w: int,
    src_h: int,
    max_w: int = DEFAULT_MAX_PREVIEW_W,
    max_h: int = DEFAULT_MAX_PREVIEW_H,
    max_fraction: float = DEFAULT_MAX_MONITOR_FRACTION,
) -> Tuple[int, int, float]:
    """Compute a comfortable preview size strictly preserving src_w:src_h aspect ratio."""
    src_w = max(1, int(src_w))
    src_h = max(1, int(src_h))
    scale = min(
        1.0,
        float(max_fraction),
        float(max_w) / float(src_w),
        float(max_h) / float(src_h),
    )
    preview_w = max(1, int(round(src_w * scale)))
    preview_h = max(1, int(round(src_h * scale)))
    return preview_w, preview_h, scale


def roi_to_capture_region(
    roi: Tuple[int, int, int, int],
    preview_w: int,
    preview_h: int,
    monitor: Mapping[str, int],
    min_preview_px: int = 16,
) -> Optional[CaptureRegion]:
    """Map an OpenCV preview ROI (x, y, w, h) back to clamped mss monitor coordinates."""
    rx, ry, rw, rh = (int(v) for v in roi)
    if rw < min_preview_px or rh < min_preview_px:
        return None

    mon_left = int(monitor["left"])
    mon_top = int(monitor["top"])
    mon_w = max(1, int(monitor["width"]))
    mon_h = max(1, int(monitor["height"]))
    pw = max(1, int(preview_w))
    ph = max(1, int(preview_h))

    # Clamp preview ROI inside preview bounds before scaling back
    x0_p = max(0, min(pw - 1, rx))
    y0_p = max(0, min(ph - 1, ry))
    x1_p = max(x0_p + 1, min(pw, rx + rw))
    y1_p = max(y0_p + 1, min(ph, ry + rh))

    scale_x = float(mon_w) / float(pw)
    scale_y = float(mon_h) / float(ph)

    rel_x0 = max(0, min(mon_w - 1, int(round(x0_p * scale_x))))
    rel_y0 = max(0, min(mon_h - 1, int(round(y0_p * scale_y))))
    rel_x1 = max(rel_x0 + 1, min(mon_w, int(round(x1_p * scale_x))))
    rel_y1 = max(rel_y0 + 1, min(mon_h, int(round(y1_p * scale_y))))

    return CaptureRegion(
        left=mon_left + rel_x0,
        top=mon_top + rel_y0,
        width=rel_x1 - rel_x0,
        height=rel_y1 - rel_y0,
    )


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

    h, w = img.shape[:2]
    preview_w, preview_h, _ = compute_preview_size(w, h)
    preview = (
        cv2.resize(img, (preview_w, preview_h), interpolation=cv2.INTER_AREA)
        if (preview_w != w or preview_h != h)
        else img.copy()
    )

    title = "Select Video Region (Drag + Enter/Space, Esc=Cancel)"
    # Use WINDOW_AUTOSIZE on the pre-scaled preview so Windows HighGUI opens at the exact
    # (preview_w, preview_h) 1:1 aspect ratio instead of squishing into a tiny square WINDOW_NORMAL box.
    cv2.namedWindow(title, cv2.WINDOW_AUTOSIZE)
    cv2.imshow(title, preview)
    cv2.waitKey(1)
    try:
        roi = cv2.selectROI(title, preview, fromCenter=False, showCrosshair=True)
    finally:
        cv2.destroyWindow(title)

    region = roi_to_capture_region(roi, preview_w, preview_h, mon)
    if region is None:
        logger.info("Region selection cancelled")
        return None

    if save_path:
        region.save(save_path)
        logger.info("Saved capture region %s -> %s", region, save_path)
    return region
