#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
app=${1:?Usage: build-apk.sh APP}
[[ $app =~ ^[a-z0-9][a-z0-9-]*$ ]] || exit 2
src="apps/$app"
sdk=${ANDROID_HOME:-${ANDROID_SDK_ROOT:?Set ANDROID_HOME}}
jar="$sdk/platforms/android-35/android.jar"
kit="$sdk/build-tools/35.0.0"
mkdir -p build
work=$(mktemp -d "${RUNNER_TEMP:-/tmp}/astralab.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work"/{java,classes,dex}
rm -f -- "build/$app.apk"
resources=()
if [[ -d "$src/res" ]]; then
  "$kit/aapt2" compile --dir "$src/res" -o "$work/res.zip"
  resources+=("$work/res.zip")
fi
"$kit/aapt2" link -I "$jar" --manifest "$src/AndroidManifest.xml" \
  --java "$work/java" -o "$work/unaligned.apk" "${resources[@]}"
mapfile -d '' sources < <(find "$src/src" "$work/java" -type f -name '*.java' -print0)
javac -encoding UTF-8 --release 8 -cp "$jar" -d "$work/classes" "${sources[@]}"
jar cf "$work/classes.jar" -C "$work/classes" .
min_sdk=$(python3 -c 'import sys, xml.etree.ElementTree as ET; node = ET.parse(sys.argv[1]).find("uses-sdk"); print(node.attrib["{http://schemas.android.com/apk/res/android}minSdkVersion"])' "$src/AndroidManifest.xml")
"$kit/d8" --min-api "$min_sdk" --lib "$jar" --output "$work/dex" "$work/classes.jar"
python3 - "$work" <<'PY'
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile
work = Path(sys.argv[1])
with ZipFile(work / 'unaligned.apk', 'a', ZIP_DEFLATED) as apk:
    for dex in sorted((work / 'dex').glob('classes*.dex')):
        apk.write(dex, dex.name)
PY
"$kit/zipalign" -f 4 "$work/unaligned.apk" "$work/aligned.apk"
keytool -genkeypair -keystore "$work/debug.p12" -storetype PKCS12 -storepass android \
  -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 3650 -dname 'CN=Astralab CI Debug'
"$kit/apksigner" sign --ks "$work/debug.p12" --ks-pass pass:android \
  --out "$work/signed.apk" "$work/aligned.apk"
"$kit/apksigner" verify --verbose "$work/signed.apk"
mv -- "$work/signed.apk" "build/$app.apk"
