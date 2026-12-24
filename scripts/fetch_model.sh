#!/usr/bin/env bash
# 下载 Vosk 中文小模型 vosk-model-small-cn-0.22 并解压到
# AndroidApp/app/src/main/assets/model-cn/（14 个文件，68,292,271 字节）。
# 仓库不提交 66MB 模型二进制；本地开发与 GitHub Actions 都用本脚本获取。
set -euo pipefail

URL="https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip"
SHA256="3af8b0e7e0f835ae9d414ce5df580237a3cfb08d586c9fbbb0f7ff29ad5b14ba"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="$ROOT/AndroidApp/app/src/main/assets/model-cn"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "==> downloading $URL"
curl -fL --retry 5 --retry-delay 5 --retry-all-errors --connect-timeout 30 \
  -o "$TMP/model.zip" "$URL"

echo "==> verifying sha256"
echo "$SHA256  $TMP/model.zip" | sha256sum -c -

echo "==> extracting to $DEST"
rm -rf "$DEST"
mkdir -p "$DEST"
unzip -q "$TMP/model.zip" -d "$TMP/model"
cp -r "$TMP/model/vosk-model-small-cn-0.22/." "$DEST/"

COUNT="$(find "$DEST" -type f | wc -l | tr -d ' ')"
BYTES="$(find "$DEST" -type f -printf '%s\n' | awk '{s+=$1} END {print s}')"
echo "==> done: files=$COUNT bytes=$BYTES"
test "$COUNT" -eq 14
test "$BYTES" -eq 68292271
