# 樹莓派視覺動態手勢控制機械手臂（網頁端即時預覽＋控制）

本專案針對 **Raspberry Pi（樹莓派）＋ 6 軸 PWM 伺服馬達機械手臂** 設計，整合 **OpenCV ＋ MediaPipe Hands** 視覺手勢辨識與 **Flask 網頁控制台**，可在同一區網內的電腦、手機或平板瀏覽器即時觀看攝影機畫面、手部骨架與動態軌跡，並切換多種控制模式或進行緊急停止。

---

## 一、檔案結構

- `app.py`：Flask 網頁伺服器與主控迴圈（MJPEG 影像串流＋REST API）
- `config.py`：硬體驅動模式、GPIO/I2C 設定、6 軸安全角度上下限與平滑濾波參數
- `servo_driver.py`：舵機驅動抽象層（支援 **I2C PCA9685**、**GPIO PWM (`pigpio`/`RPi.GPIO`)** 與 **Mock 模擬模式**）
- `camera.py`：背景攝影機擷取（支援 **USB Webcam** 與 **Picamera2**）
- `gesture_recognizer.py`：視覺動態手勢辨識引擎（連續跟隨＋揮手軌跡＋靜態姿勢）
- `probe_hardware.py`：樹莓派硬體探測與 1~6 號舵機逐軸安全微動測試工具
- `templates/index.html`、`static/style.css`、`static/app.js`：網頁控制台前端介面

---

## 二、樹莓派環境安裝步驟

建議使用 **Raspberry Pi OS (64-bit, Bookworm 或 Bullseye)**，於樹莓派終端機執行：

```bash
# 1. 更新系統並安裝基礎相依套件
sudo apt update
sudo apt install -y python3-pip python3-venv python3-smbus i2c-tools libatlas-base-dev

# 2. 確認已開啟 I2C（以及若使用 CSI 鏡頭請開啟 Camera）
sudo raspi-config
# 進入 Interfacing Options -> I2C -> Yes
```

建立 Python 虛擬環境並安裝套件：

```bash
cd ~/pi-gesture-arm
python3 -m venv --system-site-packages venv
source venv/bin/activate

pip install --upgrade pip
pip install -r requirements.txt
```

> **若使用樹莓派 CSI 官方鏡頭（Picamera2）**：使用 `--system-site-packages` 建立虛擬環境可直接沿用系統的 `python3-picamera2`。
> **若擴充板未經 PCA9685 而是由 GPIO 直接輸出 PWM**：建議安裝並啟動 `pigpio` 以消除舵機抖動：
> ```bash
> sudo apt install -y pigpio python3-pigpio
> sudo systemctl enable --now pigpiod
> ```

---

## 三、首次上電前必做：硬體偵測與安全校正

從您提供的擴充板照片可見，6 顆舵機分別接在「PWM舵机接口 1~6」，且右下方有外部電源端子與 `ON / OFF` 開關。

1. **電源注意**：請確認外接電源（通常為 5V~6V 高電流供電，視舵機規格而定）已接妥且擴充板開關切至 `ON`，切勿僅靠樹莓派 USB 供電同時帶動 6 顆舵機，以免壓降重開機。
2. **執行硬體探測腳本**：
   ```bash
   python probe_hardware.py
   ```
   - 若掃描出 `0x40`，代表擴充板內建 **PCA9685**，`config.py` 預設的 `SERVO_DRIVER = "auto"` 會自動啟用它。
   - 若掃描不到 I2C 位址，請依擴充板說明書確認 1~6 號接口對應的 BCM GPIO 腳位，修改 `config.py` 中的 `GPIO_SERVO_PINS`。
   - **本機實測設定（2026-12-15）**：此機械手臂不使用 PCA9685，而是 pigpio GPIO 直接控制，依邏輯軸順序（底座、肩部、肘部、腕部俯仰、腕部旋轉、夾爪）BCM 腳位為 `[13, 19, 21, 20, 16, 12]`，home 角度為 `[90, 88.2, 91.8, 90, 90, 90]`。注意舊程式清單 `[12, 16, 20, 21, 19, 13]` 的順序是夾爪、腕部旋轉、腕部俯仰、肘部、肩部、底座，已於 2026-12-15 逐一實機確認，已寫入 `config.py` 並完成逐軸小幅實機測試。網頁「回到原點」使用舊程式 `armpiInit` 的彎肘朝前姿勢 `HOME_POSE_ANGLES = [90, 64.7, 22.6, 0.7, 90, 90]`，與舵機中立直立姿勢不同。啟動時建議明確指定 `ARM_SERVO_DRIVER=gpio`。
   - 依序測試 1~6 號舵機微動，確認每一軸的 `min_angle`、`max_angle` 與 `invert`（正反轉方向）不會撞到機構。

---

## 四、啟動程式與網頁控制

```bash
python app.py
```

啟動後，在同一網路下的電腦或手機瀏覽器輸入：

```text
http://<您的樹莓派IP>:5050
```
> 安全提醒：網頁控制台需要存取碼。建議先設定環境變數 ARM_ACCESS_TOKEN 為一串長隨機字，開啟網頁時加上 ?key=你的存取碼；未設定時程式會產生隨機碼並印在終端機。若在可信區網想免存取碼，可設定 ARM_ACCESS_TOKEN=off 停用，但區網內任何人都能開啟控制台操控手臂。建議使用 Python 3.10 或 3.11。

（可在樹莓派終端機執行 `hostname -I` 查詢 IP。）

### 支援的三種控制模式

1. **手動控制（Manual）**：透過網頁 6 軸滑桿精準微調、一鍵回原點（Home）、夾爪開合。
2. **即時手勢跟隨（Follow）**：
   - 手掌左右移動 → 底座旋轉（第 1 軸）
   - 手掌上下移動 → 肩部與腕部俯仰（第 2、4 軸）
   - 手掌離鏡頭遠近 → 肘部前後伸展（第 3 軸）
   - 手掌左右傾斜 → 腕部旋轉（第 5 軸）
   - 拇指與食指捏合比例 → 線性控制夾爪開合（第 6 軸）
   - Follow 模式只映射到 `config.py` 的 `FOLLOW_ANGLE_RANGES` 保守範圍（約 home ±30°），不會直接衝到各軸硬體上下限，避免頂住機構或舵機堵轉；確認實機安全後再逐步放寬。
3. **動態揮手指令（Dynamic Gesture）**：
   - 向左／向右／向上／向下快速揮手 → 對應軸步進移動
   - **握拳** → 夾爪閉合
   - **張開手掌** → 夾爪張開
   - **比 YA（✌️）** → 機械手臂回到預設安全原點（Home）

隨時可點擊右上角紅色 **「緊急停止 (E-STOP)」** 按鈕立即切斷所有舵機 PWM 輸出。

## Android APK / Windows EXE

- `android/`：Android 控制台 App，第一次開啟輸入樹莓派位址與存取碼，之後自動連線。
- `windows/`：Windows 控制台啟動器，輸入位址與存取碼後以 Edge App 模式開啟控制台。
- 存取碼只保存在裝置本機，不會寫進 APK、EXE 或 GitHub。
- GitHub Actions 會在 `android/`、`windows/` 或 release workflow 變更時自動建置，並把 APK、EXE 與 SHA256 校驗檔發布到 GitHub Release `v1.0.0`。

## 六軸 IMU 傾斜操控（ESP32 + MPU6050）

- 發送端：`esp32_imu/esp32_imu.ino`（LOLIN32 + GY-521/MPU6050，I2C：SDA=GPIO21、SCL=GPIO22，VCC 接 3V3）。
- 燒錄前複製 `esp32_imu/secrets.example.h` 為 `secrets.h`，填入 Wi-Fi 與樹莓派 IP（`secrets.h` 不進 Git）。
- 開機前保持模組水平靜止約 2 秒自動校正陀螺儀零點；之後以 Wi-Fi UDP（port 5051，約 50 Hz）傳送 `{"pitch":度,"roll":度,"gz":deg/s}`，姿態以互補濾波估計。
- 樹莓派端 `imu_receiver.py` 接收並映射：左右傾（roll）控制底座、前後傾（pitch）控制肩部，肘部與腕部俯仰反向補償；夾爪與腕部旋轉維持網頁操作。映射沿用 follow 安全範圍（home 約 ±30°）、3° 死區、傾角 45° 到達邊界；封包中斷超過 0.5 秒手臂保持不動。
- 使用：網頁控制台切到「IMU 傾斜操控」模式；`/api/status` 的 `imu` 欄位可看 pitch/roll 與在線狀態。
