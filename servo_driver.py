"""
機械手臂伺服馬達驅動模組
支援三種後端：
1. PCA9685 (透過 smbus2 直接讀寫 I2C 暫存器，無相依套件衝突)
2. GPIO PWM (支援 pigpio 硬體定時 PWM 或 RPi.GPIO)
3. Mock 模擬模式 (無實體硬體時可正常測試網頁與手勢辨識)
"""

import logging
import math
import threading
import time
from typing import Dict, List, Optional

import config

logger = logging.getLogger(__name__)


class BaseServoBackend:
    name = "base"

    def set_pulse_us(self, channel: int, pulse_us: float) -> None:
        raise NotImplementedError

    def release_all(self) -> None:
        pass

    def close(self) -> None:
        self.release_all()


class PCA9685Backend(BaseServoBackend):
    """使用 smbus2 直接驅動 PCA9685 16 路 PWM 晶片。"""

    name = "pca9685"
    _MODE1 = 0x00
    _MODE2 = 0x01
    _PRESCALE = 0xFE
    _LED0_ON_L = 0x06
    _ALL_LED_OFF_H = 0xFD

    def __init__(self, bus_num: int = 1, address: int = 0x40, freq: int = 50):
        import smbus2  # 延遲匯入，避免非樹莓派環境啟動失敗

        self._bus = smbus2.SMBus(bus_num)
        self._address = address
        self._freq = freq
        self._init_chip()

    def _init_chip(self) -> None:
        # 讀寫測試，確認 I2C 裝置確實存在
        old_mode = self._bus.read_byte_data(self._address, self._MODE1)
        prescale = int(round(25_000_000.0 / (4096.0 * self._freq)) - 1)

        # 進入睡眠模式才能寫入 PRESCALE
        sleep_mode = (old_mode & 0x7F) | 0x10
        self._bus.write_byte_data(self._address, self._MODE1, sleep_mode)
        self._bus.write_byte_data(self._address, self._PRESCALE, prescale)
        self._bus.write_byte_data(self._address, self._MODE1, old_mode & 0xEF)
        time.sleep(0.005)
        # 啟用 Auto-Increment (AI=1, bit 5) 與 Restart (bit 7)
        self._bus.write_byte_data(self._address, self._MODE1, (old_mode & 0xEF) | 0xA0)
        # OUTDRV=1 (totem pole)
        self._bus.write_byte_data(self._address, self._MODE2, 0x04)

    def set_pulse_us(self, channel: int, pulse_us: float) -> None:
        period_us = 1_000_000.0 / self._freq
        ticks = int(round((pulse_us / period_us) * 4096.0))
        ticks = max(0, min(4095, ticks))
        reg = self._LED0_ON_L + 4 * channel
        self._bus.write_i2c_block_data(
            self._address,
            reg,
            [0, 0, ticks & 0xFF, (ticks >> 8) & 0x0F],
        )

    def release_all(self) -> None:
        try:
            # 設定 ALL_LED_OFF_H 的 bit 4 (FULL_OFF) 關閉全部輸出
            self._bus.write_byte_data(self._address, self._ALL_LED_OFF_H, 0x10)
        except Exception as exc:
            logger.warning("PCA9685 release_all 失敗: %s", exc)

    def close(self) -> None:
        self.release_all()
        try:
            self._bus.close()
        except Exception:
            pass


class GPIOPWMBackend(BaseServoBackend):
    """直接透過樹莓派 GPIO 腳位輸出 50Hz 舵機 PWM (優先使用 pigpio 降低抖動)。"""

    name = "gpio"

    def __init__(self, pin_map: Dict[int, int], freq: int = 50):
        self._pin_map = pin_map
        self._freq = freq
        self._mode = None
        self._pi = None
        self._pwm_objs = {}

        try:
            import pigpio

            pi = pigpio.pi()
            if pi.connected:
                self._pi = pi
                self._mode = "pigpio"
                self.name = "gpio(pigpio)"
                return
        except Exception:
            pass

        import RPi.GPIO as GPIO

        self._gpio = GPIO
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        for ch, pin in self._pin_map.items():
            GPIO.setup(pin, GPIO.OUT)
            pwm = GPIO.PWM(pin, self._freq)
            pwm.start(0)
            self._pwm_objs[ch] = pwm
        self._mode = "rpi_gpio"
        self.name = "gpio(RPi.GPIO)"

    def set_pulse_us(self, channel: int, pulse_us: float) -> None:
        pin = self._pin_map.get(channel)
        if pin is None:
            return
        if self._mode == "pigpio":
            self._pi.set_servo_pulsewidth(pin, int(round(pulse_us)))
        elif self._mode == "rpi_gpio":
            period_us = 1_000_000.0 / self._freq
            duty = max(0.0, min(100.0, (pulse_us / period_us) * 100.0))
            self._pwm_objs[channel].ChangeDutyCycle(duty)

    def release_all(self) -> None:
        if self._mode == "pigpio" and self._pi is not None:
            for pin in self._pin_map.values():
                self._pi.set_servo_pulsewidth(pin, 0)
        elif self._mode == "rpi_gpio":
            for pwm in self._pwm_objs.values():
                pwm.ChangeDutyCycle(0)

    def close(self) -> None:
        self.release_all()
        if self._mode == "pigpio" and self._pi is not None:
            self._pi.stop()
        elif self._mode == "rpi_gpio":
            for pwm in self._pwm_objs.values():
                pwm.stop()
            self._gpio.cleanup()


class MockServoBackend(BaseServoBackend):
    """無硬體時的模擬後端。"""

    name = "mock"

    def __init__(self):
        self.last_pulses: Dict[int, float] = {}

    def set_pulse_us(self, channel: int, pulse_us: float) -> None:
        self.last_pulses[channel] = pulse_us


def create_backend(preferred: str = "auto") -> BaseServoBackend:
    preferred = (preferred or "auto").lower()

    if preferred == "mock":
        logger.info("使用模擬舵機後端 (mock)")
        return MockServoBackend()

    if preferred in ("auto", "pca9685"):
        try:
            backend = PCA9685Backend(
                bus_num=config.I2C_BUS,
                address=config.PCA9685_ADDRESS,
                freq=config.PWM_FREQUENCY,
            )
            logger.info("成功連接 PCA9685 (I2C bus=%d, addr=0x%02X)", config.I2C_BUS, config.PCA9685_ADDRESS)
            return backend
        except Exception as exc:
            if preferred == "pca9685":
                logger.error("PCA9685 初始化失敗，改用模擬模式: %s", exc)
                return MockServoBackend()
            logger.info("未偵測到 PCA9685 (%s)，嘗試 GPIO PWM...", exc)

    if preferred in ("auto", "gpio"):
        try:
            backend = GPIOPWMBackend(config.GPIO_SERVO_PINS, freq=config.PWM_FREQUENCY)
            logger.info("成功啟用 %s 舵機驅動", backend.name)
            return backend
        except Exception as exc:
            logger.warning("GPIO PWM 初始化失敗 (%s)，退回模擬模式 (mock)", exc)

    return MockServoBackend()


class ArmController:
    """管理 6 軸機械手臂角度限制、平滑插值與緊急停止。"""

    def __init__(self, driver_mode: Optional[str] = None):
        self._lock = threading.Lock()
        self._specs = list(config.SERVOS)
        self._backend = create_backend(driver_mode or config.SERVO_DRIVER)

        # 啟動姿勢使用原點姿勢，避免程式重啟時從原點跳回舵機中立直立姿勢。
        home_pose = getattr(config, "HOME_POSE_ANGLES", None)
        initial = [
            float(home_pose[idx]) if home_pose else float(spec["home_angle"])
            for idx, spec in enumerate(self._specs)
        ]
        self._current_angles: List[float] = list(initial)
        self._target_angles: List[float] = list(initial)
        self._max_step_deg: float = float(config.DEFAULT_MAX_STEP_DEG)
        self._estopped: bool = False
        self._running: bool = True

        # 先送出一次初始安全姿態
        self._apply_all_locked()

        self._thread = threading.Thread(target=self._control_loop, daemon=True)
        self._thread.start()

    @property
    def current_angles(self) -> List[float]:
        with self._lock:
            return list(self._current_angles)

    @property
    def backend_name(self) -> str:
        return self._backend.name

    @property
    def is_estopped(self) -> bool:
        with self._lock:
            return self._estopped

    def _clamp_angle(self, idx: int, angle: float) -> float:
        spec = self._specs[idx]
        if math.isnan(angle) or math.isinf(angle):
            return self._target_angles[idx]
        return max(float(spec["min_angle"]), min(float(spec["max_angle"]), float(angle)))

    def _angle_to_pulse_us(self, idx: int, angle: float) -> float:
        spec = self._specs[idx]
        effective_angle = 180.0 - angle if spec.get("invert", False) else angle
        effective_angle = max(0.0, min(180.0, effective_angle))
        ratio = effective_angle / 180.0
        return config.SERVO_MIN_PULSE_US + ratio * (config.SERVO_MAX_PULSE_US - config.SERVO_MIN_PULSE_US)

    def _apply_all_locked(self) -> None:
        if self._estopped:
            return
        for idx, angle in enumerate(self._current_angles):
            pulse = self._angle_to_pulse_us(idx, angle)
            try:
                self._backend.set_pulse_us(idx, pulse)
            except Exception as exc:
                logger.error("寫入第 %d 軸舵機失敗: %s", idx + 1, exc)

    def _control_loop(self) -> None:
        while self._running:
            time.sleep(config.CONTROL_LOOP_INTERVAL)
            with self._lock:
                if self._estopped:
                    continue
                moved = False
                for idx in range(len(self._specs)):
                    diff = self._target_angles[idx] - self._current_angles[idx]
                    if abs(diff) <= 0.05:
                        continue
                    step = max(-self._max_step_deg, min(self._max_step_deg, diff))
                    self._current_angles[idx] += step
                    pulse = self._angle_to_pulse_us(idx, self._current_angles[idx])
                    try:
                        self._backend.set_pulse_us(idx, pulse)
                    except Exception as exc:
                        logger.error("更新第 %d 軸舵機失敗: %s", idx + 1, exc)
                    moved = True
                _ = moved

    def set_servo(self, idx: int, angle: float) -> float:
        with self._lock:
            if self._estopped or not (0 <= idx < len(self._specs)):
                return self._current_angles[idx] if 0 <= idx < len(self._specs) else 0.0
            clamped = self._clamp_angle(idx, angle)
            self._target_angles[idx] = clamped
            return clamped

    def nudge_servo(self, idx: int, delta_deg: float) -> float:
        with self._lock:
            if self._estopped or not (0 <= idx < len(self._specs)):
                return self._current_angles[idx] if 0 <= idx < len(self._specs) else 0.0
            clamped = self._clamp_angle(idx, self._target_angles[idx] + delta_deg)
            self._target_angles[idx] = clamped
            return clamped

    def set_all_targets(self, angles: List[float]) -> None:
        with self._lock:
            if self._estopped:
                return
            for idx in range(min(len(angles), len(self._specs))):
                self._target_angles[idx] = self._clamp_angle(idx, angles[idx])

    def set_max_step(self, max_step_deg: float) -> None:
        with self._lock:
            self._max_step_deg = max(0.5, min(20.0, float(max_step_deg)))

    def go_home(self) -> None:
        with self._lock:
            if self._estopped:
                return
            home_pose = getattr(config, "HOME_POSE_ANGLES", None)
            for idx, spec in enumerate(self._specs):
                angle = home_pose[idx] if home_pose else spec["home_angle"]
                self._target_angles[idx] = self._clamp_angle(idx, float(angle))

    def estop(self) -> None:
        with self._lock:
            self._estopped = True
            self._target_angles = list(self._current_angles)
            self._backend.release_all()
            logger.warning("觸發緊急停止 (E-STOP)，已釋放所有舵機輸出")

    def release_estop(self) -> None:
        with self._lock:
            self._estopped = False
            self._target_angles = list(self._current_angles)
            self._apply_all_locked()
            logger.info("解除緊急停止，恢復舵機控制")

    def get_state(self) -> dict:
        with self._lock:
            servos_info = []
            for idx, spec in enumerate(self._specs):
                servos_info.append(
                    {
                        "id": idx,
                        "port": spec["port"],
                        "name": spec["name"],
                        "min_angle": spec["min_angle"],
                        "max_angle": spec["max_angle"],
                        "home_angle": spec["home_angle"],
                        "current_angle": round(self._current_angles[idx], 1),
                        "target_angle": round(self._target_angles[idx], 1),
                    }
                )
            return {
                "backend": self._backend.name,
                "estopped": self._estopped,
                "max_step_deg": round(self._max_step_deg, 1),
                "servos": servos_info,
            }

    def close(self) -> None:
        self._running = False
        if self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._backend.close()
