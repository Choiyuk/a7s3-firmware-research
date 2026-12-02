# A7S3 电池验证（InfoLITHIUM / Battery Authentication）独立小结

> 目标：把 Sony A7S III（ILCE-7SM3, 固件 5.01）电池识别/认证链路的离线逆向结论，
> 整理成一份**不依赖其他笔记、别人拿到就能读**的文档。所有结论均来自静态分析
> （capstone / objdump / grep），未上真机、未写固件。
>
> 详细日志见 `findings-2026-12-02.md` 第 445 行起的电池章节；本文是它的精简独立版。

---

## 0. 结论先行（TL;DR）

1. 电池识别/认证的**真正判定在 CP 协处理器固件 `cpapp-b.bin`**，不在 `appFw.so`、也不在 `upm.ko`。
2. 判定是**纯数值比较**（`status == 1 / 2` 置标志位），**不是**密码学挑战-响应：
   全链路（upm.ko + cpapp-b.bin）**没有** AES/SHA/HMAC/S-box/密钥表/加密库字符串。
3. `upm.ko` 只负责**缓存** CP 发来的认证结果 + 提供 senser getter API；
   `appFw.so` 把结果映射成 `attached_battery_type` 枚举，决定 UI 警告与功能限制。
4. 第三方电池被拒的根因：CP 读不到合格 status → 标志位落空 → upm.ko 缓存「NG」→
   appFw 显示 `OTHER` 并触发「不支持的电池」警告；未认证电池电量走 **dummy 假值**路径。
5. 想「绕过」的可行面只有 `cpapp-b.bin`（协处理器固件，需重签名重打包）或伪造
   `BattCheck` 应答；改 `appFw.so` 只能隐藏 UI 警告，改不了识别与电量读取本身。

---

## 1. 三层架构总览

```
appFw.so（应用层）── senser 命令 ──▶ upm.ko（内核 UPM）── CP comm ──▶ cpapp-b.bin（CP 协处理器）
  决定 UI / 警告 / 功能限制           缓存状态 + getter API            真正读电池芯片 + 判断认证
```

| 层 | 文件 | 角色 |
|---|---|---|
| 应用 | `nflasha15_unpacked/lib/appFw.so`（97.8MB） | 把认证结果映射成 `ATTACHED_BATTERY_TYPE`，触发警告/限制 |
| 内核 | `nflasha15_unpacked/kmod/upm.ko`（470KB, Universal Power Management） | 缓存 CP 结果 + senser getter API，标签 `[UPM_FRONT_BATTERY_AUTHENTICATION]` |
| 协处理器 | `nflasha8_unpacked/cpapp-b.bin`（16MB, ARM32 Thumb-2, TOPPERS-FMP, 镜像基址 `0x00108000`） | 跟电池芯片通信、读状态、**做认证判定**；电池服务为 C++ 类 `Camera::FC_Sync::BatteryInfo`（Impl/Proxy） |

> ⚠️ 修正历史：早期笔记写「upm.ko 做 SMBus/串行通信 + InfoLITHIUM 加密认证」是**错的**。
> upm.ko 里没有任何 SMBus/InfoLITHIUM/加密字符串（全固件 grep 的 SMBus 命中是匹配到别的词，误报）。

---

## 2. 关键文件与基址

| 文件 | 路径（相对 `firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/`） | 说明 |
|---|---|---|
| upm.ko | `nflasha15_unpacked/kmod/upm.ko` | AArch64 relocatable，VMA=0；未 strip，符号完整 |
| cpapp-b.bin | `nflasha8_unpacked/cpapp-b.bin` | ARM32 Thumb-2；**代码区 file offset = VA**，**数据区 VA = file offset + 0x108000** |

可逆工具：`<PYTHON3_WITH_CAPSTONE>`（带 capstone）+ 系统 objdump。

---

## 3. 关键地址表

### 3.1 upm.ko（AArch64）

| 地址 | 符号 / 作用 |
|---|---|
| `0x16810` | `k_upm_dump_front_batt_auth`（printk 调试 dump，认证结构 + 枚举字符串在此定义） |
| `0x2d700` | `upm_senser_ib_auth`（In-Battery 认证 getter，读 `.bss+0x1770 + (slot-1)*4 + 0xb5`） |
| `0x2d1b8` / `0x2d438` / `0x2d228` / `0x2d298` | `ib_connect` / `ib_type` / `ib_code` / `ib_info` getter |
| `0x2db18` / `0x2dbc0` | `batt_level_set_dummy`（未认证→假电量）/ `certif`（认证→真电量）；`dev_cmd`(0xbaf8) 的跳表 case |
| `0x285e8` | `k_upm_snd_cp_comm`：**只发送** CP comm（msg 通道 `0x80920022`，osal_valloc_msg → memcpy → osal_snd_msg），不带解析 |
| `0x283e8` | CP comm 任务（发送侧，经 `upm_notify_wrapper_async`(0x9092083f) 转发） |
| `0x28778`(objdump 标签) / `0x287a0` | `k_upm_snd_cp_comm_c3p` 尾部：默认值初始化，写 `.bss+0x1770` 的 +0x28~+0xe2 |
| `0x1bff0` `0x1c058` `0x1c0b8` `0x1c0f8` `0x1c118` `0x1c150` | **默认值初始化函数族**（写 rsrc 认证字段 +0x8a/+0x8e/+0x92；0x1c150 写 `+0xb5` 处 0x3ff） |
| file `0x71760` | framework init data 表：每项 0x18 字节 `{key u64, 函数指针 u64, 字段偏移 u64}`，偏移 0x290→0x388 步进 ~8 |
| `.bss+0x1770` | 电池缓存结构（67 处重定位引用；槽数组 +0x28 起步进 0x14；认证字节数组 +0xb5/+0xb9/+0xbd 步进 4） |
| rodata `+0x19b8` `+0x2428`~`+0x24a0` | 认证/连接/数据状态字符串标签区 |

### 3.2 cpapp-b.bin（ARM32 Thumb-2）

| 地址（file = VA，代码区） | 作用 |
|---|---|
| file `0xac0ef8` | **发送表** `{名字指针 VA, msg_id, 参数}`×12B |
| file `0xac1490` | **接收表**；`BattCheck_Rcv`=0x03020102 param 0x2（@0xac149c/0xac14a4）、`BattCheckInfo_Rcv`=0x03020103 param 0x4（@0xac14a8/0xac14b0） |
| file `0xcb4afa` | `BattCheck_Rcv` 名字字符串（VA `0x00dbcafa`） |
| file `0xcb4b08` | `BattCheckInfo_Rcv` 名字字符串（VA `0x00dbcb08`） |
| `0x8a1c60` | **BatteryInfo 消息处理大函数**（判定逻辑所在，见 §6） |
| `0x8a203c` | 相邻第二个处理函数（ACV / 检测状态，写 `[r8,#0x502/#0x503]`、`[fp,#0x55]` 标志） |
| file `0xb08458` | BatteryInfo vtable（方法指针 0x799xxx 汇聚进 0x8a1c60 内部） |
| file `0x133c1c` 区域 | i2c 日志字符串 `CC: IR_i2c_read_snd_err / rcv_err / write_err …`（VA=file+0x108000）——电池 I2C 读写的旁证 |

> 说明：0x8a1c60 内部**没有**电池消息 ID 常量（0x03020102 等），它是被消息分发器
> （按注册表 msg_id 查表）间接调用的 handler；vtable 多个方法入口指向其内部不同偏移
> （共享代码 + switch 风格，典型 C++ 消息服务写法）。

---

## 4. CP ↔ 主 CPU 的电池 IPC 消息 ID

| 消息 | ID | 方向 |
|---|---|---|
| `BATT_AUTH_Snd` | 0x03000089 | CP→主CPU（认证结果） |
| `BATT_STATE1/2/3_Snd` | 0x0302008a / 8b / 8c | CP→主CPU（3 个电池槽状态） |
| `BATT_TYPE1/2_Snd` | 0x0300008d / 8e | CP→主CPU（2 个电池类型） |
| `ACV_BATT_Snd` | 0x03000088 | CP→主CPU（AC/电池判定） |
| `BattCheck_Rcv` | 0x03020102 | 主CPU→CP（请求检查电池） |
| `BattCheckInfo_Rcv` | 0x03020103 | 主CPU→CP（请求电池信息） |

注册表：file `0xac0ef8`（发送表）/ `0xac1490`（接收表）。

---

## 5. 认证状态结构 + 枚举语义

每个电池槽的认证结构 4 字节 `{battery_id, connect_state, data_state, authentication}`
（来源：`k_upm_dump_front_batt_auth` 的 printk 格式串）：

| 字段 | 枚举值 |
|---|---|
| `authentication`（认证） | `0=OK`、`1=NG`、`2=UNKNOWN` |
| `data_state`（数据有效） | `0=UNKNOWN`、`1=OK`、`2=RENEWAL` |
| `connect_state`（芯片连接） | `0=UNKNOWN`、`1=ACTIVE`、`2=INACTIVE`、`3=NON_CONNECT` |

upm.ko 里其余认证枚举（字符串证据）：

| 前缀 | 含义 | 关键值 |
|---|---|---|
| `BA_AUTHENTICATION` | 电池认证 | `OK` / `NG` |
| `BA_CONNECT_STATE` | 认证芯片连接 | `ACTIVE`/`INACTIVE`/`NON_CONNECT`/`UNKNOWN` |
| `BA_DATA_STATE` | 认证数据 | `OK`/`RENEWAL`/`UNKNOWN` |
| `BL_CERTIFICATION_STATUS` | 电池证书/许可 | `OK`/`NG`/`UNKNOWN` |
| `BS_CERTIFICATION_STATE` | 电池状态认证 | `OK`/`NG` |
| `BS_OVER_VOLTAGE`/`BS_OVER_CURRENT` | 过压/过流保护 | `OK`/`NG` |
| `BT_BATT_FLAG_BATT_TYPE` | 电池类型标志 | `H`/`L`/`OTHER` |
| `BT_BATT_FLAG_BATT_SAFE` | 电池安全 | `OK`/`UNKNOWN` |
| `BT_BATT_FLAG_IB_EN` | In-Battery 使能 | `OK`/`NG` |
| `BT_INFO` | 是否有 Info 芯片 | `YES`/`NO` |
| `BT_CODE_*` | 电池型号代码 | `NP_BN1`/`NP_BG1`/`NP_BN3`/`NOCOM_BN`/`NOCOM_BX`/`DC_PLATE` |

关键函数：`upm_senser_ib_auth`（In-Battery 认证）、`upm_senser_batt_level_set_certif`
（认证电池→读真实电量）、`upm_senser_batt_level_set_dummy`（未认证电池→dummy 电量）、
`k_upm_dump_front_batt_auth` / `k_upm_dump_front_batt_type`。

---

## 6. 认证字段的写入路径：默认值 vs CP 应答

### 6.1 唯一直接写认证字节区的代码 = 默认值初始化

- 函数族 `0x1bff0/0x1c058/0x1c0b8/0x1c0f8/0x1c118/0x1c150`，通过 **framework init data 表**
  （file `0x71760`，每项 0x18B `{key, fn, 字段偏移}`）注册；写死「无电池」默认值：
  `authentication=NG`、`data_state=RENEWAL`、`connect_state=NON_CONNECT`，以及 `+0xb5` 处 0x3ff。
- 另一默认值函数 `0x287a0`（写 `.bss+0x1770` +0x28~+0xe2）：3 槽循环填 1，+0xc0=0x3e8(1000)，
  +0xc7~+0xdd=0x3ff(1023)，+0xe2=-1。
- **全模块搜 `+0xb5/+0xb9/+0xbd` 写操作（strb）——除了默认值函数没有任何命中。**
  （`upm_senser_ib_auth` 0x2d728 是 `ldrb` 读取，不是写。）

### 6.2 推论：真实值 = CP 应答整块结构拷贝

`k_upm_snd_cp_comm`（0x285e8）只负责发送（`osal_valloc_msg → memcpy → osal_snd_msg`，
通道 `0x80920022`），不带解析。真实认证值不是 upm.ko 用固定偏移写进去的，而是
**CP 应答回来时整块结构拷贝**（memcpy/变址循环）灌入 `.bss+0x1770` 缓存，
getter 再按 `槽×4+0xb5` 读。判定逻辑本体在 CP 固件。

---

## 7. CP 固件侧：BatteryInfo 处理函数 0x8a1c60（判定代码）

- vtable 方法入口（0x799e21/0x799d69/…）汇聚到**一个大处理函数 `0x8a1c60`**
  （prologue：`push {r4-r7,lr}; push.w {r8,sb,sl,fp}; sub sp,#0x84`）。
- 函数内有**判定代码**（0x8a1df8-0x8a1e10）：

```asm
ldr r0, [r4, #4]      ; 读状态/配置结构
ldr r0, [r0, #0x18]   ; status 字段
cmp r0, #1
movne r1, #0          ; r1 = (status==1)
strb r1, [r5, #0x8a]  ; → 电池结构标志 +0x8a
cmp r0, #2
moveq r1, #1          ; r1 = (status==2)
strb r1, [r5, #0x8b]  ; → +0x8b
```

即从硬件状态读一个 status，`==1` / `==2` 分别置两个标志位——这就是
connect/认证判定的**最底层证据：纯数值比较，无密码学运算**。

- 函数同时做大量字段搬运：`blx 0x45dd74`（memcpy，长度 0x13/0x90/0x2e0/0x58/0x1f4/0x15c），
  把电池数据（电压/温度/容量等）拷入消息结构 + 拷出硬件状态。
- 0x8a203c 是相邻第二个处理函数（ACV/检测状态，写 `[r8,#0x502/#0x503]`、`[fp,#0x55]` 标志）。
- i2c 日志字符串（file 0x133c1c 区域，`CC: IR_i2c_read_snd_err` 等）佐证 CP 确实通过
  I2C 直连电池芯片。

---

## 8. 认证为什么不是密码学挑战-响应

1. `upm.ko` 与 `cpapp-b.bin` **均没有** SHA/AES/HMAC/S-box/密钥表/加密库字符串；
   upm.ko 也不调用任何 crypto 内核符号。
2. 找到的最底层判定是数值比较（§7），没有密钥交换/随机数/挑战应答痕迹。
3. 最可能的真实机制是**数据级校验**：CP 读电池芯片是否存在（connect_state）、
   数据段是否有效（data_state）、型号/ID/标志位是否合格（authentication）→ 结果发 upm.ko。
   （也不排除电池芯片内部自行完成密钥运算、相机只转发——但固件里无痕迹可证。）

---

## 9. appFw.so 里的消费与事件链

- 枚举 `ATTACHED_BATTERY_TYPE`：`NONE(0)` / `SONY_INFO(1)` / `SONY(2)` / `OTHER(3)`。
- 扩展枚举 `BATTERY_TYPE_*`：`DC_IN`/`COIN_BATTERY`/`SONY_INFO_EXT`/`SONY_EXT`/`OTHER_EXT`/`DC_IN_EXT`。
- 函数：`is_attached_unsupported_battery`、`start_timer_by_attached_unsupported_battery`。
- 事件：`MODEL_ATTACHED_UNSUPPORTED_BATTERY`(0x034c)、
  `MODEL_UNSUPPORTED_BATTERY_TIMER_EXPIRED`(0x0350)、
  `INFRA_NOTIFY_UNSUPPORTED_BATTERY_TIMER_EXPIRED`(notify 0x227)。
- 状态：`VAL_battery_status_BATTERY_STATUS_UNKNOWN/NORMAL/INVALID`。

**完整事件链**：
```
CP 读电池 → upm.ko 缓存 → appFw 算 attached_battery_type
  → 若 OTHER：触发警告事件 + 启动计时器
    → 计时器到期发 MODEL/INFRA 通知（警告 + 功能限制）
```

---

## 10. 对「第三方电池 / 破解验证」的意义

1. 电池识别/认证的判定在 **CP 协处理器固件 `cpapp-b.bin`** + 电池内芯片之间；
   **改 appFw.so 只能改 UI 表现**（隐藏警告），改不了识别本身与电量读取。
2. 未认证电池走 `upm_senser_batt_level_set_dummy`（电量是**假值**）——这是第三方电池
   「电量显示不准/不显示」的根因；`is_attached_unsupported_battery` 触发警告 + 计时器。
3. 认证不是固件里的密码学算法（无 AES/SHA/密钥表）。想绕过的可行面：
   - 改 `cpapp-b.bin`（协处理器固件 + 重签名 + 重新打包）；
   - 或向 CP 伪造 `BattCheck` 应答。
   - 两者均**超出当前只读研究范围**，且会影响真电池的过压/过流/充电安全判断。

---

## 11. 复现方法（怎么重新跑出这些结论）

前置：`<PYTHON3_WITH_CAPSTONE>`（带 capstone）+ objdump。

1. **upm.ko 反汇编**：`objdump -dr kmod/upm.ko > upm.dis`；
   定位符号用 `nm -n kmod/upm.ko | grep -iE "batt|auth"`。
2. **认证 getter**：看 `upm_senser_ib_auth`(0x2d700)，确认读 `.bss+0x1770+(slot-1)*4+0xb5`。
3. **默认值初始化**：在 dis 里搜 `#0xb5]`/`#0xb9]`/`#0xbd]` 的 strb（只有默认值函数命中）；
   init data 表在 file 0x71760（每项 0x18B `{key, fn, 字段偏移}`）。
4. **CP 消息表**：解析 cpapp-b.bin file 0xac0ef8/0xac1490 的 12B 项 `{名字VA, msg_id, 参数}`。
5. **判定函数**：capstone Thumb 反汇编 0x8a1c60（注意代码区 VA=file offset）；
   判定段在 0x8a1df8-0x8a1e10。
6. **枚举语义**：`k_upm_dump_front_batt_auth`(0x16810) 的 printk 格式串 / rodata 字符串。

---

## 12. 未决问题 / 下一步

- [ ] 追 0x8a1c60 的调用者：从消息分发器反查它具体响应哪个消息
      （`BattCheck_Rcv`? `BATT_STATE*`?），把「判定 → 消息 → upm.ko → appFw」链彻底闭环。
- [ ] 定位 CP 侧 I2C 电池芯片驱动的具体寄存器语义（哪些 I2C 地址/寄存器被读）。
- [ ] 真机验证（需 Windows+Zadig 接管 USB；macOS IOKit 会阻止 USB claim）——当前不进行。

---

## 13. 参考

- 主日志：`notes/findings-2026-12-02.md` 第 445 行起（电池章节，含更细的反汇编片段）。
- 固件解包：`firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/`
  `nflasha15_unpacked/`（appFw.so、upm.ko）与 `nflasha8_unpacked/`（cpapp-b.bin）。
- 版本说明：用户机身固件为 Ver. 4.0，本分析基于 **5.01**。
