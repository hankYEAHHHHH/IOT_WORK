"""Small entry point: reserve Wi-Fi before importing the real application."""

def reserve_radar_uart():
    """在載入 v6 前先建立雷達 UART（ESP-IDF 記憶體之後會被用光）"""
    try:
        import config
        if not getattr(config, 'RADAR_ENABLED', True):
            return None
        import machine
        uart = machine.UART(getattr(config, 'RADAR_UART_ID', 1),
                            baudrate=getattr(config, 'RADAR_BAUD', 256000),
                            rx=getattr(config, 'RADAR_RX_PIN', 35),
                            tx=getattr(config, 'RADAR_TX_PIN', 4),
                            rxbuf=512)
        print('[Radar] UART 已預先保留')
        return uart
    except Exception as error:
        print('[Radar] UART 預先保留失敗:', type(error).__name__, str(error))
        return None


def start():
    print('[Main] socket-v3: starting application')
    from startup import reserve_wifi, configure_runtime, report_memory
    try:
        reserve_wifi()
        radar_uart = reserve_radar_uart()   # 跟 Wi-Fi 一樣，趁記憶體還夠先開好雷達 UART
        configure_runtime()
        import gc
        gc.collect()
        try:
            # 停用 PIR 紅外線（已拔除模組）
            import pir_off
            pir_off.install()
        except Exception as pir_error:
            print('[PIR] 停用失敗:', type(pir_error).__name__, str(pir_error))
        try:
            # LD2410B 雷達：掛入 v6 網站啟動流程（失敗也不影響原功能）
            import config
            if getattr(config, 'RADAR_ENABLED', True):
                import radar_server
                radar_server.install(radar_uart)
            else:
                print('[Radar] RADAR_ENABLED = False，不載入雷達')
        except Exception as radar_error:
            print('[Radar] 未載入:', type(radar_error).__name__, str(radar_error))
        gc.collect()
        report_memory('before-app')
        from app import run
        run()
        return True
    except Exception as error:
        print('[Fatal Error]', type(error).__name__, str(error))
        report_memory('startup-stopped')
        return False


if __name__ == '__main__':
    start()
