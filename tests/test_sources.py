from dataclasses import replace
import struct

import pytest

from heartbeat.features import extract, recording_features
from heartbeat.sources import BadFrame, ClockReset, DEMO_PATH, Frame, ReplaySource, SerialParser, SerialSource, decode_heart_rate, read_recording


def test_serial_parser_wraparound_reset_and_bad_frames():
    parser = SerialParser()
    a = parser.parse(f"HB1,{2**32-1},{2**32-10},512,75,800,10\n".encode())
    b = parser.parse(b"HB1,0,10,515,75,800,10\n")
    assert b.seq == a.seq + 1
    assert b.ibi_ms == 800
    assert b.t - a.t == pytest.approx(.02)
    with pytest.raises(BadFrame):
        parser.parse(b"75,800,512\n")
    with pytest.raises(BadFrame):
        parser.parse(b"HB1,1,30,2048,75,800,10\n")
    with pytest.raises(ClockReset):
        parser.parse(b"HB1,1,0,512,75,800,0\n")
    c = parser.parse(b"HB1,2,50,512,75,800,10\n")
    assert c.seq == b.seq + 2


def test_ble_flags_optional_energy_and_multiple_rr():
    payload = bytes([1 | 2 | 4 | 8 | 16]) + struct.pack("<HHHH", 120, 42, 512, 768)
    bpm, rr, contact = decode_heart_rate(payload)
    assert (bpm, rr, contact) == (120, (500., 750.), True)
    assert decode_heart_rate(bytes([4, 72])) == (72, (), False)
    assert decode_heart_rate(bytes([0, 72])) == (72, (), None)
    for data in (b"", bytes([1, 72]), bytes([16, 72, 1]), bytes([8, 72])):
        with pytest.raises(BadFrame):
            decode_heart_rate(data)


def test_quality_rejects_flat_clipped_gaps_and_short_windows():
    _, rows = read_recording(DEMO_PATH)
    window = [f for f, _ in rows[:500]]
    good = extract(window)
    assert good["valid"]
    assert 60 < good["bpm"] < 90
    for bad in ([replace(f, raw=512) for f in window], [replace(f, raw=1023) for f in window],
                window[:100] + window[150:], window[:200]):
        assert not extract(bad)["valid"]
    features, rejected = recording_features([f for f, _ in rows[100:1200]])
    assert len(features) == 2 and rejected == 0
    assert features[0] is not features[1]


def test_replay_retains_timing_and_is_interruptible():
    source = ReplaySource(DEMO_PATH, speed=20)
    first, second = source.read(), source.read()
    assert second.t - first.t == pytest.approx(.02)
    assert second.seq == first.seq + 1
    source.close()
    assert source.read() is None


def test_ble_bpm_features_do_not_require_or_fabricate_rr():
    frames = [Frame(i, float(i), bpm=80 + i / 10, contact=True) for i in range(11)]
    result = extract(frames, "ble")
    assert result["valid"]
    assert result["bpm"] == pytest.approx(80.5)
    assert all(not f.rr_ms for f in frames)
    assert not extract([replace(f, contact=False) for f in frames], "ble")["valid"]


def test_real_serial_reader_retains_partial_lines():
    pytest.importorskip("serial")
    import os
    pty = pytest.importorskip("pty")
    master, slave = pty.openpty()
    source = None
    try:
        source = SerialSource(os.ttyname(slave))
        os.write(master, b"HB1,0,20,512,")
        assert source.read() is None
        os.write(master, b"75,800,1\nHB1,1,40,520,75,800,1\n")
        first = None
        for _ in range(10):
            first = source.read()
            if first:
                break
        assert first and first.raw == 512
        second = None
        for _ in range(10):
            second = source.read()
            if second:
                break
        assert second and second.raw == 520
    finally:
        if source:
            source.close()
        os.close(master)
        os.close(slave)


def test_ble_adapter_connect_notify_and_close(monkeypatch):
    bleak = pytest.importorskip("bleak")
    from heartbeat.sources import BLESource
    class Client:
        is_connected = False
        def __init__(self, address, timeout):
            assert address == "test-sensor"
            assert timeout == 30
        async def connect(self):
            self.is_connected = True
        async def start_notify(self, characteristic, callback):
            callback(characteristic, bytes([16, 75]) + struct.pack("<H", 819))
        async def disconnect(self):
            self.is_connected = False
    monkeypatch.setattr(bleak, "BleakClient", Client)
    source = BLESource("test-sensor")
    try:
        frame = source.read()
        assert frame.bpm == 75
        assert frame.rr_ms == (819 * 1000 / 1024,)
        assert source.read(.01) is None
    finally:
        source.close()
    assert not source.client.is_connected
    assert source.loop.is_closed()
