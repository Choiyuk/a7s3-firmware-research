#!/usr/bin/env python3
"""
对一组 menu_item 调用点，反汇编其所在函数窗口，并把 ADRP+ADD/LDR 引用的
.rodata 字符串解析出来，用于给每个门控点命名（它到底管哪个菜单/功能）。

纯离线，只读 appFw.so。

用法:
    python3 scripts/annotate_menuitem_sites.py 0x16dcc54 0x1be2638 ...
"""
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools/sony-a7iv-feature-research/scripts"))
from appfw_elf import AppElf  # noqa: E402


def resolve_adrp(ins, pc):
    """解析 adrp 目标页；返回 (page, rd)。"""
    import struct
    raw = struct.unpack("<I", ins.bytes)[0]
    immlo = (raw >> 29) & 3
    immhi = (raw >> 5) & 0x7FFFF
    imm = (immhi << 2) | immlo
    if imm & (1 << 20):
        imm -= 1 << 21
    page = (pc & ~0xFFF) + (imm << 12)
    rd = raw & 31
    return page, rd


def main():
    appfw = Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("0x") else (
        Path(__file__).resolve().parent.parent
        / "firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha15_unpacked/lib/appFw.so"
    )
    sites = [int(a, 0) for a in sys.argv[1:] if a.startswith("0x")]
    if not sites:
        print("用法: 提供十六进制地址列表")
        return

    elf = AppElf(appfw)
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    base, blob = elf.text

    for site in sites:
        # 反汇编窗口：站点前 0x20 到后 0x80
        start = site - 0x20
        length = 0xA0
        code = blob[start - base : start - base + length]
        print(f"\n===== 0x{site:x} =====")
        pending = {}  # rd -> page
        for ins in md.disasm(code, start):
            pc = ins.address
            mn, ops = ins.mnemonic, ins.operands
            annot = ""
            if mn == "adrp":
                page, rd = resolve_adrp(ins, pc)
                pending[rd] = page
            elif mn in ("add", "ldr", "ldrb", "ldrh", "adr"):
                # 找 rd 在 pending 里，且带立即数
                if ops and ops[0].type == 1:
                    rd = ops[0].reg
                    imm = next((op.imm for op in ops if op.type == 2), None)
                    if rd in pending and imm is not None:
                        va = pending[rd] + imm
                        try:
                            s = elf.cstr(va, 60)
                            if all(32 <= ord(c) < 127 or c in "\t" for c in s) and len(s) > 2:
                                annot = f"  ; \"{s}\" @0x{va:x}"
                        except Exception:
                            pass
            line = f"  {pc:08x}: {mn:8s} {ins.op_str}"
            if annot:
                line += annot
            print(line)
            if pc >= site + 0x50:
                break


if __name__ == "__main__":
    main()
