from mesa.command_sync import CommandSync


def test_publishes_only_on_change():
    s = CommandSync(resync_after_s=2)
    s.set_desired("OFF")
    assert s.tick(0, True, True, "OFF") == "OFF"
    for t in range(1, 20):
        assert s.tick(t, True, True, "OFF") is None
    s.set_desired("OFF")
    assert s.tick(21, True, True, "OFF") is None
    s.set_desired("ON")
    assert s.tick(22, True, True, "OFF") == "ON"


def test_change_while_disconnected_sends_only_current_state():
    s = CommandSync()
    s.set_desired("ON")
    assert s.tick(0, False, False, None) is None
    s.set_desired("OFF")
    s.set_desired("ON")
    assert s.tick(1, False, False, None) is None
    assert s.tick(2, True, True, "OFF") == "ON"
    assert s.tick(2.1, True, True, "SUBINDO") is None


def test_resync_when_status_diverges():
    s = CommandSync(resync_after_s=2)
    s.set_desired("ON")
    assert s.tick(0, True, True, "OFF") == "ON"
    assert s.tick(0.5, True, True, "SUBINDO") is None
    # watchdog do ESP32 parou o motor (ex.: Wi-Fi caiu e voltou)
    assert s.tick(10, True, True, "PARADA") is None
    assert s.tick(11, True, True, "PARADA") is None
    assert s.tick(12, True, True, "PARADA") == "ON"
    # não fica metralhando: próximo reenvio só depois de mais resync_after_s
    assert s.tick(12.5, True, True, "PARADA") is None
    assert s.tick(14.5, True, True, "PARADA") == "ON"


def test_esp_online_forces_resend():
    s = CommandSync()
    s.set_desired("ON")
    s.tick(0, True, True, "ON")
    s.notify_esp_online()
    assert s.tick(1, True, True, "ON") == "ON"


def test_no_resync_while_esp_offline():
    s = CommandSync(resync_after_s=2)
    s.set_desired("ON")
    s.tick(0, True, True, "OFF")
    for t in range(1, 10):
        assert s.tick(t, True, False, "PARADA") is None


def test_moving_states_satisfy():
    s = CommandSync(resync_after_s=1)
    s.set_desired("OFF")
    s.tick(0, True, True, "ON")
    for t in range(1, 10):
        assert s.tick(t, True, True, "DESCENDO") is None
