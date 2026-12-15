"""
樹莓派硬體探測與快速驗證工具
用途：
1. 掃描 I2C 匯流排，確認擴充板是否使用 PCA9685 (通常為 0x40) 或其他 I2C 晶片
2. 測試攝影機是否可正常擷取影像
3. 互動式小幅度微調 1~6 號舵機，確認每一個通道對應哪一個機械手臂關節與轉向
"""

import sys
import time

import config
from servo_driver import PCA9685Backend, GPIOPWMBackend


def scan_i2c():
    print("\n=== [1] I2C 裝置掃描 (Bus 1) ===")
    try:
        import smbus2

        bus = smbus2.SMBus(config.I2C_BUS)
        found = []
        for addr in range(0x03, 0x78):
            try:
                bus.read_byte(addr)
                found.append(f"0x{addr:02X}")
            except Exception:
                pass
        bus.close()
        if found:
            print("偵測到的 I2C 位址:", ", ".join(found))
            if f"0x{config.PCA9685_ADDRESS:02X}" in found:
                print(f"-> 找到 PCA9685 預設位址 0x{config.PCA9685_ADDRESS:02X}！")
        else:
            print("未掃描到任何 I2C 裝置。若確定插在 I2C，請確認 raspi-config 已開啟 I2C；")
            print("否則您的黑色擴充板可能是直接透過樹莓派 GPIO 腳位輸出 PWM。")
        return found
    except Exception as exc:
        print(f"I2C 掃描略過或失敗: {exc}")
        return []


def check_camera():
    print("\n=== [2] 攝影機測試 ===")
    try:
        import cv2

        cap = cv2.VideoCapture(config.CAMERA_INDEX)
        if cap.isOpened():
            ok, frame = cap.read()
            cap.release()
            if ok and frame is not None:
                print(f"USB Webcam (index={config.CAMERA_INDEX}) 正常！解析度: {frame.shape[1]}x{frame.shape[0]}")
                return
        print(f"USB Webcam (index={config.CAMERA_INDEX}) 未開啟，嘗試檢查 Picamera2...")
    except Exception as exc:
        print(f"OpenCV 攝影機測試失敗: {exc}")

    try:
        from picamera2 import Picamera2

        picam = Picamera2()
        picam.start()
        frame = picam.capture_array()
        picam.stop()
        print(f"Picamera2 正常！解析度: {frame.shape[1]}x{frame.shape[0]}")
    except Exception as exc:
        print(f"Picamera2 測試失敗: {exc}")


def angle_to_pulse(angle: float) -> float:
    return config.SERVO_MIN_PULSE_US + (angle / 180.0) * (
        config.SERVO_MAX_PULSE_US - config.SERVO_MIN_PULSE_US
    )


def test_servos(use_pca9685: bool):
    print("\n=== [3] 舵機通道安全微動測試 ===")
    print("注意：每個通道只會在 90° -> 100° -> 80° -> 90° 小幅度擺動，請注意安全。")
    answer = input("是否開始測試 1~6 號舵機？(y/N): ").strip().lower()
    if answer != "y":
        return

    if use_pca9685:
        backend = PCA9685Backend(config.I2C_BUS, config.PCA9685_ADDRESS, config.PWM_FREQUENCY)
    else:
        backend = GPIOPWMBackend(config.GPIO_SERVO_PINS, config.PWM_FREQUENCY)

    try:
        for spec in config.SERVOS:
            ch = spec["id"]
            input(f"\n按 Enter 測試第 {spec['port']} 號接口 [{spec['name']}] ...")
            for deg in (90, 102, 78, 90):
                backend.set_pulse_us(ch, angle_to_pulse(deg))
                time.sleep(0.45)
            print(f"第 {spec['port']} 號接口測試完成。")
    finally:
        backend.close()
        print("已釋放所有舵機訊號。")


if __name__ == "__main__":
    found_addrs = scan_i2c()
    check_camera()
    has_pca = f"0x{config.PCA9685_ADDRESS:02X}" in found_addrs
    if "--servos" in sys.argv or len(sys.argv) == 1:
        try:
            test_servos(use_pca9685=has_pca)
        except KeyboardInterrupt:
            print("\n使用者中斷測試。")
