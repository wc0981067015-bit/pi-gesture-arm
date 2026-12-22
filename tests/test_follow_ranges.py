"""Follow 模式安全範圍測試（不需要攝影機或 MediaPipe）。"""

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# gesture_recognizer 會 import cv2/numpy；測試映射邏輯時以空模組替代。
sys.modules.setdefault("cv2", types.ModuleType("cv2"))
_numpy_stub = types.ModuleType("numpy")
_numpy_stub.ndarray = object
sys.modules.setdefault("numpy", _numpy_stub)

import config
from gesture_recognizer import GestureRecognizer


class Point:
    def __init__(self, x, y):
        self.x = x
        self.y = y


def make_landmarks(palm_x, palm_y, palm_size=0.28, pinch=0.0):
    lm = [Point(palm_x, palm_y) for _ in range(21)]
    lm[0] = Point(palm_x, palm_y + palm_size / 2)       # wrist
    lm[9] = Point(palm_x, palm_y - palm_size / 2)       # middle MCP
    lm[4] = Point(palm_x, palm_y)                       # thumb tip
    lm[8] = Point(palm_x + pinch, palm_y)               # index tip
    return lm


def compute(lm):
    recognizer = object.__new__(GestureRecognizer)
    recognizer.ema_alpha = 1.0
    recognizer._smoothed_angles = None
    angles, _ = recognizer._compute_follow_angles(lm)
    return angles


def test_follow_ranges_inside_hardware_limits_and_contain_home():
    assert len(config.FOLLOW_ANGLE_RANGES) == len(config.SERVOS)
    for (low, high), servo in zip(config.FOLLOW_ANGLE_RANGES, config.SERVOS):
        assert servo["min_angle"] < low < servo["home_angle"] < high < servo["max_angle"]


def test_follow_extremes_stay_inside_safe_ranges():
    cases = [
        make_landmarks(0.0, 0.0, palm_size=0.5, pinch=0.0),
        make_landmarks(1.0, 1.0, palm_size=0.01, pinch=1.0),
        make_landmarks(0.5, 0.5, palm_size=0.19, pinch=0.1),
    ]
    effective = list(config.FOLLOW_ANGLE_RANGES)
    effective[1] = config.FOLLOW_SHOULDER_RANGE
    for lm in cases:
        angles = compute(lm)
        for angle, (low, high) in zip(angles, effective):
            assert low <= angle <= high


def test_gpio_pins_and_home_match_measured_hardware():
    assert [config.GPIO_SERVO_PINS[i] for i in range(6)] == [13, 19, 21, 20, 16, 12]
    assert [s["home_angle"] for s in config.SERVOS] == [90.0, 88.2, 91.8, 90.0, 90.0, 90.0]


def test_hand_up_moves_shoulder_up():
    # 實機確認：肩部角度變小 = 手臂往上；手往上（palm_y 小）應給較小肩部角度，
    # 腕部俯仰反向補償（角度變大）。
    hand_up = compute(make_landmarks(0.5, 0.2))
    hand_down = compute(make_landmarks(0.5, 0.8))
    assert hand_up[1] < hand_down[1]
    assert hand_up[3] > hand_down[3]


def test_follow_shoulder_range_is_asymmetric():
    # 向上（角度變小）幅度 15 度、向下（角度變大）幅度 40 度。
    low, high = config.FOLLOW_SHOULDER_RANGE
    home = config.SERVOS[1]["home_angle"]
    assert abs((home - low) - 15.0) < 1e-9
    assert abs((high - home) - 40.0) < 1e-9
    hand_up = compute(make_landmarks(0.5, 0.0))
    hand_down = compute(make_landmarks(0.5, 1.0))
    assert hand_up[1] == low
    assert hand_down[1] == high


def test_home_pose_matches_legacy_armpi_init():
    assert config.HOME_POSE_ANGLES == [90.0, 64.7, 22.6, 0.7, 90.0, 90.0]
    for angle, spec in zip(config.HOME_POSE_ANGLES, config.SERVOS):
        assert spec["min_angle"] <= angle <= spec["max_angle"]
