# ESP32 IoT v6 ＋ LD2410B 人體存在雷達

MicroPython（v1.29）ESP32 物聯網專案：以 IoT socket v6 為基底，加入 HLK-LD2410B 毫米波人體存在雷達，並移除 PIR 紅外線。

## 功能
- **v6 原有**：DHT11 溫濕度、光照折線圖、RFID 讀卡紀錄、RGB LED 控制與光照警示、實體按鈕、OLED 中文顯示、MQTT（可關閉）、socket 網頁（port 80）
- **LD2410B 雷達**（port 8080）：
  - 運動門／靜止門數量、無人持續時間、讀取／設置／重置
  - 各距離門運動／靜止靈敏度，門檻（綠線）與即時能量（藍／紅線）圖
  - 探測距離 X-T 圖、即時距離
  - UART／藍牙來源切換、工程模式、距離解析度、自動底噪檢測
- 首頁有雷達卡片，可連到雷達設定頁

## 接線
| LD2410B | ESP32 |
|---|---|
| VCC | 5V |
| GND | GND |
| TX | GPIO35 |
| RX | GPIO4 |
| OUT | 不接 |

PIR 模組已移除。

## 使用
1. 在 `config.py` 填入自己的 Wi-Fi（`WIFI_PROFILES`、`SSID`、`PASSWORD`）。
2. 用 Thonny 把整個資料夾（`radar_source/` 除外）上傳到 ESP32 根目錄。
3. 重開後，首頁 `http://ESP32_IP/`，雷達頁 `http://ESP32_IP:8080/`。

詳細上傳步驟、功能開關（`MQTT_ENABLED`、`RADAR_ENABLED` 等）與記憶體說明見 [`先讀我_雷達整合.txt`](先讀我_雷達整合.txt)。

## 檔案結構
- `main.py`：入口，啟動前掛入雷達、停用 PIR／MQTT
- `index.html`：v6 首頁（含雷達卡片）
- `radar.html`：雷達設定頁
- `runtime/`：編譯好的 `.mpy`（v6 與雷達模組）
- `radar_source/`：雷達模組原始碼（`radar_server.py`、`ld2410.py`、`ble_link.py`、`pir_off.py`）
