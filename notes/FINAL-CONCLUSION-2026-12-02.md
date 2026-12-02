# A7S3 → FX3 "Cine EI / Cinema Line" 菜单解锁 — 最终结论

> 日期：2026-12-02　固件：Sony ILCE-7SM3 (A7S3) Ver 5.01（appFw.so）
> 性质：研究/学习，用户自有设备；不重分发固件、不刷真机。
> 本文固化本轮全部结论，数字均附真实固件字节/反汇编证据。

---

## 一、一句话结论

**Sony 给 A7S3 与 FX3 发的是同一套 `appFw.so`；Cine EI / Cinema Line 功能代码与 UI 资源
100% 编译在 A7S3 二进制内，只是被一个编译期「产品类」常量门控关闭。**

**把该常量从 `20`(OT_UUD/A7S3) 改成 `4`(ALCIN_UUD/FX3)，级联三个门控全部翻到 Cine EI 侧：
`menu_item` 20→2、`product_concept` 2→1(CINEMA_LINE)、`camera_parameters` 14→2。
逻辑上（getter/门控层）Cine EI 菜单被解锁；视觉渲染尚未做（需 FX3 式 CP 建模，见 §七）。**

---

## 二、feature index 运行时来源：硬编码，非硬件

静态追踪结论（反汇编 + 真实表数据双向印证）：

| 环节 | 地址 | 内容 |
|---|---|---|
| 产品类常量（补丁点） | `0x2902f7c` | `mov w0, #0x14`（20 = OT_UUD）|
| 写入全局 | `0x2902454` | 把 w0 写到 `0x7f64a60`（.bss 产品类缓存）|
| 读取+switch | `0x17f7ee4` | 读产品类 → 字节表 `0x371d060` → computed-goto |
| feature index 存储 | `0x59a4f28` | `.data`，初始值 26，init 改写为 6（或 24）|

**产品类来源确认非硬件**（无 NVRAM / service-mode / 硬件 ID 读取路径），即不存在「换机即变 FX3」的
硬件路径 —— 印证「A7S3 与 FX3 同主板、仅固件产品类不同」的假设。

---

## 三、单点补丁

| 项 | 值 |
|---|---|
| 文件偏移（= vaddr，第一 RX 段） | `0x2902f7c` |
| 原始 | `0x52800280` = `mov w0, #0x14` |
| 补丁 | `0x52800080` = `mov w0, #0x4` |
| 产物 | `analysis/patched/appFw.so.patched-6to24`（97,781,960 B）|

capstone 反汇编已验证明补丁前后指令语义。

---

## 四、switch 分发机制（反汇编证据）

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

---

## 五、门控表（真实 ELF `.rodata` 字节，file offset == vaddr）

| getter | 表地址 | index 6（A7S3） | index 24（FX3） | 含义 |
|---|---|---|---|---|
| `menu_item` | `0x371d338` | **20** | **2** | `TYPE_MENU_ITEM_ALCIN_UUD`（Cine EI 菜单目录）|
| `product_concept` | `0x371e448` | **2** | **1** | `TYPE_PRODUCT_CONCEPT_CINEMA_LINE` |
| `camera_parameters` | `0x371e838` | **14** | **2** | `TYPE_CAMERA_PARAMETERS_ALCIN_UUD` |

getter 均为叶子函数 `ldrsw x1,[state]; ldr w0,[table,x1,lsl#2]; ret`，查表逻辑确定。
（`analysis/a7s3-feature-matrix.json` 的 `feature_index` 与 `products` 枚举与上述一致：
`"20":6`、`"4":24`、products `"20"=OT_UUD`、`"4"=ALCIN_UUD`。）

---

## 六、Cine EI 功能在 A7S3 固件中「完整存在」的证据

`strings` 扫描 A7S3 appFw.so：

1. **204 处** `cine.?ei` / `cinema.?line` 字符串。
2. **完整 C++ 模型类**（RTTI 名，即全套 setting 实现已编译）：
   `N5model29setting_user_matrix_cine_ei_tE`、
   `N5model30setting_knee_setting_cine_ei_tE`、
   `N5model35setting_axis_multi_matrix_cine_ei_tE`、
   `N5model38setting_paint_detail_setting_cine_ei_tE`、
   `N5model42setting_paint_detail_b_w_balance_cine_ei_tE`、
   `N5model43extern_noisesuppression_level_for_cine_ei_tE`、
   `N5model45extern_noisesuppression_setting_for_cine_ei_tE`、…
3. **完整菜单设施**：`BASE_ISO`、`BASE_ISO_SWITCH_EI`、`BASE_ISO_LOW_DUAL_GAIN`、`BASE_SENSITIVITY`、
   `EXPOSURE_INDEX`、`LOG_SHOOTING`、`FLEXIBLE_ISO`、`BASE_LOOK_LUT`、`BASE_LOOK_OUTPUT`、
   `BKID_APP_SETTING_LOG_SHOOTING`、`BKID_APP_MR_SETTING_BASE_ISO_SWITCH_EI`、
   `CAUTION_ID_FACTOR_LOG_SHOOTING_CINE_EI_MSG` 等。
4. **本地化 UI 资源**（索尼 `No<lang>` 命名，即用户可见菜单文案）：
   `No43_CineEIBaseISO`、`No44_`、`No56_`、`No57_`、`No60_`、`No61_`、`No67_`、`No70_`、
   `No699_`、`No1148_`（"Cine EI Base ISO" 多语言条目）。
5. **门控枚举串**：`VAL_FEATURE_MANAGER_menu_item_TYPE_MENU_ITEM_ALCIN_UUD`、
   `VAL_HAITA_FEATURE_MANAGER_..._TYPE_ALCIN_UUD_...`（菜单/参数门控枚举本体）。

---

## 七、尚未证明 / 边界

- **视觉渲染未做**：getter/门控层解锁 ≠ 菜单真的画出像素。要让 `appFw.so` 在 QEMU 里跑到
  渲染 Cine EI 菜单，需先越过 im.elf 的 CP 握手（`osal_rcv_msg_tmo` 等 Cortex-R 副芯片回复），
  再移植 FX3 模板的 CAPID/UIPC/GPE/GRM shim —— 这是 FX3 团队 100+ phase 的多月工作量。
- **门控完整性未穷尽**：已确认 `menu_item`/`product_concept`/`camera_parameters` 三个关键 getter，
  但 Cine EI 菜单是否还有其它隐藏门（如服务端能力位、CP 上报的能力），尚未逐一排除。
- **真机版本漂移**：本结论基于 **Ver 5.01** 固件；用户真机 body 是 **Ver 4.0**，落地前须用真机
  备份的 appFw.so 重验 `0x2902f7c` 立即数是否仍为 `#0x14`（地址可能漂移，需重算）。
- **只读边界**：不重分发固件、不刷真机（brick + C&D 风险）。

---

## 八、已交付产物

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

## 九、若继续（Stage B2）的路线图

1. 用 `LD_PRELOAD` 的 ioctl-trace shim 抓 im.elf 首条发往 CP 的请求（dst/命令/长度）。
2. 移植 `fx3-capid-v1.c` 思路（拦截 `osal_snd_msg`，dst `0x9004015e`/`0x92850750` 按
   `cap_control`/`cap_sync` 协议回复），让 im.elf 越过 `osal_rcv_msg_tmo`。
3. QMP 内存检查确认 `0x59a4f28 = 24`、getter 返回 CINEMA_LINE/ALCIN_UUD。
4. 移植 GRM/GPE/OSD shim，渲染 Cine EI 菜单并截图（真正视觉证明）。
