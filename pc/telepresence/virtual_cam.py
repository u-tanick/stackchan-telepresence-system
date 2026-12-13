"""Optional OBS Virtual Camera output via pyvirtualcam (graceful fallback if unavailable)."""

from __future__ import annotations

import logging
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger(__name__)


class VirtualCameraOutput:
    """Pushes CoreS3 eye-view frames to OBS Virtual Camera when available."""

    def __init__(self, width: int = 640, height: int = 480, fps: int = 15, enabled: bool = True) -> None:
        self.width = width
        self.height = height
        self.fps = fps
        self._cam = None
        self._active = False
        self.device_name: Optional[str] = None
        self.error_reason: Optional[str] = None

        if enabled:
            self._init_cam()
        else:
            self.error_reason = "disabled by option"

    @property
    def active(self) -> bool:
        return self._active and self._cam is not None

    def _init_cam(self) -> None:
        try:
            import pyvirtualcam
        except ImportError:
            self.error_reason = "pyvirtualcam not installed (pip install pyvirtualcam)"
            logger.info("Virtual camera disabled: %s", self.error_reason)
            return

        try:
            self._cam = pyvirtualcam.Camera(
                width=self.width,
                height=self.height,
                fps=self.fps,
                fmt=pyvirtualcam.PixelFormat.RGB,
            )
            self._active = True
            self.device_name = getattr(self._cam, "device", "Virtual Camera")
            logger.info(
                "Virtual camera started: %s (%dx%d @ %dfps)",
                self.device_name,
                self.width,
                self.height,
                self.fps,
            )
        except Exception as exc:
            self.error_reason = (
                f"OBS Virtual Camera not available ({exc}). "
                "Install OBS Studio and start/register OBS Virtual Camera for Stage 2."
            )
            logger.warning("Virtual camera fallback: %s", self.error_reason)
            self._cam = None
            self._active = False

    def send_bgr(self, bgr: np.ndarray) -> None:
        if not self.active or self._cam is None:
            return
        try:
            if bgr.shape[1] != self.width or bgr.shape[0] != self.height:
                bgr = cv2.resize(bgr, (self.width, self.height), interpolation=cv2.INTER_LINEAR)
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            self._cam.send(rgb)
        except Exception as exc:
            logger.debug("Virtual camera frame send error: %s", exc)

    def close(self) -> None:
        self._active = False
        if self._cam is not None:
            try:
                self._cam.close()
            except Exception:
                pass
            self._cam = None
