# Rundown for Android TV

An Android app for Google TV and other Android TV devices. It shows your server's page full screen, brings it to the front at boot and whenever the screen comes on, holds a high-performance Wi-Fi lock (some mesh routers drop a device whose Wi-Fi chip naps), and restarts wireless debugging once Wi-Fi is up after a boot or a drop (Android tries once at boot, before Wi-Fi connects, and never retries).

- `MainActivity`: the full-screen WebView. It retries every 5 seconds until the server answers and passes the remote's Back button to the page.
- `BoardService`: foreground service for the Wi-Fi lock and the screen-on and Wi-Fi watchers.
- `Schedule`: weekday alarms. At `ON_HOUR` it wakes the device and opens the page. At `OFF_HOUR` it locks the screen, which puts the device to sleep. HDMI-CEC turns the TV on and off with it. `Admin` is the device admin that allows the lock.
- `StartupAccessibility`: Google TV resets "display over other apps" for sideloaded apps at boot. An enabled accessibility service is a background-start exemption that survives.

## Configure

Settings live in `config.env`, which is git-ignored. Copy the example and edit it:

```sh
cp config.example.env config.env
```

| Setting | Meaning |
|---|---|
| `BOARD_URL` | The address of your server, with a trailing slash. |
| `ON_HOUR`, `OFF_HOUR` | Weekday wake and lock hours in the device's local time (0 to 23). |
| `KEYSTORE_PASS` | Password for the signing key, created as `rundown.keystore` on the first build. |
| `ANDROID_HOME`, `BUILD_TOOLS`, `PLATFORM` | Android SDK location and versions. Defaults to `~/Library/Android/sdk`, build tools 34.0.0 and platform android-34. |

## Build and install

Needs the Android SDK with build tools and the platform listed above, and a JDK.

```sh
./build.sh                                   # writes rundown.apk
adb connect <tv-ip>:5555                     # or the address and port wireless debugging shows
adb install -r rundown.apk
adb shell pm grant app.rundown.tv android.permission.WRITE_SECURE_SETTINGS
adb shell dpm set-active-admin app.rundown.tv/.Admin
adb shell appops set app.rundown.tv TURN_SCREEN_ON allow
adb shell am start -n app.rundown.tv/.MainActivity
```

The service enables its own accessibility service with that permission.

## Ticking to-dos

A screen can tick to-dos only with the server's write key (`config/write-key` on the server). Hand it to the page once. The page keeps it in its storage and drops it from the address:

```sh
adb shell am start -n app.rundown.tv/.MainActivity -d "<BOARD_URL>#key=<contents of write-key>"
```

The app only accepts an address on the host in `BOARD_URL`.

## Try the schedule by hand

```sh
adb shell am broadcast -a app.rundown.tv.OFF -n app.rundown.tv/.Schedule   # then .ON
```
