#!/usr/bin/env python3
"""Minimal Flattened Device Tree (FDT/DTB) inspector.
Usage: python3 fdt_dump.py <file.dtb> [--all]
Prints the top-level nodes, the memory node reg, chosen/bootargs, and
(optionally) the full tree with property addresses.
"""
import sys, struct

FDT_BEGIN_NODE = 0x1
FDT_END_NODE = 0x2
FDT_PROP = 0x3
FDT_NOP = 0x4
FDT_END = 0x9

def u32(b, off):
    return struct.unpack_from(">I", b, off)[0]

def u64(b, off):
    return struct.unpack_from(">Q", b, off)[0]

def parse(path):
    b = open(path, "rb").read()
    magic, totalsize, off_struct, off_strings, off_rsvmap, ver, lcv, bootcpu, sz_strings, sz_struct = struct.unpack_from(">10I", b, 0)
    assert magic == 0xd00dfeed, f"bad magic {magic:#x}"
    strings = b[off_strings:off_strings + sz_strings]
    def s_at(off):
        end = strings.index(b"\x00", off)
        return strings[off:end].decode("utf-8", "replace")

    nodes = []  # stack of (name, props)
    root = None
    o = off_struct
    def walk(o, depth, parent_name):
        # returns (offset, parsed children)
        pass
    # iterative walk
    stack = []
    tree = {}
    cur = {"name": "/", "props": [], "children": []}
    path_stack = [cur]
    o = off_struct
    while o < off_struct + sz_struct:
        tok = u32(b, o); o += 4
        if tok == FDT_BEGIN_NODE:
            end = b.index(b"\x00", o)
            name = b[o:end].decode("utf-8", "replace")
            o = (end + 4) & ~3
            node = {"name": name, "props": [], "children": []}
            path_stack[-1]["children"].append(node)
            path_stack.append(node)
        elif tok == FDT_END_NODE:
            path_stack.pop()
        elif tok == FDT_PROP:
            ln = u32(b, o); o += 4
            nameoff = u32(b, o); o += 4
            name = s_at(nameoff)
            val = b[o:o + ln]; o += ln
            o = (o + 3) & ~3
            path_stack[-1]["props"].append((name, val))
        elif tok == FDT_NOP:
            pass
        elif tok == FDT_END:
            break
        else:
            raise RuntimeError(f"unknown token {tok:#x} @ {o-4}")
    return {"magic": magic, "totalsize": totalsize, "tree": cur}

def fmt_mem(val):
    if len(val) == 16:
        return f"addr=0x{u64(val,0):x} size=0x{u64(val,8):x}"
    if len(val) == 8:
        return f"addr=0x{u32(val,0):x} size=0x{u32(val,4):x}"
    return val.hex()

def find(node, name):
    if node["name"] == name:
        return node
    for c in node["children"]:
        r = find(c, name)
        if r: return r
    return None

def walk(node, depth=0, all_nodes=False):
    nm = node["name"] or "/"
    if all_nodes or depth <= 2:
        print("  " * depth + nm)
        for (k, v) in node["props"]:
            if k in ("reg", "phys", "size"):
                print("  " * (depth+1) + f"{k} = {fmt_mem(v)}")
            elif k in ("bootargs", "compatible", "device_type", "model", "stdout-path", "status", "interrupts"):
                txt = v.rstrip(b"\x00").decode("utf-8", "replace")
                print("  " * (depth+1) + f"{k} = {txt}")
            elif all_nodes:
                print("  " * (depth+1) + f"{k} = {v.hex() if len(v)<40 else v[:40].hex()+'...'}")
    for c in node["children"]:
        walk(c, depth+1, all_nodes)

def main():
    p = sys.argv[1]
    all_nodes = "--all" in sys.argv
    d = parse(p)
    t = d["tree"]
    print(f"FDT magic=0x{d['magic']:x} totalsize={d['totalsize']}")
    print("=" * 60)
    walk(t, 0, all_nodes)

if __name__ == "__main__":
    main()
