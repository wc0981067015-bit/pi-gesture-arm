const MODE_HINTS = {
  manual: "手動模式：可直接拖曳右側滑桿或點擊快速按鈕控制各軸角度。",
  follow: "即時跟隨：手掌左右/上下移動控制底座與臂身，手掌遠近控制伸展，拇指食指捏合控制夾爪。",
  imu: "IMU 傾斜操控：左右傾控制底座、前後傾控制肩部與肘部；夾爪請用下方按鈕。ESP32 需與樹莓派同一區網。",
  dynamic: "動態手勢：左/右/上/下快速揮手微調手臂；握拳＝夾爪閉合、張開手掌＝夾爪張開、比 YA (✌️)＝回到原點。",
};

let servosInitialized = false;
let isDraggingSlider = false;
let currentEstop = false;

async function postJSON(url, payload = {}) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return res.json();
}

function buildServoControls(servos) {
  const container = document.getElementById("servo-list");
  container.innerHTML = "";
  servos.forEach((s) => {
    const row = document.createElement("div");
    row.className = "servo-row";
    row.innerHTML = `
      <div class="servo-top">
        <span>#${s.port} ${s.name}</span>
        <span class="servo-angle" id="angle-label-${s.id}">${s.current_angle}°</span>
      </div>
      <input
        type="range"
        id="slider-${s.id}"
        min="${s.min_angle}"
        max="${s.max_angle}"
        step="1"
        value="${s.target_angle}"
      />
    `;
    const slider = row.querySelector("input");
    slider.addEventListener("pointerdown", () => { isDraggingSlider = true; });
    slider.addEventListener("pointerup", () => { isDraggingSlider = false; });
    slider.addEventListener("input", (e) => {
      const val = parseFloat(e.target.value);
      document.getElementById(`angle-label-${s.id}`).textContent = `${val.toFixed(1)}°`;
      sendServoAngle(s.id, val);
    });
    container.appendChild(row);
  });
  servosInitialized = true;
}

let servoThrottleTimers = {};
function sendServoAngle(id, angle) {
  if (servoThrottleTimers[id]) {
    clearTimeout(servoThrottleTimers[id]);
  }
  servoThrottleTimers[id] = setTimeout(() => {
    postJSON("/api/servo", { id, angle, auto_manual: true });
  }, 35);
}

async function setMode(mode) {
  await postJSON("/api/mode", { mode });
  refreshStatus();
}

async function goHome() {
  await postJSON("/api/home");
  refreshStatus();
}

async function setGripper(action) {
  await postJSON("/api/gripper", { action });
  refreshStatus();
}

async function toggleEstop() {
  await postJSON("/api/estop", { active: !currentEstop });
  refreshStatus();
}

async function updateSettings() {
  const ema = parseFloat(document.getElementById("ema-slider").value);
  const speed = parseFloat(document.getElementById("speed-slider").value);
  document.getElementById("ema-val").textContent = ema.toFixed(2);
  document.getElementById("speed-val").textContent = speed.toFixed(1);
  await postJSON("/api/settings", { ema_alpha: ema, max_step_deg: speed });
}

async function refreshStatus() {
  try {
    const res = await fetch("/api/status");
    const data = await res.json();

    document.getElementById("conn-dot").classList.add("online");
    document.getElementById("backend-name").textContent = data.arm.backend;
    document.getElementById("camera-name").textContent = data.camera_backend;
    document.getElementById("fps-val").textContent = data.fps.toFixed(1);
    document.getElementById("gesture-text").textContent = data.gesture;
    document.getElementById("mode-hint").textContent = MODE_HINTS[data.mode] || "";

    const badge = document.getElementById("hand-badge");
    if (data.hand_detected) {
      badge.textContent = "已偵測到手部";
      badge.classList.add("detected");
    } else {
      badge.textContent = data.mode === "manual" ? "手動模式" : "等待手部進入畫面";
      badge.classList.remove("detected");
    }

    document.querySelectorAll(".mode-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.mode === data.mode);
    });

    currentEstop = data.arm.estopped;
    const estopBtn = document.getElementById("estop-btn");
    estopBtn.classList.toggle("active", currentEstop);
    estopBtn.textContent = currentEstop ? "解除急停 (恢復控制)" : "緊急停止 (E-STOP)";

    if (!servosInitialized) {
      buildServoControls(data.arm.servos);
    } else {
      data.arm.servos.forEach((s) => {
        const label = document.getElementById(`angle-label-${s.id}`);
        const slider = document.getElementById(`slider-${s.id}`);
        if (label) {
          label.textContent = `${s.current_angle.toFixed(1)}°`;
        }
        if (slider && !isDraggingSlider && document.activeElement !== slider) {
          slider.value = s.target_angle;
        }
      });
    }
  } catch (err) {
    document.getElementById("conn-dot").classList.remove("online");
  }
}

refreshStatus();
setInterval(refreshStatus, 250);
