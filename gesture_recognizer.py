"""
視覺動態手勢辨識與機械手臂映射引擎
支援兩種視覺控制模式：
1. follow  (即時手勢跟隨): 掌心位置、前後遠近、傾斜角度與拇指食指捏合距離，平滑映射到 6 軸角度
2. dynamic (動態手勢指令): 辨識向左/右/上/下揮手軌跡與握拳/張掌/比YA 姿勢觸發動作
"""

from collections import deque
import logging
import math
import time
from typing import Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np

import config

logger = logging.getLogger(__name__)


def _dist(p1, p2) -> float:
    return math.hypot(p1.x - p2.x, p1.y - p2.y)


def _map_range(val: float, in_min: float, in_max: float, out_min: float, out_max: float) -> float:
    if in_max == in_min:
        return out_min
    t = (val - in_min) / (in_max - in_min)
    t = max(0.0, min(1.0, t))
    return out_min + t * (out_max - out_min)


class GestureRecognizer:
    def __init__(self):
        self.available = False
        self._hands = None
        self._mp_hands = None
        self._mp_draw = None
        self._init_mediapipe()

        self.ema_alpha: float = config.DEFAULT_EMA_ALPHA
        self._smoothed_angles: Optional[List[float]] = None

        # 動態手勢軌跡佇列: 儲存 (timestamp, x, y)
        self._trail: Deque[Tuple[float, float, float]] = deque(maxlen=config.SWIPE_HISTORY_LEN)
        self._last_dynamic_trigger: float = 0.0
        self._last_gesture_label: str = "等待手勢..."
        self._last_gesture_time: float = 0.0

        # 靜態姿勢防抖計數器
        self._pose_candidate: Optional[str] = None
        self._pose_streak: int = 0

    def _init_mediapipe(self) -> None:
        try:
            import mediapipe as mp

            if hasattr(mp, "solutions") and hasattr(mp.solutions, "hands"):
                self._mp_hands = mp.solutions.hands
                self._mp_draw = mp.solutions.drawing_utils
                self._hands = self._mp_hands.Hands(
                    static_image_mode=False,
                    max_num_hands=1,
                    model_complexity=0,  # 0 為輕量模型，最適合樹莓派即時運算
                    min_detection_confidence=config.HAND_DETECTION_CONFIDENCE,
                    min_tracking_confidence=config.HAND_TRACKING_CONFIDENCE,
                )
                self.available = True
                logger.info("MediaPipe Hands 初始化成功 (model_complexity=0)")
            else:
                logger.warning("目前 mediapipe 版本不含 solutions.hands，手勢辨識暫時停用")
        except Exception as exc:
            logger.warning("MediaPipe 初始化失敗 (%s)，請確認套件已安裝", exc)

    def reset_tracking(self, initial_angles=None) -> None:
        self._trail.clear()
        # 從目前手臂姿勢開始平滑，避免由原點切入 follow 時目標角度瞬間跳變。
        self._smoothed_angles = (
            [float(a) for a in initial_angles] if initial_angles else None
        )
        self._pose_candidate = None
        self._pose_streak = 0

    @staticmethod
    def _classify_static_pose(lm) -> str:
        """依據指尖與指節相對位置判斷基本靜態姿勢。"""
        wrist = lm[0]
        # 四指 (食、中、無名、小指) 指尖 vs PIP 關節到腕部距離
        fingers_open = []
        for tip_idx, pip_idx in ((8, 6), (12, 10), (16, 14), (20, 18)):
            fingers_open.append(_dist(lm[tip_idx], wrist) > _dist(lm[pip_idx], wrist) * 1.12)

        open_count = sum(fingers_open)
        if open_count == 0:
            return "FIST"
        if open_count == 4:
            return "OPEN_PALM"
        if fingers_open[0] and fingers_open[1] and not fingers_open[2] and not fingers_open[3]:
            return "PEACE"
        return "OTHER"

    def _detect_dynamic_swipe(self, now: float) -> Optional[str]:
        if len(self._trail) < 6:
            return None
        if now - self._last_dynamic_trigger < config.SWIPE_COOLDOWN_SEC:
            return None

        t0, x0, y0 = self._trail[0]
        t1, x1, y1 = self._trail[-1]
        dt = t1 - t0
        if dt <= 0.05 or dt > 1.0:
            return None

        dx = x1 - x0
        dy = y1 - y0
        thresh = config.SWIPE_MIN_DISPLACEMENT

        if abs(dx) > abs(dy) and abs(dx) >= thresh:
            self._last_dynamic_trigger = now
            self._trail.clear()
            return "SWIPE_RIGHT" if dx > 0 else "SWIPE_LEFT"
        if abs(dy) > abs(dx) and abs(dy) >= thresh:
            self._last_dynamic_trigger = now
            self._trail.clear()
            return "SWIPE_DOWN" if dy > 0 else "SWIPE_UP"
        return None

    def _compute_follow_angles(self, lm) -> Tuple[List[float], str]:
        """將手部關鍵點連續映射為 6 軸目標角度。"""
        wrist = lm[0]
        middle_mcp = lm[9]
        thumb_tip = lm[4]
        index_tip = lm[8]

        # 掌心近似中心點
        palm_x = (wrist.x + middle_mcp.x) * 0.5
        palm_y = (wrist.y + middle_mcp.y) * 0.5
        palm_size = max(0.06, _dist(wrist, middle_mcp))

        # Follow 使用 config.FOLLOW_ANGLE_RANGES 的保守範圍，不映射到硬體極限。
        # 肩部改用非對稱範圍：向上幅度小、向下幅度大（見 config.FOLLOW_SHOULDER_RANGE）。
        ranges = list(config.FOLLOW_ANGLE_RANGES)
        ranges[1] = config.FOLLOW_SHOULDER_RANGE

        # 1. 底座旋轉 (Base): 畫面左右 X (0.15 ~ 0.85)
        base_deg = _map_range(palm_x, 0.15, 0.85, ranges[0][1], ranges[0][0])

        # 2. 肩部 (Shoulder): 畫面上下 Y (0.20 ~ 0.80)
        # 實機確認肩部角度變小才是手臂往上，故手往上（palm_y 變小）映射到範圍下限。
        shoulder_deg = _map_range(palm_y, 0.20, 0.80, ranges[1][0], ranges[1][1])

        # 3. 肘部 (Elbow): 結合手掌距離(大小)與上下位置，控制手臂前後伸展
        elbow_deg = _map_range(palm_size, 0.10, 0.28, ranges[2][0], ranges[2][1])

        # 4. 腕部俯仰 (Wrist Pitch): 與肩部反向補償，保持夾爪大致水平
        wrist_pitch_deg = _map_range(palm_y, 0.20, 0.80, ranges[3][1], ranges[3][0])

        # 5. 腕部旋轉 (Wrist Roll): 計算手掌傾斜角度 (弧度 -> 角度)
        roll_rad = math.atan2(middle_mcp.x - wrist.x, -(middle_mcp.y - wrist.y))
        roll_deg_raw = math.degrees(roll_rad)  # 約 -60 ~ +60 度
        wrist_roll_deg = _map_range(roll_deg_raw, -50.0, 50.0, ranges[4][0], ranges[4][1])

        # 6. 夾爪 (Gripper): 拇指與食指距離 / 掌心大小比例
        pinch_ratio = _dist(thumb_tip, index_tip) / palm_size
        # 比例小 (捏合) -> follow 上限 (閉合)；比例大 (張開) -> follow 下限 (張開)
        gripper_deg = _map_range(pinch_ratio, 0.22, 0.95, ranges[5][1], ranges[5][0])

        raw_angles = [
            base_deg,
            shoulder_deg,
            elbow_deg,
            wrist_pitch_deg,
            wrist_roll_deg,
            gripper_deg,
        ]
        # 最後一道防線：即使映射公式日後被修改，follow 目標也不得超出安全範圍。
        raw_angles = [
            max(low, min(high, angle))
            for angle, (low, high) in zip(raw_angles, ranges)
        ]

        if self._smoothed_angles is None:
            self._smoothed_angles = list(raw_angles)
        else:
            a = self.ema_alpha
            self._smoothed_angles = [
                a * r + (1.0 - a) * prev for r, prev in zip(raw_angles, self._smoothed_angles)
            ]

        pinch_pct = int(round(_map_range(pinch_ratio, 0.22, 0.95, 0, 100)))
        status_text = f"Follow | 夾爪張開度 {pinch_pct}%"
        return list(self._smoothed_angles), status_text

    def process_frame(self, frame: np.ndarray, mode: str) -> Dict:
        """
        處理單張影像：
        - 若 mode in ("follow", "dynamic") 且 MediaPipe 可用，執行手部追蹤與視覺疊加
        - 回傳 dict: {"frame": annotated_frame, "hand_detected": bool, "gesture": str,
                      "target_angles": Optional[List[float]], "command": Optional[str]}
        """
        annotated = frame.copy()
        h, w = annotated.shape[:2]
        result = {
            "frame": annotated,
            "hand_detected": False,
            "gesture": self._last_gesture_label,
            "target_angles": None,
            "command": None,
        }

        if mode == "manual":
            # 手動模式仍做手部辨識與畫面疊加，方便安全預覽；
            # 但不產生 target_angles / command，因此不會驅動機械手臂。
            self._trail.clear()
            self._pose_candidate = None
            self._pose_streak = 0

        if not self.available or self._hands is None:
            cv2.putText(
                annotated,
                "MediaPipe unavailable - install mediapipe",
                (20, h - 25),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 140, 255),
                2,
            )
            result["gesture"] = "未安裝 MediaPipe"
            return result

        rgb = cv2.cvtColor(annotated, cv2.COLOR_BGR2RGB)
        mp_res = self._hands.process(rgb)
        now = time.time()

        if mp_res.multi_hand_landmarks:
            hand_lm = mp_res.multi_hand_landmarks[0]
            result["hand_detected"] = True

            self._mp_draw.draw_landmarks(
                annotated,
                hand_lm,
                self._mp_hands.HAND_CONNECTIONS,
            )

            lm = hand_lm.landmark
            palm_x = (lm[0].x + lm[9].x) * 0.5
            palm_y = (lm[0].y + lm[9].y) * 0.5

            if mode == "manual":
                result["gesture"] = "手動模式（已偵測到手，未驅動）"
            elif mode == "imu":
                result["gesture"] = "IMU 傾斜操控中（視覺僅預覽）"
            elif mode == "follow":
                angles, label = self._compute_follow_angles(lm)
                result["target_angles"] = angles
                result["gesture"] = label
                self._last_gesture_label = label

                # 畫出跟隨準心
                cx, cy = int(palm_x * w), int(palm_y * h)
                cv2.circle(annotated, (cx, cy), 10, (0, 230, 180), 2)
                p_thumb = (int(lm[4].x * w), int(lm[4].y * h))
                p_index = (int(lm[8].x * w), int(lm[8].y * h))
                cv2.line(annotated, p_thumb, p_index, (255, 200, 50), 3)

            elif mode == "dynamic":
                self._trail.append((now, palm_x, palm_y))

                # 繪製動態軌跡尾跡
                if len(self._trail) >= 2:
                    pts = np.array(
                        [[int(px * w), int(py * h)] for (_, px, py) in self._trail],
                        dtype=np.int32,
                    )
                    cv2.polylines(annotated, [pts], False, (50, 220, 255), 3)

                swipe = self._detect_dynamic_swipe(now)
                if swipe:
                    result["command"] = swipe
                    self._last_gesture_label = f"動態指令: {swipe}"
                    self._last_gesture_time = now
                else:
                    pose = self._classify_static_pose(lm)
                    if pose in ("FIST", "OPEN_PALM", "PEACE"):
                        if pose == self._pose_candidate:
                            self._pose_streak += 1
                        else:
                            self._pose_candidate = pose
                            self._pose_streak = 1

                        if self._pose_streak == 6 and (now - self._last_gesture_time > 0.8):
                            result["command"] = pose
                            self._last_gesture_label = f"姿勢指令: {pose}"
                            self._last_gesture_time = now
                    else:
                        self._pose_candidate = None
                        self._pose_streak = 0

                if now - self._last_gesture_time > 2.0:
                    self._last_gesture_label = "偵測中 (揮手或比握拳/張掌/YA)"
                result["gesture"] = self._last_gesture_label
        else:
            self._trail.clear()
            self._pose_candidate = None
            self._pose_streak = 0
            result["gesture"] = {
                "manual": "手動模式（未偵測到手）",
                "imu": "IMU 傾斜操控中",
            }.get(mode, "未偵測到手部")

        return result
