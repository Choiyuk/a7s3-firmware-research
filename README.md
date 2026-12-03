# A7S3 Firmware Research

对自有 Sony ILCE-7SM3（A7S3 III）固件的一次逆向工程研究记录：固件解包、产品类别
对比、ARM64 反汇编、QEMU 全系统加载测试，以及 macOS 上通过 USB 服务模式对真机做
只读读取。

研究问题：A7S3 与 FX3 使用同一份 `appFw.so`，Cine EI / Cinema Line 的代码与 UI
资源在 A7S3 二进制里都存在，但菜单不出现。怀疑原因是启动时产品类别（product
class）常量把 feature index 指向了非 Cinema 目录。

> ⚠️ 合规边界（务必先读）
> - 本仓库**不含任何固件字节**：没有 BODYDATA.DAT、没有解包出的 .so/.ko/vmlinux、没有 initrd 镜像。
> - 固件请**自行从 Sony 官网下载**（ILCE-7SM3 固件更新页），用本仓库工具在自己的机器上解包。
> - **不刷真实相机**。所有仿真在 QEMU 里做；真机只允许只读观察（USB 服务模式只读备份）。
> - 仅供安全研究 / 学习 / 逆向工程学习使用，请遵守当地法律与 Sony 的条款。

---

## 两个数字层级（先说明，避免混用）

文档里出现两组数字，属于不同层级：

| 层级 | 数值 | 说明 |
|---|---|---|
| 产品类别枚举（product class enum） | **20（A7S3, OT_UUD）→ 4（FX3, ALCIN_UUD）** | 补丁实际改的东西：`appFw.so + 0x2902f7c` 的 `mov w0,#0x14` 改成 `mov w0,#0x4` |
| feature index（下游级联结果） | **6（A7S3）→ 24（FX3）** | 产品类枚举经字节表 `0x371d060` 映射成 feature index，再经它查 menu_item / product_concept / camera_parameters 三张门控表 |

补丁字节直接改的是枚举 **20→4**；feature index **6→24** 是级联结果，不是补丁字节
本身。产物文件名 `appFw.so.patched-6to24` 里的 `6to24` 指的就是这个级联结果。

---

## 仓库结构

```
a7s3-firmware-research/
├── README.md                 # 本文档
├── notes/                    # 研究笔记与结论
│   ├── FINAL-CONCLUSION-2026-12-02.md   # 阶段性结论：产品类门控（区分实证/推断/未验证）
│   ├── README.md             # QEMU 全系统仿真记录（run19–run25）
│   ├── real-device-read-2026-12-03.md  # 真机只读实测记录（FW 4.0，服务模式读取）
│   ├── battery-auth.md       # 电池认证链路逆向（独立文档）
│   ├── findings-2026-12-02.md           # 当日工作日志（长文，原始记录）
│   └── SOURCES.md            # 上游项目与资料索引
├── analysis/                 # 文本分析产物（JSON/TXT/DIS，非固件字节）
├── scripts/                  # 自研工具（解包/对比/属性分析/反汇编辅助）
└── qemu/                     # QEMU 全系统仿真（shim 源码 + 构建/运行/补丁脚本）
```

---

## 研究进度（按状态）

### 有实证的部分

- **固件解包**：`fwtool.py`（a7iv 分支）能解 A7S3 5.01 与 FX3 7.02（同 CXD90057 平台）。
- **门控常量定位**：`appFw.so + 0x2902f7c` = `mov w0,#0x14`（返回产品类枚举 20）；
  字节表 `0x371d060` 把枚举映射到 feature index（enum 20 → index 6，enum 4 → index 24）。
- **门控表取值**（真实 `.rodata` 字节）：index 6 与 index 24 在
  `menu_item` / `product_concept` / `camera_parameters` 三张表里的值已读出。
- **Cine EI 代码存在**：A7S3 的 `appFw.so` 内能找到 Cine EI 相关字符串、C++ RTTI
  类、本地化菜单资源、色彩矩阵符号（`AXIS_MULTI_MATRIX_CINE_EI_*`）。
- **QEMU 加载**：原版内核在 QEMU 跑通 BusyBox；补丁版 `appFw.so` 成功 `dlopen`
  （run23），随后 AppFw init 线程在 libObj 显示设备对象注册处 abort（run24/25）。
- **macOS 真机只读**：USB 服务模式 `bk r` + 全备份区只读解析链路跑通（FW 4.0 机身）。

### 推测（基于静态分析，未在真机验证）

- 把枚举 20 改成 4 会让 feature index 变 24，三个门控 getter 返回 FX3/Cinema 侧的值
  —— 这有表字节 + 函数级模拟支持，但不是真机行为证据。

### 未完成 / 未验证

- **Cine EI 菜单视觉渲染**：QEMU 卡在「无显示设备」；真机写入明确不做。
- **FW 4.0 固件静态分析**：4.00 固件已被 Sony 下架，无法离线分析；对 FW 4.0 机身
  只做了只读读取，未做固件字节级对照（`0x2902f7c` 的立即数在 4.0 上未重验）。
- **真机菜单是否出现**：未验证，也不打算用写入方式验证。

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
# 产品类对比：找出 A7S3 与 FX3 的 product class 差异
bash scripts/compare_product_class.sh

# 找 Cine EI / LUT 相关属性
bash scripts/find_properties.sh a7s3 'LOG_SHOOTING|LUT|EI'
```

关键结果（详见 `notes/FINAL-CONCLUSION-2026-12-02.md`）：

- `appFw.so + 0x2902f7c` 返回产品类别枚举：`mov w0,#0x14`（20，A7S3 类）。
- 改成立即数 `#0x4`（FX3 类）→ 级联 feature index 6→24 → 三个门控表翻到 Cinema 侧。
  **这只是门控层的结果，不等于菜单渲染。**
- A7S3 的 appFw 里能找到 `CineEI`、`AXIS_MULTI_MATRIX_CINE_EI_*` 色彩矩阵、
  `rep_menu_controller/presenter` 等符号。

### 第 3 步：QEMU 全系统加载测试（可选）

目标：把 `appFw.so` 在原厂内核 + 动态加载器下 `dlopen` 起来（不是渲染菜单）。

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

结果（详见 `notes/README.md`）：

- run23：补丁版 `appFw.so` 首次 dlopen 成功
  （`A7S3_DLOPEN pid=145 path=appFw.so result=0x7f70102930`），
  前提是复现索尼「全库 RTLD_GLOBAL 符号池」（244 库 3-pass 预加载，242 成功）。
- run24：AppFw init 线程建 640×480 widget 窗口时 libObj 显示设备对象注册失败
  （QEMU 无显示设备）→ abort，11 帧回溯已解码。
- **局限**：能加载 ≠ 能渲染。渲染被「无显示设备」挡住，是环境限制。

### 第 4 步：真机只读（可选，已跑通）

- 只做**只读观察**：`scripts/read_camera.command`（USB 服务模式只读备份，需 sudo，
  不写任何东西），已在 **FW 4.0 真机 + macOS** 上实测跑通
  （`notes/real-device-read-2026-12-03.md`）。
- 关键：相机必须切 **MSC（海量存储）模式**；`pmca_patched.py` 的
  `detach_kernel_driver(0)` 必须保留为真功能（root 下剥离 Apple 的
  `IOUSBMassStorageInterfaceNub` 独占，PMCA 才能 claim 接口）。
- **不刷真机**：改过的 appFw 过不了签名校验，刷入 = 变砖，无恢复手段。

---

## 给后来者的记录（踩过的坑）

1. **符号池**：Sony loader 开机把全部库 RTLD_GLOBAL 打进一个全局符号池，QEMU 里
   建不出来 → 必须 3-pass 预加载全部库再 dlopen appFw。
2. **符号归属要实证**：`_ZTIN2ux6wgtsys6WidgetE` 仅 libObj DEFINE、
   `_ZN4sidb*` 仅 libmpr DEFINE —— 别猜，用 `readelf`/重定位验证谁定义谁引用。
3. **dlsym(RTLD_NEXT) 在 shim 里会撞 do_lookup_x（DABT）**，dlerror 用直接调用。
4. **显示子系统**：libObj 需要显示设备对象，QEMU 没有 → 要渲染菜单需要像 FX3 参考
   （a7c2-qemu / menu-observe.c）那样做几十个服务桩，工程量大。
5. **补丁偏移只对 5.01 复验过**：换固件版本必须重新定位，别照搬。
6. **macOS 读真机**：相机必须 **MSC 模式**（MTP 会被 `ptpcamerad` 独占）；
   `detach_kernel_driver(0)` 必须保留为真功能并在 root 下执行，才能剥离 Apple 的
   `IOUSBMassStorageInterfaceNub` 让 PMCA claim 接口（`pmca_patched.py` 曾把它
   patch 成 no-op 导致一直 `Access denied`）。

---

## 上游项目（见 `notes/SOURCES.md`）

- 解包：`fwtool.py` (a7iv 分支) · 产品类分析：`sony-a7iv-feature-research`
- QEMU 参考：`chocotan/a7c2-qemu`（menu-observe.c 的显示/菜单观察桩）
- 服务模式只读：`ma1co/Sony-PMCA-RE` · A7S3 逆向参考：`A7SIII-AF`、`a7siii-open-gate-test`

这些是**只读参考**；本仓库不含也不分发它们。
