"""Unit tests for interactive screen region preview scaling and ROI coordinate mapping."""

import pytest

from telepresence.select_region import compute_preview_size, roi_to_capture_region


@pytest.mark.parametrize(
    "src_w,src_h",
    [
        (1920, 1080),
        (2560, 1440),
        (3840, 2160),
        (1920, 1200),
        (3440, 1440),
        (1280, 720),
    ],
)
def test_compute_preview_size_preserves_aspect_ratio_and_bounds(src_w: int, src_h: int):
    pw, ph, scale = compute_preview_size(src_w, src_h)
    assert 0.0 < scale <= 0.80
    assert pw <= 1200
    assert ph <= 720
    assert pw <= int(round(src_w * 0.80))
    assert ph <= int(round(src_h * 0.80))

    src_ratio = src_w / src_h
    preview_ratio = pw / ph
    assert abs(preview_ratio - src_ratio) < 0.015


def test_roi_to_capture_region_roundtrip_and_multimonitor_offset():
    mon = {"left": -1920, "top": 100, "width": 1920, "height": 1080}
    pw, ph, _ = compute_preview_size(mon["width"], mon["height"])
    assert (pw, ph) == (1200, 675)

    # Select exact center quadrant in preview coordinates
    roi = (300, 169, 600, 338)
    reg = roi_to_capture_region(roi, pw, ph, mon)
    assert reg is not None
    assert reg.left == -1920 + 480
    assert abs(reg.top - (100 + 270)) <= 1
    assert reg.width == 960
    assert abs(reg.height - 541) <= 1

    # Aspect ratio of selected region stays consistent
    assert abs((reg.width / reg.height) - (roi[2] / roi[3])) < 0.01


def test_roi_to_capture_region_clamps_to_monitor_and_handles_cancel():
    mon = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    pw, ph, _ = compute_preview_size(1920, 1080)

    # Cancelled selection (0x0 or tiny box)
    assert roi_to_capture_region((0, 0, 0, 0), pw, ph, mon) is None
    assert roi_to_capture_region((10, 10, 10, 10), pw, ph, mon) is None

    # Full-frame / slightly overflowing selection is clamped strictly inside monitor bounds
    reg = roi_to_capture_region((-20, -10, pw + 50, ph + 50), pw, ph, mon)
    assert reg is not None
    assert reg.left == 0
    assert reg.top == 0
    assert reg.width == 1920
    assert reg.height == 1080
