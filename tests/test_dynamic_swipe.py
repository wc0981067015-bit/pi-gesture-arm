"""Dynamic 揮手上下方向測試（不需要攝影機或硬體）。"""

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

sys.modules.setdefault("cv2", types.ModuleType("cv2"))
_numpy_stub = types.ModuleType("numpy")
_numpy_stub.ndarray = object
sys.modules.setdefault("numpy", _numpy_stub)

import config
from app import VisionArmSystem


class FakeArm:
    def __init__(self):
        self.nudges = []

    def nudge_servo(self, servo_id, delta):
        self.nudges.append((servo_id, delta))


def run(cmd):
    system = object.__new__(VisionArmSystem)
    system.arm = FakeArm()
    system._handle_dynamic_command(cmd)
    return system.arm.nudges


def test_swipe_up_moves_shoulder_up():
    # 實機確認：肩部角度變小 = 手臂往上（2026-12-22）。
    nudges = run("SWIPE_UP")
    assert nudges[0] == (1, -config.SWIPE_STEP_DEG)


def test_swipe_down_moves_shoulder_down():
    nudges = run("SWIPE_DOWN")
    assert nudges[0] == (1, +config.SWIPE_STEP_DEG)
