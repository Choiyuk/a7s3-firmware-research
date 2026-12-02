# 上游项目与资料来源

## 已克隆到 tools/ 的仓库

| 仓库 | 用途 | 关键内容 |
|---|---|---|
| `DavidBuchanan314/fwtool.py` (a7iv 分支) | 固件解包 | 支持 CXD90057 / `CXD90057_k8` crypter；解出 `nflasha3/7/8/15` 分区 |
| `leogenot/sony-a7iv-feature-research` | **核心对比工具** | `feature_manager_matrix.py`（产品类矩阵）、`appfw_elf.py`（名字记录/重定位）、`bkid_inventory.py`（BKID 属性映射）、`docs/PRODUCT_CLASS.md` |
| `ma1co/Sony-PMCA-RE` | 服务模式备份 | 只读备份、服务 shell（本路线只用到只读） |
| `dzxpert/A7SIII-AF` | A7S3 协处理器逆向范例 | 从 5.01 的 `cpapp-b.elf` 逆向出 12 个函数，证明 A7S3 固件可解析 |
| `ArcaneLantern/a7siii-open-gate-test` | A7S3 RAM 补丁 + 只读检查 | `s3read_v9` 只读预检、25 个协处理器位点、MP4 头修改、速度限制警告 |
| `chocotan/a7c2-qemu` | 模拟器模板 | 跑原厂 ARM64 内核 + `appFw.so`，`overwrite/` 机制替换 `.so`，AP+CP 双芯片软件模型 |

## 在线参考（未克隆）

- `Rem021/sony-fx3-fx6-lab` — FX3/FX6 的 QEMU + 菜单工具，真机持久化刷写硬锁 NO-GO；FX6 菜单在 FX3 虚拟机上跑通过。
- `QAQLeonard/a7c2-tools` — A7C II 2.01 卡刷 CFW，公钥授信/恢复流程的参考。
- `Hearts-Ace/sony-a7r5-custom-firmware` — A7R V 4.73 CFW，签名与色彩研究。
- `Robert/robinshie Sony_A7M3` — A7M3 的 QEMU 菜单模拟与 FL 外观实现参考。

## 关键文档链接

- 产品类分析: https://github.com/leogenot/sony-a7iv-feature-research/blob/main/docs/PRODUCT_CLASS.md
- 固件提取: https://github.com/leogenot/sony-a7iv-feature-research/blob/main/docs/FIRMWARE_EXTRACTION.md
- 属性映射证据: https://github.com/leogenot/sony-a7iv-feature-research/blob/main/docs/RESEARCH_EVIDENCE.md
- A7S3 Open Gate 警告: https://github.com/ArcaneLantern/a7siii-open-gate-test

## 重要更正（来自上游文档）

- A7 IV 是 `PRODUCT_MODEL_LS`，**不是** `LAX`。早期资料说 LAX 的是错的。
- `PRODUCT_MODEL_ALCIN_UUD` 是 FX3 类，使用 `IMX510`（与 A7S III 同传感器）。
- 数字 ID 碰撞不能作为属性映射证据；必须用名字记录 + 重定位 + 构造函数确认。
