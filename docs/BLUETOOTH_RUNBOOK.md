# Windows Bluetooth runbook for Heartbeat Lab

## Connect a Polar Sense

1. Open [Heartbeat Lab on Windows](http://127.0.0.1:5001). If unavailable, [start the Windows server](#start-or-restart-on-windows). Use one browser tab to control one armband at a time.
2. Fit the armband snugly on the upper arm, activate heart-rate mode, and keep it near the PC. Close other apps using this sensor.
3. Select **Bluetooth armband → Scan Bluetooth**. After the four-second scan, select the full name matching the physical sensor. Confirm the address against the device you intend to use. The list refreshes after every scan.
4. Click **Connect** once. If Windows asks to pair the expected sensor, click **Allow** once. On this PC the button turned gray after clicking and pairing succeeded. A saved pairing alone does not confirm live readings.
5. Wait through `connecting` and `checking signal`. Setup can take up to 30 seconds, followed by up to 30 seconds for the first reading. Signal quality needs additional samples. Leave the sensor on while waiting.
6. Before recording, look for `ready`, a visible BPM, and a live indicator for ten seconds. [Verify the stream](#verify-the-stream) if unsure. If readings stop, [retry](#retry-after-a-failure).

| Local shorthand | Select this exact scan result |
| --- | --- |
| 2425 | Polar Sense 2425FA35 |
| 2426 | Polar Sense 24260A39 |

## Retry after a failure

- **First disconnect or timeout** — Leave the sensor powered on and paired. Wait for `disconnected`, scan again, reselect the same sensor, and click **Connect** once. This retry worked on both armbands. Recheck the stream.
- **Stale signal or frozen BPM** — Stop any active trial. If readings resume, verify again. Otherwise click **Disconnect** if enabled and wait for `disconnected`. A failed link can close immediately. A silent link can take 30 seconds to close.
- **Second failure or missing device** — Check Windows Bluetooth, fit, power, range, and competing phone or desktop connections. Power-cycle just the armband, return to heart-rate mode, then repeat the scan and connection once. This fallback has not been verified here.
- **Still failing** — Keep the pairing record. Note the sensor shorthand, time, attempt number, exact error, and whether the cursor advanced. Avoid sharing device addresses or personal readings. Switch to the other armband or use the synthetic demo in a fresh session if the workshop must continue.

For the same participant and sensor, reconnect without resetting to keep completed trials. Before switching, finish any active trial or training, click **Disconnect**, and wait for `disconnected`. Export needed recordings and models before **Start a new session**. Use a new session for a different participant or to switch devices with existing trials or a model. A reset clears in-memory work.

## Verify the stream

Run this read-only check in Windows PowerShell **before recording**. It samples the local status six times over about ten seconds. The high `after` value omits individual frames.

```powershell
$uri = "http://127.0.0.1:5001/api/state?after=2147483647"
$previous = $null
$pass = $true
foreach ($i in 0..5) {
    if ($i -gt 0) { Start-Sleep -Seconds 2 }
    $s = Invoke-RestMethod $uri -TimeoutSec 5 -ErrorAction Stop
    $ok = $s.source_kind -eq "ble" -and $s.state -eq "ready" -and
          $s.source -eq "Bluetooth heart-rate sensor" -and !$s.synthetic -and
          $s.connected -and !$s.stale -and $s.quality.valid
    if ($previous) {
        $ok = $ok -and $s.session_id -eq $previous.session_id -and
              $s.cursor -gt $previous.cursor -and $s.bad_frames -eq $previous.bad_frames
    }
    $pass = $pass -and $ok
    Write-Output "$i state=$($s.state) cursor=$($s.cursor) ok=$ok"
    $previous = $s
}
if ($pass) { "PASS" } else { "WAIT or troubleshoot before recording" }
```

**PASS** requires a live, valid Bluetooth source at each check, an unchanged session, increasing sample count, and no new malformed frames. It covers only the sampled interval. Continue watching **Live signal** during the [hardware pilot](HARDWARE.md). If the cursor stalls, follow the retry steps even if the state still reads `ready`.

## What worked on December 17, 2026

Both sensors reached `ready` on retry. On 2426, without a restart, the first samples appeared between checks at 10 and 15 seconds. The app reached `ready` by 25 seconds and received 35 samples with zero malformed frames. A later check advanced from 443 to 454, then subsequent checks stalled at 471 before the app reported a Bluetooth disconnect. The cause remains unknown. These observations do not establish a reliable first-attempt success rate.

## Choose the server

The WSL2 server on port 5000 returned `org.bluez ... ServiceUnknown`. That environment lacked BlueZ and a visible Bluetooth controller. Windows reported a working Intel Bluetooth adapter. Running the same checkout with Windows Python gave Bleak access to that adapter. Changing the port simply allowed both servers to coexist.

## Start or restart on Windows

Open Windows PowerShell in the repository root. For a WSL checkout, navigate to `\\wsl.localhost\Ubuntu\home\<user>\heartbeat-workshop`. Keep the Windows environment separate from the Linux `.venv`.

For a **new installation** with Python 3.12 or later, run once.

```powershell
python -m venv "$env:LOCALAPPDATA\HeartbeatWorkshop\venv"
```

Locate the interpreter in each PowerShell session. The fallback handles the Microsoft Store Python 3.13 directory redirection observed on this machine.

```powershell
$python = Join-Path $env:LOCALAPPDATA "HeartbeatWorkshop\venv\Scripts\python.exe"
if (!(Test-Path $python)) {
    $package = (Get-AppxPackage PythonSoftwareFoundation.Python.3.13).PackageFamilyName
    if ($package) {
        $python = Join-Path $env:LOCALAPPDATA "Packages\$package\LocalCache\Local\HeartbeatWorkshop\venv\Scripts\python.exe"
    }
}
if (!(Test-Path $python)) { throw "Windows workshop environment missing" }
& $python --version
```

Install the runtime dependencies from `pyproject.toml` on first use or when requirements change.

```powershell
& $python -m pip install "flask>=3.1.2,<4" "numpy>=2.3.4,<3" "pyserial>=3.5,<4" "bleak>=2,<4"
& $python -m pip check
```

Start the server and leave PowerShell open.

```powershell
& $python -m app --port 5001
```

The launcher disables automatic reload. Before restarting, finish any trial, export needed recordings and models, and click **Disconnect**. Press Ctrl+C in the server terminal and repeat the launch command. Restarting clears in-memory session state.

## Timeout changes and regression checks

Live BLE previously used a five-second client timeout, an eight-second setup limit, and a five-second idle timeout. In `heartbeat/sources.py`, connection and notification setup now share a 30-second deadline. In `heartbeat/session.py`, a separate 30-second idle timer covers the first reading and resets after each received frame. Serial and replay retain five seconds. Predictions pause after two seconds without fresh data.

Run `python -m pytest -q` in the development environment. All 26 tests passed in WSL, including simulated BLE and default idle timeouts. For a workshop without a working sensor, use **Try the sample experiment** in a fresh session. Its synthetic data cannot validate Bluetooth.
