#!/usr/bin/env bash
# 用 fwtool (a7iv 分支) 解包索尼固件。纯离线，不接触相机。
# 用法: bash scripts/unpack.sh a7s3 | fx3
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FWTOOL="$ROOT/tools/fwtool-a7iv"

MODEL="${1:-}"
case "$MODEL" in
  a7s3) ;;
  fx3)  ;;
  *) echo "用法: $0 a7s3|fx3"; exit 1 ;;
esac

SRC="$ROOT/firmware/$MODEL/BODYDATA.DAT"
OUT="$ROOT/firmware/$MODEL/unpacked"

if [ ! -f "$SRC" ]; then
  echo "[ERROR] 找不到 $SRC"
  echo "请先把官方固件放进去："
  if [ "$MODEL" = a7s3 ]; then
    echo "  ILCE-7SM3 5.01 BODYDATA.DAT -> firmware/a7s3/BODYDATA.DAT"
    echo "  官网: https://www.sony-asia.com/electronics/support/e-mount-body-ilce-7-series/ilce-7sm3/software/00345069"
  else
    echo "  ILME-FX3 7.02 BODYDATA.DAT -> firmware/fx3/BODYDATA.DAT"
  fi
  exit 1
fi

echo "=== 解包 $MODEL ==="
echo "输入: $SRC ($(stat -f%z "$SRC" 2>/dev/null || stat -c%s "$SRC" 2>/dev/null) 字节)"
mkdir -p "$OUT"

cd "$FWTOOL"
python3 ./fwtool.py unpack -f "$SRC" -o "$OUT"

echo
echo "=== 关键目标文件 ==="
DEV="$OUT/firmware.tar_unpacked/0700_part_image/dev"
for f in \
  "$DEV/nflasha15_unpacked/lib/appFw.so" \
  "$DEV/nflasha8_unpacked/cpapp-b.bin" \
  "$DEV/nflasha3_unpacked/av-cam.bin"; do
  if [ -f "$f" ]; then
    echo "  [OK]   $f"
  else
    echo "  [MISS] $f"
    echo "         (分区编号可能因版本不同，请查看 $DEV 下的实际目录)"
  fi
done
echo
echo "完成。下一步: bash scripts/compare_product_class.sh"
