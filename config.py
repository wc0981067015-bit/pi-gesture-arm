"""
樹莓派視覺動態手勢控制機械手臂 - 全域設定檔
可依實際硬體接線、伺服馬達型號與攝影機類型微調以下參數。
"""

import os

# === 伺服器設定 ===
HOST = os.environ.get("ARM_HOST", "0.0.0.0")
PORT = int(os.environ.get("ARM_PORT", "5050"))
ACCESS_TOKEN = os.environ.get("ARM_ACCESS_TOKEN", "")  # 網頁控制台存取碼；未設定時 app.py 會產生隨機碼，設為 off 則停用存取碼

# === 攝影機設定 ===
# CAMERA_TYPE: "auto" (優先嘗試 Picamera2，失敗改用 USB Webcam), "usb", "picamera2", "mock"
CAMERA_TYPE = os.environ.get("ARM_CAMERA_TYPE", "auto")
CAMERA_INDEX = int(os.environ.get("ARM_CAMERA_INDEX", "0"))
FRAME_WIDTH = 640
FRAME_HEIGHT = 480
CAMERA_FPS = 30
FLIP_HORIZONTAL = True  # 鏡像翻轉，讓操作者的左右方向與畫面一致

# === 舵機驅動設定 ===
# SERVO_DRIVER:
#   "auto"    -> 自動偵測 I2C PCA9685 (0x40)，若無則嘗試 GPIO，最後退回 mock 模擬模式
#   "pca9685" -> I2C PWM 擴充板 (預設 0x40)
#   "gpio"    -> 樹莓派 GPIO 直接輸出 PWM (支援 pigpio 或 RPi.GPIO)
#   "mock"    -> 純軟體模擬模式 (無實體硬體時測試網頁與手勢辨識用)
SERVO_DRIVER = os.environ.get("ARM_SERVO_DRIVER", "auto")

# PCA9685 設定
I2C_BUS = 1
PCA9685_ADDRESS = 0x40
PWM_FREQUENCY = 50  # 標準舵機 50Hz

# 脈寬範圍 (微秒 us)，多數 MG996R / DS3218 / SG90 適用 500~2500us
SERVO_MIN_PULSE_US = 500
SERVO_MAX_PULSE_US = 2500

# GPIO 直接控制時的 BCM 腳位對照
# 本機實測（2026-12-15）：此機械手臂不使用 PCA9685，而是 pigpio GPIO 直接控制。
# 腳位依樹莓派舊程式 ArmPiControl(20200819) 與實機逐軸測試確認。
# 邏輯軸順序固定為底座、肩部、肘部、腕部俯仰、腕部旋轉、夾爪。
# 2026-12-15 逐一實機確認：舊程式清單 [12,16,20,21,19,13] 的順序是
# 夾爪、腕部旋轉、腕部俯仰、肘部、肩部、底座，與邏輯軸順序不同。
GPIO_SERVO_PINS = {
    0: 13,  # 底座旋轉 (Base)
    1: 19,  # 肩部 (Shoulder)
    2: 21,  # 肘部 (Elbow)
    3: 20,  # 腕部俯仰 (Wrist Pitch)
    4: 16,  # 腕部旋轉 (Wrist Roll)
    5: 12,  # 夾爪 (Gripper)
}

# === 6 軸機械手臂關節定義與安全限制 ===
# 請務必先用 probe_hardware.py 測試各軸轉動方向與極限，避免機構撞擊卡死！
SERVOS = [
    {
        "id": 0,
        "port": 6,  # 舊程式清單第 6 個接口
        "name": "底座旋轉 (Base)",
        "min_angle": 10.0,
        "max_angle": 170.0,
        "home_angle": 90.0,
        "invert": False,
    },
    {
        "id": 1,
        "port": 5,  # 舊程式清單第 5 個接口
        "name": "肩部關節 (Shoulder)",
        "min_angle": 25.0,
        "max_angle": 155.0,
        "home_angle": 88.2,  # GPIO 19 對應舊程式初始脈寬 1480us
        "invert": False,
    },
    {
        "id": 2,
        "port": 4,  # 舊程式清單第 4 個接口
        "name": "肘部關節 (Elbow)",
        "min_angle": 20.0,
        "max_angle": 160.0,
        "home_angle": 91.8,  # GPIO 21 對應舊程式初始脈寬 1520us
        "invert": False,
    },
    {
        "id": 3,
        "port": 3,  # 舊程式清單第 3 個接口
        "name": "腕部俯仰 (Wrist Pitch)",
        "min_angle": 0.0,  # 舊程式 armpiInit 原點脈寬 508us，約 0.7 度
        "max_angle": 165.0,
        "home_angle": 90.0,  # GPIO 20 對應舊程式初始脈寬 1500us
        "invert": False,
    },
    {
        "id": 4,
        "port": 2,  # 舊程式清單第 2 個接口
        "name": "腕部旋轉 (Wrist Roll)",
        "min_angle": 10.0,
        "max_angle": 170.0,
        "home_angle": 90.0,  # GPIO 16 對應舊程式初始脈寬 1500us
        "invert": False,
    },
    {
        "id": 5,
        "port": 1,  # 舊程式清單第 1 個接口
        "name": "夾爪開合 (Gripper)",
        "min_angle": 25.0,   # 張開角度 (依實際夾爪機構調整)
        "max_angle": 135.0,  # 閉合角度 (勿過度閉合以免堵轉過熱)
        "home_angle": 90.0,  # GPIO 12 對應舊程式初始脈寬 1500us
        "invert": False,
    },
]

# 回到原點姿勢（邏輯軸：底座、肩部、肘部、腕部俯仰、腕部旋轉、夾爪）。
# 依舊程式 ArmPiControl 的 armpiInit 脈寬（舊清單順序）
# [1500, 1500, 508, 751, 1219, 1500]us 換算；外觀為肘部彎曲、夾爪朝前，
# 不是 SERVOS.home_angle 的舵機中立直立姿勢。follow 範圍仍以中立姿勢為中心。
HOME_POSE_ANGLES = [90.0, 64.7, 22.6, 0.7, 90.0, 90.0]

# 平滑移動限制：每次更新最大變化角度 (度/步) 與更新週期 (秒)
CONTROL_LOOP_INTERVAL = 0.03  # 約 33 Hz
DEFAULT_MAX_STEP_DEG = 3.5    # 防止舵機瞬間高速甩動

# === 視覺手勢控制參數 ===
HAND_DETECTION_CONFIDENCE = 0.65
HAND_TRACKING_CONFIDENCE = 0.60

# 即時跟隨模式平滑係數 (0.05 ~ 0.6，越小越平順但延遲略增)
DEFAULT_EMA_ALPHA = 0.25

# Follow 模式專用安全角度範圍 (min, max)，刻意比 SERVOS 的硬體上下限窄。
# 實機曾因 follow 直接映射到硬體極限（肘部 160 度、夾爪 25 度）而頂住機構，
# 因此 follow 只允許在 home 附近約 +/-30 度內活動；手動模式仍可使用完整範圍。
FOLLOW_ANGLE_RANGES = [
    (60.0, 120.0),   # 底座 (home 90 +/- 30)
    (58.2, 118.2),   # 肩部 (home 88.2 +/- 30)
    (61.8, 121.8),   # 肘部 (home 91.8 +/- 30)
    (60.0, 120.0),   # 腕部俯仰
    (60.0, 120.0),   # 腕部旋轉
    (60.0, 120.0),   # 夾爪，避免張開/閉合到機構極限堵轉
]

# Follow 肩部上下非對稱範圍（僅即時跟隨模式，IMU 仍用上面的對稱範圍）。
# 實機確認肩部角度變小 = 手臂往上、變大 = 往下；依使用者需求
# 向上幅度調小（home 88.2 - 15 = 73.2）、向下幅度調大（home 88.2 + 40 = 128.2）。
FOLLOW_SHOULDER_RANGE = (73.2, 128.2)

# 動態揮手軌跡判定參數
SWIPE_HISTORY_LEN = 12        # 取樣幀數視窗
SWIPE_MIN_DISPLACEMENT = 0.16 # 畫面比例位移門檻 (0.16 = 16% 畫面寬/高)
SWIPE_COOLDOWN_SEC = 0.8      # 動態手勢觸發冷卻時間 (秒)
SWIPE_STEP_DEG = 18.0         # 每次揮手觸發的角度變化量

# === 六軸 IMU（ESP32 + MPU6050）操控設定 ===
# ESP32 以 Wi-Fi UDP 傳送 JSON: {"pitch": 度, "roll": 度, "gz": deg/s}
IMU_UDP_PORT = int(os.environ.get("ARM_IMU_UDP_PORT", "5051"))
IMU_TIMEOUT_SEC = 0.5        # 超過此時間沒收到封包視為斷線，手臂保持不動
IMU_DEADZONE_DEG = 3.0       # 傾角死區，避免手抖造成微動
IMU_MAX_TILT_DEG = 45.0      # 傾到此角度時關節到達安全範圍邊界
IMU_EMA_ALPHA = 0.35         # 樹莓派端二次平滑
