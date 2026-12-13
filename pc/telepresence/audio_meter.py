"""PC audio output peak meter for Stack-chan Face mode lip-sync."""

from __future__ import annotations

import logging
import math
import sys
import time
from typing import Optional

logger = logging.getLogger(__name__)


class LipSyncEnvelope:
    """Noise-gated, smoothed envelope follower converting raw peak [0..1] to mouth openness [0..1]."""

    def __init__(
        self,
        noise_floor: float = 0.02,
        gain: float = 3.0,
        attack: float = 0.65,
        release: float = 0.30,
    ) -> None:
        self.noise_floor = noise_floor
        self.gain = gain
        self.attack = attack
        self.release = release
        self._value = 0.0

    def update(self, raw_peak: float) -> float:
        level = max(0.0, float(raw_peak) - self.noise_floor) * self.gain
        level = max(0.0, min(1.0, level))
        alpha = self.attack if level > self._value else self.release
        self._value += (level - self._value) * alpha
        if self._value < 0.01:
            self._value = 0.0
        return self._value


class SystemAudioMeter:
    """Reads Windows default output device peak level via pycaw (WASAPI IAudioMeterInformation)."""

    def __init__(
        self,
        noise_floor: float = 0.02,
        gain: float = 3.2,
    ) -> None:
        self._env = LipSyncEnvelope(noise_floor=noise_floor, gain=gain)
        self._meter = None
        self._com_initialized = False
        self._available = False
        self._synthetic = False
        self._init_wasapi()

    @property
    def available(self) -> bool:
        return self._available

    @property
    def synthetic(self) -> bool:
        return self._synthetic

    @synthetic.setter
    def synthetic(self, value: bool) -> None:
        self._synthetic = bool(value)

    def _init_wasapi(self) -> None:
        if sys.platform != "win32":
            logger.info("WASAPI audio meter is Windows-only; using 0.0 unless synthetic mode is on")
            return
        try:
            import comtypes
            from ctypes import POINTER, cast
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

            comtypes.CoInitialize()
            self._com_initialized = True
            speakers = AudioUtilities.GetSpeakers()
            # pycaw >= 20240210 may wrap IMMDevice in AudioDevice or return raw IMMDevice
            if hasattr(speakers, "EndpointVolume"):
                # Newer pycaw AudioDevice wrapper exposes _dev
                dev = getattr(speakers, "_dev", speakers)
            else:
                dev = speakers
            iface = dev.Activate(IAudioMeterInformation._iid_, comtypes.CLSCTX_ALL, None)
            self._meter = cast(iface, POINTER(IAudioMeterInformation))
            self._available = True
            logger.info("WASAPI system output audio meter initialized")
        except Exception as exc:
            logger.warning("WASAPI audio meter unavailable (%s); lip-sync will stay idle unless synthetic test mode is enabled", exc)
            self._available = False

    def read_level(self) -> float:
        if self._synthetic:
            # Speech-like modulated envelope for Stage 1 local testing without audio playback
            t = time.monotonic()
            syllable = 0.5 + 0.5 * math.sin(t * 9.5)
            phrase = 1.0 if (math.sin(t * 1.4) > -0.25) else 0.0
            raw = 0.35 * syllable * phrase
            return self._env.update(raw)

        if not self._available or self._meter is None:
            return self._env.update(0.0)

        try:
            peak = float(self._meter.GetPeakValue())
            return self._env.update(peak)
        except Exception:
            return self._env.update(0.0)

    def close(self) -> None:
        self._meter = None
        if self._com_initialized:
            try:
                import comtypes

                comtypes.CoUninitialize()
            except Exception:
                pass
            self._com_initialized = False
