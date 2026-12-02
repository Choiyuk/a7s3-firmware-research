#!/usr/bin/env bash
# 检查研究环境是否就绪；不修改任何文件。
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TOOLS="$ROOT/tools"

echo "=== A7S3 研究环境检查 ==="
echo "项目根目录: $ROOT"
echo

fail=0
check_file() {
  if [ -f "$1" ]; then
    echo "  [OK]   $2"
  else
    echo "  [MISS] $2 -> $1"
    fail=1
  fi
}
check_dir() {
  if [ -d "$1" ]; then
    echo "  [OK]   $2"
  else
    echo "  [MISS] $2 -> $1"
    fail=1
  fi
}

echo "-- 基础工具 --"
for cmd in python3 git curl objdump; do
  if command -v "$cmd" >/dev/null 2>&1; then
    echo "  [OK]   $cmd ($(command -v "$cmd"))"
  else
    echo "  [MISS] $cmd"
    fail=1
  fi
done

echo
echo "-- Python 版本 --"
python3 --version 2>&1
pyver=$(python3 -c 'import sys; print(sys.version_info[0]*100+sys.version_info[1])' 2>/dev/null)
if [ "${pyver:-0}" -ge 308 ]; then
  echo "  [OK]   Python >= 3.8"
else
  echo "  [MISS] 需要 Python >= 3.8"
  fail=1
fi

echo
echo "-- 核心分析脚本 --"
R="$TOOLS/sony-a7iv-feature-research"
check_file "$R/scripts/feature_manager_matrix.py" "feature_manager_matrix.py"
check_file "$R/scripts/appfw_elf.py" "appfw_elf.py"
check_file "$R/scripts/bkid_inventory.py" "bkid_inventory.py"
check_file "$R/scripts/analyze_feature_properties.py" "analyze_feature_properties.py"

echo
echo "-- 解包工具 --"
check_file "$TOOLS/fwtool-a7iv/fwtool.py" "fwtool.py (a7iv 分支)"
check_file "$TOOLS/fwtool-a7iv/devices.yml" "devices.yml"

echo
echo "-- 其他参考仓库 --"
check_dir "$TOOLS/Sony-PMCA-RE" "Sony-PMCA-RE"
check_dir "$TOOLS/A7SIII-AF" "A7SIII-AF"
check_dir "$TOOLS/a7siii-open-gate-test" "a7siii-open-gate-test"
check_dir "$TOOLS/a7c2-qemu" "a7c2-qemu"

echo
echo "-- 固件文件 --"
if [ -f "$ROOT/firmware/a7s3/BODYDATA.DAT" ]; then
  sz=$(stat -f%z "$ROOT/firmware/a7s3/BODYDATA.DAT" 2>/dev/null || stat -c%s "$ROOT/firmware/a7s3/BODYDATA.DAT" 2>/dev/null)
  echo "  [OK]   A7S3 BODYDATA.DAT ($sz 字节)"
  if [ "$sz" != "743818632" ]; then
    echo "  [WARN] 大小与官方 5.01 标称值 743818632 不符，请确认版本"
  fi
else
  echo "  [TODO] A7S3 BODYDATA.DAT 未放入 firmware/a7s3/"
fi
if [ -f "$ROOT/firmware/fx3/BODYDATA.DAT" ]; then
  echo "  [OK]   FX3 BODYDATA.DAT"
else
  echo "  [TODO] FX3 BODYDATA.DAT 未放入 firmware/fx3/ (7.02 为正参照)"
fi

echo
if [ "$fail" -eq 0 ]; then
  echo "环境就绪。下一步：放入固件后运行 scripts/unpack.sh a7s3"
else
  echo "有缺失项，请先补齐上面标记为 [MISS] 的内容。"
fi
exit 0
