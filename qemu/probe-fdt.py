#!/usr/bin/env python3
"""QMP probe: read A7S3 kernel __fdt_pointer and the DTB it points at."""
import socket, subprocess, time, json, os, sys, struct

QEMU = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'build', 'qemu-system-aarch64')
KERNEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'firmware', 'a7s3', 'unpacked', 'firmware.tar_unpacked', '0700_part_image', 'dev', 'nflasha3_unpacked', 'vmlinux.bin')
INITRD = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'minimal-initrd', 'initrd.cpio')
SOCK = '/tmp/a7s3-qmp.sock'
CMD = ("console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init init=/init nokaslr "
       "ignore_loglevel loglevel=8 panic=-1 initcall_debug "
       "initcall_blacklist=__boottime___udif_init_udif_hwtimer,__boottime___udif_init_udif_wdt,"
       "__boottime___udif_init_udif_fusb_otg,__boottime___udif_init_udif_pcie,"
       "__boottime___udif_init_udif_ddrc,__boottime___udif_init_pcidma,__boottime_sony_usb_init")

def main():
    try:
        os.unlink(SOCK)
    except OSError:
        pass
    env = os.environ.copy()
    env['FX3_VM_HIGH_DDR'] = '1'
    env['FX3_VM_ESRAM_RAM'] = '1'
    args = [QEMU, '-machine', 'virt,gic-version=2,secure=off', '-accel', 'tcg',
            '-cpu', 'cortex-a35', '-smp', '1', '-m', '2048', '-display', 'none',
            '-nodefaults', '-nic', 'none', '-no-reboot', '-monitor', 'none',
            '-serial', 'file:/tmp/a7s3-probe-serial.log',
            '-qmp', 'unix:' + SOCK + ',server=on,wait=off', '-S',
            '-kernel', KERNEL, '-initrd', INITRD, '-append', CMD]
    p = subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            if os.path.exists(SOCK) or p.poll() is not None:
                break
            time.sleep(0.05)
        if p.poll() is not None:
            print('QEMU exited early'); return
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(8)
        s.connect(SOCK)
        f = s.makefile('rb')
        f.readline()
        state = {'seq': 0}
        def qmp(cmd, a=None):
            state['seq'] += 1
            req = {'execute': cmd, 'id': state['seq']}
            if a is not None:
                req['arguments'] = a
            s.sendall((json.dumps(req) + '\n').encode())
            while True:
                raw = f.readline()
                r = json.loads(raw)
                if r.get('id') == state['seq']:
                    return r
        qmp('qmp_capabilities')
        qmp('cont')
        time.sleep(6)
        qmp('stop')
        def read_va(va, n, tag):
            qmp('human-monitor-command', {'command-line': f'memsave {va} {n} "/tmp/a7s3-{tag}.bin"'})
            return open(f'/tmp/a7s3-{tag}.bin', 'rb').read()
        print('=== __fdt_pointer @ 0xffffff800865bea8 ===')
        fp = read_va(0xffffff800865bea8, 8, 'fdtptr')
        dt_phys = struct.unpack('<Q', fp)[0]
        print(f'  __fdt_pointer bytes={fp.hex()}  dt_phys={dt_phys:#x}')
        print('=== DTB header @ dt_phys ===')
        d = read_va(dt_phys, 16, 'dtb')
        magic, totalsize = struct.unpack('>II', d[:8])
        print(f'  magic={magic:#x} (expect 0xd00dfeed)  totalsize={totalsize:#x} (2MB={0x200000:#x})')
        print('  first16=' + d.hex())
        qmp('quit')
    finally:
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
    print('done')

main()
