"""
樹莓派視覺動態手勢控制機械手臂 - Flask 網頁伺服器與主控程式
啟動後請於瀏覽器開啟 http://<樹莓派IP>:5050
"""

import atexit
import hmac
import secrets
import logging
import threading
import time
from typing import Optional

import cv2
from flask import Flask, Response, abort, jsonify, render_template, request

import config
from camera import CameraStream
from gesture_recognizer import GestureRecognizer
from imu_receiver import ImuReceiver, imu_to_angles
from servo_driver import ArmController

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("pi-gesture-arm")


class VisionArmSystem:
    """整合攝影機串流、動態手勢辨識與機械手臂控制的協調器。"""

    def __init__(self):
        self.arm = ArmController()
        self.camera = CameraStream()
        self.recognizer = GestureRecognizer()
        self.imu = ImuReceiver()

        self._lock = threading.Lock()
        self._mode: str = "manual"  # 預設先進入手動安全模式，確認無誤後可一鍵切換手勢控制
        self._fps: float = 0.0
        self._hand_detected: bool = False
        self._gesture_text: str = "手動模式 (網頁滑桿控制)"
        self._latest_jpeg: Optional[bytes] = None
        self._frame_cond = threading.Condition()
        self._running: bool = True

        self._thread = threading.Thread(target=self._vision_loop, daemon=True)
        self._thread.start()

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    def set_mode(self, new_mode: str) -> str:
        if new_mode not in ("manual", "follow", "dynamic", "imu"):
            raise ValueError(f"不支援的模式: {new_mode}")
        with self._lock:
            if new_mode != self._mode:
                self._mode = new_mode
                self.recognizer.reset_tracking(self.arm.current_angles)
                logger.info("切換控制模式 -> %s", new_mode)
            return self._mode

    def _handle_dynamic_command(self, cmd: str) -> None:
        step = config.SWIPE_STEP_DEG
        if cmd == "SWIPE_LEFT":
            self.arm.nudge_servo(0, +step)
        elif cmd == "SWIPE_RIGHT":
            self.arm.nudge_servo(0, -step)
        elif cmd == "SWIPE_UP":
            # 實機確認肩部角度變小才是手臂往上（2026-12-22）。
            self.arm.nudge_servo(1, -step)
            self.arm.nudge_servo(2, +step * 0.5)
        elif cmd == "SWIPE_DOWN":
            self.arm.nudge_servo(1, +step)
            self.arm.nudge_servo(2, -step * 0.5)
        elif cmd == "FIST":
            # 動態手勢同樣只到 follow 安全範圍，避免夾爪閉合到機構極限堵轉。
            self.arm.set_servo(5, config.FOLLOW_ANGLE_RANGES[5][1])
        elif cmd == "OPEN_PALM":
            self.arm.set_servo(5, config.FOLLOW_ANGLE_RANGES[5][0])
        elif cmd == "PEACE":
            self.arm.go_home()

    def _draw_hud(self, frame, mode: str, fps: float, gesture: str, estopped: bool) -> None:
        h, w = frame.shape[:2]
        # 頂部半透明資訊條
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, 0), (w, 42), (18, 22, 30), -1)
        cv2.addWeighted(overlay, 0.72, frame, 0.28, 0, frame)

        mode_label = {
            "manual": "MODE: MANUAL",
            "follow": "MODE: HAND FOLLOW",
            "dynamic": "MODE: DYNAMIC GESTURE",
            "imu": "MODE: IMU TILT",
        }.get(mode, mode)

        cv2.putText(frame, mode_label, (12, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (90, 220, 255), 2)
        cv2.putText(
            frame,
            f"FPS: {fps:.1f}",
            (w - 115, 27),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.62,
            (180, 255, 180),
            2,
        )

        if estopped:
            cv2.rectangle(frame, (0, h - 48), (w, h), (0, 0, 180), -1)
            cv2.putText(
                frame,
                "E-STOP ACTIVE - SERVOS RELEASED",
                (18, h - 16),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.72,
                (255, 255, 255),
                2,
            )
        else:
            # 僅繪製 ASCII 狀態避免 OpenCV 中文亂碼；完整中文狀態會顯示在網頁端
            cv2.putText(
                frame,
                f"Backend: {self.arm.backend_name}",
                (12, h - 14),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (210, 215, 225),
                1,
            )

    def _vision_loop(self) -> None:
        prev_time = time.time()
        while self._running:
            frame = self.camera.get_frame()
            current_mode = self.mode
            estopped = self.arm.is_estopped

            res = self.recognizer.process_frame(frame, current_mode)
            annotated = res["frame"]

            if not estopped:
                if current_mode == "follow" and res["target_angles"] is not None:
                    self.arm.set_all_targets(res["target_angles"])
                elif current_mode == "dynamic" and res["command"] is not None:
                    self._handle_dynamic_command(res["command"])
                elif current_mode == "imu":
                    pitch, roll, online = self.imu.latest()
                    if online:
                        self.arm.set_all_targets(
                            imu_to_angles(pitch, roll, self.arm.current_angles)
                        )

            now = time.time()
            dt = max(1e-4, now - prev_time)
            prev_time = now
            inst_fps = 1.0 / dt

            with self._lock:
                self._fps = 0.85 * self._fps + 0.15 * inst_fps if self._fps > 0 else inst_fps
                self._hand_detected = bool(res["hand_detected"])
                self._gesture_text = str(res["gesture"])
                fps_val = self._fps

            self._draw_hud(annotated, current_mode, fps_val, res["gesture"], estopped)

            ok, buf = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
            if ok:
                jpg_bytes = buf.tobytes()
                with self._frame_cond:
                    self._latest_jpeg = jpg_bytes
                    self._frame_cond.notify_all()

            # 手動模式不需全速推論，適度釋放 CPU
            time.sleep(0.03 if current_mode == "manual" else 0.005)

    def generate_mjpeg(self):
        while self._running:
            with self._frame_cond:
                self._frame_cond.wait(timeout=0.5)
                jpg = self._latest_jpeg
            if jpg is None:
                continue
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
            )

    def get_status(self) -> dict:
        with self._lock:
            mode = self._mode
            fps = round(self._fps, 1)
            hand_detected = self._hand_detected
            gesture = self._gesture_text
        return {
            "mode": mode,
            "fps": fps,
            "hand_detected": hand_detected,
            "gesture": gesture,
            "camera_backend": self.camera.backend_name,
            "mediapipe_available": self.recognizer.available,
            "ema_alpha": round(self.recognizer.ema_alpha, 2),
            "imu": self._imu_status(),
            "arm": self.arm.get_state(),
        }

    def _imu_status(self) -> dict:
        pitch, roll, online = self.imu.latest()
        return {
            "online": online,
            "pitch": round(pitch, 1) if pitch is not None else None,
            "roll": round(roll, 1) if roll is not None else None,
            "udp_port": self.imu.port,
        }

    def close(self) -> None:
        self._running = False
        with self._frame_cond:
            self._frame_cond.notify_all()
        if self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self.camera.close()
        self.imu.close()
        self.arm.close()


def create_app(system: Optional[VisionArmSystem] = None) -> Flask:
    app = Flask(__name__)
    sys_ctrl = system or VisionArmSystem()
    app.config["SYSTEM_CTRL"] = sys_ctrl
    # ARM_ACCESS_TOKEN=off 明確停用存取碼（僅建議在可信區網使用）；
    # 未設定時仍產生隨機碼，避免控制台無意間裸奔。
    auth_disabled = config.ACCESS_TOKEN.strip().lower() in ("off", "none", "disabled")
    access_token = "" if auth_disabled else (config.ACCESS_TOKEN or secrets.token_urlsafe(24))
    if auth_disabled:
        logger.warning("ARM_ACCESS_TOKEN=off，網頁控制台存取碼已停用，區網內任何人都能開啟")
    elif not config.ACCESS_TOKEN:
        logger.warning("未設定 ARM_ACCESS_TOKEN，本次存取碼: %s（開啟網頁時加 ?key=此碼）", access_token)

    @app.before_request
    def _auth():
        if auth_disabled:
            return None
        given = request.cookies.get("key") or request.args.get("key") or ""
        if not hmac.compare_digest(given, access_token):
            abort(401)

    @app.after_request
    def _remember_key(resp):
        if not auth_disabled and request.args.get("key") == access_token:
            resp.set_cookie("key", access_token, samesite="Lax", httponly=True)
        return resp

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/video_feed")
    def video_feed():
        return Response(
            sys_ctrl.generate_mjpeg(),
            mimetype="multipart/x-mixed-replace; boundary=frame",
        )

    @app.route("/api/status")
    def api_status():
        return jsonify(sys_ctrl.get_status())

    @app.route("/api/mode", methods=["POST"])
    def api_mode():
        data = request.get_json(silent=True) or {}
        mode = data.get("mode", "")
        try:
            active_mode = sys_ctrl.set_mode(mode)
            return jsonify({"ok": True, "mode": active_mode})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/servo", methods=["POST"])
    def api_servo():
        data = request.get_json(silent=True) or {}
        try:
            servo_id = int(data["id"])
            angle = float(data["angle"])
        except (KeyError, TypeError, ValueError):
            return jsonify({"ok": False, "error": "請提供有效的 id 與 angle"}), 400

        if data.get("auto_manual", True) and sys_ctrl.mode != "manual":
            sys_ctrl.set_mode("manual")

        applied = sys_ctrl.arm.set_servo(servo_id, angle)
        return jsonify({"ok": True, "id": servo_id, "target_angle": round(applied, 1)})

    @app.route("/api/home", methods=["POST"])
    def api_home():
        sys_ctrl.set_mode("manual")
        sys_ctrl.arm.go_home()
        return jsonify({"ok": True})

    @app.route("/api/gripper", methods=["POST"])
    def api_gripper():
        data = request.get_json(silent=True) or {}
        action = data.get("action")
        spec = config.SERVOS[5]
        if action == "open":
            sys_ctrl.arm.set_servo(5, spec["min_angle"])
        elif action == "close":
            sys_ctrl.arm.set_servo(5, spec["max_angle"])
        else:
            return jsonify({"ok": False, "error": "action 須為 open 或 close"}), 400
        return jsonify({"ok": True, "action": action})

    @app.route("/api/estop", methods=["POST"])
    def api_estop():
        data = request.get_json(silent=True) or {}
        if "active" in data:
            active = bool(data["active"])
        else:
            active = not sys_ctrl.arm.is_estopped

        if active:
            sys_ctrl.arm.estop()
        else:
            sys_ctrl.arm.release_estop()
        return jsonify({"ok": True, "estopped": sys_ctrl.arm.is_estopped})

    @app.route("/api/settings", methods=["POST"])
    def api_settings():
        data = request.get_json(silent=True) or {}
        try:
            if "ema_alpha" in data:
                alpha = max(0.05, min(0.8, float(data["ema_alpha"])))
                sys_ctrl.recognizer.ema_alpha = alpha
            if "max_step_deg" in data:
                sys_ctrl.arm.set_max_step(float(data["max_step_deg"]))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "參數須為數字"}), 400
        return jsonify(
            {
                "ok": True,
                "ema_alpha": round(sys_ctrl.recognizer.ema_alpha, 2),
                "max_step_deg": sys_ctrl.arm.get_state()["max_step_deg"],
            }
        )

    return app


if __name__ == "__main__":
    vision_system = VisionArmSystem()
    atexit.register(vision_system.close)
    flask_app = create_app(vision_system)
    logger.info("網頁控制台已啟動: http://%s:%d", config.HOST, config.PORT)
    flask_app.run(host=config.HOST, port=config.PORT, threaded=True, use_reloader=False)
