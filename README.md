# A7S3 Firmware Research — Sony A7S III 固件研究（从零开始的参考）

研究 Sony ILCE-7SM3（A7S III, FW 5.01）固件中 **Cine EI / Cinema Line 菜单**被
「产品类别（product class）」常量门控关闭的问题：A7S3 与 FX3 共用同一份 `appFw.so`，
Cine EI 的全部代码与 UI 资源都编译在 A7S3 二进制里，只是被类别常量挡住。

本仓库是一个**从零开始的参考**：固件解包、结构分析、双机对比、QEMU 全系统仿真
每一步的做法与结论都保留在这里，供后来者按图索骥，不必重复踩坑。

> ⚠️ **合规边界（务必先读）**
> - 本仓库**不含任何固件字节**：没有 BODYDATA.DAT、没有解包出的 .so/.ko/vmlinux、没有 initrd 镜像。
> - 固件请**自行从 Sony 官网下载**（ILCE-7SM3 固件更新页），用本仓库工具在自己的机器上解包。
> - **不刷真实相机**。所有仿真在 QEMU 里做；真机只允许只读观察（USB 服务模式只读备份）。
> - 仅供安全研究 / 学习 / 逆向工程学习使用，请遵守当地法律与 Sony 的条款。

---

## 仓库结构

```
a7s3-firmware-research/
├── README.md                 # 本文档：从零开始的指南
├── notes/                    # 研究结论与笔记（从结论读起）
│   ├── FINAL-CONCLUSION-2026-12-02.md   # 最终结论：6→24 补丁机制
│   ├── README.md             # QEMU 仿真研究小结（run19–run25）
│   ├── real-device-read-2026-12-03.md  # 真机只读实测记录（FW 4.0，服务模式读取）
│   ├── battery-auth.md       # 电池认证链路逆向（独立文档）
│   ├── findings-2026-12-02.md           # 当天详细发现（长文）
│   └── SOURCES.md            # 上游项目与资料索引
├── analysis/                 # 文本分析产物（JSON/TXT/DIS，非固件字节）
├── scripts/                  # 自研工具（解包/对比/属性分析/反汇编辅助）
└── qemu/                     # QEMU 全系统仿真（shim 源码 + 构建/运行/补丁脚本）
```

---

## 从零开始（建议顺序）

### 第 0 步：环境

- macOS 或 Linux，`aarch64` 交叉工具链（本仓库用 ziglang 的 `zig cc --target=aarch64-linux-gnu`）
- Python3 + `capstone`（反汇编）、`pyelftools`（可选）
- QEMU（`qemu-system-aarch64`），源码见 `qemu/src/`（自行下载 qemu 11.x 构建）

### 第 1 步：拿固件并解包

1. 从 Sony 官网下载 A7S III 固件更新包（`BODYDATA.DAT`，约 743MB），放到 `firmware/a7s3/`。
2. 解包（用上游 `fwtool.py` a7iv 分支，支持 CXD90057 crypter）：
   ```bash
   bash scripts/unpack.sh a7s3
   ```
3. 产物：`firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/`
   - `nflasha15_unpacked/` → `lib/appFw.so`（相机应用固件）、`bin/im.elf`（主进程）
   - `nflasha3_unpacked/` → `vmlinux.bin`（内核）、`initrd.img_unpacked/`

### 第 2 步：结构分析（产品类别 + Cine EI）

```bash
# 产品类对比（核心）：找出 A7S3 与 FX3 的 product class 差异
bash scripts/compare_product_class.sh

# 找 Cine EI / LUT 相关属性
bash scripts/find_properties.sh a7s3 'LOG_SHOOTING|LUT|EI'
```

关键结论（详见 `notes/FINAL-CONCLUSION-2026-12-02.md`）：

- `appFw.so + 0x2902f7c` 是一个返回产品类别常量的微型 getter：
  - 原版 `mov w0,#0x14`（=20，A7S3 类）
  - 改成 `mov w0,#4`（=FX3 类）即"6→24 补丁"
- A7S3 的 appFw 里就含 `CineEI`、`view_cinema_preset_belt`、`AXIS_MULTI_MATRIX_CINE_EI_*`
  色彩矩阵、`rep_menu_controller/presenter` —— 门控机制成立。

### 第 3 步：QEMU 全系统仿真（可选，最硬核）

目标：把 `appFw.so` 在原厂内核 + 动态加载器下真正 `dlopen` 起来。

```bash
cd qemu
# 构建 shim（LD_PRELOAD 拦截 osal/dlopen/abort）
<zig> cc --target=aarch64-linux-gnu -nostdlib -O2 -fno-omit-frame-pointer \
    -fPIC -shared -o a7s3-osal-trace.so a7s3-osal-trace.c

# 烘焙补丁版 appFw 进 initrd（INCLUDE_APPFW=1）
INCLUDE_APPFW=1 ./build-apploader-initrd.sh

# 运行（RUN_ID/SECONDS_LIMIT 可调）
RUN_ID=run24 SECONDS_LIMIT=150 ./run-apploader.sh
```

里程碑（详见 `notes/README.md`）：

- **run23 突破**：`A7S3_DLOPEN pid=145 path=appFw.so result=0x7f70102930` ——
  补丁版 appFw 首次在 QEMU 里 dlopen 成功。前提是复现索尼"全库 RTLD_GLOBAL
  符号池"（244 库 3-pass 预加载，242 成功）。
- **run24 回溯**：AppFw init 线程建 640×480 widget 窗口时，libObj 显示设备对象
  注册失败（QEMU 无显示设备）→ abort，11 帧回溯已完整解码。
- 结论：补丁机制成立；渲染验证被"无显示设备"挡住（环境限制，非补丁失败）。

### 第 4 步：真机（只读，已验证跑通）

- 只做**只读观察**：确认类别 20 的 A7S3 上 Cine EI 菜单确实不出现（验证门控前提）。
- `scripts/read_camera.command`（USB 服务模式只读备份，需 sudo，不写任何东西）
  已在 **FW 4.0 真机 + macOS** 上实测跑通（`notes/real-device-read-2026-12-03.md`）。
  关键：相机必须切 **MSC（海量存储）模式**，且 `pmca_patched.py` 的
  `detach_kernel_driver(0)` 必须保留为真功能（root 下剥离 Apple 的
  `IOUSBMassStorageInterfaceNub` 独占，PMCA 才能 claim 接口）。
- **不刷真机**：改过的 appFw 过不了签名校验，刷入 = 变砖，无恢复手段。

---

## 已验证的事实（速查）

| 项目 | 值 |
|---|---|
| 研究目标 | A7S III (ILCE-7SM3) FW 5.01 → Cine EI 菜单 |
| 补丁位置 | `appFw.so + 0x2902f7c`：`mov w0,#0x14` → `mov w0,#4` |
| 补丁语义 | 产品类别 getter，20(A7S3) → 4(FX3) |
| Cine EI 机制 | 在 A7S3 appFw 内部（共享代码，非 FX3 独有） |
| QEMU 里程碑 | 补丁版 appFw dlopen 成功 + AppFw init 线程回溯（run23/24） |
| 当前卡点 | QEMU 无显示设备对象 → libObj 显示 init abort（环境限制） |
| 真机 | 只读读取链路已在 FW 4.0 真机跑通（`notes/real-device-read-2026-12-03.md`）；**刷入不可行**（签名校验，变砖风险） |

---

## 给后来者的建议（我们踩过的坑）

1. **符号池是第一个坑**：Sony loader 开机把全部库 RTLD_GLOBAL 打进一个全局符号池，
   QEMU 里建不出来 → 必须 3-pass 预加载全部库再 dlopen appFw。
2. **符号归属要实证**：`_ZTIN2ux6wgtsys6WidgetE` 仅 libObj DEFINE、`_ZN4sidb*` 仅 libmpr
   DEFINE —— 别猜，用 `readelf`/重定位验证谁定义谁引用。
3. **dlsym(RTLD_NEXT) 在 shim 里会撞 do_lookup_x（DABT）**，dlerror 用直接调用。
4. **显示子系统是第二堵墙**：libObj 需要显示设备对象，QEMU 没有 → 需要像 FX3 参考
   （a7c2-qemu / menu-observe.c）那样做几十个服务桩才能渲染菜单。工程量大。
5. **补丁偏移只对 5.01 复验过**：换固件版本必须重新定位，别照搬。
6. **macOS 读真机的坑**：相机必须 **MSC 模式**（MTP 会被 `ptpcamerad` 独占）；
   `detach_kernel_driver(0)` 必须保留为真功能并在 root 下执行，才能剥离 Apple 的
   `IOUSBMassStorageInterfaceNub` 让 PMCA claim 接口（`pmca_patched.py` 曾把它
   patch 成 no-op 导致一直 `Access denied`）。

---

## 上游项目（见 `notes/SOURCES.md`）

- 解包：`fwtool.py` (a7iv 分支) · 产品类分析：`sony-a7iv-feature-research`
- QEMU 参考：`chocotan/a7c2-qemu`（menu-observe.c 的显示/菜单观察桩）
- 服务模式只读：`ma1co/Sony-PMCA-RE` · A7S3 逆向参考：`A7SIII-AF`、`a7siii-open-gate-test`

这些是**只读参考**；本仓库不含也不分发它们。
