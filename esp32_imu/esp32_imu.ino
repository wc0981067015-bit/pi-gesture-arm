/*
 * ESP32 (LOLIN32) + MPU6050 (GY-521) 六軸 IMU 操控發送端
 *
 * 接線（I2C）：
 *   MPU6050 VCC -> ESP32 3V3
 *   MPU6050 GND -> ESP32 GND
 *   MPU6050 SDA -> ESP32 GPIO21
 *   MPU6050 SCL -> ESP32 GPIO22
 * 若你的接線不同，改下面 SDA_PIN / SCL_PIN 即可。
 *
 * 使用方式：
 *   1. 複製 secrets.example.h 為 secrets.h，填入 Wi-Fi 與樹莓派 IP。
 *   2. Arduino IDE 選 LOLIN32 / ESP32 Dev Module，燒錄本程式。
 *   3. 開機前 2 秒保持模組水平靜止，程式會自動校正陀螺儀零點。
 *   4. 樹莓派網頁控制台切到「IMU 傾斜操控」模式。
 *
 * 協定：Wi-Fi UDP JSON，50 Hz
 *   {"pitch": 前後傾角(度), "roll": 左右傾角(度), "gz": Z軸角速度(deg/s)}
 * 姿態估計：加速度計傾角 + 陀螺儀積分的互補濾波（alpha=0.98）。
 */

#include <Wire.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <math.h>
#include "secrets.h"

static const int SDA_PIN = 21;
static const int SCL_PIN = 22;
static const uint8_t MPU_ADDR = 0x68;  // AD0 接 GND 時為 0x68，接 3V3 時為 0x69

WiFiUDP udp;
float gyroBiasX = 0, gyroBiasY = 0, gyroBiasZ = 0;
float pitch = 0, roll = 0;
unsigned long lastMs = 0;

void mpuWrite(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(value);
  Wire.endTransmission();
}

bool mpuRead(int16_t &ax, int16_t &ay, int16_t &az,
             int16_t &gx, int16_t &gy, int16_t &gz) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x3B);  // ACCEL_XOUT_H
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)MPU_ADDR, 14) != 14) return false;
  ax = (Wire.read() << 8) | Wire.read();
  ay = (Wire.read() << 8) | Wire.read();
  az = (Wire.read() << 8) | Wire.read();
  Wire.read(); Wire.read();  // 溫度，略過
  gx = (Wire.read() << 8) | Wire.read();
  gy = (Wire.read() << 8) | Wire.read();
  gz = (Wire.read() << 8) | Wire.read();
  return true;
}

void calibrateGyro() {
  Serial.println("校正中，請保持模組水平靜止...");
  long sumX = 0, sumY = 0, sumZ = 0;
  const int samples = 500;
  int16_t ax, ay, az, gx, gy, gz;
  for (int i = 0; i < samples; i++) {
    if (mpuRead(ax, ay, az, gx, gy, gz)) {
      sumX += gx; sumY += gy; sumZ += gz;
    }
    delay(4);
  }
  gyroBiasX = sumX / (float)samples;
  gyroBiasY = sumY / (float)samples;
  gyroBiasZ = sumZ / (float)samples;
  Serial.printf("零點校正完成 bias=(%.1f, %.1f, %.1f)\n",
                gyroBiasX, gyroBiasY, gyroBiasZ);
}

void setup() {
  Serial.begin(115200);
  Wire.begin(SDA_PIN, SCL_PIN, 400000);
  mpuWrite(0x6B, 0x00);  // PWR_MGMT_1：喚醒
  mpuWrite(0x1B, 0x08);  // GYRO_CONFIG：±500 deg/s
  mpuWrite(0x1C, 0x00);  // ACCEL_CONFIG：±2g
  delay(100);
  calibrateGyro();

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("連接 Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(300);
    Serial.print(".");
  }
  Serial.printf("\n已連線，IP=%s，傳送至 %s:%d\n",
                WiFi.localIP().toString().c_str(), PI_IP, PI_UDP_PORT);
  lastMs = millis();
}

void loop() {
  int16_t ax, ay, az, gx, gy, gz;
  if (!mpuRead(ax, ay, az, gx, gy, gz)) {
    delay(20);
    return;
  }
  unsigned long now = millis();
  float dt = (now - lastMs) / 1000.0f;
  lastMs = now;
  if (dt <= 0 || dt > 0.2f) dt = 0.02f;

  // 單位換算：加速度 ±2g -> 16384 LSB/g；陀螺儀 ±500deg/s -> 65.5 LSB/(deg/s)
  float axg = ax / 16384.0f, ayg = ay / 16384.0f, azg = az / 16384.0f;
  float gxDps = (gx - gyroBiasX) / 65.5f;
  float gyDps = (gy - gyroBiasY) / 65.5f;
  float gzDps = (gz - gyroBiasZ) / 65.5f;

  float accelPitch = atan2f(-axg, sqrtf(ayg * ayg + azg * azg)) * 180.0f / PI;
  float accelRoll = atan2f(ayg, azg) * 180.0f / PI;

  const float alpha = 0.98f;  // 互補濾波
  pitch = alpha * (pitch + gyDps * dt) + (1 - alpha) * accelPitch;
  roll = alpha * (roll + gxDps * dt) + (1 - alpha) * accelRoll;

  char packet[96];
  snprintf(packet, sizeof(packet),
           "{\"pitch\":%.2f,\"roll\":%.2f,\"gz\":%.2f}", pitch, roll, gzDps);
  udp.beginPacket(PI_IP, PI_UDP_PORT);
  udp.write((const uint8_t *)packet, strlen(packet));
  udp.endPacket();

  delay(20);  // 約 50 Hz
}
