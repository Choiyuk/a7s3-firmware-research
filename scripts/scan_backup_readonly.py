#!/usr/bin/env python3
"""A7S3 服务模式只读扫描：一次读取整个设置备份区并解析全部属性。全程无写入。

链路复用 Sony-PMCA-RE 已验证的 macOS 方案：
  1. 切服务模式 + 认证（SonySenserAuthDevice）
  2. complete 回调直接拿 SonySenserCamera（不进入交互 shell）
  3. getBackupPresetData(True) —— 从内存读整个设置备份区（PDT_READ，只读）
  4. BackupFile 解析所有属性 id -> 值，输出 0x02cf*（产品/feature 区域）并全量存档

前置：相机 USB 模式 = 海量存储(MSC)；需 root（macOS 下 detach Apple 驱动）。
用法：sudo <python3> scan_backup_readonly.py   （由 scan_backup.command 包装）
"""
import sys
import os
import io
import json
import hashlib

pmca_dir = os.environ.get('PMCA_DIR', os.getcwd())
sys.path.insert(0, pmca_dir)

# macOS: libusb-package 后端（无 Homebrew）
import libusb_package
libusb_package.get_libusb1_backend()

import usb.core

# detach_kernel_driver 必须为真功能（root 下剥离 Apple 的 IOUSBMassStorageInterfaceNub）
usb.core.Device.detach_kernel_driver_original = usb.core.Device.detach_kernel_driver


def _detach(self, intf):
    try:
        if self.is_kernel_driver_active(intf):
            return usb.core.Device.detach_kernel_driver_original(self, intf)
        return None
    except NotImplementedError:
        return None


usb.core.Device.detach_kernel_driver = _detach

from pmca.commands.usb import senserShellCommand


def _dump_hex(data, n=16):
    lines = []
    for i in range(0, len(data), n):
        chunk = data[i:i + n]
        hexs = ' '.join('%02x' % b for b in chunk)
        text = ''.join(chr(b) if 0x21 <= b <= 0x7e else '.' for b in chunk)
        lines.append('%08x  %-48s  %s' % (i, hexs, text))
    return '\n'.join(lines)


def complete(camera):
    print('Reading the settings backup from memory (read-only)...')
    backup = camera.getBackupPresetData(True)
    print('Backup bytes: %d   SHA-256: %s' % (len(backup), hashlib.sha256(backup).hexdigest()))
    print('')

    raw_path = os.path.join(os.getcwd(), 'backup_live.bin')
    with open(raw_path, 'wb') as f:
        f.write(backup)
    print('Raw backup saved to: %s' % raw_path)

    # 解析（Backup.bin 格式，BK 头）。若 A7S3 返回的是 BK4 多 bank 布局，
    # BackupFile 会失败 —— 此时仍保留 raw bin + hexdump 供离线分析。
    try:
        from pmca.backup import BackupFile
        bf = BackupFile(io.BytesIO(backup))
        props = {}
        for pid, prop in bf.listProperties():
            props[pid] = prop
        region = bf.getRegion()
        version = bf.header.version.decode('latin1', 'replace').rstrip('\0')
        print('BackupFile parsed OK: revision %s  region %r  version %r  properties %d'
              % (bf.revision, region, version, len(props)))
        print('')

        rows = []
        for pid in sorted(props):
            p = props[pid]
            rows.append({'id': '0x%08x' % pid, 'attr': p.attr,
                         'data': p.data.hex(),
                         'reset': p.resetData.hex() if p.resetData is not None else None})
        with open(os.path.join(os.getcwd(), 'backup_props.json'), 'w') as f:
            json.dump(rows, f, indent=1)
        print('All %d properties saved to backup_props.json' % len(rows))

        feat = [r for r in rows if r['id'].lower().startswith('0x02cf')]
        print('')
        print('=== 0x02cf* properties (%d) ===' % len(feat))
        for r in feat:
            reset = ''
            if r['reset'] and r['reset'] != r['data']:
                reset = '  reset=%s' % r['reset']
            print('  %s  attr=0x%02x  size=%d  data=%s%s'
                  % (r['id'], r['attr'], len(r['data']) // 2, r['data'], reset))
    except Exception as e:
        print('BackupFile parse failed: %s' % type(e).__name__)
        print(str(e))
        print('First 512 bytes of the raw backup:')
        print(_dump_hex(backup[:512]))


senserShellCommand(complete=complete)
print('')
print('Done (read-only: nothing written to the camera)')
