import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config
from imu_receiver import imu_to_angles

CURRENT = [90.0, 88.2, 91.8, 90.0, 90.0, 90.0]


def test_level_keeps_home():
    angles = imu_to_angles(0.0, 0.0, CURRENT)
    assert angles == CURRENT


def test_deadzone():
    angles = imu_to_angles(2.0, -2.0, CURRENT)
    assert angles == CURRENT


def test_extreme_tilt_stays_in_safe_range():
    for pitch, roll in [(90, 90), (-90, -90), (90, -90), (-90, 90)]:
        angles = imu_to_angles(pitch, roll, CURRENT)
        for angle, (low, high) in zip(angles, config.FOLLOW_ANGLE_RANGES):
            assert low <= angle <= high


def test_roll_moves_base_pitch_moves_shoulder():
    angles = imu_to_angles(45.0, 45.0, CURRENT)
    assert angles[0] == config.FOLLOW_ANGLE_RANGES[0][1]
    assert angles[1] == config.FOLLOW_ANGLE_RANGES[1][1]
    # 夾爪與腕部旋轉不受 IMU 控制
    assert angles[4] == CURRENT[4]
    assert angles[5] == CURRENT[5]
