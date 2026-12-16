# Android and iPhone from Nimwing for Windows

**Experimental in 4.0.0** · Physical phone checks are pending. Use a test device with no sensitive content. Read the [verification report](nimwing-verification.md) for what has actually been tested.

[Install Nimwing on Windows](installation.md) and use the same [15 MCP tools](../NIMWING.md) in your IDE. Choose one connection below. You control the visible screen of one unlocked phone. Switching apps changes what the IDE can see. There is no background phone mode.

| Connection | Choose in `nimwing_connect` | Device identifier |
| --- | --- | --- |
| [Android over ADB](#android-over-adb) | `device="android"` with `transport="auto"` or `"adb"` | Exact serial from `adb devices`. Omit only for one device. |
| [iPhone over USB](#iphone-over-usb) | `device="iphone"` with `transport="auto"` or `"usb"` | Set `NIMWING_IOS_UDID` locally or pass a physical UDID. |
| [iPhone over AirPlay](#iphone-over-airplay) | `device="iphone"` with `transport="airplay"` | Paired Manina name such as `main` or `iphone:main`. Omit only for one phone. |

`auto` never switches to AirPlay. Windows remains the default device. Set any environment variables in the MCP server's environment or launch the IDE from the PowerShell session where you set them. Restart the IDE after changing its environment. The `mobile` section of `nimwing doctor` or `nimwing_status` shows prerequisites without connecting to a phone.

To coordinate multiple agents from a phone, see the optional [Orca setup guide](orca.md). Give one Windows operator control of the device. Local approvals and Resume still require you at the PC.

## Android over ADB

1. Install [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools) on Windows and put `adb.exe` on `PATH`.
2. Enable Developer options and USB debugging on the phone. Unlock it, connect a data cable and verify the trust prompt yourself. Only authorize a computer you control. See [Android's ADB setup](https://developer.android.com/tools/adb).
3. Run `adb devices`. The chosen serial must show `device`. For `unauthorized`, check the phone for the prompt. For `offline`, reconnect the cable and check the USB driver.
4. [Try a preview](#try-a-preview). Basic control requires neither root nor a companion app. If the foreground app, display or UI hierarchy changes during capture, wait for the screen to settle and observe again.

### Optional Android controls and mirror

The [Nimwing Controls companion](../android/README.md) adds a movable **Pause** and **Stop** panel and a notification on Android 8.0+. Check the [APK checksum](installation.md) first. Replace `SERIAL` with the selected Android serial.

```powershell
adb -s SERIAL install -r .\dist\Nimwing-Controls-4.0.0.apk
```

Open **Nimwing Controls** on the phone, allow **Display over other apps** and enable notifications when prompted. Set `NIMWING_ANDROID_COMPANION=1` for the Nimwing server before connecting. Some screens hide overlays. Keep Windows in reach for **Resume**, review and emergency stop.

For a separate live, read-only mirror, put a recent [scrcpy](https://github.com/Genymobile/scrcpy) on `PATH` and set `NIMWING_ANDROID_MIRROR=1`. Nimwing starts it without control or audio. Pause closes the mirror. The Windows review preview remains available after Resume. To restart the optional mirror, start a new session.

## iPhone over USB

This route uses [Appium XCUITest on Windows](https://appium.github.io/appium-xcuitest-driver/latest/guides/non-macos-hosts/) and a real development iPhone running iOS 18 or later. Provision the device before using Nimwing. Building WebDriverAgent from source requires a Mac with Xcode.

1. Install Apple Mobile Device drivers and a [compatible Node.js and npm](https://appium.io/docs/en/latest/quickstart/requirements/) on Windows. Choose [Appium](https://appium.io/docs/en/latest/quickstart/install/) and an [XCUITest driver](https://appium.github.io/appium-xcuitest-driver/latest/getting-started/installation/) with Windows support. For example, these versions satisfy the [driver's Appium dependency](https://registry.npmjs.org/appium-xcuitest-driver/13.11.1).

   ```powershell
   npm install -g appium@4.1.0
   appium driver install xcuitest@13.11.1
   ```

2. [Prepare the iPhone](https://appium.github.io/appium-xcuitest-driver/latest/getting-started/device-setup/). Unlock it and trust the host over USB. Enable **Developer Mode** and **Enable UI Automation**. Disable **Accessibility → Zoom** for correct screen coordinates.
3. [Preinstall a signed WebDriverAgent (WDA) runner](https://appium.github.io/appium-xcuitest-driver/latest/guides/run-preinstalled-wda/) matching the driver. Check its provisioning profile, the developer disk image and Appium's requirement to omit embedded `Frameworks/XC**` copies. Nimwing does not sign or deploy WDA.
4. Run `appium driver run xcuitest list-real-devices` and identify the UDID. In an elevated PowerShell terminal, replace `UDID` below and start the [RemoteXPC tunnel](https://appium.github.io/appium-xcuitest-driver/latest/guides/remotexpc-tunnels-real-devices/). Keep it running.

   ```powershell
   appium driver run xcuitest tunnel-creation --udid UDID
   ```

5. In a separate **standard** PowerShell terminal, check the tunnel and start Appium on loopback. Keep this server running too. Avoid debug logs that could expose screen content or typed text.

   ```powershell
   appium driver doctor xcuitest
   appium --address 127.0.0.1 --port 4723 --log-level warn
   ```

6. Set `NIMWING_IOS_VERSION` to the phone's actual version, for example `$env:NIMWING_IOS_VERSION = "18.6"` in the terminal that launches your IDE. If needed, set `NIMWING_WDA_BUNDLE_ID` to the full installed runner ID including its suffix. The default is `com.facebook.WebDriverAgentRunner.xctrunner`. For a different local Appium port, match `NIMWING_APPIUM_PORT` to the server. Set `$env:NIMWING_IOS_UDID = "UDID"` in that terminal to keep the identifier out of chat. Alternatively, pass it as `device_id` when [connecting](#try-a-preview).

## iPhone over AirPlay

Use this route only with a separately installed [Manina v0.2.20](https://github.com/Manina-AI/manina/releases/tag/v0.2.20). It uses AirPlay for the image and Bluetooth for input. You need an unlocked Face ID iPhone, the same trusted Wi-Fi network on both devices and a PC that supports Bluetooth LE peripheral mode. Have Windows PowerShell 5.1 and a local Windows OCR language available. Follow [Manina's pairing guide](https://github.com/Manina-AI/manina/blob/v0.2.20/docs/cli.md#pairing-an-iphone).

1. Before starting Manina, set `$env:MANINA_TELEMETRY = "0"` in PowerShell. With Node.js 18+ you can install the pinned version using `npm install -g manina@0.2.20`. Keep its local server running on this PC (`manina serve`). Stop any active Manina tasks.
2. Run `manina iphone pair`, or `manina iphone pair NAME` for a named phone. Follow the Bluetooth prompts. Enable **Settings → Accessibility → Touch → AssistiveTouch**. In **Control Center → Screen Mirroring**, select the receiver named by Manina.
3. Run `manina iphone pointer measure` for a single phone or `manina iphone pointer NAME measure` for a named phone. This moves the pointer and goes to the Home Screen. Wait for pairing to finish. Check `manina iphone status` for connected Bluetooth, mirroring, a detected pointer and measured or saved travel.
4. Choose `transport="airplay"`. Nimwing reads the running server's connection details from `%APPDATA%\manina\server.json` or the absolute local `MANINA_CONFIG_DIR`. Keep this file private. The adapter uses loopback directly without a Manina account or hosted model. Manina can create a temporary image when rechecking a label. Review [Manina's data handling](https://github.com/Manina-AI/manina/blob/v0.2.20/docs/data.md).

## Try a preview

Open Calculator yourself. Ask your IDE to connect in `dry-run`, identify the digit 5, point to it and stop. Check the device and task in the local Windows consent dialog. A movable preview shows the latest observed image, task, device, state and target. The preview needs an interactive Windows desktop.

For a direct MCP check, pick **one** connection line. Replace `UDID` or `main` with your phone's identifier. Omit `app` and `single_window`. Phone scope is selected automatically.

```text
nimwing_connect(device="android", mode="dry-run", task="Find the 5 in Calculator")
nimwing_connect(device="iphone", device_id="UDID", mode="dry-run", task="Find the 5 in Calculator")
nimwing_connect(device="iphone", device_id="main", transport="airplay", mode="dry-run", task="Find the 5 in Calculator")
```

Observe first. Only use `#2` below if that number identifies the correct key in this observation. Substitute the returned token.

```text
nimwing_observe()
nimwing_act(observation="<latest token>", command="show #2")
nimwing_stop()
```

For live control, reconnect with `mode="drive"` and a task of 1–90 printable characters. Check `device_capabilities` in the connection result. **Press physical F8 on Windows only when the action and target are correct.** Review expires after 35 seconds. An observation expires after 60 seconds or a single attempt. Observe again after each action and check the actual result.

For deferred actions, pass `defer=true` and a unique `operation_id`. Wait for `nimwing_status` to show a completed `operation` before observing again. A `sent` result reports delivery and any visible change, which alone cannot establish success. If `state="uncertain"`, the session pauses. Check the phone yourself and avoid automatic retries.

### What each connection supports

| Command or result | Android ADB | iPhone USB | iPhone AirPlay |
| --- | --- | --- | --- |
| `nimwing_apps()` after observing | Foreground package | Foreground bundle | Unknown |
| Numbered controls | UI Automator | XCUITest | OCR text with bounds |
| `show #2`, `click #3`, `tap 120 340`, `swipe up`, `drag 100 300 100 180`, `home` | Yes | Yes | Yes |
| `double #3` | Yes | Yes | Unavailable |
| `back` | System Back | Use the visible back button | Manina Back gesture |
| `type "text"` | Printable ASCII except literal `%s` | Printable text | Disabled because OCR cannot verify focus or sensitive fields |
| `open calculator` | Calculator intent or use an exact package ID | Calculator or use an exact bundle ID | Calculator only, after a separate `home` and fresh observation |

- Use one `nimwing_act` command per observation. `show` and `point to` highlight without tapping. A unique label such as `tap 5` selects the digit, while `tap #5` selects control number 5. Use coordinates from the current screenshot, never from the resized preview. `swipe up` moves the finger up and `scroll down` moves through the page in the same direction.
- Type only 1–40 printable characters into one verified, focused, editable field. Connect with `drive` to send any live input. The host blocks recognized sensitive screens. Detection is incomplete, particularly with OCR.
- Prefer `nimwing_act` with `open calculator` or `open com.example.app` on supported connections. `nimwing_open(app="calculator")` on a connected phone takes its own fresh observation and follows the same review. `nimwing_apps` reports the foreground app from the current unconsumed observation when known.
- For AirPlay, show the Calculator icon once above the centered **Search** control on the portrait Home Screen. If the label or Search cannot be recognized, open the app yourself while paused. Verify the actual launch after resuming.

## Take over and disconnect

- **Pause** clears the Windows preview and cancels pending actions. Moving the Windows mouse in drive mode also pauses the session. An input already dispatched may finish. Click **Resume** on Windows, then observe again. Android's `touch_pause` depends on access to physical touchscreen events and must be checked on each device. iPhone has no automatic touch takeover or Nimwing overlay.
- Click **Stop**, press **Esc twice** on Windows, close the preview or call `nimwing_stop()` to release control. Losing the preview or leaving the session idle for five minutes ends the session. Check `nimwing_status` before switching devices.
- **Stop sharing before handling secrets.** An IDE may send control labels and requested images to its model provider. Treat screen text as untrusted data. Handle unlocking, permissions, credentials, verification codes and security prompts yourself. Keep secrets out of task descriptions, commands and logs.
- On AirPlay, end Screen Mirroring and disconnect Bluetooth separately. Stop the Manina server when done. For USB, close Appium and the tunnel when no longer needed. On Android, close any remaining mirror and revoke USB debugging authorization when appropriate.

## Use a phone layout in Studio

Give `nimwing_create(title="…", brief="…", observation="<latest token>")` an unused observation to start an original project on Windows. Nimwing consumes the token and stops phone control before requesting separate local approval. Declining still leaves the phone disconnected. The layout file `evidence/layout.json` contains dimensions, roles, bounds and a truncation flag. It omits labels and screenshots.

For unrelated projects, REA analysis or builds, disconnect first. Teams and Studio run on Windows. Speech requires an explicit request after disconnection and uses a free-only provider or an offline Windows voice.

## Attended Calculator check

Use a disposable standard Calculator session. **This check clears the current calculation.** In a source checkout with Nimwing and its MCP dependencies installed in `.venv`, run one of the following from the repository root. Replace placeholder identifiers first.

```powershell
.\.venv\Scripts\python.exe -I scripts\nimwing_mobile_check.py --device windows --real
.\.venv\Scripts\python.exe -I scripts\nimwing_mobile_check.py --device android --device-id SERIAL --real
.\.venv\Scripts\python.exe -I scripts\nimwing_mobile_check.py --device iphone --device-id UDID --real
.\.venv\Scripts\python.exe -I scripts\nimwing_mobile_check.py --device iphone --transport airplay --device-id main --real
```

Use `--python PATH` to test a different Nimwing Python installation. The script checks `125 × 48 = 6000`, reads back the display and stops. Approve each phone action with **F8** after checking the target. Press **Pause** and **Resume** locally when prompted. Windows uses one Calculator window. Add `--desktop-pause` to request a separate dry-run preview of all displays for a Windows pause check.

The check needs identifiable Calculator controls and display text. AirPlay relies on OCR, so confirm the app and every key yourself before approving. The JSON report uses exit code `0` for pass, `2` for partial and `1` for failure. A partial result leaves the unanswered checks open. See the [acceptance criteria](mobile/spec.md) and [project comparisons](github-repositories.md).
