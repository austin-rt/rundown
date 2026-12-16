#!/bin/bash
# Builds and signs rundown.apk with the Android SDK command-line tools (no Gradle). Settings come from config.env.
set -euo pipefail
cd "$(dirname "$0")"
[ -f config.env ] || { echo "Copy config.example.env to config.env and edit it first." >&2; exit 1; }
set -a; . ./config.env; set +a
: "${BOARD_URL:?set BOARD_URL in config.env}" "${KEYSTORE_PASS:?set KEYSTORE_PASS in config.env}"
ON_HOUR=${ON_HOUR:-7}; OFF_HOUR=${OFF_HOUR:-17}
SDK=${ANDROID_HOME:-$HOME/Library/Android/sdk}
BT=$SDK/build-tools/${BUILD_TOOLS:-34.0.0}; JAR=$SDK/platforms/${PLATFORM:-android-34}/android.jar

rm -rf out && mkdir -p out/classes out/res out/gen out/config/values
# The settings reach the app as Android resources, so changing one never means editing source.
xml_escape() { sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e "s/'/\\\\'/g"; }
printf '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <string name="board_url">%s</string>\n    <integer name="on_hour">%s</integer>\n    <integer name="off_hour">%s</integer>\n</resources>\n' \
  "$(printf %s "$BOARD_URL" | xml_escape)" "$ON_HOUR" "$OFF_HOUR" > out/config/values/config.xml

"$BT/aapt2" compile --dir res -o out/res
"$BT/aapt2" compile --dir out/config -o out/res
"$BT/aapt2" link --manifest AndroidManifest.xml -I "$JAR" --java out/gen -o out/base.apk out/res/*.flat
javac -source 8 -target 8 -bootclasspath "$JAR" -d out/classes $(find src out/gen -name '*.java') -Xlint:-options -nowarn
"$BT/d8" --lib "$JAR" --min-api 29 --output out $(find out/classes -name '*.class')
(cd out && cp base.apk unsigned.apk && zip -q unsigned.apk classes.dex)
"$BT/zipalign" -f 4 out/unsigned.apk out/aligned.apk
[ -f rundown.keystore ] || keytool -genkeypair -keystore rundown.keystore -storepass "$KEYSTORE_PASS" -alias rundown \
  -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Rundown" >/dev/null 2>&1
"$BT/apksigner" sign --ks rundown.keystore --ks-pass "pass:$KEYSTORE_PASS" --out rundown.apk out/aligned.apk
"$BT/apksigner" verify rundown.apk && rm -rf out && ls -l rundown.apk
