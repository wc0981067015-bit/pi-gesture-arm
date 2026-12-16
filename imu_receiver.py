"""
六軸 IMU（ESP32 + MPU6050）接收與姿態映射。

ESP32 端以 Wi-Fi UDP 傳送 JSON 封包，例如：
    {"pitch": 12.3, "roll": -8.5, "gz": 1.2}
pitch 為前後傾角、roll 為左右傾角（度），gz 為 Z 軸角速度（deg/s，選填）。

映射原則（沿用 follow 模式安全範圍，中立 home 約 ±30°）：
    roll  -> 底座旋轉
    pitch -> 肩部（主）、肘部與腕部俯仰（輔助，保持夾爪大致水平）
    夾爪與腕部旋轉不由 IMU 控制，維持網頁按鈕/滑桿操作。
"""

import json
import logging
import socket
import threading
import time
from typing import List, Optional

import config

logger = logging.getLogger("pi-gesture-arm.imu")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def imu_to_angles(pitch: float, roll: float, current_angles: List[float]) -> List[float]:
    """把傾角映射成六軸目標角度，結果必在 FOLLOW_ANGLE_RANGES 內。"""
    def scale(tilt: float) -> float:
        if abs(tilt) < config.IMU_DEADZONE_DEG:
            return 0.0
        ratio = _clamp(tilt / config.IMU_MAX_TILT_DEG, -1.0, 1.0)
        return ratio * 30.0

    homes = [spec["home_angle"] for spec in config.SERVOS]
    roll_offset = scale(roll)
    pitch_offset = scale(pitch)
    targets = [
        homes[0] + roll_offset,          # 底座：左右傾
        homes[1] + pitch_offset,         # 肩部：前後傾
        homes[2] - pitch_offset * 0.5,   # 肘部：反向補償
        homes[3] - pitch_offset * 0.5,   # 腕部俯仰：保持夾爪水平
        current_angles[4],               # 腕部旋轉：IMU 不控制
        current_angles[5],               # 夾爪：IMU 不控制
    ]
    return [
        _clamp(angle, low, high)
        for angle, (low, high) in zip(targets, config.FOLLOW_ANGLE_RANGES)
    ]


class ImuReceiver:
    """背景 UDP 接收執行緒，保存最新一筆姿態與接收時間。"""

    def __init__(self, port: Optional[int] = None):
        self.port = port or config.IMU_UDP_PORT
        self._lock = threading.Lock()
        self._pitch: Optional[float] = None
        self._roll: Optional[float] = None
        self._last_rx: float = 0.0
        self._running = True
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("0.0.0.0", self.port))
        self._sock.settimeout(0.5)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        logger.info("IMU UDP 接收已啟動，port=%d", self.port)

    def _loop(self) -> None:
        while self._running:
            try:
                data, _addr = self._sock.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                payload = json.loads(data.decode("utf-8"))
                pitch = float(payload["pitch"])
                roll = float(payload["roll"])
            except (ValueError, KeyError, TypeError, UnicodeDecodeError):
                continue
            with self._lock:
                if self._pitch is None:
                    self._pitch, self._roll = pitch, roll
                else:
                    a = config.IMU_EMA_ALPHA
                    self._pitch = a * pitch + (1 - a) * self._pitch
                    self._roll = a * roll + (1 - a) * self._roll
                self._last_rx = time.time()

    def latest(self):
        """回傳 (pitch, roll, 是否在線)。"""
        with self._lock:
            online = (
                self._pitch is not None
                and time.time() - self._last_rx <= config.IMU_TIMEOUT_SEC
            )
            return self._pitch, self._roll, online

    def close(self) -> None:
        self._running = False
        try:
            self._sock.close()
        except OSError:
            pass
