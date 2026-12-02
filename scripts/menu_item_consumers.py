#!/usr/bin/env python3
"""
分析 appFw.so 里 menu_item getter (0x17f8030) 的调用点，精确追踪返回值 w0 的
第一次使用（比较/范围判断），避免把后续指令的地址运算误判为菜单目录比较。

纯离线，只读 appFw.so。

用法:
    python3 scripts/menu_item_consumers.py [appFw.so] [getter_va]
"""
import sys
from collections import defaultdict
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
from capstone.arm64_const import ARM64_REG_W0, ARM64_REG_X0

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools/sony-a7iv-feature-research/scripts"))
from appfw_elf import AppElf  # noqa: E402

GETTER = 0x17F8030


def reg_is(wreg, operand_reg):
    # 追踪 w0 与派生寄存器
    return operand_reg in (ARM64_REG_W0, ARM64_REG_X0, wreg)


def main():
    appfw = Path(sys.argv[1]) if len(sys.argv) > 1 else (
        Path(__file__).resolve().parent.parent
        / "firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha15_unpacked/lib/appFw.so"
    )
    getter = int(sys.argv[2], 0) if len(sys.argv) > 2 else GETTER

    elf = AppElf(appfw)
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True

    callers = sorted(elf.callers(getter))
    print(f"menu_item getter 0x{getter:x} 调用点: {len(callers)} 处\n")

    base, blob = elf.text
    by_imm = defaultdict(list)

    for pc in callers:
        off = pc - base
        code = blob[off + 4 : off + 4 + 8 * 4]  # bl 之后的 8 条指令
        insns = list(md.disasm(code, pc + 4))
        track = ARM64_REG_W0   # 当前承载 menu_item 值的寄存器（w 视角）
        summary = []
        for ins in insns:
            m, ops = ins.mnemonic, ins.operands
            reads_track = any(op.type == 1 and reg_is(track, op.reg) for op in ops)
            # mov 复制：wN, w0  -> 更新 track
            if m in ("mov", "uxtb", "sxtb", "uxth", "sxth", "uxtw", "sxtw") and ops and ops[0].type == 1 and ops[1].type == 1 and reg_is(track, ops[1].reg):
                track = ops[0].reg
                summary.append(f"{m} {ins.op_str}")
                continue
            if m in ("cmp", "cmn", "cbz", "cbnz", "subs", "adds") and reads_track:
                imm = next((op.imm for op in ops if op.type == 2), None)
                summary.append(f"{m} {ins.op_str}")
                if imm is not None and imm < 0x100:
                    by_imm[imm].append(pc)
                break
            # sub w0, w0, #imm （范围判断的前半）
            if m == "sub" and ops and ops[0].type == 1 and ops[1].type == 1 and reg_is(track, ops[1].reg):
                imm = next((op.imm for op in ops if op.type == 2), None)
                if imm is not None and imm < 0x100:
                    summary.append(f"sub {ins.op_str}  (范围基址)")
                    by_imm[imm].append(pc)
                break
            # add w0, w0, #imm —— 可能是缩放，记录但不当作枚举
            if m == "add" and ops and ops[0].type == 1 and ops[1].type == 1 and reg_is(track, ops[1].reg):
                imm = next((op.imm for op in ops if op.type == 2), None)
                if imm is not None and imm < 0x100:
                    summary.append(f"add {ins.op_str}")
                break
            # 其它读 track 的指令：索引访存等
            if reads_track:
                summary.append(f"{m} {ins.op_str}")
                break
        # 打印（可选：只打印摘要）

    # 只输出 cmp 类（真正的枚举比较）
    print("=== 菜单目录枚举比较 (menu_item == X) ===")
    for imm in sorted(by_imm):
        sites = sorted(set(by_imm[imm]))
        print(f"  == {imm:2d} (0x{imm:02x}): {len(sites)} 处 -> " + " ".join(f"0x{p:x}" for p in sites))


if __name__ == "__main__":
    main()
