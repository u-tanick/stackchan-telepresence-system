"""Video frame sources (Screen Region, Webcam, Synthetic Test Card) encoded to 320x240 JPEG."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)

TARGET_W = 320
TARGET_H = 240


@dataclass
class CaptureRegion:
    left: int
    top: int
    width: int
    height: int

    def to_mss(self) -> dict:
        return {"left": self.left, "top": self.top, "width": self.width, "height": self.height}

    def save(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(
                {"left": self.left, "top": self.top, "width": self.width, "height": self.height},
                indent=2,
            ),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: str | Path) -> Optional["CaptureRegion"]:
        p = Path(path)
        if not p.exists():
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            r = cls(
                left=int(data["left"]),
                top=int(data["top"]),
                width=int(data["width"]),
                height=int(data["height"]),
            )
            return r if (r.width >= 32 and r.height >= 32) else None
        except Exception as exc:
            logger.warning("Failed to load capture region from %s: %s", p, exc)
            return None


def resize_letterbox(bgr: np.ndarray, width: int = TARGET_W, height: int = TARGET_H) -> np.ndarray:
    """Resize BGR image preserving aspect ratio inside (width, height) with black letterbox."""
    src_h, src_w = bgr.shape[:2]
    if src_w == width and src_h == height:
        return bgr
    scale = min(width / max(1, src_w), height / max(1, src_h))
    new_w = max(1, int(round(src_w * scale)))
    new_h = max(1, int(round(src_h * scale)))
    resized = cv2.resize(bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    x0 = (width - new_w) // 2
    y0 = (height - new_h) // 2
    canvas[y0 : y0 + new_h, x0 : x0 + new_w] = resized
    return canvas


def pixelate_block_average(bgr: np.ndarray, block_size: int = 10) -> np.ndarray:
    """Divide image into (block_size x block_size) tiles and fill each tile with its exact mean color."""
    bs = int(block_size)
    if bs <= 1:
        return bgr.copy()

    h, w = bgr.shape[:2]
    c = bgr.shape[2] if bgr.ndim == 3 else 1
    if h == 0 or w == 0:
        return bgr.copy()

    if h % bs == 0 and w % bs == 0:
        bh, bw = h // bs, w // bs
        if bgr.ndim == 3:
            blocks = bgr.reshape(bh, bs, bw, bs, c)
            means = np.rint(blocks.mean(axis=(1, 3))).astype(np.uint8)
            return np.repeat(np.repeat(means, bs, axis=0), bs, axis=1)
        blocks = bgr.reshape(bh, bs, bw, bs)
        means = np.rint(blocks.mean(axis=(1, 3))).astype(np.uint8)
        return np.repeat(np.repeat(means, bs, axis=0), bs, axis=1)

    out = np.empty_like(bgr)
    for y in range(0, h, bs):
        y1 = min(h, y + bs)
        for x in range(0, w, bs):
            x1 = min(w, x + bs)
            tile = bgr[y:y1, x:x1]
            if bgr.ndim == 3:
                out[y:y1, x:x1] = np.rint(tile.mean(axis=(0, 1))).astype(np.uint8)
            else:
                out[y:y1, x:x1] = np.rint(tile.mean()).astype(np.uint8)
    return out


def encode_bgr_to_jpeg(
    bgr: np.ndarray,
    quality: int = 62,
    max_bytes: int = 32000,
    width: int = TARGET_W,
    height: int = TARGET_H,
    privacy_block_size: int = 0,
) -> Optional[bytes]:
    """Fit frame to 320x240, optionally apply privacy block-averaging, and encode to baseline JPEG."""
    fitted = resize_letterbox(bgr, width, height)
    if privacy_block_size and privacy_block_size > 1:
        fitted = pixelate_block_average(fitted, block_size=privacy_block_size)
    q = max(20, min(90, int(quality)))
    for _ in range(4):
        ok, buf = cv2.imencode(".jpg", fitted, [int(cv2.IMWRITE_JPEG_QUALITY), q])
        if not ok:
            return None
        data = buf.tobytes()
        if len(data) <= max_bytes or q <= 25:
            return data
        q = max(25, q - 15)
    return data


class VideoSource:
    """Base interface for PC -> CoreS3 remote participant video sources."""

    name: str = "base"

    def grab_bgr(self) -> Optional[np.ndarray]:
        raise NotImplementedError

    def grab_jpeg(self, quality: int = 62, privacy_block_size: int = 0) -> Optional[bytes]:
        frame = self.grab_bgr()
        if frame is None:
            return None
        return encode_bgr_to_jpeg(
            frame, quality=quality, privacy_block_size=privacy_block_size
        )

    def close(self) -> None:
        pass


class TestCardSource(VideoSource):
    """Animated test card for Stage 1 local verification (no webcam/Discord needed)."""

    __test__ = False
    name = "testcard"

    def __init__(self) -> None:
        self._frame_idx = 0
        self._start = time.monotonic()

    def grab_bgr(self) -> Optional[np.ndarray]:
        img = np.zeros((TARGET_H, TARGET_W, 3), dtype=np.uint8)
        # SMPTE-like top color bars
        colors = [
            (220, 220, 220),
            (0, 210, 210),
            (210, 210, 0),
            (0, 200, 0),
            (200, 0, 200),
            (0, 0, 210),
            (210, 0, 0),
        ]
        bar_w = TARGET_W // len(colors)
        for i, col in enumerate(colors):
            x0 = i * bar_w
            x1 = TARGET_W if i == len(colors) - 1 else (i + 1) * bar_w
            img[0:130, x0:x1] = col

        # Dark info strip with moving animation indicator
        img[130:TARGET_H, :] = (24, 28, 38)
        t = time.monotonic() - self._start
        cx = int(40 + ((t * 90) % (TARGET_W - 80)))
        cv2.circle(img, (cx, 152), 10, (80, 220, 255), -1)

        cv2.putText(
            img,
            "REMOTE VIDEO TEST",
            (26, 192),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.75,
            (245, 245, 245),
            2,
            cv2.LINE_AA,
        )
        cv2.putText(
            img,
            f"Frame #{self._frame_idx:04d}  {t:6.1f}s",
            (26, 224),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (150, 220, 170),
            1,
            cv2.LINE_AA,
        )
        self._frame_idx += 1
        return img


class ScreenRegionSource(VideoSource):
    """Captures a screen region (e.g. Discord remote participant video tile) via mss."""

    name = "screen"

    def __init__(self, region: Optional[CaptureRegion] = None) -> None:
        import mss

        self._sct = mss.mss()
        if region is None:
            mon = self._sct.monitors[1]
            # Default to a centered 640x480 region on the primary monitor
            w = min(640, mon["width"])
            h = min(480, mon["height"])
            region = CaptureRegion(
                left=mon["left"] + (mon["width"] - w) // 2,
                top=mon["top"] + (mon["height"] - h) // 2,
                width=w,
                height=h,
            )
        self.region = region

    def set_region(self, region: CaptureRegion) -> None:
        self.region = region

    def grab_bgr(self) -> Optional[np.ndarray]:
        try:
            raw = self._sct.grab(self.region.to_mss())
            bgra = np.asarray(raw)
            return cv2.cvtColor(bgra, cv2.COLOR_BGRA2BGR)
        except Exception as exc:
            logger.debug("Screen capture error: %s", exc)
            return None

    def close(self) -> None:
        try:
            self._sct.close()
        except Exception:
            pass


class WebcamSource(VideoSource):
    """Captures local PC webcam (handy for Stage 1 solo video verification)."""

    name = "webcam"

    def __init__(self, camera_index: int = 0) -> None:
        self._cap = cv2.VideoCapture(camera_index)
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.ok = self._cap.isOpened()
        if not self.ok:
            logger.warning("Failed to open local webcam index %d", camera_index)

    def grab_bgr(self) -> Optional[np.ndarray]:
        if not self.ok:
            return None
        ret, frame = self._cap.read()
        return frame if ret else None

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
