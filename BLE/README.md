# LD2410B ESP32 網頁設定工具（MicroPython 藍牙版）

ESP32 用**藍牙**連 LD2410B（跟手機 HLKRadarTool App 一樣的方式），再用 Wi-Fi 提供網頁。
網頁功能跟串口版完全一樣。

## 檔案（四個都要上傳到 ESP32 根目錄）
- `main.py`：主程式（Wi-Fi、網頁伺服器、藍牙自動連線）
- `ld2410.py`：LD2410B 協議驅動
- `ble_link.py`：藍牙連線（掃描 → 連線 → 送密碼 HiLink）
- `index.html`：網頁

## 接線
藍牙模式下雷達**只要接電源**：
| LD2410B | 接到 |
|---|---|
| VCC | 5V |
| GND | GND |

TX / RX / OUT 都不用接（OUT 狀態從藍牙數據讀取）。

## 設定（main.py 開頭）
- `WIFI_SSID` / `WIFI_PASS`：留空則開熱點 `LD2410B-Radar`（密碼 `12345678`，網址 `http://192.168.4.1/`）
- `LINK = "ble"`：藍牙（預設）；改成 `"uart"` 就回到串口版（TX→GPIO35、RX→GPIO4）
- `RADAR_BLE_NAME = "HLK-LD2410"`：會連第一個名稱以此開頭的雷達
- `RADAR_BLE_MAC`：有好幾顆雷達時填 MAC 指定要連哪一顆（Thonny Shell 會印出找到的 MAC）
- `BLE_PASSWORD = "HiLink"`：出廠密碼；如果用 App 改過密碼這裡也要改

## 使用
1. Thonny 連上 ESP32（MicroPython **v1.20 以上**，需含 bluetooth 模組，官方 ESP32 韌體都有）。
2. 上傳四個檔到 `/`，按 Ctrl+D 重開。
3. Shell 會依序印出：網址 → `[藍牙] 找到 HLK-LD2410B_xxxx` → `藍牙已連線` → `讀取雷達參數`。
4. 打開網址，左上角綠色標籤顯示「藍牙已連線 …」就能讀取／設置。

## 注意
- **雷達的藍牙一次只能被一個裝置連**：手機 App 要先斷開（或關掉手機藍牙），ESP32 才連得上。
- 距離建議 4 公尺內，中間少隔牆。
- 斷線會自動重連；「重置」、「重啟雷達」、「套用解析度」會讓雷達重啟、藍牙斷線，網頁會在重連後自動重新讀取參數。
- Wi-Fi 和藍牙同時開比較吃記憶體；如果出現 MemoryError，先重開 ESP32 再試。
