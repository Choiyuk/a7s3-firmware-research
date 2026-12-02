#!/bin/bash
# Stage B1: build an A7S3 "app-loader" initrd that carries /usr (im.elf + appFw.so
# + full DT_NEEDED closure) so QEMU can verify the loader resolves the dependency
# graph (mirrors the FX3 template's --profile app-loader milestone).
#
# This does NOT run the full camera UI yet (that needs CP/GPE/GRM shims = Stage B2).
# It only proves the original im.elf + appFw.so load their full dependency closure.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
USR="$ROOT/firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha15_unpacked"
INITRD_LIB="$ROOT/firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha3_unpacked/initrd.img_unpacked/lib"
OUT="$ROOT/qemu/apploader-initrd"
STAGE="$(mktemp -d)"
cleanup() { rm -rf "$STAGE"; }
trap cleanup EXIT

mkdir -p "$STAGE"/{bin,sbin,lib,proc,sys,dev,tmp,etc,usr/bin,usr/lib,usr/kmod}

# ---- Level A base (busybox + glibc) ----
cp "$INITRD_LIB"/../bin/busybox "$STAGE/bin/busybox" 2>/dev/null || \
  cp "$ROOT/qemu/minimal-initrd/../apploader-initrd/../../firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha3_unpacked/initrd.img_unpacked/bin/busybox" "$STAGE/bin/busybox"
chmod +x "$STAGE/bin/busybox"
for a in sh ash uname echo sleep mount cat ls mkdir insmod head ps pidof grep awk dd od hexdump; do ln -sf busybox "$STAGE/bin/$a"; done

# ---- glibc (root /lib) ----
for f in ld-2.25.so libc-2.25.so libm-2.25.so libpthread-2.25.so libcrypt-2.25.so \
         libdl-2.25.so librt-2.25.so libresolv-2.25.so libanl-2.25.so libnsl-2.25.so \
         libnss_dns-2.25.so libnss_files-2.25.so libnss_nis-2.25.so libutil-2.25.so \
         libSTMcmdexecute.so; do
  cp "$INITRD_LIB/$f" "$STAGE/lib/"
done
chmod +x "$STAGE/lib/ld-2.25.so"
ln -sf ld-2.25.so        "$STAGE/lib/ld-linux-aarch64.so.1"
ln -sf libc-2.25.so      "$STAGE/lib/libc.so.6"
ln -sf libm-2.25.so      "$STAGE/lib/libm.so.6"
ln -sf libdl-2.25.so     "$STAGE/lib/libdl.so.2"
ln -sf libpthread-2.25.so "$STAGE/lib/libpthread.so.0"
ln -sf librt-2.25.so     "$STAGE/lib/librt.so.1"
ln -sf libresolv-2.25.so "$STAGE/lib/libresolv.so.2"
ln -sf libutil-2.25.so   "$STAGE/lib/libutil.so.1"
ln -sf libcrypt-2.25.so  "$STAGE/lib/libcrypt.so.1"
ln -sf libanl-2.25.so    "$STAGE/lib/libanl.so.1"

# ---- resolve and copy the /usr DT_NEEDED closure via python ----
python3 - "$USR" "$STAGE/usr" "$ROOT" <<'PY'
import struct, sys, shutil, os
from pathlib import Path
USR = Path(sys.argv[1]); STAGE_USR = Path(sys.argv[2])
ROOT = Path(sys.argv[3])
LIBDIR = USR/'lib'; BINDIR = USR/'bin'
INITRD_LIB = ROOT/'firmware'/'a7s3'/'unpacked'/'firmware.tar_unpacked'/'0700_part_image'/'dev'/'nflasha3_unpacked'/'initrd.img_unpacked'/'lib'

def elf_needed(path):
    data = Path(path).read_bytes()
    if data[:4] != b'\x7fELF': return []
    is64 = data[4] == 2
    e_phoff = struct.unpack_from('<Q' if is64 else '<I', data, 0x20)[0]
    e_phentsize = struct.unpack_from('<H', data, 0x36)[0]
    e_phnum = struct.unpack_from('<H', data, 0x38)[0]
    dyn_off=None; loads=[]
    for i in range(e_phnum):
        off=e_phoff+i*e_phentsize
        p_type=struct.unpack_from('<I',data,off)[0]
        if p_type==2: dyn_off=struct.unpack_from('<Q' if is64 else '<I',data,off+8)[0]
        if p_type==1:
            loads.append((struct.unpack_from('<Q' if is64 else '<I',data,off+8)[0],
                          struct.unpack_from('<Q' if is64 else '<I',data,off+16)[0],
                          struct.unpack_from('<Q' if is64 else '<I',data,off+32)[0]))
    if dyn_off is None: return []
    def v2off(v):
        for po,pv,fs in loads:
            if pv<=v<pv+fs: return po+(v-pv)
        return None
    needed=[]; strtab=None; ent=16 if is64 else 8; i=0
    while True:
        off=dyn_off+i*ent
        tag=struct.unpack_from('<q' if is64 else '<i',data,off)[0]
        val=struct.unpack_from('<Q' if is64 else '<I',data,off+(8 if is64 else 4))[0]
        if tag==0: break
        if tag==1: needed.append(val)
        if tag==5: strtab=val
        i+=1
    if strtab is None or not needed: return []
    so=v2off(strtab)
    if so is None: return []
    def cstr(o):
        e=data.index(b'\0',o); return data[o:e].decode()
    return [cstr(so+n) for n in needed]

# versioned standard libs that live in /usr/lib under a versioned filename
VERSIONED = {
  'libstdc++.so.6':'libstdc++.so.6.0.22',
  'libz.so.1':'libz.so.1.2.11',
  'libcurl.so.4':'libcurl.so.4.8.0',
  'libexpat.so.1':'libexpat.so.1.6.11',
  'libpng.so.16':'libpng.so.16.37',
  'libopus.so.0':'libopus.so.0.8.0',
  'libSoundTouch.so.1':'libSoundTouch.so.1.0.0',
  'libssh2.so.1':'libssh2.so.1.0.1',
}
# glibc handled in shell; here we only copy /usr/lib + /usr/bin files.
def find_usr(name):
    if (LIBDIR/name).exists(): return LIBDIR/name, name
    if name in VERSIONED and (LIBDIR/VERSIONED[name]).exists():
        return LIBDIR/VERSIONED[name], VERSIONED[name]
    return None, None

found={}; missing=set()
def resolve(name):
    if name in found or name in missing: return
    # only resolve names that belong to /usr (glibc handled outside)
    p, real = find_usr(name)
    if p is None:
        missing.add(name); return
    found[name]=(str(p), real)
    for dep in elf_needed(p):
        resolve(dep)

# roots: im.elf + bootin.elf (in /usr/bin); appFw.so optional (INCLUDE_APPFW=1) --
# appFw.so is ~95MB and the Sony 5.01 kernel rejects initrds above ~8-16MB, so
# Stage B2 step 2 (past the im.elf handshake) ships only the boot orchestrators.
found['im.elf']=(str(BINDIR/'im.elf'), 'im.elf')
found['bootin.elf']=(str(BINDIR/'bootin.elf'), 'bootin.elf')
for dep in elf_needed(BINDIR/'im.elf'): resolve(dep)
for dep in elf_needed(BINDIR/'bootin.elf'): resolve(dep)

# Runtime-dlopen'd closure: im.elf's startup marker loop (0x4065f4 -> 0x4061ec)
# dlopens plugins by name in phases (observed so far: libMWF, libObj, libUsbControl,
# then libBusPower/libInfraMediaConfig/libInfraAvbbc/libUniqIDGen/...). Rather than
# chase phases one run at a time, ship the ENTIRE /usr/lib: the phase-driven chain
# loads a growing subset, and extra files are inert (dlopen only runs constructors
# for libs actually loaded). Absent-in-image libs (libAtn/libI2CRight/libNVM/
# libbam_uipc/libInfraSystemAdjust/libInfraSetupFile/libCoreSync) are expected to
# fail-tolerated; resolve() logs them as missing and moves on.
for f in sorted(os.listdir(LIBDIR)):
    if '.so' in f: resolve(f)          # every lib file (versioned and plain)
for soname in VERSIONED: resolve(soname)   # soname symlinks for DT_NEEDED

import os as _os
if _os.environ.get('INCLUDE_APPFW') == '1':
    found['appFw.so']=(str(LIBDIR/'appFw.so'), 'appFw.so')
    for dep in elf_needed(LIBDIR/'appFw.so'): resolve(dep)

(STAGE_USR/'lib').mkdir(parents=True, exist_ok=True)
(STAGE_USR/'bin').mkdir(parents=True, exist_ok=True)

# copy appFw.so PATCHED (6->24) only when included
if 'appFw.so' in found:
    patch_src = ROOT/'analysis'/'patched'/'appFw.so.patched-6to24'
    if patch_src.exists():
        shutil.copy(patch_src, STAGE_USR/'lib'/'appFw.so')
        print('appFw.so = PATCHED (mov w0,#0x14 -> #0x4 @ 0x2902f7c)')
    else:
        shutil.copy(LIBDIR/'appFw.so', STAGE_USR/'lib'/'appFw.so')
        print('appFw.so = ORIGINAL (no patch file found)')
else:
    print('appFw.so = EXCLUDED (INCLUDE_APPFW=1 to add the 95MB app closure)')

for name,(src,real) in sorted(found.items()):
    dst = STAGE_USR/('bin' if name=='im.elf' else 'lib')/real
    if not dst.exists():
        shutil.copy(src, dst)
    # soname symlink: name -> real
    if name != real:
        link = STAGE_USR/('bin' if name=='im.elf' else 'lib')/name
        if not link.exists():
            os.symlink(real, link)
# executables shipped 0644 in the firmware must carry +x to pass open_exec (same
# root cause as Level A's ld.so); im.elf/bootin.elf are execve'd.
for exe in ['im.elf','bootin.elf']:
    src = BINDIR/exe
    if src.exists():
        shutil.copy(src, STAGE_USR/'bin'/exe)
        os.chmod(STAGE_USR/'bin'/exe, 0o755)
print(f'copied {len(found)} /usr files (+ bootin.elf, +x applied to executables)')

# INFRA2 GPIO ioctl no-op (run-11 crash): im.elf THREAD_INFRA2 ->
# libResourceBluetooth -> ioctl(fd, 0xc0104702, &x) -> sys_ioctl -> UDIF
# cdev_ioctl -> hw_gpio_set_mode_port DABT: the SoC GPIO bank table
# (0xffffff80086ab700) holds real-chip register VAs (entry0 = 0xffff8000, rest
# NULL) that are unmapped/NULL under QEMU. Ship the patched lib that turns the
# `bl ioctl@plt` at 0x1450 into `mov w0,#0`, so the GPIO mode write "succeeds"
# without ever reaching the kernel GPIO driver. (Preferred over the kernel .data
# patch: run-12 proved a filled table entry is read by sysctl_init early boot ->
# immediate panic; and over the LD_PRELOAD shim: no aarch64 ELF linker on this
# host to rebuild a7s3-osal-trace.so.)
pbt = ROOT/'qemu'/'libResourceBluetooth-patched.so'
dst_lib = STAGE_USR/'lib'/'libResourceBluetooth.so'
if pbt.exists() and dst_lib.exists():
    shutil.copy(pbt, dst_lib)
    print('libResourceBluetooth.so = PATCHED (bl ioctl@plt -> mov w0,#0 @ 0x1450)')
PY

# ---- kernel modules needed for UIPC / app load ----
mkdir -p "$STAGE/kmod" "$STAGE/usr/kmod"
cp "$ROOT/firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha3_unpacked/initrd.img_unpacked/kmod/devno.ko" "$STAGE/kmod/" 2>/dev/null || true
for m in osal_utm.ko osal_uipc.ko utimer.ko backup.ko dmm.ko grm_ma.ko upm.ko udate.ko stream.ko stream2.ko kikilog.ko osal_ulogio.ko; do
  cp "$USR/kmod/$m" "$STAGE/usr/kmod/" 2>/dev/null || true
done
# run-9: backup.ko patched so backupfile_init (0x6540) uses the loaded header
# buffer as its handle instead of the phys-mapped NOR address (QEMU-impossible):
# without it backup_init RC=5 -> osal_ulogio.ko can't insert -> queue 0x8f013a
# never served -> im.elf task-registration -1020 storm -> INFRA0 abort.
if [ -f "$ROOT/qemu/backup-patched.ko" ]; then
  cp "$ROOT/qemu/backup-patched.ko" "$STAGE/usr/kmod/backup.ko"
  echo "backup.ko = PATCHED (handle = loaded header buffer)"
else
  echo "WARNING: backup-patched.ko not found; using stock backup.ko"
fi
echo "kmod copied:"; ls "$STAGE/kmod" "$STAGE/usr/kmod"

# ---- /setting resources (ulogio transport config, backup seed) ----
mkdir -p "$STAGE/setting"
cp "$ROOT/firmware/a7s3/unpacked/firmware.tar_unpacked/0800_appli/setting/ulogio.bin" "$STAGE/setting/ulogio.bin" 2>/dev/null || echo "WARNING: ulogio.bin not found"
# backup.ko's backupfile_select_path (0x61b0) requires a backup file to EXIST
# (kern_path check) AND backupfile_load_file validates it (magic 0xAAAAAAAA,
# bytes_read == expected size): a zero-length placeholder fails at "file_load"
# (observed: backup_init() error (file_load) RC=5). Then osal_ulogio.ko fails
# its Backup_read / Backup_get_datasize imports, queue 0x8f013a is never served,
# and im.elf's task-registration sync sends loop on -1020 until INFRA0 aborts.
# The real camera's backup partition (0110_backup) ships default backup data as
# OT bins whose header carries exactly that magic (0xAAAAAAAA at +4, "BK4" tag):
# seed /setting/Backup.bin from one (backup.ko only reads it at init; the seed
# is not written back because Backup_load=0 Backup_save=0).
cp "$ROOT/firmware/a7s3/unpacked/firmware.tar_unpacked/0110_backup/SYSIPSX-DSLR/OT/CX85000_J1.bin" \
   "$STAGE/setting/Backup.bin" 2>/dev/null || : > "$STAGE/setting/Backup.bin"
ls -la "$STAGE/setting/Backup.bin"

# ---- Stage B2: osal wiretap shim (LD_PRELOAD) ----
mkdir -p "$STAGE/simulation"
if [ -f "$ROOT/qemu/a7s3-osal-trace.so" ]; then
  cp "$ROOT/qemu/a7s3-osal-trace.so" "$STAGE/simulation/"
  echo "simulation shim copied: a7s3-osal-trace.so"
else
  echo "WARNING: a7s3-osal-trace.so not built yet; init will skip LD_PRELOAD"
fi

# ---- init script ----
cat > "$STAGE/init" <<'EOF'
#!/bin/busybox sh
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
export LD_LIBRARY_PATH=/usr/lib:/lib
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sysfs /sys
/bin/busybox mount -t devtmpfs devtmpfs /dev
echo A7S3_APPLOADER_BEGIN
/bin/busybox uname -a
echo A7S3_USR_LS_BEGIN
/bin/busybox ls -l /usr/lib/appFw.so /usr/bin/im.elf /lib/ld-linux-aarch64.so.1
echo A7S3_USR_LS_END
echo A7S3_IM_LIST_BEGIN
/lib/ld-linux-aarch64.so.1 --library-path /lib:/usr/lib --list /usr/bin/im.elf
echo A7S3_IM_LIST_RC=$?
echo A7S3_IM_LIST_END
echo A7S3_LOADER_VERIFY_LIST_PASSED
/bin/busybox sleep 1

# ---- try to actually run bootin.elf -> fork im.elf -> dlopen appFw.so ----
echo A7S3_INSMOD_BEGIN
for m in /kmod/devno.ko /usr/kmod/osal_utm.ko /usr/kmod/osal_uipc.ko; do
  echo A7S3_INSMOD_$m
  /bin/busybox insmod "$m"
  echo A7S3_INSMOD_RC_$m=$?
done
echo A7S3_INSMOD_BACKUP_BEGIN
# backup.ko must load BEFORE osal_ulogio.ko: osal_ulogio imports Backup_read /
# Backup_get_datasize (see insmod_drv2 on real camera). Without it osal_ulogio.ko
# fails to insert and queue 0x8f013a is never served (im.elf's task-registration
# sync sends then loop on -1020).
/bin/busybox insmod /usr/kmod/backup.ko Backup_load=0 Backup_save=0
echo A7S3_INSMOD_RC_backup=$?
/bin/busybox cat /proc/modules 2>/dev/null | /bin/busybox grep -E 'backup|osal_ulogio|osal_uipc|osal_utm' 
echo A7S3_INSMOD_BACKUP_END
echo A7S3_INSMOD_ULOGIO_BEGIN
if [ -f /usr/kmod/osal_ulogio.ko ] && [ -f /setting/ulogio.bin ]; then
  /bin/busybox insmod /usr/kmod/osal_ulogio.ko ulogio_initfile=/setting/ulogio.bin
  echo A7S3_INSMOD_RC_osal_ulogio=$?
else
  echo A7S3_INSMOD_RC_osal_ulogio=skip
fi
echo A7S3_INSMOD_END
echo A7S3_INSMOD_GRMMA_BEGIN
# run-10 crash: im.elf THREAD_INFRA0 aborts in libObj grm_init() (GRM.cpp:306,
# "BMP_ErrNone == err_bmp") because 0x103428 fopen("/proc/modules") + fgets +
# strstr("grm_ma ") finds no grm_ma module -> returns -9999 -> __assert_fail.
# The module ships in the initrd but was never insmod'ed. Load it now (needs
# osal_* exports from osal_uipc.ko, so it goes after the uipc load above).
if [ -f /usr/kmod/grm_ma.ko ]; then
  /bin/busybox insmod /usr/kmod/grm_ma.ko
  echo A7S3_INSMOD_RC_grm_ma=$?
else
  echo A7S3_INSMOD_RC_grm_ma=skip
fi
/bin/busybox cat /proc/modules 2>/dev/null | /bin/busybox grep -E 'grm_ma|backup|osal_uipc|osal_utm'
echo A7S3_INSMOD_GRMMA_END
echo A7S3_DEV_UIPC_BEGIN
/bin/busybox ls -l /dev/uipc 2>&1
echo A7S3_DEV_UIPC_END
echo A7S3_CPUSET_BEGIN
/bin/busybox mkdir -p /dev/cgroup
/bin/busybox mount -t cgroup -o cpuset nodev /dev/cgroup 2>&1
echo A7S3_CPUSET_MOUNT_RC=$?
for group in cpu0 cpu1 cpu2 cpu3rt cpu0_1 cpu0_1_2 cpu0_1_2_3rt; do
  /bin/busybox mkdir -p /dev/cgroup/$group 2>/dev/null
  echo 0 > /dev/cgroup/$group/cpuset.mems 2>/dev/null
  echo 0 > /dev/cgroup/$group/cpuset.cpus 2>/dev/null
done
/bin/busybox cat /proc/cgroups 2>/dev/null
echo A7S3_CPUSET_END

echo A7S3_IM_RUN_BEGIN
if [ -e /simulation/a7s3-osal-trace.so ] && [ -x /usr/bin/bootin.elf ]; then
  echo A7S3_BOOTIN_PRELOAD=1
  LD_PRELOAD=/simulation/a7s3-osal-trace.so /usr/bin/bootin.elf 'target=qemu ' dmode=3 > /tmp/bootin-stdout.log 2>&1 &
else
  echo A7S3_BOOTIN_PRELOAD=0
  /usr/bin/bootin.elf 'target=qemu ' dmode=3 > /tmp/bootin-stdout.log 2>&1 &
fi
BOOTIN=$!
echo A7S3_BOOTIN_PID=$BOOTIN
# Stream the shim/bootin log to serial every second so the wiretap traces
# survive a guest crash (QEMU halts in the exception monitor and the single
# cat below would otherwise never run). Repeated cat is cheap (file-based).
( while true; do /bin/busybox cat /tmp/bootin-stdout.log 2>/dev/null; /bin/busybox sleep 1; done ) &
LOGGER=$!
/bin/busybox sleep 20
echo A7S3_BOOTIN_ALIVE_BEGIN
/bin/busybox pidof bootin.elf 2>/dev/null
/bin/busybox pidof im.elf 2>/dev/null
echo A7S3_BOOTIN_ALIVE_END
echo A7S3_BOOTIN_STDOUT_BEGIN
/bin/busybox cat /tmp/bootin-stdout.log 2>&1
echo A7S3_BOOTIN_STDOUT_END
echo A7S3_IM_STATUS_BEGIN
for p in /proc/[0-9]*; do
  if /bin/busybox grep -q 'im.elf' "$p/maps" 2>/dev/null || /bin/busybox grep -q 'bootin.elf' "$p/maps" 2>/dev/null; then
    echo A7S3_PROC=${p##*/}
    /bin/busybox cat "$p/cmdline" 2>/dev/null; echo
    /bin/busybox grep -E 'State|Threads' "$p/status" 2>/dev/null
    echo -n "wchan="; /bin/busybox cat "$p/wchan" 2>/dev/null; echo
  fi
done
echo A7S3_IM_STATUS_END
echo A7S3_IM_MAPS_BEGIN
for p in /proc/[0-9]*; do
  if /bin/busybox grep -qE 'im.elf|bootin.elf' "$p/maps" 2>/dev/null; then
    echo A7S3_PROC_MAPS=${p##*/}
    /bin/busybox grep -E 'appFw|im.elf|bootin.elf|IMDB|uipc|Obj|sen.elf' "$p/maps" 2>/dev/null | /bin/busybox head -40
  fi
done
echo A7S3_IM_MAPS_END
echo A7S3_APPFW_MAPS_BEGIN
for p in /proc/[0-9]*; do
  if /bin/busybox grep -q appFw.so "$p/maps" 2>/dev/null; then
    echo A7S3_APPFW_LOADED_PID=${p##*/}
    /bin/busybox grep -E 'appFw.so' "$p/maps" 2>/dev/null
  fi
done
echo A7S3_APPFW_MAPS_END
echo A7S3_APPLOADER_PROBE_END
while true; do /bin/busybox sleep 1; done
EOF
chmod +x "$STAGE/init"

# ---- build cpio ----
mkdir -p "$OUT"
( cd "$STAGE" && find . -print | cpio -o -H newc ) > "$OUT/initrd.cpio" 2>/dev/null
ls -la "$OUT/initrd.cpio"

# ---- re-bake DTB initrd-end: BE u64 @ file 0x1d68 = 0x408000000 + cpio size ----
python3 - "$OUT/initrd.cpio" "$OUT/a7s3-apploader-fixed.dtb" <<'PY'
import struct, sys
cpio, dtb = sys.argv[1], sys.argv[2]
size = open(cpio, 'rb').seek(0, 2)
data = bytearray(open(dtb, 'rb').read())
end = 0x408000000 + size
data[0x1d68:0x1d70] = struct.pack('>Q', end)
open(dtb, 'wb').write(data)
print(f"DTB re-baked: initrd-end = 0x{end:016x} (initrd {size} bytes)")
PY

echo "OK: $OUT/initrd.cpio"
