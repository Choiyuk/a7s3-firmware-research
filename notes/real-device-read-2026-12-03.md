# 真机只读实测记录 — A7S3 (ILCE-7SM3, FW 4.0) 服务模式读取

日期：2026-12-03
性质：**只读**（`bk r` 读机身属性；全程无任何写入，未改相机任何设置/固件）。
设备：用户自有 A7S3，固件版本 4.0。

> 隐私：序列号等设备唯一标识已从公开版本中移除，仅保留机型与读取结果。

---

## 1. 结论

本仓库的 macOS 读取链路（`scripts/read_camera.command` + `scripts/pmca_patched.py`）
在 **FW 4.0 真机 + macOS** 上**首次实测跑通**：成功进入服务模式 shell，并读取到
机身模型信息与三个候选属性地址的值。

- 本次实测用的是 FW **4.0** 机身；本仓库静态分析针对 FW **5.01** 固件。
- 因此本次读取的机身值是 **4.0 真机 ground truth**，可作参考；**不能**直接外推到 5.01。

## 2. 实测输出（服务模式 shell）

```
Model:              ILCE-7SM3
Product code:       32851970
Backup region:      CX85001_CN2
```

三个候选属性地址（`bk r`）：

| 地址 | 值 |
|---|---|
| `0x02cf15a5` | `00` |
| `0x02cf15a7` | `10` |
| `0x02cf1020` | `01` |

> 如实标注：这三个地址是早期研究推测与 feature 门控相关的**候选**地址，
> 读取到的是本机当前值。它们与研究固件 5.01 的对应关系、以及是否与
> Cine EI 产品类别门控直接相关，均**未经证实**，不在此下结论。

## 3. 完整备份区只读扫描（本次新增）

除 `bk r` 单点读取外，本次还做了**整块备份区只读扫描**：
`getBackupPresetData(True)` + 原版 PMCA `BackupFile` 一次读整备份区并解析全部属性
（`scripts/scan_backup_readonly.py`，纯只读 `PDT_READ`，无任何写入）。

实测输出：

```
Backup bytes: 2294852
BackupFile parsed OK: revision 4, region 'CX85001_CN2', version '39183_14.2025040201', properties 28876
```

- 全部 28876 个属性（含 `0x02cf*` 区域 6553 个）已保存到本地 `backup_props.json`。
- `bk r` 单点读取的三个候选地址值与 `backup_props.json` 对应项**完全一致**
  （`0x02cf15a5=00`、`0x02cf15a7=10`、`0x02cf1020=01`），交叉验证 OK。
- 解读见本地分析笔记；公开仓库**不含** `backup_live.bin` 与 `backup_props.json`
  （含设备设置数据与个人数据，仅留本地）。

## 4. 跑通的关键（对 macOS 从零研究者的价值）

此前在 macOS 上一直卡在 `USBError: [Errno 13] Access denied`（libusb claim 接口被拒）。
本次跑通的三个关键点：

1. **相机 USB 模式必须是「海量存储 / Mass Storage (MSC)」**，不是 MTP。
   - MTP 模式下 macOS 的 `ptpcamerad`（LaunchAgent 托管）会独占接口，
     即使 root 也 claim 不了。
   - MSC 模式下独占者是 `IOUSBMassStorageInterfaceNub`（内核 mass-storage 驱动）。

2. **`detach_kernel_driver(0)` 必须是真的**（root 下执行），不能 patch 成 no-op。
   - `pmca_patched.py` 原先把 `detach_kernel_driver` 改成 `lambda: None`
     （沿用了 Linux 思路注释），这是 bug——macOS 正是靠它在 root 下
     让 Apple 的 mass-storage 驱动「让位」，PMCA 才能 claim 接口。
   - 修复后 `UsbBackend.reset()` 会调 `is_kernel_driver_active(0)` +
     `detach_kernel_driver(0)`，绕开独占。

3. **需要 sudo**（root）执行：`read_camera.command` 内部用 `sudo /bin/bash -c ...`
   包住读取调用。无 sudo 时枚举能看到设备，但 claim 被拒。

成功流程日志（关键行）：

```
Querying mass storage device
Sony DSC is a camera in mass storage mode
Switching to service mode
Waiting for camera to switch...
Found a camera in service mode
Authenticating
Starting service shell...
```

## 5. 边界与安全（fail-closed）

- 只读：全程只有 `info` 和 `bk r` / 备份区只读解析，未执行任何写命令；未碰固件升级路径。
- 固件 4.0 ≠ 研究固件 5.01：本记录只作为「同类机身属性读取链路可行」的实证，
  不构成对 5.01 行为的任何推断。
- 服务模式进入依赖 Sony-PMCA-RE（第三方，本仓库 tools/ 未包含）：
  `serviceshell` 会先切换服务模式并认证，这是该工具自身行为。
