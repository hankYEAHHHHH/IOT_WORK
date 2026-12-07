# pir_off.py — 停用 v6 的部分功能以減輕記憶體負擔（不修改 runtime 內的 .mpy）
# main.py 在 import app 之前呼叫 install()。
#
# 在 config.py 加下列設定可控制（不加就用預設）：
#   PIR_ENABLED  = False   # 預設停用：PIR 偵測＋移入提示音（模組已拔除）
#   MQTT_ENABLED = False   # 預設停用：開機不載入 MQTT（最省記憶體）
#   OLED_ENABLED = True    # False：不建立 OLED 畫面
#   RFID_ENABLED = True    # False：開機不初始化 RFID
#
# 停用 MQTT / RFID 的方式：在 v6 載入前先放一個「假模組」，
# v6 建立到的是不做事的假物件（永遠未連線），v6 照常啟動，
# 真正的程式庫（mqtt_as 等）和網路連線完全不會佔記憶體。
import sys
try:
    import uasyncio as asyncio
except ImportError:
    import asyncio

# (設定名稱, 預設, 要換成閒置的任務, 要擋下的模組, 模組裡的類別)
FEATURES = (
    ("PIR_ENABLED", False, ("pir_monitor_task", "music_on_motion_task"), None, None),
    ("MQTT_ENABLED", False, ("mqtt_publish_task", "mqtt_subscribe_task"),
     "communication.mqtt_client", "MqttManager"),
    ("OLED_ENABLED", True, ("oled_display_task",), None, None),
    ("RFID_ENABLED", True, ("rfid_read_task",), "hardware.rfid", "RfidReader"),
)


async def _idle(*args, **kwargs):
    while True:
        await asyncio.sleep(3600)


class _Done:
    """假結果：當作 False，也可以被 await（得到 None）"""
    def __bool__(self):
        return False

    def __await__(self):
        return iter(())

    def __iter__(self):
        return iter(())


_DONE = _Done()


def _make_off_class(label):
    """假的類別：v6 建立時不會失敗，所有方法都回傳「未連線／沒做事」"""
    msg = label + " 已停用（config.py 設為 False）"

    class _Off:
        def __init__(self, *args, **kwargs):
            self.status = "unavailable"
            self.error = msg
            self.client = None
            print("[停用]", msg)

        def is_connected(self, *args, **kwargs):
            return False

        def publish_status(self, *args, **kwargs):
            return {"status": "unavailable", "error": msg}

        def request_publish(self, *args, **kwargs):
            return {"accepted": False, "status": "unavailable", "error": msg}

        def __getattr__(self, name):
            # 其他任何方法：呼叫或 await 都直接回傳「沒做事」
            def _noop(*args, **kwargs):
                return _DONE
            return _noop
    return _Off


class _FakeModule:
    pass


def _block(modname, clsname, label):
    """在 sys.modules 放假模組，v6 import 時拿到會失敗的類別"""
    if modname in sys.modules:
        return False
    fake = _FakeModule()
    setattr(fake, clsname, _make_off_class(label))
    sys.modules[modname] = fake
    pkg, _, attr = modname.rpartition(".")
    if pkg:
        try:
            p = __import__(pkg)
            setattr(p, attr, fake)
        except Exception:
            pass
    return True


def install():
    try:
        import config
    except ImportError:
        config = None
    off = []
    blocked = []
    for flag, default, task_names, modname, clsname in FEATURES:
        if getattr(config, flag, default):
            continue
        label = flag.replace("_ENABLED", "")
        if modname and _block(modname, clsname, label):
            blocked.append(label)
        off.append(label)
    try:
        import tasks
        for flag, default, task_names, modname, clsname in FEATURES:
            if getattr(config, flag, default):
                continue
            for name in task_names:
                if hasattr(tasks, name):
                    setattr(tasks, name, _idle)
    except Exception as e:
        print("[停用] 找不到 tasks 模組:", repr(e))
    print("[停用]", ", ".join(off) if off else "（無）",
          ("；開機不載入: " + ", ".join(blocked)) if blocked else "")
