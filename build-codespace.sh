#!/usr/bin/env bash
# One-shot full build for GitHub Codespaces (x86_64 + Docker, free tier).
# Produces an installable debug APK. Run inside a Codespace terminal:
#   bash build-codespace.sh
# Tip: run under tmux so a dropped browser session does not kill the build:
#   tmux new -s build 'bash build-codespace.sh'
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

log() { printf "\033[1;34m==>\033[0m %s\n" "$*"; }
die() { printf "\033[1;31mERROR:\033[0m %s\n" "$*"; exit 1; }

[ "$(uname -m)" = "x86_64" ] || die "Run this inside a Codespace (x86_64)."
command -v docker >/dev/null || die "Docker is not available in this Codespace."

# 1) arm64 emulation for the `FROM --platform=linux/arm64` Alpine stages.
log "Registering arm64 binfmt (qemu-user-static)"
sudo docker run --privileged --rm tonistiigi/binfmt --install arm64 >/dev/null

# 2) Android SDK: reuse the one shipped in the universal image, else install.
if [ -z "${ANDROID_HOME:-}" ] && [ -d /usr/local/lib/android/sdk ]; then
    export ANDROID_HOME=/usr/local/lib/android/sdk
fi
if [ -z "${ANDROID_HOME:-}" ] || [ ! -d "${ANDROID_HOME}" ]; then
    log "Installing Android cmdline-tools into \$HOME/android-sdk"
    export ANDROID_HOME="$HOME/android-sdk"
    mkdir -p "$ANDROID_HOME/cmdline-tools"
    curl -fsSL -o /tmp/clt.zip \
        https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip
    unzip -q -o /tmp/clt.zip -d "$ANDROID_HOME/cmdline-tools"
    if [ ! -d "$ANDROID_HOME/cmdline-tools/latest" ]; then
        mv -f "$ANDROID_HOME/cmdline-tools/cmdline-tools" "$ANDROID_HOME/cmdline-tools/latest"
    fi
fi
SDKM="$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager"
if [ -x "$SDKM" ]; then
    yes | "$SDKM" --licenses >/dev/null 2>&1 || true
    "$SDKM" "platform-tools" "platforms;android-36" "build-tools;36.0.0" >/dev/null \
        || log "sdkmanager install failed; if the image already has the SDK this is harmless"
fi
echo "sdk.dir=$ANDROID_HOME" > local.properties
log "ANDROID_HOME=$ANDROID_HOME"

# 3) full build: initramfs + rootfs + qemu + UML kernels + APK.
log "Starting full build (1.5-3h on a 2-core Codespace)"
./build-all.sh all

# 4) report the artifact.
APK=app/build/outputs/apk/debug/app-debug.apk
[ -f "$APK" ] || die "APK not found at $APK"
log "Done"
ls -lh "$APK"
sha256sum "$APK"
echo
echo "Download it from the Codespace file explorer, or push it to a release:"
echo "  gh release create custom-\$(date +%Y%m%d) '$APK' -R k1vinvin224/Podroid --title 'custom build'"
