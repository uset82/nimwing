# Nimwing Controls for Android

The optional companion adds **Pause** and **Stop** to an Android 8.0+ phone. Windows runs the session. The app itself cannot capture screens, inject taps, or resume automation.

## Set up the phone

1. Unlock the phone and authorize USB debugging for your trusted computer. Use `adb devices` to identify its serial.
2. Install the supplied APK on the phone, or replace `SERIAL` in the following PowerShell command.

   ```powershell
   adb -s SERIAL install -r .\dist\Nimwing-Controls-4.0.0.apk
   ```

3. Open **Nimwing Controls** on the phone. Tap **Open overlay settings**. Select Nimwing Controls if Android shows a list, allow **Display over other apps**, then return to the app.
4. Allow notifications for a second set of controls. Tap **Done** and open the app you want to work in.
5. Set `NIMWING_ANDROID_COMPANION=1` in the environment of the Nimwing host. Restart that host and start an Android session. If the companion cannot connect, Nimwing cancels startup. Omit this setting to use Windows controls alone.

Drag the Nimwing status label to move the bar, or tap it to switch edges. **Pause** hands control to you. Resume in the Windows preview. **Stop** ends the session. A gesture already sent to Android may finish. Touching the bar may also trigger the host’s touch takeover. Some apps and system screens hide overlays, so keep the Windows controls available.

## Connection and cleanup

An authorized ADB shell starts a foreground service for this session. The app accepts one [local socket](https://developer.android.com/reference/android/net/LocalSocket) from the shell UID through [ADB forwarding](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md). Both sides verify separate SHA-256 proofs of a fresh random secret. The link only carries session states, heartbeats, Pause and Stop. The app requests no Internet or accessibility permissions.

Loss of the connection or missing heartbeats stops the host session. The bar and foreground notification close on disconnect. The host removes only its own ADB forward. To remove the app, uninstall **Nimwing Controls** in Android settings. Disable USB debugging or revoke debugging authorizations when you are done.

If the bar fails to appear, check the overlay permission and USB authorization. Some Android builds restrict overlays, foreground services, or ADB forwarding. A previous disconnected session may take several seconds to close. If Android reports incompatible certificates during an update, verify the new APK’s source before uninstalling the old app and repeating setup.

## Build from source

From the repository root on Windows x64 with Python 3.11 or newer, run

```powershell
python android/build.py
```

The script caches SHA-256 verified copies of Temurin JDK 17, the AOSP API 35 public Android library, AAPT2, D8 and apksig under `build/android/`. The first run needs HTTPS access to GitHub, AOSP and Google Maven. It compiles the app, verifies APK signature schemes v2 and v3, and prints the SHA-256 of `build/android/Nimwing-Controls.apk`. Substitute that path in the install command for a local build.

By default a random development key and password are created under `build/android/`. Keep this directory private. Share only the APK. Deleting the key changes the signing identity on the next build. For repeatable releases, supply an existing RSA PKCS12 keystore with alias `nimwing` via `NIMWING_APK_KEYSTORE` and its password via `NIMWING_APK_PASSWORD` using your secret manager.

## Verify a session

Run `python -m pytest tests/test_mobile_companion.py` in the project environment for host loopback tests. To check a device build manually, start a harmless preview session, move the bar, rotate the phone, and press Pause. Confirm Windows shows Paused and requires local resume. Resume and press Stop. Check that the bar, foreground notification, and session disappear. Repeat with a cable disconnect and confirm that the session ends automatically.
