"""
攝影機擷取模組
支援：
1. Picamera2 (樹莓派官方 CSI 攝影機)
2. OpenCV USB Webcam
3. Mock 模擬畫面 (未接攝影機時自動退回，方便網頁端測試)
"""

import logging
import os
import threading
import time
from typing import Optional, Tuple

import cv2
import numpy as np

import config

logger = logging.getLogger(__name__)


class CameraStream:
    def __init__(
        self,
        camera_type: str = config.CAMERA_TYPE,
        camera_index: int = config.CAMERA_INDEX,
        width: int = config.FRAME_WIDTH,
        height: int = config.FRAME_HEIGHT,
        flip_horizontal: bool = config.FLIP_HORIZONTAL,
    ):
        self.width = width
        self.height = height
        self.flip_horizontal = flip_horizontal
        self.backend_name = "mock"

        self._cap = None
        self._picam2 = None
        self._lock = threading.Lock()
        self._latest_frame: Optional[np.ndarray] = None
        self._running = True

        self._init_camera(camera_type.lower(), camera_index)
        self._thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._thread.start()

    def _init_picamera2(self) -> bool:
        try:
            from picamera2 import Picamera2

            picam = Picamera2()
            cam_config = picam.create_preview_configuration(
                main={"format": "RGB888", "size": (self.width, self.height)}
            )
            picam.configure(cam_config)
            picam.start()
            self._picam2 = picam
            self.backend_name = "picamera2"
            logger.info("已啟用 Picamera2 (%dx%d)", self.width, self.height)
            return True
        except Exception as exc:
            logger.info("Picamera2 無法使用: %s", exc)
            return False

    def _init_usb(self, index: int) -> bool:
        backends = [None]
        if os.name == "nt" and hasattr(cv2, "CAP_DSHOW"):
            backends.append(cv2.CAP_DSHOW)

        for api in backends:
            try:
                cap = cv2.VideoCapture(index) if api is None else cv2.VideoCapture(index, api)
                if not cap.isOpened():
                    cap.release()
                    continue
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
                cap.set(cv2.CAP_PROP_FPS, config.CAMERA_FPS)
                ok, frame = cap.read()
                if not ok or frame is None:
                    cap.release()
                    continue
                self._cap = cap
                self.backend_name = f"usb({index})"
                logger.info("已啟用 USB 攝影機 index=%d (%dx%d)", index, self.width, self.height)
                return True
            except Exception as exc:
                logger.info("USB 攝影機嘗試失敗: %s", exc)
        return False

    def _init_usb_scan(self, preferred_index: int) -> bool:
        """USB 攝影機重插後 index 可能改變，先試指定 index，再掃描 0~4。"""
        candidates = [preferred_index] + [i for i in range(5) if i != preferred_index]
        for candidate in candidates:
            if self._init_usb(candidate):
                if candidate != preferred_index:
                    logger.info(
                        "指定攝影機 index=%d 不可用，改用 index=%d",
                        preferred_index,
                        candidate,
                    )
                return True
        return False

    def _init_camera(self, camera_type: str, index: int) -> None:
        if camera_type == "mock":
            self.backend_name = "mock"
            return
        if camera_type == "picamera2":
            if self._init_picamera2():
                return
        elif camera_type == "usb":
            if self._init_usb_scan(index):
                return
        else:  # auto: 優先 USB (常見教學架設於上方 USB 鏡頭) 或 Picamera2
            if self._init_usb_scan(index) or self._init_picamera2():
                return

        logger.warning("未偵測到實體攝影機，將使用模擬畫面 (mock)")
        self.backend_name = "mock"

    def _make_mock_frame(self) -> np.ndarray:
        frame = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        frame[:] = (24, 28, 36)
        cv2.rectangle(frame, (16, 16), (self.width - 16, self.height - 16), (60, 120, 200), 2)
        cv2.putText(
            frame,
            "NO CAMERA DETECTED (MOCK STREAM)",
            (36, 70),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.75,
            (100, 200, 255),
            2,
        )
        cv2.putText(
            frame,
            time.strftime("%Y-%m-%d %H:%M:%S"),
            (36, 115),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (200, 210, 220),
            1,
        )
        cv2.putText(
            frame,
            "Connect USB Webcam or Pi Camera and restart app.py",
            (36, 165),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (160, 170, 180),
            1,
        )
        return frame

    def _capture_loop(self) -> None:
        while self._running:
            frame = None
            if self._picam2 is not None:
                try:
                    rgb = self._picam2.capture_array()
                    frame = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                except Exception as exc:
                    logger.error("Picamera2 取像錯誤: %s", exc)
                    time.sleep(0.1)
            elif self._cap is not None:
                ok, raw = self._cap.read()
                if ok and raw is not None:
                    frame = raw
                else:
                    time.sleep(0.05)
            else:
                frame = self._make_mock_frame()
                time.sleep(0.1)

            if frame is not None:
                if self.flip_horizontal:
                    frame = cv2.flip(frame, 1)
                with self._lock:
                    self._latest_frame = frame

    def get_frame(self) -> np.ndarray:
        with self._lock:
            if self._latest_frame is not None:
                return self._latest_frame.copy()
        return self._make_mock_frame()

    def close(self) -> None:
        self._running = False
        if self._thread.is_alive():
            self._thread.join(timeout=1.0)
        if self._cap is not None:
            self._cap.release()
        if self._picam2 is not None:
            try:
                self._picam2.stop()
            except Exception:
                pass
