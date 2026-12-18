"""Device adapters. Only the acquisition worker opens, reads, or closes sources."""
import asyncio
from dataclasses import asdict, dataclass, replace
import json
import math
from pathlib import Path
import struct
import time
from typing import Protocol

DEMO_PATH = Path(__file__).parent / "data" / "demo.jsonl"
HR_CHARACTERISTIC = "00002a37-0000-1000-8000-00805f9b34fb"


@dataclass(frozen=True)
class Frame:
    seq: int
    t: float
    raw: float | None = None
    bpm: float | None = None
    rr_ms: tuple = ()
    contact: bool | None = None
    beat: int | None = None
    ibi_ms: float | None = None

    def to_dict(self):
        return asdict(self)


class BadFrame(ValueError):
    pass


class ClockReset(RuntimeError):
    pass


class SensorSource(Protocol):
    kind: str
    speed: float

    def read(self, timeout: float = .2) -> Frame | None: ...
    def close(self): ...


class SerialParser:
    """HB1,sequence,report_millis,raw_adc,bpm,ibi_ms,beat_counter."""
    def __init__(self):
        self.previous = None
        self.elapsed_ms = 0
        self.sequence = 0

    def parse(self, line):
        try:
            fields = line.decode("ascii").strip().split(",")
            if len(fields) != 7 or fields[0] != "HB1":
                raise BadFrame("Upload the workshop HB1 sketch; legacy CSV has no timestamps.")
            seq, tick, raw, bpm, ibi, beat = map(int, fields[1:])
            if not (0 <= seq < 2**32 and 0 <= tick < 2**32 and 0 <= raw <= 1023
                    and 0 <= bpm <= 300 and 0 <= ibi <= 10000 and 0 <= beat < 2**32):
                raise BadFrame("Out-of-range sensor values")
            if self.previous is None:
                self.elapsed_ms, self.sequence = tick, seq
            else:
                delta_seq = (seq - self.previous[0]) % 2**32
                delta_ms = (tick - self.previous[1]) % 2**32
                if delta_seq == 0:
                    raise BadFrame("Duplicate sensor sequence")
                if delta_seq > 2**31 or delta_ms > 2**31 or delta_ms == 0:
                    raise ClockReset("Arduino clock restarted. Reconnect to begin a fresh stream.")
                self.elapsed_ms += delta_ms
                self.sequence += delta_seq
            self.previous = (seq, tick)
            return Frame(self.sequence, self.elapsed_ms / 1000, raw, bpm or None,
                         (), None, beat, ibi or None)
        except (UnicodeError, ValueError) as exc:
            if isinstance(exc, BadFrame):
                raise
            raise BadFrame("Malformed serial frame") from exc


class SerialSource:
    kind, speed = "ppg", 1.0

    def __init__(self, port):
        try:
            import serial
        except ImportError as exc:
            raise RuntimeError("Install the project dependencies to use Arduino serial.") from exc
        self.serial = serial.Serial(port, 115200, timeout=.2)
        self.serial.reset_input_buffer()
        self.parser = SerialParser()
        self.pending = bytearray()

    def read(self, timeout=.2):
        # Keep partial lines across reads; never mistake a timeout for a complete frame.
        end = self.pending.find(b"\n")
        if end < 0:
            self.pending.extend(self.serial.read(max(1, min(self.serial.in_waiting, 4096))))
            end = self.pending.find(b"\n")
        if end >= 0:
            line = bytes(self.pending[:end + 1])
            del self.pending[:end + 1]
            return self.parser.parse(line)
        if len(self.pending) > 4096:
            self.pending.clear()
            raise BadFrame("Serial line exceeds maximum length")
        return None

    def close(self):
        self.serial.close()


def read_recording(path):
    """Read exported JSONL; metadata and recording events are preserved separately."""
    frames, metadata = [], {}
    with Path(path).open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("type") == "metadata":
                metadata.update(record)
            if record.get("type") != "frame":
                continue
            data = record["frame"]
            frame = Frame(int(data["seq"]), float(data["t"]), data.get("raw"), data.get("bpm"),
                          tuple(data.get("rr_ms", ())), data.get("contact"), data.get("beat"), data.get("ibi_ms"))
            numeric = [frame.t, *frame.rr_ms] + [v for v in (frame.raw, frame.bpm) if v is not None]
            if not all(math.isfinite(float(v)) for v in numeric):
                raise ValueError(f"Nonfinite sample on line {number}.")
            frames.append((frame, record))
    if not frames:
        raise ValueError("No frames found in the recording.")
    return metadata, frames


class ReplaySource:
    def __init__(self, path=DEMO_PATH, speed=1, loop=False):
        self.metadata, self.records = read_recording(path)
        self.kind = self.metadata.get("source_kind", "ppg")
        if self.kind not in ("ppg", "ble") or not 0 < speed <= 20:
            raise ValueError("Unsupported recording kind or playback speed.")
        self.speed, self.loop = speed, loop
        self.index, self.cycle = 0, 0
        self.started = time.monotonic()
        self.origin = self.records[0][0].t
        self.duration = self.records[-1][0].t - self.origin + (.02 if self.kind == "ppg" else 1)
        # An export can span reconnects. The engine logs a continuous session timeline.
        if any(b[0].t <= a[0].t for a, b in zip(self.records, self.records[1:])):
            raise ValueError("Replay timestamps must increase; use an export from this app.")
        self.closed = False

    def read(self, timeout=.2):
        if self.closed:
            return None
        if self.index == len(self.records):
            if not self.loop:
                raise EOFError("Replay complete. Reconnect to play it again.")
            self.index, self.cycle = 0, self.cycle + 1
        frame = self.records[self.index][0]
        t = frame.t - self.origin + self.cycle * self.duration
        remaining = self.started + t / self.speed - time.monotonic()
        if remaining > 0:
            time.sleep(min(remaining, timeout))
            if remaining > timeout:
                return None
        seq = frame.seq + self.cycle * (self.records[-1][0].seq + 1)
        self.index += 1
        return replace(frame, seq=seq, t=t)

    def close(self):
        self.closed = True


def decode_heart_rate(payload):
    """Bluetooth HRS flags, optional energy, and ALL RR intervals (1/1024 s)."""
    if len(payload) < 2:
        raise BadFrame("Truncated heart-rate notification")
    flags, offset = payload[0], 1
    size = 2 if flags & 1 else 1
    if len(payload) < offset + size:
        raise BadFrame("Truncated heart-rate value")
    bpm = int.from_bytes(payload[offset:offset + size], "little")
    offset += size
    contact = bool(flags & 2) if flags & 4 else None
    if flags & 8:
        offset += 2
    if offset > len(payload) or (flags & 16 and (len(payload) - offset) % 2):
        raise BadFrame("Truncated optional heart-rate field")
    rr = tuple(v[0] * 1000 / 1024 for v in struct.iter_unpack("<H", payload[offset:])) if flags & 16 else ()
    if not 0 <= bpm <= 300 or any(not 0 < value < 10000 for value in rr):
        raise BadFrame("Invalid heart-rate value")
    return bpm, rr, contact


class BLESource:
    connect_timeout = 30
    idle_timeout = 30
    kind, speed = "ble", 1.0

    def __init__(self, address):
        try:
            from bleak import BleakClient
        except ImportError as exc:
            raise RuntimeError("Install the bluetooth extra to use a BLE sensor.") from exc
        self.loop = asyncio.new_event_loop()
        self.queue = asyncio.Queue(maxsize=100)
        self.client = BleakClient(address, timeout=self.connect_timeout)
        self.sequence, self.started = 0, time.monotonic()

        def notification(_, payload):
            self.sequence += 1
            try:
                bpm, rr, contact = decode_heart_rate(payload)
                value = Frame(self.sequence, time.monotonic() - self.started, None, bpm, rr, contact)
            except BadFrame as exc:
                value = exc
            if self.queue.full():
                self.queue.get_nowait()
            self.queue.put_nowait(value)

        async def connect():
            await self.client.connect()
            await self.client.start_notify(HR_CHARACTERISTIC, notification)

        try:
            self.loop.run_until_complete(asyncio.wait_for(connect(), timeout=self.connect_timeout))
        except Exception:
            self.close()
            raise

    def read(self, timeout=.2):
        if not self.client.is_connected:
            raise ConnectionError("Bluetooth sensor disconnected. Check fit and reconnect.")
        try:
            value = self.loop.run_until_complete(asyncio.wait_for(self.queue.get(), timeout))
            if isinstance(value, Exception):
                raise value
            return value
        except asyncio.TimeoutError:
            return None

    def close(self):
        try:
            if self.client.is_connected:
                self.loop.run_until_complete(asyncio.wait_for(self.client.disconnect(), 2))
        finally:
            self.loop.close()


def serial_ports():
    try:
        from serial.tools.list_ports import comports
        return [{"port": p.device, "description": p.description} for p in comports()]
    except ImportError:
        return []
