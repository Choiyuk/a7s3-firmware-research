#!/usr/bin/env bash
# 在本机终端运行（不要在 WorkBuddy 沙箱里跑）。
# 读取 A7S3 机身的固件版本和三个候选属性地址。
# 采用 ArcaneLantern kit 验证过的 macOS 方案：libusb-package + sudo。
set -o pipefail

BASE="<A7S3_RESEARCH_ROOT>"
PY="<PYTHON3_WITH_CAPSTONE>"
PMCA="$BASE/tools/Sony-PMCA-RE"

echo "=========================================="
echo "A7S3 机身属性只读验证（不做任何写入）"
echo "=========================================="
echo "Python: $($PY --version 2>&1)"
echo
echo "前置：相机 USB 模式 = 海量存储，数据线已连接"
echo "接下来会要求输入 Mac 密码（sudo 接管 USB 接口必需）"
echo

# 卸载相机 U 盘挂载，释放 USB 接口（不弹物理设备、不碰数据）
CAM_DISK=$(diskutil list 2>/dev/null | awk '/\/dev\/disk[0-9]+ \(external/,/^$/ {if (match($0, /\/dev\/disk[0-9]+/)) {print substr($0,RSTART,RLENGTH); exit}}')
if [ -n "$CAM_DISK" ]; then
  echo "卸载相机磁盘挂载 ${CAM_DISK} 以释放 USB 接口"
  diskutil unmountDisk "$CAM_DISK" 2>&1 || true
  echo
fi

# sudo 下运行：恢复文件属主给用户，避免后续权限问题
sudo /bin/bash -c 'pmca="$1"; shift; cd "$pmca" || exit 1
  "$@" <<EOF2
info
bk r 0x02cf15a5
bk r 0x02cf15a7
bk r 0x02cf1020
exit
EOF2
' _ "$PMCA" env PMCA_DIR="$PMCA" "$PY" "$BASE/scripts/pmca_patched.py"

echo
echo "=========================================="
echo "把上面的输出完整贴给 WorkBuddy"
echo "=========================================="
