#!/usr/bin/env bash
# 在 appFw.so 里按正则查 BKID_APP_* 属性名，映射到物理地址。
# 用法: bash scripts/find_properties.sh a7s3 'LOG_SHOOTING|LUT|EI'
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
R="$ROOT/tools/sony-a7iv-feature-research"
MODEL="${1:-a7s3}"
PATTERN="${2:-LOG_SHOOTING|LUT|EI|SHUTTER}"

case "$MODEL" in
  a7s3|fx3) ;;
  *) echo "用法: $0 a7s3|fx3 '正则'"; exit 1 ;;
esac

BIN="$ROOT/firmware/$MODEL/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha15_unpacked/lib/appFw.so"
if [ ! -f "$BIN" ]; then
  echo "[ERROR] 找不到 $BIN，先解包固件"
  exit 1
fi

cd "$R"
echo "=== $MODEL 属性查询: $PATTERN ==="
python3 scripts/bkid_inventory.py "$BIN" --grep "$PATTERN" --constructors
