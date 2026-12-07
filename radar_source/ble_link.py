# ble_link.py — ESP32 用藍牙 (BLE) 連到 HLK-LD2410B
# 模擬成「串口」：any() / read() / awrite()，讓 ld2410.py 不用改就能用。
# LD2410B 藍牙：服務 0xFFF0，通知(收資料) 0xFFF1，寫入(送命令) 0xFFF2
import bluetooth
from ld2410 import sleep_ms, ticks_ms, ticks_diff

_IRQ_SCAN_RESULT = 5
_IRQ_SCAN_DONE = 6
_IRQ_PERIPHERAL_CONNECT = 7
_IRQ_PERIPHERAL_DISCONNECT = 8
_IRQ_GATTC_SERVICE_RESULT = 9
_IRQ_GATTC_SERVICE_DONE = 10
_IRQ_GATTC_CHARACTERISTIC_RESULT = 11
_IRQ_GATTC_CHARACTERISTIC_DONE = 12
_IRQ_GATTC_DESCRIPTOR_RESULT = 13
_IRQ_GATTC_DESCRIPTOR_DONE = 14
_IRQ_GATTC_WRITE_DONE = 17
_IRQ_GATTC_NOTIFY = 18
_IRQ_MTU_EXCHANGED = 21

_SVC = bluetooth.UUID(0xFFF0)
_NOTIFY = bluetooth.UUID(0xFFF1)
_WRITE = bluetooth.UUID(0xFFF2)
_CCCD = bluetooth.UUID(0x2902)


def _adv_name(adv):
    i = 0
    n = len(adv)
    while i + 1 < n:
        L = adv[i]
        if L == 0:
            break
        if adv[i + 1] in (0x08, 0x09):
            try:
                return bytes(adv[i + 2:i + 1 + L]).decode()
            except Exception:
                return ""
        i += 1 + L
    return ""


def _mac(addr):
    return ":".join("%02X" % b for b in bytes(addr))


class BleLink:
    def __init__(self, name_prefix="HLK-LD2410", mac=""):
        self.prefix = name_prefix
        self.want_mac = mac.upper()
        self.ble = bluetooth.BLE()
        self.enabled = False
        self.enable()
        self.conn = None
        self.rx = bytearray()
        self.state = "藍牙未連線"
        self.name = ""
        self._clear()

    def enable(self):
        self.ble.active(True)
        try:
            self.ble.config(mtu=247)
        except Exception:
            pass
        self.ble.irq(self._irq)
        self.enabled = True
        self.state = "藍牙未連線"

    def disable(self):
        """切換到 UART 時呼叫：斷線並關閉藍牙"""
        self.enabled = False
        self.disconnect()
        try:
            self.ble.gap_scan(None)
        except Exception:
            pass
        try:
            self.ble.active(False)
        except Exception:
            pass
        self.rx = bytearray()
        self.state = "藍牙已關閉"

    def _clear(self):
        self.found = None
        self.scan_done = False
        self.svc = None
        self.nh = None       # 通知特徵值 handle
        self.wh = None       # 寫入特徵值 handle
        self.wdef = None
        self.wprops = 0
        self.cccd = None
        self.done = False
        self.wdone = False
        self.mtu = 23
        self.ready = False   # GATT 都設定好了

    # ---- 藍牙事件（由 MicroPython 排程呼叫）----
    def _irq(self, ev, data):
        if ev == _IRQ_SCAN_RESULT:
            if self.found:
                return
            addr_type, addr, adv_type, rssi, adv = data
            name = _adv_name(adv)
            mac = _mac(addr)
            if (self.want_mac and mac == self.want_mac) or \
               (not self.want_mac and name.startswith(self.prefix)):
                self.found = (addr_type, bytes(addr), name, mac, rssi)
                self.ble.gap_scan(None)
        elif ev == _IRQ_SCAN_DONE:
            self.scan_done = True
        elif ev == _IRQ_PERIPHERAL_CONNECT:
            self.conn = data[0]
        elif ev == _IRQ_PERIPHERAL_DISCONNECT:
            if data[0] == self.conn:
                self.conn = None
                self.ready = False
                self.state = "藍牙斷線，重新連線中…"
        elif ev == _IRQ_GATTC_SERVICE_RESULT:
            h, start, end, uuid = data
            if uuid == _SVC:
                self.svc = (start, end)
        elif ev == _IRQ_GATTC_CHARACTERISTIC_RESULT:
            h, def_h, val_h, props, uuid = data
            if uuid == _NOTIFY:
                self.nh = val_h
            elif uuid == _WRITE:
                self.wh = val_h
                self.wdef = def_h
                self.wprops = props
        elif ev == _IRQ_GATTC_DESCRIPTOR_RESULT:
            h, dsc_h, uuid = data
            if uuid == _CCCD and self.cccd is None:
                self.cccd = dsc_h
        elif ev in (_IRQ_GATTC_SERVICE_DONE, _IRQ_GATTC_CHARACTERISTIC_DONE,
                    _IRQ_GATTC_DESCRIPTOR_DONE):
            self.done = True
        elif ev == _IRQ_GATTC_WRITE_DONE:
            self.wdone = True
        elif ev == _IRQ_GATTC_NOTIFY:
            h, val_h, d = data
            if val_h == self.nh:
                self.rx += d
                if len(self.rx) > 4096:
                    self.rx = self.rx[-1024:]
        elif ev == _IRQ_MTU_EXCHANGED:
            self.mtu = data[1]

    async def _wait(self, cond, ms):
        t0 = ticks_ms()
        while not cond():
            if not self.enabled or ticks_diff(ticks_ms(), t0) > ms:
                return False
            await sleep_ms(20)
        return True

    def disconnect(self):
        if self.conn is not None:
            try:
                self.ble.gap_disconnect(self.conn)
            except Exception:
                pass
        self.conn = None
        self.ready = False

    def _fail(self, msg):
        self.state = msg
        print("[藍牙]", msg)
        self.disconnect()
        return False

    # ---- 掃描、連線、設定通知 ----
    async def connect(self):
        if not self.enabled:
            return False
        self._clear()
        self.rx = bytearray()
        who = self.want_mac or (self.prefix + "…")
        self.state = "掃描藍牙中（找 %s）" % who
        # 間隔 100ms、只掃 30ms：留 70% 時間給 Wi-Fi（ESP32 的 Wi-Fi 和藍牙共用同一顆天線）
        self.ble.gap_scan(8000, 100000, 30000, True)
        await self._wait(lambda: self.found or self.scan_done, 9000)
        if not self.found:
            try:
                self.ble.gap_scan(None)
            except Exception:
                pass
            self.state = "找不到雷達藍牙（%s），確認手機 App 已斷開" % who
            print("[藍牙]", self.state)
            return False
        addr_type, addr, name, mac, rssi = self.found
        self.name = name or mac
        print("[藍牙] 找到 %s %s RSSI %d" % (name, mac, rssi))
        self.state = "連線中 %s" % self.name
        await sleep_ms(100)
        try:
            try:  # 連線間隔 50~100ms，避免藍牙佔滿天線讓網頁連不上
                self.ble.gap_connect(addr_type, addr, 3000, 50000, 100000)
            except TypeError:  # 舊版 MicroPython 不支援這些參數
                self.ble.gap_connect(addr_type, addr)
        except OSError as e:
            return self._fail("連線失敗 %s" % e)
        if not await self._wait(lambda: self.conn is not None, 8000):
            try:
                self.ble.gap_connect(None)
            except Exception:
                pass
            return self._fail("連線逾時（距離太遠或被其他裝置連著）")
        try:
            self.ble.gattc_exchange_mtu(self.conn)
        except Exception:
            pass
        await sleep_ms(300)

        self.done = False
        try:
            self.ble.gattc_discover_services(self.conn)
        except OSError as e:
            return self._fail("搜尋服務失敗（%s）" % e)
        await self._wait(lambda: self.done or self.conn is None, 5000)
        if not self.svc:
            return self._fail("找不到雷達服務 FFF0")
        self.done = False
        await sleep_ms(100)
        try:
            self.ble.gattc_discover_characteristics(self.conn, self.svc[0], self.svc[1])
        except OSError as e:
            return self._fail("搜尋特徵值失敗（%s）" % e)
        await self._wait(lambda: self.done or self.conn is None, 5000)
        if self.nh is None or self.wh is None:
            return self._fail("找不到特徵值 FFF1/FFF2")
        # 找通知的 CCCD；部分 ESP32 韌體這步會 EINVAL，失敗就用慣例位置 handle+1
        end = self.svc[1]
        if self.wdef is not None and self.wdef > self.nh:
            end = self.wdef - 1           # 只找到下一個特徵值之前
        if end > self.nh:
            self.done = False
            try:
                self.ble.gattc_discover_descriptors(self.conn, self.nh + 1, end)
                await self._wait(lambda: self.done or self.conn is None, 3000)
            except OSError as e:
                print("[藍牙] 略過描述元搜尋（%s），使用 handle+1" % e)
                await sleep_ms(100)
        cccd = self.cccd if self.cccd is not None else self.nh + 1

        self.wdone = False
        try:
            self.ble.gattc_write(self.conn, cccd, b"\x01\x00", 1)  # 打開通知
        except OSError as e:
            return self._fail("無法開啟通知（%s）" % e)
        if not await self._wait(lambda: self.wdone or self.conn is None, 3000) or self.conn is None:
            return self._fail("無法開啟通知")
        if not self.enabled:
            return self._fail("已切換來源")
        self.ready = True
        self.state = "藍牙已連線 %s" % self.name
        print("[藍牙]", self.state, "MTU", self.mtu)
        return True

    # ---- 給 ld2410.py 用的串口介面 ----
    def any(self):
        return len(self.rx)

    def read(self, n=None):
        d = self.rx
        self.rx = bytearray()
        return bytes(d)

    async def awrite(self, data):
        if self.conn is None or self.wh is None:
            return
        mode = 0 if (self.wprops & 0x04) else 1   # 支援就用「不需回應」寫入
        step = max(20, self.mtu - 3)
        for i in range(0, len(data), step):
            chunk = data[i:i + step]
            self.wdone = False
            for _ in range(3):
                try:
                    self.ble.gattc_write(self.conn, self.wh, chunk, mode)
                    break
                except OSError:
                    await sleep_ms(20)
            if mode == 1:
                await self._wait(lambda: self.wdone or self.conn is None, 1000)
            else:
                await sleep_ms(5)
