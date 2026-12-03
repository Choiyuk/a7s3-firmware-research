# QEMU 全系统仿真记录（A7S3 appFw.so 加载测试）

状态：**结构证据 + QEMU 加载证据**（不刷真机，不重新分发固件）。本文件只列我们自己
解码/日志实证的值。固件版本：**Ver 5.01**（与用户真机 4.0 不混用）。

关于「6→24」：补丁点 `0x2902f7c` 直接改的是**产品类别枚举 20→4**；feature index
6→24 是枚举经字节表映射后的**级联结果**，见 `FINAL-CONCLUSION-2026-12-02.md` §一。

---

## 0. 一句话结果

`appFw.so @ 0x2902f7c` 是一个**返回产品类别常量的微型 getter**（原版返回 `20`，补丁
改 `4`=FX3）。A7S3 自己的 `appFw.so` 里就带着整套 Cine EI 相关机制（字符串、色彩
矩阵、菜单 controller/presenter、preset-belt 视图），说明它像是索尼共享代码、由
产品类别门控（**推断**，未在真机验证）。QEMU 全系统仿真把补丁版 `appFw.so` 真正
`dlopen` 起来了，但 AppFw init 线程 abort：**已观察到** abort 在 libObj 显示设备
对象注册失败处；**推测**是 QEMU 环境缺显示设备所致（未证实）。**能加载 ≠ 菜单能
渲染**：菜单渲染未验证，需真机或完整显示服务桩。

---

## 1. 补丁事实（已复验）

- 原版：`appFw.so + 0x2902f7c` = `80 02 80 52` = `mov w0, #0x14`（返回产品类 20）
- 补丁：`80 00 80 52` = `mov w0, #0x4`（返回产品类 4）
- 每次 initrd 构建脚本输出复验行：`appFw.so = PATCHED (mov w0,#0x14 -> #0x4 @ 0x2902f7c)`
- 两版均用我们自己解码器（capstone aarch64）解出的指令值，非猜测。

### 该指令的上下文

```
0x2902f54: sub  w0, w0, #1            ; 类别范围检查函数：w0-1 <= 0x1a(26) 才合法
0x2902f58: cmp  w0, #0x1a
0x2902f5c: b.ls #0x2902f78            ; 合法 -> ret
0x2902f60..74: assert 路径 (b 0x35b5a44)
0x2902f78: ret
0x2902f7c: mov  w0, #0x14   <== PATCH 点（独立微型函数，mov+ret）
0x2902f80: ret
0x2902f84: mov  x0, #0x11d8 ; ret   ← 同族常量 getter（经 RELATIVE 重定位挂 vtable）
0x2902f8c: mov  x0, #0x424  ; ret
0x2902f94: mov  x0, #0x140  ; ret
...（一长串同模式常量 getter）
```

- 邻近函数 0x2902e60（表注册函数）把 4 张表（0xa6dc / 0xa46c / 0x2564 / 0x2eb8 项）
  逐个调 `0x2b397f8` 注册——是索尼常见的「常量/枚举注册表」初始化。
- 0x2902f7c 是 `mov+ret` 的叶子 getter；同族 getter（0x2902f84 起）经 `.rela.dyn`
  `R_AARCH64_RELATIVE(1027)` 挂在数据区函数指针表（如 0x55c90f8 → addend 0x2902f84）。
- **0x2902f7c 的运行时调用链（已实证，2026-12-03 复核）**：全文件 BL 位解码确认
  直接调用者是唯一的 `0x290245c`（位于函数 `0x2902454` 内）；`0x2902454` 的唯一
  调用者是 `0x26c35d0`，且 `0x26c35d4` 紧跟着 `bl 0x17f7ee4`（feature index 初始化）。
  即：
  ```
  0x26c35d0: bl 0x2902454        ; 初始化序列
  0x26c35d4: bl 0x17f7ee4        ; 紧接着初始化 feature index
  0x290245c: bl 0x2902f7c        ; 取产品类别常量（mov w0,#0x14 -> 20）
  0x2902468: str w0, [0x7f64a60] ; 写入 .bss 产品类缓存
  0x17f7ee4 内经 bl 0x289deac 返回 0x7f64a60 指针 -> ldr w19, [x0]
  0x17f7f20: ldrb w1, [0x371d060 + w19]  ; 字节表映射
  0x17f7f2c: br  x1                       ; computed-goto -> 写 0x59a4f28
  ```
  写入地址（`0x2902468`）与读取地址（`0x289deac` 返回）同为 `0x7f64a60`，链路闭环。
  结论：**0x2902f7c 直接参与 feature index 的运行时初始化**，不是悬空/未使用函数。

---

## 2. 结构证据：Cine EI 相关代码在 A7S3 appFw 内（不是 FX3 独有）

对补丁版 `appFw.so.patched-6to24` 的字符串/符号扫描：

- `19rep_menu_controller` / `rep_menu_controller` / `18rep_menu_presenter`
- `view_cinema_preset_belt` / `view_touch_func_cinema_preset_belt`（Cine EI 预设带视图）
- `AXIS_MULTI_MATRIX_CINE_EI_{B,CY,G,MG,R,YL}` 及 `_PLUS/_MINUS/_INVALID` 色彩矩阵名
- `CineEI` @0x4041b3a，附近字符串含 `No61_CineEIBaseISO`、`No31_movierecdisplayarea` 等菜单项名
- `dlg_set139_MENU_controller`、`BKID_APP_EXTERN_CINEMATIC_MODE*`

即：**A7S3 固件的 appFw 里就有 Cine EI 相关的菜单/矩阵机制**。这与「被产品类别
gate 挡住」的推断一致，但**不证明**菜单能渲染。

### 反证面（如实记录）

A7S3 固件 363 个 .so 里**没有** FX3 的 `gui.so` / `libMpApp.so` / `libVssApp.so` /
`subapp` 的任何副本。phase 表 [149][152][153] 是 FX3 专用项；appFw=[150] 是 A7S3
上 phase-9 唯一真实库。所以即使 appFw 继续跑，Cine EI **菜单的屏幕渲染**在 A7S3
上可能没有对应的 GUI 子系统可观察——菜单内部状态（controller / feature 表）应在
appFw 内，渲染层是另一回事。

---

## 3. QEMU 实测（run19–run25）

| run | 结论 |
|---|---|
| run19 | dlerror 修复后，appFw 首败根因 = `libAdjChkConfig.so: undefined symbol: _ZTIN2ux6wgtsys6WidgetE` |
| run22 | boot_order(38 库) 预加载后越过 AdjChkConfig，卡 `_ZN4sidb7referer7s_countE` |
| run23 | all_libs(244 库) 3-pass RTLD_GLOBAL 预加载（pass0 212/31, pass1 234/9, pass2 242/1），`A7S3_DLOPEN pid=145 path=appFw.so mode=101 result=0x7f70102930` —— **appFw.so 首次 dlopen 成功**。随后 AppFw 线程 Abort（PC 在 libc-2.25 的 raise/abort 路径）|
| run24 | abort 拦截器生效，拿到 11 帧回溯 |
| run25 | abort 改「捕获后继续」，因失败显示初始化留下破损对象图，随后 DABT @0x89 崩溃 |

### run24 回溯解码（帧 → 库+偏移，全是我们对 maps 的实证匹配）

```
abort() ← libObj.so+0x15c154（widget 显示上下文 init）
← libObj+0x15c724 ← +0x11be14 ← +0x170ad0 ← +0x172450 ← +0x15c98c
← appFw.so+0x17f78e4 ← appFw.so+0x3700060（AppFw 线程入口）
← libosal_utm.so 线程 stub ← libpthread-2.25 +0x7020 ← libc clone
```

- AppFw init 线程经 libObj 的 `ux::wgtsys` 建 **640×480** widget 窗口（0x280×0x1e0），
  与 FX3 参考 `menu-observe.c` 里虚拟显示 `640×480` 一致。
- abort 前置检查 `libObj+0x5c794`：内层初始化失败返回非零 → 走 abort；内层 `0x5c52c`
  走对象注册（`0xc9` = 对象/设备不存在，`0x77640`/`0x6ec38` 是对象注册表查询而非普通
  malloc）。**已观察到**：失败发生在显示对象注册处；**推测**是 QEMU 里没有显示设备
  对象所致，**未证实**。这是环境限制的推断，不是补丁本身失败的证据。

---

## 4. 成功加载的前提（为什么之前一直失败）

Sony loader 开机把 ~全部库 `RTLD_GLOBAL` 打进**一个全局符号池**，appFw 闭包靠它
解析；QEMU boot 卡在 state=3 建不出池。因此 shim 在 drive phase 9 前按 all_libs
（244 库，主引导顺序在前）**3-pass RTLD_GLOBAL 预加载**，appFw.so 本身排除（必须
经 phase-9 drive 加载）。这与 FX3 参考 `menu-observe.c` 给 appFw 预加载
`libInfraCrypt` 是同一类问题、同一种解法。

- 符号归属实证（谁 DEFINE）：`_ZTIN2ux6wgtsys6WidgetE` 仅 libObj DEFINE；
  `_ZTIN3MWF13ObjActiveBaseE` 仅 libMWF；`_ZN4sidb6entity7s_countE`/`referer` 仅
  libmpr——预加载顺序关键在 libMWF 先于 libObj。
- appFw 闭包 364 个 load-time UNDEF：274 个 rootfs 可提供，90 个无提供者（多为
  weak，不阻加载）。
- pass2 仍 fail=1：`libjemalloc.so.2`（`cannot allocate memory in static TLS block`，
  非缺符号），不影响 appFw dlopen——待查项，不影响上述结论。

---

## 5. 局限 / 未完成

- 显示子系统在 QEMU 里无法初始化（**推测**因无显示设备对象），挡住 appFw init
  继续走，未能观察到 Cine EI 菜单 controller/feature 门控的实际取值。
- 要走到「菜单渲染」需要 FX3 参考那套 opt-in 服务桩（`QEMU_DISPLAY_INFO_SERVICE`、
  `QEMU_DMM_SERVICE`、GPE 绘制 hook 等，几十个桩）——大工程，本次不继续。
- 0x2902f7c 的**直接调用链已钉死**（`0x26c35d0 → 0x2902454 → 0x290245c: bl 0x2902f7c`，
  见 §1）；未做的是在 QEMU 里运行时验证补丁后 `0x59a4f28=24` 的实际取值。
- 任何设备结论（真机行为）都未做；本小结只给结构证据 + QEMU 加载证据。

---

## 6. 关键文件

- shim：`qemu/a7s3-osal-trace.c`（all_libs 预加载 + phase9 CAS 驱动 + abort 拦截回溯）
- run23 日志：`qemu/apploader-initrd/run23.serial.log`（appFw dlopen result=0x7f70102930）
- run24 日志：`qemu/apploader-initrd/run24.serial.log`（A7S3_ABORT 11 帧）
- run25 日志：`qemu/apploader-initrd/run25.serial.log`（abort 后继续 → DABT @0x89）
- 构建/运行：`qemu/build-apploader-initrd.sh`（INCLUDE_APPFW=1）、`qemu/run-apploader.sh`（RUN_ID/SECONDS_LIMIT）
- 补丁版：`analysis/patched/appFw.so.patched-6to24`
- 原版：`firmware/a7s3/unpacked/.../0700_part_image/dev/nflasha15_unpacked/lib/appFw.so`
- FX3 参考（只读）：`tools/a7c2-qemu/runtime/analysis/menu-observe.c`
