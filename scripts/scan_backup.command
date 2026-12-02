#!/usr/bin/env bash
# 在本机终端运行。
# A7S3 服务模式只读扫描：一次读取整个设置备份区并解析全部属性（纯只读，不写任何东西）。
# 复用已验证链路：MSC 模式 + sudo + detach Apple 驱动（见 notes/real-device-read-2026-12-03.md）。
set -o pipefail

BASE="$(cd "$(dirname "$0")/.." && pwd)"
PY="$(command -v python3 || echo python3)"
PMCA="$BASE/tools/Sony-PMCA-RE"

echo "=========================================="
echo "A7S3 机身设置备份区只读扫描（不做任何写入）"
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

# sudo 下运行：读整个设置备份区 -> backup_live.bin + backup_props.json
sudo /bin/bash -c 'pmca="$1"; shift; cd "$pmca" || exit 1
  "$@" 2>&1
' _ "$PMCA" env PMCA_DIR="$PMCA" "$PY" "$BASE/scripts/scan_backup_readonly.py"

echo
echo "=========================================="
echo "产物（本目录）：backup_live.bin（原始备份区）"
echo "                 backup_props.json（全部属性 id->值）"
echo "把上面的输出完整贴回。"
echo "=========================================="
