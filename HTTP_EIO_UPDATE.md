# socket v6：HTTP poll EIO 修正

## 本次日誌與原因

使用者日誌顯示 lib/socket_http.py 的 _ready_to_accept() 呼叫 poller.poll(0) 時發出 Errno 5 EIO。前版僅在 accept() 周圍處理已知網路例外，readiness 判斷位於保護範圍外，因此例外離開 HTTP 任務，再由主程式清理並斷開 MQTT。

[MicroPython v1.29.0 ESP32 原始碼](https://github.com/micropython/micropython/blob/v1.29.0/ports/esp32/modsocket.c#L757-L783) 的 socket_stream_ioctl 在底層 select() 失敗時統一回傳 MP_EIO。這個 traceback 指向 socket readiness，不能據此判為感測器、GPIO 或檔案系統故障，也無法還原底層原本的 errno。

此次記憶體為 gc_free 37536 bytes，ESP-IDF 最後一區 free 23912、largest 22528 bytes。與先前僅剩 796 bytes 的日誌不同，不能直接歸因為同一種記憶體耗盡；網路、韌體及原生資源的具體觸發原因仍待板上確認。

## 已實作的恢復方式

- readiness 與 accept() 一起進入 HTTP 的錯誤處理範圍。
- poll 或 accept 的 EIO 會解除舊 listener 的 poll 註冊、關閉舊 listener，再綁定原本的 HTTP port。已受理的 client socket 與其任務繼續執行，不重設 Wi-Fi，不重新初始化硬體。
- 重新建立 socket、bind、listen 或 poll 註冊時的已知暫時／資源錯誤會退避重試。EADDRINUSE 限於建立監聽器時處理。
- EIO 與資源重試以 250、500、1000、2000 ms 遞增，後續最多等待 2000 ms。持續失敗會讓出排程，錯誤診斷約每五秒最多一筆，不形成快速忙迴圈。
- 依 poll event mask 處理 POLLERR／POLLHUP，避免把任何非空事件當作可 accept。未知錯誤及無效描述符 EBADF 仍保留診斷。
- stop／取消會關閉 listener 與回收任務。初始化部分失敗也會關閉已建立 socket，避免逐次洩漏。

重建監聽器時，尚未 accept 的連線可能中斷。瀏覽器下次輪詢可重新連線；原本的感測、PIR、音樂、LED、RFID 與 MQTT 任務不因已處理的 HTTP EIO 直接退出。若底層網路一直故障，HTTP 會繼續退避等待，不能保證在網路尚未恢復時就能連上網站。

## 已安裝 v5 時的最小更新

使用 `IoT_Course_socket_ESP32_v6_http_patch.zip`，解壓縮後在 Thonny 停止程式，僅覆蓋 ESP32 上這個檔案：

```text
/runtime/lib/socket_http.mpy
```

保留其他檔案與 config.py，然後重新啟動 ESP32。此 .mpy 使用 MicroPython v1.29.0／MPY v6.3 編譯，對應使用者目前韌體。更新包只含上述程式、說明與 manifest。

同樣的 socket v3／v4 runtime 結構也可替換此 HTTP 模組，但最小更新不會新增尚未安裝的 v4 PIR 或 v5 綠燈功能。

## 完整 v6

使用 `IoT_Course_socket_ESP32_v6_mpy129.zip` 可一次取得所有 v5 功能及此修正。依同包 UPLOAD_README.md 上傳，已有裝置設定時保留原 config.py。完整包內附的是最初提供的 config，可能與使用者後來在板上調整的光照條件不同。

HTTP 啟動會顯示：

```text
[HTTP] socket-v6 listening on 0.0.0.0:80
```

Boot／Main 沿用原入口，因此仍可顯示 socket-v3。發生可恢復錯誤時可看到：

```text
[HTTP] accept retry: listener ... total= ... listener_restarts= ...
[Memory] http-accept-retry ...
```

請保留從 Boot 到錯誤發生的完整記錄，包含 listener_restarts、Memory、Wi-Fi／MQTT 狀態，以便判斷板上的持續情況。

## 驗證與回復

90 項 Python 桌面測試與兩組 Node 網站測試通過。新增模擬 poll EIO 後同 port 恢復 HTTP、既有 client 繼續完成、accept EIO、重新 bind 暫時失敗與部分 socket 清理、連續 EIO 的有界退避與停止、poll 註冊記憶體失敗、EINTR 讓出排程、event mask／擴充 tuple，以及未知錯誤不被隱藏。這些測試使用桌面 loopback 與故障注入，尚未連接使用者 ESP32 實測。

上傳後可重複打開網站、按綠燈三次、觸發 PIR 並觀察 MQTT 是否維持運行。保留 v5 ZIP，需要回復時從其中取回 runtime/lib/socket_http.mpy。來源修改前備份在 mdy_08，不部署備份資料夾。

事件語意參考 [MicroPython select 文件](https://docs.micropython.org/en/v1.29.0/library/select.html)。
