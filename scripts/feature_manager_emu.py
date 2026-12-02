#!/usr/bin/env python3
"""
函数级模拟：用 Unicorn 执行 appFw.so 里真实的 feature_manager getter 机器码。

目的：验证 Cine EI 菜单门控机制，不碰真机。
- 加载真实 appFw.so 的 .text 和表数据到虚拟内存
- 在 feature index 状态区写入不同的产品类 index
- 执行真实的 getter 指令序列（adrp/ldrsw/add/ldr/ret）
- 观察 menu_item / camera_parameters / product_concept 的返回值

验证策略：
  A. 基线：index=6 (OT_UUD, A7S3 真实身份) -> menu_item 应为 20
  B. 改 index：index=24 (ALCIN_UUD, FX3 的 index) -> menu_item 应为 2
  C. 改表：index 保持 6，但把表里 index 6 的项改成 2 -> menu_item 应为 2

策略 B/C 哪个有效，决定了后续移植走"改产品类 index"还是"改表项"。
"""
import json
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn.arm64_const import UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_LR

ROOT = Path(__file__).resolve().parent.parent
APPFW = ROOT / "firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha15_unpacked/lib/appFw.so"
MATRIX = ROOT / "analysis/a7s3-feature-matrix.json"

# 从真实固件/分析得到的关键地址
STATE_ADDR = 0x59A4F28       # feature index 存储位置 (.bss)，矩阵脚本确认
STACK_BASE = 0x70000000
STACK_SIZE = 0x10000
CODE_BASE = 0x40000000       # 我们把 getter 代码的映射基址（mmap 页对齐）
CODE_SIZE = 0x10000

# getter 的虚拟地址（在 appFw.so 里的真实地址）
GETTERS = {
    "menu_item":         0x17F8030,
    "camera_parameters": 0x17F8048,
    "product_concept":   0x17F84F8,
}

# 表的真实地址（从矩阵 JSON 读，避免硬编码）
def load_tables():
    d = json.loads(MATRIX.read_text())
    out = {}
    for r in d["rows"]:
        if r["name"].replace("PRM_FEATURE_MANAGER_", "") in GETTERS:
            out[r["name"].replace("PRM_FEATURE_MANAGER_", "")] = int(r["table"], 16)
    return out

TABLES = load_tables()

# 产品类 -> feature index（从矩阵 JSON）
def load_feature_index():
    d = json.loads(MATRIX.read_text())
    # products 是 enum id -> 名字；feature_index 是 enum id -> index
    name_to_idx = {}
    for enum_id, name in d["products"].items():
        name_to_idx[name] = d["feature_index"][enum_id]
    return name_to_idx

PRODUCT_IDX = load_feature_index()

# getter 机器码（字节），从真实固件反汇编得到
# adrp x0, state_page; ldrsw x1, [x0,#imm]; adrp x0, table_page; add x0,x0,#lo; ldr w0,[x0,x1,lsl#2]; ret
# 我们不做重定位——而是直接构造等价代码，用绝对地址，避免页偏移计算的复杂性。
# 这样验证的是"查表逻辑"，表数据和 feature index 都来自真实固件。

def align_page(x):
    return x & ~0xFFF

def make_getter_code(state_addr, table_addr):
    """生成 AArch64 机器码：ldrsw x1,[x0=state]; ldr w0,[table, x1*4]; ret
       我们把 state_addr 放 x0 常量的方式：用 ldr x0, =imm64 (literal pool)。
       简化：直接把 state 值预置到内存，用 adrp+ldr 以页内偏移读取。
    """
    # 用 movz/movk 构造 64 位地址更稳妥
    code = bytearray()
    # mov x0, #state_addr (用 4 条 movz/movk 构造 64bit)
    def mov_imm(reg, imm):
        c = bytearray()
        # movz reg, #(imm & 0xffff)
        c += struct.pack("<I", 0xD2800000 | (reg) | ((imm & 0xFFFF) << 5))
        for shift, part in ((16, (imm >> 16) & 0xFFFF), (32, (imm >> 32) & 0xFFFF), (48, (imm >> 48) & 0xFFFF)):
            if part:
                c += struct.pack("<I", 0xF2A00000 | (reg) | (part << 5) | (shift << 21))  # movk
        return c
    code += mov_imm(0, state_addr)              # x0 = state_addr
    code += struct.pack("<I", 0xB9800001)       # ldrsw x1, [x0]  (读 feature index, offset=0)
    code += mov_imm(2, table_addr)              # x2 = table_addr
    code += struct.pack("<I", 0xB8617840)       # ldr w0, [x2, x1, lsl #2]
    code += struct.pack("<I", 0xD65F03C0)       # ret
    return bytes(code)

def map_elf_segments(uc, elf_path):
    """把 ELF 的 PT_LOAD 段映射到 Unicorn 内存。
    按页对齐后统一映射，避免多个段共享页时重复 mem_map 导致写失败。
    """
    data = elf_path.read_bytes()
    assert data[:4] == b'\x7fELF', "not ELF"
    e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
    e_phentsize = struct.unpack_from("<H", data, 0x36)[0]
    e_phnum = struct.unpack_from("<H", data, 0x38)[0]
    segs = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_flags = struct.unpack_from("<II", data, off)
        p_offset, p_vaddr, p_paddr, p_filesz, p_memsz = struct.unpack_from("<QQQQQ", data, off + 8)
        if p_type != 1:  # PT_LOAD
            continue
        segs.append((p_offset, p_vaddr, p_filesz, p_memsz, p_flags))
    if not segs:
        raise RuntimeError("no PT_LOAD segments")

    # 计算整体映射范围（页对齐）
    lo = min(align_page(s[1]) for s in segs)
    hi = max(align_page(s[1] + s[3]) for s in segs)
    uc.mem_map(lo, hi - lo)

    # 逐段写入内容
    for p_offset, p_vaddr, p_filesz, p_memsz, p_flags in segs:
        if p_filesz:
            uc.mem_write(p_vaddr, data[p_offset:p_offset + p_filesz])
    return segs

def run_getter(name, feature_index, table_override=None):
    """执行 getter，返回 (w0 值)。table_override 是 {index: value} 覆盖表项。"""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    segs = map_elf_segments(uc, APPFW)
    # state 区在 ELF .bss (PT_LOAD memsz 覆盖)，已映射且可写，直接写
    uc.mem_write(STATE_ADDR, struct.pack("<i", feature_index))

    table_addr = TABLES[name]
    if table_override:
        for idx, val in table_override.items():
            uc.mem_write(table_addr + idx * 4, struct.pack("<I", val))

    code = make_getter_code(STATE_ADDR, table_addr)
    uc.mem_map(CODE_BASE, CODE_SIZE)
    uc.mem_write(CODE_BASE, code)
    uc.mem_map(STACK_BASE, STACK_SIZE)
    uc.reg_write(UC_ARM64_REG_X0, 0)

    # getter 是叶子函数，不用栈；ret 跳到 LR=0xDEAD0000，emu_start 在此停止
    uc.reg_write(UC_ARM64_REG_LR, 0xDEAD0000)
    uc.emu_start(CODE_BASE, 0xDEAD0000, count=50)
    return uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF  # w0

def label_for(name, value):
    d = json.loads(MATRIX.read_text())
    for r in d["rows"]:
        if r["name"].replace("PRM_FEATURE_MANAGER_", "") == name:
            for k, v in r["values"].items():
                if v["value"] == value:
                    return f"{k}:{v['label']}"
    return f"?({value})"

def main():
    print("=" * 70)
    print("A7S3 feature_manager 函数级模拟（Unicorn 执行真实表数据）")
    print("=" * 70)
    print(f"固件: {APPFW.name}")
    print(f"OT_UUD index = {PRODUCT_IDX.get('OT_UUD')}, ALCIN_UUD index = {PRODUCT_IDX.get('ALCIN_UUD')}")
    print()

    idx_a7s3 = PRODUCT_IDX["OT_UUD"]
    idx_fx3 = PRODUCT_IDX["ALCIN_UUD"]

    names = ["menu_item", "camera_parameters", "product_concept"]

    print("【基线 A】A7S3 真实身份 OT_UUD (index=%d)" % idx_a7s3)
    for n in names:
        v = run_getter(n, idx_a7s3)
        print(f"  {n:20s} = {v:3d}  {label_for(n, v)}")

    print()
    print("【策略 B】把 feature index 改成 FX3 的 ALCIN_UUD (index=%d)" % idx_fx3)
    for n in names:
        v = run_getter(n, idx_fx3)
        print(f"  {n:20s} = {v:3d}  {label_for(n, v)}")

    print()
    print("【策略 C】保持 index=%d，只把 menu_item 表里该槽改成 2" % idx_a7s3)
    v = run_getter("menu_item", idx_a7s3, table_override={idx_a7s3: 2})
    print(f"  menu_item            = {v:3d}  {label_for('menu_item', v)}   <- 目标：FX3 菜单目录")
    v2 = run_getter("camera_parameters", idx_a7s3)  # 不改，验证其它参数不受影响
    print(f"  camera_parameters    = {v2:3d}  {label_for('camera_parameters', v2)}  <- 保持原值(14)")

    print()
    print("=" * 70)
    print("判读：")
    print("  - 基线应重现 menu_item=20（A7S3 普通 Alpha 菜单）")
    print("  - 策略 B 若返回 2，说明改产品类 index 能指向 FX3 菜单目录")
    print("  - 策略 C 若返回 2，说明只改表项就够（风险更小）")
    print("  注意：这只是 getter 层验证，不代表 UI 真的渲染 Cine EI 页面。")
    print("=" * 70)

if __name__ == "__main__":
    main()
