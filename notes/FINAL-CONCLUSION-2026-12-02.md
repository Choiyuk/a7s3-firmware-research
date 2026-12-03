# A7S3 产品类别门控：阶段性研究结论（2026-12-02）

> 日期：2026-12-02　固件：Sony ILCE-7SM3 (A7S3) Ver 5.01（appFw.so）
> 性质：研究/学习，用户自有设备；不重分发固件、不刷真机。
> 这是**阶段性**结论：只固化本轮（静态分析 + QEMU 加载）已实证的事实，区分
> 证据与推断。视觉渲染与真机行为**尚未验证**，见 §六。

---

## 一、两个数字层级（先说明）

- **产品类别枚举**：`20`（A7S3, `PRODUCT_MODEL_OT_UUD`）与 `4`（FX3, `PRODUCT_MODEL_ALCIN_UUD`）。
  补丁点 `0x2902f7c` 改的是**这个枚举**：`mov w0,#0x14` → `mov w0,#0x4`。
- **feature index**：由枚举经字节表 `0x371d060` 映射而来 —— `20 → 6`（A7S3）、`4 → 24`（FX3）。
  「6→24」是这个映射的**结果**，不是补丁字节本身改的东西。

本文件提到的「6→24」一律指上述**级联结果**；补丁本身的语义是「产品类别 20→4」。

---

## 二、实证结论（本轮已验证）

### 2.1 feature index 运行时来源：编译期硬编码常量

静态追踪（反汇编 + 真实表数据双向印证）：

| 环节 | 地址 | 内容 |
|---|---|---|
| 产品类常量（补丁点） | `0x2902f7c` | `mov w0, #0x14`（20 = OT_UUD）|
| 写入全局 | `0x2902454` | 把 w0 写到 `0x7f64a60`（.bss 产品类缓存）|
| 读取+switch | `0x17f7ee4` | 读产品类 → 字节表 `0x371d060` → computed-goto |
| feature index 存储 | `0x59a4f28` | `.data`，初始值 26，init 改写为 6（或 24）|

**已实证**：静态分析**未发现**从 NVRAM / service-mode / 硬件 ID 读取产品类的路径；
feature index 的来源是编译期写死在 appFw.so 里的常量。是否真机也如此、以及 4.0
固件是否相同，**未验证**。

**调用链实证（2026-12-03 复核，全文件 BL 位解码）**：`0x2902f7c` 不是悬空函数，
直接参与运行时初始化，链路闭环：

```
0x26c35d0: bl 0x2902454        ; 初始化序列
0x26c35d4: bl 0x17f7ee4        ; 紧接着初始化 feature index
0x290245c: bl 0x2902f7c        ; 取产品类别常量（mov w0,#0x14 -> 20）
0x2902468: str w0, [0x7f64a60] ; 写入 .bss 产品类缓存
0x17f7ee4 内经 bl 0x289deac 返回 0x7f64a60 指针 -> ldr w19, [x0]
0x17f7f20: ldrb w1, [0x371d060 + w19]   ; 字节表映射（enum 20 -> 字节 15）
0x17f7f2c: br  x1                       ; computed-goto -> 0x17f7f6c: mov w1,#6
0x17f7f44: str w1, [0x59a4f28]          ; feature index = 6
```

- 写入地址（`0x2902468`）与读取地址（`0x289deac` 返回）同为 `0x7f64a60`。
- `0x2902454` 唯一调用者 `0x26c35d0`；`0x2902f7c` 唯一直接调用者 `0x290245c`。
- 补丁把 `0x2902f7c` 返回 20 改成 4 后，整条链自动级联到 `0x59a4f28 = 24`。

### 2.2 单点补丁（仅验证了指令语义）

| 项 | 值 |
|---|---|
| 文件偏移（= vaddr，第一 RX 段） | `0x2902f7c` |
| 原始 | `0x52800280` = `mov w0, #0x14` |
| 补丁 | `0x52800080` = `mov w0, #0x4` |
| 产物 | `analysis/patched/appFw.so.patched-6to24`（97,781,960 B）|

capstone 反汇编验证了改动前后指令语义（把立即数 0x14 改成 0x4）。

### 2.3 switch 分发机制（反汇编证据）

`0x17f7ee4` 关键指令：
```asm
017f7f0c: cmp  w19, #0x1a          ; 产品类 enum 合法范围 0..26（>26 走 default）
017f7f14: adrp x1, #0x371d000
017f7f1c: add  x1, x1, #0x60       ; x1 = 0x371d060（字节表）
017f7f20: ldrb w1, [x1, w19, uxtw] ; w1 = 字节表[enum]
017f7f24: adr  x2, #0x17f7f30      ; 跳转基址
017f7f28: add  x1, x2, w1, sxtb #2 ; x1 = 0x17f7f30 + (int8)字节*4
017f7f2c: br   x1                  ; computed-goto
```
case body（写 index 到 `0x59a4f28`）：
```asm
017f7f6c: mov w1, #6       ; 字节 15 → 此 case → index 6（A7S3）
017f7f70: b   #0x17f7f44
...
017f7ffc: mov w1, #0x18    ; 0x18=24；字节 51 → 此 case → index 24（FX3）
017f8000: b   #0x17f7f44
```

字节表实测（真实 `.rodata`）：
```
字节表 0x371d060:  enum 4 -> 51    enum 20 -> 15
  enum 20(OT_UUD)   -> 字节 15 -> 0x17f7f6c -> mov w1,#6      -> 0x59a4f28 = 6
  enum 4(ALCIN_UUD) -> 字节 51 -> 0x17f7ffc -> mov w1,#0x18   -> 0x59a4f28 = 24
```
`0x59a4f28` 初始值实测 = 26，与「init 改写前默认」一致。

### 2.4 门控表（真实 ELF `.rodata` 字节，file offset == vaddr）

| getter | 表地址 | index 6（A7S3） | index 24（FX3） | 含义 |
|---|---|---|---|---|
| `menu_item` | `0x371d338` | **20** | **2** | `TYPE_MENU_ITEM_ALCIN_UUD`（Cine EI 菜单目录）|
| `product_concept` | `0x371e448` | **2** | **1** | `TYPE_PRODUCT_CONCEPT_CINEMA_LINE` |
| `camera_parameters` | `0x371e838` | **14** | **2** | `TYPE_CAMERA_PARAMETERS_ALCIN_UUD` |

getter 均为叶子函数 `ldrsw x1,[state]; ldr w0,[table,x1,lsl#2]; ret`，查表逻辑确定。
（`analysis/a7s3-feature-matrix.json` 的 `feature_index` 与 `products` 枚举与上述一致：
`"20":6`、`"4":24`、products `"20"=OT_UUD`、`"4"=ALCIN_UUD`。）

### 2.5 Cine EI 代码在 A7S3 appFw 内的存在性（字符串/符号证据）

`strings` 扫描 A7S3 appFw.so：

1. **204 处** `cine.?ei` / `cinema.?line` 字符串。
2. **C++ 模型类**（RTTI 名，即相关 setting 实现已编译进二进制）：
   `N5model29setting_user_matrix_cine_ei_tE`、
   `N5model30setting_knee_setting_cine_ei_tE`、
   `N5model35setting_axis_multi_matrix_cine_ei_tE`、
   `N5model38setting_paint_detail_setting_cine_ei_tE`、
   `N5model42setting_paint_detail_b_w_balance_cine_ei_tE`、
   `N5model43extern_noisesuppression_level_for_cine_ei_tE`、
   `N5model45extern_noisesuppression_setting_for_cine_ei_tE`、…
3. **菜单设施符号**：`BASE_ISO`、`BASE_ISO_SWITCH_EI`、`BASE_ISO_LOW_DUAL_GAIN`、`BASE_SENSITIVITY`、
   `EXPOSURE_INDEX`、`LOG_SHOOTING`、`FLEXIBLE_ISO`、`BASE_LOOK_LUT`、`BASE_LOOK_OUTPUT`、
   `BKID_APP_SETTING_LOG_SHOOTING`、`BKID_APP_MR_SETTING_BASE_ISO_SWITCH_EI`、
   `CAUTION_ID_FACTOR_LOG_SHOOTING_CINE_EI_MSG` 等。
4. **本地化 UI 资源**（索尼 `No<lang>` 命名）：
   `No43_CineEIBaseISO`、`No44_`、`No56_`、`No57_`、`No60_`、`No61_`、`No67_`、`No70_`、
   `No699_`、`No1148_`（"Cine EI Base ISO" 多语言条目）。
5. **门控枚举串**：`VAL_FEATURE_MANAGER_menu_item_TYPE_MENU_ITEM_ALCIN_UUD`、
   `VAL_HAITA_FEATURE_MANAGER_..._TYPE_ALCIN_UUD_...`。

**这些是「代码/资源存在」的证据，不是「菜单可显示」的证据。**

---

## 三、推断（有证据支持，但未实证）

**最关键的一条，按验证程度分层：**

| 环节 | 状态 | 证据 |
|---|---|---|
| 改 `0x2902f7c` 立即数能改变返回值（20→4） | **已验证**（指令语义） | §2.2 capstone |
| 返回值经 `0x2902454` 写入缓存 `0x7f64a60`，再经 `0x17f7ee4` 读同一地址 | **已验证**（静态调用链，全文件 BL 解码） | §2.1 |
| enum 4 经字节表 → index 24；enum 20 → index 6 | **已验证**（表字节） | §2.3 |
| 改该函数后，**运行时** `0x59a4f28` 必然 = 24 | **未验证** | 需 QEMU QMP 内存检查（§八第 3 步） |
| 真机必然采用 index 24 | **未验证** | 需真机观察，不做写入 |

即：**因果链「补丁 → 运行时 index 24」只证到静态路径，未做运行时/真机验证。**

其他推断：
- **6→24 会让门控 getter 翻到 FX3 侧**：基于 §2.4 的表字节与函数级模拟
  （`scripts/feature_manager_emu.py`），把 feature index 从 6 换成 24 后，
  `menu_item`→2、`product_concept`→1、`camera_parameters`→2。
  这是**门控层**的结果；菜单项是否真的注册、页面是否渲染，未验证。
- **A7S3 与 FX3 同主板、仅产品类不同**：两机同用 IMX510、appFw.so 结构一致，
  是「同二进制不同产品类配置」的**推断**，未做硬件级比对；「同一份 appFw.so」
  亦**未经哈希/字节级比对确认**。

---

## 四、QEMU 加载实证（非渲染证明）

- 补丁版 `appFw.so` 在 QEMU 全系统里 dlopen 成功（run23，`A7S3_DLOPEN result=0x7f70102930`）。
- **已观察到**：AppFw init 线程 abort（run24/25），回溯显示 abort 在 libObj
  显示设备对象注册失败处（`widget 640×480` init 返回非零 → 走 abort）。
- **推测原因**：QEMU 没有相机原厂环境中的显示设备对象，导致 libObj 注册失败。
  ——这是推断，不是已证实的原因。
- **尚未验证**：补齐显示服务桩后 AppFw 能否继续跑到菜单渲染。
- **能加载 ≠ 能渲染**：以上只证明 appFw.so 可被 dlopen，不证明菜单能显示。
- 详见 `notes/README.md`。

---

## 五、反证面（如实记录）

A7S3 固件 363 个 .so 里**没有** FX3 的 `gui.so` / `libMpApp.so` / `libVssApp.so` /
`subapp` 的任何副本。phase 表 [149][152][153] 是 FX3 专用项；appFw=[150] 是 A7S3
上 phase-9 唯一真实库。所以即使 appFw 继续跑，Cine EI **菜单的屏幕渲染**在 A7S3
上可能没有对应的 GUI 子系统可观察——菜单内部状态（controller / feature 表）应在
appFw 内，渲染层是另一回事。

---

## 六、尚未证明 / 边界

- **视觉渲染未做**：门控 getter 返回值 ≠ 菜单真的画出像素。要让 `appFw.so` 在 QEMU
  里跑到渲染 Cine EI 菜单，需先越过 im.elf 的 CP 握手（`osal_rcv_msg_tmo` 等
  Cortex-R 副芯片回复），再移植 FX3 模板的 CAPID/UIPC/GPE/GRM shim——这是 FX3
  团队 100+ phase 的多月工作量。
- **门控完整性未穷尽**：已确认 `menu_item` / `product_concept` / `camera_parameters`
  三个关键 getter，但 Cine EI 菜单是否还有其它隐藏门（如服务端能力位、CP 上报的
  能力），尚未逐一排除。
- **版本边界**：本结论基于 **Ver 5.01** 固件；用户真机 body 是 **Ver 4.0**。
  真机备份的 appFw.so 未拿到、`0x2902f7c` 立即数在 4.0 上**未重验**（地址可能漂移）。
  **4.0 真机值 ≠ 5.01 分析值，不做外推。**
- **只读边界**：不重分发固件、不进行真机写入。修改后的 appFw.so 未验证能否通过
  原厂签名与启动校验，写入可能导致设备无法正常启动，故不尝试。

---

## 七、已交付产物

| 产物 | 位置 |
|---|---|
| 补丁版 appFw.so | `analysis/patched/appFw.so.patched-6to24` |
| feature matrix | `analysis/a7s3-feature-matrix.json` |
| 内核符号 | `analysis/a7s3-kallsyms.json` |
| app-loader initrd 构建 | `qemu/build-apploader-initrd.sh` |
| app-loader 探针 | `qemu/run-apploader.sh` |
| 工作日志 | `notes/findings-2026-12-02.md` |
| 本文 | `notes/FINAL-CONCLUSION-2026-12-02.md` |

---

## 八、若继续（尚未进行）的路线

1. 用 `LD_PRELOAD` 的 ioctl-trace shim 抓 im.elf 首条发往 CP 的请求（dst/命令/长度）。
2. 移植 `fx3-capid-v1.c` 思路（拦截 `osal_snd_msg`，按 `cap_control`/`cap_sync`
   协议回复），让 im.elf 越过 `osal_rcv_msg_tmo`。
3. QMP 内存检查确认 `0x59a4f28 = 24`、getter 返回 CINEMA_LINE/ALCIN_UUD。
4. 移植 GRM/GPE/OSD shim，渲染 Cine EI 菜单并截图（真正的视觉证明）。
