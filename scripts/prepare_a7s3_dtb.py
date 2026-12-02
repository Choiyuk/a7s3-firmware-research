#!/usr/bin/env python3
"""Build the A7S3 minimal research DTB from the QEMU auto-generated virt DTB.

Mirrors the FX3 lab's pipeline (prepare_virt_dtb.py + add_gicd_iomap.py) in one
self-contained step:
  1. rewrite /chosen: bootargs, linux,initrd-start/end, stdout-path
  2. add a GIC distributor iomap node so the Sony kernel's hardcoded
     VA 0xfffffffff13a1000 resolves to the QEMU virt GICD at phys 0x08000000.

Usage: prepare_a7s3_dtb.py <auto.dtb> <out.dtb> <initrd-path>
"""
import struct, sys
from pathlib import Path

BOOTARGS = ("console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init init=/init "
            "nokaslr ignore_loglevel loglevel=8 panic=-1 initcall_debug "
            "initcall_blacklist=__boottime___udif_init_udif_hwtimer,"
            "__boottime___udif_init_udif_wdt,__boottime___udif_init_udif_fusb_otg,"
            "__boottime___udif_init_udif_pcie,__boottime___udif_init_udif_ddrc,"
            "__boottime___udif_init_pcidma,__boottime_sony_usb_init")
INITRD_START = 0x408000000
STDOUT_PATH = "/pl011@9000000"


def parse(b):
    magic, total, os_, ostr, om, ver, last, cpu, ss, sz = struct.unpack_from('>10I', b)
    assert magic == 0xd00dfeed and total <= len(b) <= 2 * 1024 * 1024
    strings = b[ostr:ostr + ss]
    o = os_
    stack, root, nodes = [], None, 0
    while o < os_ + sz:
        tag = struct.unpack_from('>I', b, o)[0]; o += 4
        if tag == 1:
            z = b.index(b'\0', o, os_ + sz)
            name = b[o:z].decode(); o = (z + 4) & ~3
            node = {'name': name, 'items': []}; nodes += 1
            if stack:
                stack[-1]['items'].append(('node', node))
            else:
                root = node
            stack.append(node)
        elif tag == 2:
            stack.pop()
        elif tag == 3:
            ln, no = struct.unpack_from('>II', b, o); o += 8
            name = strings[no:strings.index(b'\0', no)].decode()
            v = b[o:o + ln]; o = (o + ln + 3) & ~3
            stack[-1]['items'].append(('prop', (name, v)))
        elif tag == 4:
            pass
        elif tag == 9:
            break
        else:
            raise ValueError('unknown FDT token %#x' % tag)
    assert root is not None
    o = om
    while True:
        a, s = struct.unpack_from('>QQ', b, o); o += 16
        if a == s == 0:
            break
    return root, b[om:o], {'version': ver, 'last_comp_version': last,
                           'boot_cpuid_phys': cpu, 'nodes': nodes}


def encode(root, reserve, meta):
    names, strings, out = {}, bytearray(), bytearray()
    def word(v): out.extend(struct.pack('>I', v))
    def pad(): out.extend(b'\0' * ((-len(out)) % 4))
    def node(n):
        word(1); out.extend(n['name'].encode() + b'\0'); pad()
        for kind, item in n['items']:
            if kind == 'node':
                node(item)
            else:
                name, v = item
                if name not in names:
                    names[name] = len(strings); strings.extend(name.encode() + b'\0')
                word(3); word(len(v)); word(names[name]); out.extend(v); pad()
        word(2)
    node(root); word(9)
    om = 40
    os_ = om + len(reserve)
    ostr = os_ + len(out)
    total = ostr + len(strings)
    h = struct.pack('>10I', 0xd00dfeed, total, os_, ostr, om, meta['version'],
                    meta['last_comp_version'], meta['boot_cpuid_phys'],
                    len(strings), len(out))
    return h + reserve + out + strings


def set_chosen(root, initrd_size):
    chosen = next((it for k, it in root['items'] if k == 'node' and it['name'] == 'chosen'), None)
    if chosen is None:
        chosen = {'name': 'chosen', 'items': []}
        root['items'].append(('node', chosen))
    rep = {
        'bootargs': BOOTARGS.encode() + b'\0',
        'linux,initrd-start': struct.pack('>Q', INITRD_START),
        'linux,initrd-end': struct.pack('>Q', INITRD_START + initrd_size),
        'stdout-path': STDOUT_PATH.encode() + b'\0',
    }
    chosen['items'] = [(k, it) for k, it in chosen['items']
                       if not (k == 'prop' and it[0] in rep)]
    chosen['items'].extend(('prop', (k, v)) for k, v in rep.items())


def add_iomap(root):
    name = 'a7s3-qemu-gicd-fixed-va'
    props = {
        'device_type': b'iomap\0',
        'phys': struct.pack('>Q', 0x08000000),
        'virt': struct.pack('>Q', 0xfffffffff13a1000),
        'size': struct.pack('>Q', 0x1000),
        'memtype': struct.pack('>I', 1),
    }
    root['items'].append(('node', {'name': name,
                                   'items': [('prop', (k, v)) for k, v in props.items()]}))


def main():
    src = Path(sys.argv[1]); dst = Path(sys.argv[2])
    initrd = Path(sys.argv[3])
    initrd_size = initrd.stat().st_size
    b = src.read_bytes()
    root, reserve, meta = parse(b)
    set_chosen(root, initrd_size)
    add_iomap(root)
    out = encode(root, reserve, meta)
    # self-check: reparse
    r2, reserve2, m2 = parse(out)
    assert reserve == reserve2
    dst.write_bytes(out)
    print('input :', src, len(b), 'bytes')
    print('output:', dst, len(out), 'bytes')
    print('initrd: start=0x%x end=0x%x' % (INITRD_START, INITRD_START + initrd_size))
    print('nodes : %d -> %d' % (meta['nodes'], m2['nodes']))


if __name__ == '__main__':
    main()
