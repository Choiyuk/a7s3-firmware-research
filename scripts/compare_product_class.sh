#!/usr/bin/env bash
# 核心对比：A7S3 vs FX3 的产品类 / feature manager 矩阵。
# 基于 leogenot/sony-a7iv-feature-research 的脚本，纯离线读取 appFw.so。
# 产品类按各自固件自动识别，不硬编码跨机型假设。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
R="$ROOT/tools/sony-a7iv-feature-research"
ANAL="$ROOT/analysis"
mkdir -p "$ANAL"

A7S3="$ROOT/firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha15_unpacked/lib/appFw.so"
FX3="$ROOT/firmware/fx3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha15_unpacked/lib/appFw.so"

if [ ! -f "$A7S3" ]; then
  echo "[ERROR] 找不到 A7S3 appFw.so: $A7S3"
  echo "先运行: bash scripts/unpack.sh a7s3"
  exit 1
fi
if [ ! -f "$FX3" ]; then
  echo "[WARN] 找不到 FX3 appFw.so: $FX3"
  echo "仅做 A7S3 单机的矩阵分析..."
  FX3=""
fi

cd "$R"

echo "=== 0. 自动识别各固件的产品类列表 ==="
for label in a7s3 fx3; do
  if [ "$label" = a7s3 ]; then bin="$A7S3"; else bin="$FX3"; fi
  [ -z "$bin" ] && continue
  echo "-- $label --"
  python3 scripts/feature_manager_matrix.py "$bin" --diff-only 2>&1 \
    | grep -E 'products:|PRODUCT_MODEL_' \
    | tee "$ANAL/${label}-product-list.txt"
done

echo
echo "=== 1. A7S3 完整 feature 矩阵（JSON）==="
echo "输出: $ANAL/a7s3-feature-matrix.json"
python3 scripts/feature_manager_matrix.py "$A7S3" \
  --json "$ANAL/a7s3-feature-matrix.json" >/dev/null

echo
echo "=== 2. A7S3 差异行 ==="
python3 scripts/feature_manager_matrix.py "$A7S3" --diff-only \
  | tee "$ANAL/a7s3-feature-diff.txt"

if [ -n "$FX3" ]; then
  echo
  echo "=== 3. FX3 完整 feature 矩阵（JSON）==="
  python3 scripts/feature_manager_matrix.py "$FX3" \
    --json "$ANAL/fx3-feature-matrix.json" >/dev/null

  echo
  echo "=== 4. FX3 差异行（ALCIN_UUD vs LAX）==="
  python3 scripts/feature_manager_matrix.py "$FX3" --diff-only --products ALCIN_UUD LAX \
    | tee "$ANAL/fx3-feature-diff.txt"

  echo
  echo "=== 5. 两机产品类名记录 ==="
  for label in a7s3 fx3; do
    if [ "$label" = a7s3 ]; then bin="$A7S3"; else bin="$FX3"; fi
    echo "-- $label --"
    python3 scripts/appfw_elf.py "$bin" names PRODUCT_MODEL_ALCIN_UUD PRODUCT_MODEL_LAX \
      | tee "$ANAL/${label}-product-model-names.txt"
  done
fi

echo
echo "=== 6. 关键属性名探测（Cine EI / Log / LUT / 快门）==="
python3 scripts/bkid_inventory.py "$A7S3" \
  --grep 'LOG_SHOOTING|LUT|EI|SHUTTER' \
  --constructors \
  --json "$ANAL/a7s3-key-properties.json" \
  | tee "$ANAL/a7s3-key-properties.txt"

echo
echo "=== 完成。产物在 $ANAL/ ==="
ls -la "$ANAL"
echo
echo "判读提示："
echo "  - 各固件的产品类不同，逐机看 xxx-product-list.txt 确认真实类名。"
echo "  - 重点对比 menu_item 与 camera_parameters 两行的取值——"
echo "    它们决定菜单目录，Cine EI 整页消失通常就在这里。"
echo "  - 不要靠数字 ID 碰撞猜属性；以名字记录 + 重定位 + 构造函数为准。"
