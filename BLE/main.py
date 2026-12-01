# main.py — ESP32 (MicroPython) 網頁設定與監看 HLK-LD2410B（藍牙版）
#
# LINK = "ble"（預設）：ESP32 用藍牙連雷達，雷達只要接電源（VCC 5V、GND），不用接 TX/RX
# LINK = "uart"：改回串口，接線 TX->GPIO35、RX->GPIO4
#
# 用 Thonny 把 main.py、ld2410.py、ble_link.py、index.html 四個檔上傳到 ESP32 根目錄，按重開即可。
# 注意：雷達藍牙一次只能被一個裝置連，手機 HLKRadarTool App 要先斷開。
import json
import machine
import network
from ld2410 import LD2410, asyncio, sleep_ms, ticks_ms, ticks_diff

# ====== 使用者設定 ======
WIFI_SSID = ""                # 家裡 Wi-Fi；留空則只開熱點
WIFI_PASS = ""
AP_SSID = "LD2410B-Radar"     # 連不上 Wi-Fi 時開的熱點
AP_PASS = "12345678"          # 至少 8 碼

LINK = "ble"                  # "ble" 藍牙 / "uart" 串口

# 藍牙設定
RADAR_BLE_NAME = "HLK-LD2410" # 雷達藍牙名稱開頭（App 上看到的名稱，如 HLK-LD2410B_xxxx）
RADAR_BLE_MAC = ""            # 有多顆雷達時填 MAC，例如 "AA:BB:CC:DD:EE:FF"
BLE_PASSWORD = "HiLink"       # 雷達藍牙密碼（出廠 HiLink）

# 串口設定（LINK = "uart" 才用到）
UART_ID = 1
RADAR_RX = 35
RADAR_TX = 4
RADAR_BAUD = 256000
RADAR_OUT_PIN = 26            # -1 = 不接 OUT 腳
PORT = 80
# ========================

if LINK == "ble":
    from ble_link import BleLink
    link = BleLink(RADAR_BLE_NAME, RADAR_BLE_MAC)
    out_pin = None
else:
    link = machine.UART(UART_ID, baudrate=RADAR_BAUD, rx=RADAR_RX, tx=RADAR_TX, rxbuf=1024)
    out_pin = machine.Pin(RADAR_OUT_PIN, machine.Pin.IN) if RADAR_OUT_PIN >= 0 else None
radar = LD2410(link)
radar.reboot_drops_link = LINK == "ble"
authed = False                # 藍牙已通過密碼驗證


def link_ok():
    return LINK != "ble" or (link.ready and authed)
want_eng = True


# ---------- Wi-Fi ----------
async def start_wifi():
    if WIFI_SSID:
        sta = network.WLAN(network.STA_IF)
        sta.active(True)
        sta.connect(WIFI_SSID, WIFI_PASS)
        print("連線 Wi-Fi", WIFI_SSID, end="")
        for _ in range(40):
            if sta.isconnected():
                break
            print(".", end="")
            await sleep_ms(250)
        print()
        if sta.isconnected():
            print("已連線，網址：http://%s/" % sta.ifconfig()[0])
            return
        sta.active(False)
    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    try:
        ap.config(essid=AP_SSID, password=AP_PASS, authmode=3)
    except Exception:
        ap.config(essid=AP_SSID, password=AP_PASS)
    print("熱點 %s / %s，網址：http://%s/" % (AP_SSID, AP_PASS, ap.ifconfig()[0]))


# ---------- HTTP ----------
def parse_qs(s, out):
    for kv in s.split("&"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            out[k] = v.replace("+", " ")
    return out


def arg_int(args, name, default, lo, hi):
    try:
        v = int(args[name])
    except (KeyError, ValueError):
        return default
    return lo if v < lo else (hi if v > hi else v)


def config_json(ok):
    o = dict(radar.cfg)
    o["ok"] = bool(ok)
    o["eng"] = 1 if want_eng else 0
    if not ok:
        o["err"] = radar.err
    return json.dumps(o)


def after_reboot(ok):
    # 藍牙：雷達重啟後連線會斷，主動斷開讓 ble_manager 重連；網頁收到 reboot 後會自動重新讀取
    if ok and LINK == "ble":
        link.disconnect()
        link.state = "雷達重啟中，稍後自動重連…"
    o = json.loads(config_json(ok))
    if LINK == "ble":
        o["reboot"] = 1
    return json.dumps(o)


def live_json():
    d = dict(radar.d)
    now = ticks_ms()
    d["age"] = ticks_diff(now, radar.frame_ms) if radar.frame_ms is not None else -1
    if not (d["eng"] and radar.eng_ms is not None and ticks_diff(now, radar.eng_ms) < 1500):
        d["eng"] = 0
    if out_pin is not None:
        d["out"] = out_pin.value()
    if LINK == "ble":
        d["link"] = link.state
    d["ready"] = 1 if link_ok() else 0
    return json.dumps(d)


async def send(w, body, ctype="application/json", code="200 OK"):
    if isinstance(body, str):
        body = body.encode()
    w.write(("HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
             "Cache-Control: no-store\r\nConnection: close\r\n\r\n" % (code, ctype, len(body))).encode())
    w.write(body)
    await w.drain()


async def send_file(w, path):
    import os
    size = os.stat(path)[6]
    w.write(("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
             "Content-Length: %d\r\nConnection: close\r\n\r\n" % size).encode())
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024)
            if not chunk:
                break
            w.write(chunk)
            await w.drain()


async def route(method, path, args, w):
    global want_eng
    eng = want_eng
    if path == "/" or path == "/index.html":
        await send_file(w, "index.html")
    elif path == "/api/data":
        await send(w, live_json())
    elif path.startswith("/api/") and not link_ok():
        radar.err = "藍牙尚未連上雷達：" + link.state
        await send(w, config_json(False))
    elif path == "/api/config" and method == "GET":
        await send(w, config_json(await radar.read_all(eng)))
    elif path == "/api/config":
        c = radar.cfg
        if not c:
            await radar.read_all(eng)
            c = radar.cfg
        if not c:
            await send(w, config_json(False))
            return
        m = [arg_int(args, "m%d" % g, c["m"][g], 0, 100) for g in range(9)]
        s = [arg_int(args, "s%d" % g, c["s"][g], 0, 100) for g in range(9)]
        ok = await radar.write_params(arg_int(args, "maxM", c["maxM"], 2, 8),
                                      arg_int(args, "maxS", c["maxS"], 2, 8),
                                      arg_int(args, "noOne", c["noOne"], 0, 65535), m, s, eng)
        await send(w, config_json(ok))
    elif path == "/api/reset":
        await send(w, after_reboot(await radar.factory_reset(eng)))
    elif path == "/api/restart":
        await send(w, after_reboot(await radar.restart(eng)))
    elif path == "/api/resolution":
        await send(w, after_reboot(await radar.set_resolution(arg_int(args, "v", 0, 0, 1), eng)))
    elif path == "/api/eng":
        want_eng = arg_int(args, "on", 1, 0, 1) == 1
        await send(w, config_json(await radar.set_eng(want_eng)))
    elif path == "/api/autonoise":
        await send(w, config_json(await radar.auto_noise(arg_int(args, "sec", 60, 1, 600), eng)))
    else:
        await send(w, "not found", "text/plain", "404 Not Found")


req_count = 0


async def handle(r, w):
    try:
        line = await r.readline()
        if not line:
            return
        method, path, _ = line.decode().split(" ", 2)
        clen = 0
        while True:
            h = await r.readline()
            if not h or h == b"\r\n":
                break
            k, _, v = h.decode().partition(":")
            if k.strip().lower() == "content-length":
                clen = int(v.strip())
        body = await r.readexactly(clen) if clen else b""
        path, _, qs = path.partition("?")
        global req_count
        req_count += 1
        if path != "/api/data" or req_count <= 3:
            print("[HTTP]", method, path)   # Shell 看得到代表網頁請求有送到 ESP32
        args = parse_qs(qs, {})
        parse_qs(body.decode(), args)
        await route(method, path, args, w)
    except Exception as e:
        print("HTTP 錯誤:", e)
    finally:
        try:
            w.close()
            await w.wait_closed()
        except Exception:
            pass


# 工程模式掉電即失效：雷達重新上電後自動再打開
async def eng_watchdog():
    last_try = ticks_ms()
    import gc
    while True:
        await sleep_ms(1000)
        gc.collect()
        now = ticks_ms()
        stale = radar.eng_ms is None or ticks_diff(now, radar.eng_ms) > 3000
        if want_eng and stale and link_ok() and ticks_diff(now, last_try) > 5000 and not radar.lock.locked():
            last_try = now
            await radar.set_eng(True)


# 藍牙：自動掃描、連線、送密碼；斷線後自動重連
async def ble_manager():
    global authed
    while True:
        try:
            await ble_step()
        except Exception as e:      # 任何錯誤都不讓藍牙任務停掉，3 秒後重試
            print("[藍牙] 連線錯誤：", repr(e))
            link.state = "藍牙連線錯誤，重試中（%s）" % e
            link.disconnect()
            await sleep_ms(3000)
        await sleep_ms(500)


async def ble_step():
    global authed
    if True:
        if not link.ready:
            authed = False
            if await link.connect():
                link.state = "驗證藍牙密碼中…"
                if await radar.ble_auth(BLE_PASSWORD):
                    authed = True
                    link.state = "藍牙已連線 " + link.name
                    ok = await radar.read_all(want_eng)
                    print("讀取雷達參數：", radar.cfg.get("fw", "") if ok else "失敗 " + radar.err)
                else:
                    link.state = "藍牙密碼驗證失敗（密碼是否改過？）"
                    print("[藍牙]", link.state)
                    link.disconnect()
                    await sleep_ms(5000)
            else:
                await sleep_ms(3000)


async def main():
    await start_wifi()
    asyncio.create_task(radar.run())
    await asyncio.start_server(handle, "0.0.0.0", PORT)
    if LINK == "ble":
        asyncio.create_task(ble_manager())
    else:
        await sleep_ms(300)
        ok = await radar.read_all(want_eng)
        print("讀取雷達參數：", radar.cfg.get("fw", "") if ok else "失敗 " + radar.err)
    asyncio.create_task(eng_watchdog())
    while True:
        await sleep_ms(60000)


asyncio.run(main())
