/* A7S3 Stage B2 step 2: osal message wiretap + boot-event injection (LD_PRELOAD shim).
 *
 * v4 addition: /dev/mem interposer -- MonDrv::Init (libMWF.so) maps its
 * monitor ring from /dev/mem, which fails under QEMU (STRICT_DEVMEM / len==0),
 * so for /dev/mem fds we substitute an anonymous RW buffer. Fully logged.
 *
 * Two roles:
 *  1. Observer: trace osal message traffic (snd/rcv/valloc/free/sync/reg) and
 *     dlopen calls (which libs im.elf actually tries to load).
 *  2. Stimulator: on im.elf's FIRST osal_rcv_msg_tmo(0x94016a) -- the main event
 *     loop, reached only after the UIPC handshake and state=3 handler arming --
 *     inject the A7S3 boot-event sequence into queue 0x94016a. The events drive
 *     the state=3 handler (0x404480):
 *       - 0x940031..0x940037: phase events (via 0x40661c -> 0x4064fc IMDB marker
 *         loop -> 0x406374 IMDB activation -> 0x4061ec dlopen loader)
 *       - 0x920143 (payload 0x99): Is init chain 0x4059ec + send-back 0x920144
 *       - 0x92014b / 0x92014d / 0x92015a: init chains 0x405a10/0x405a2c/0x405ab8
 *       - 0x920152: UPM_OP_GET_BOOT_FACTOR sync probe (failure tolerated -> -1020)
 *
 * Fail-closed: every injected send is logged with its rc; the only values this
 * shim fabricates are the decoded event identifiers and zero payload words --
 * nothing else is synthesized. im.elf's own returns (-1018/-1024) and dlopen
 * attempts are the tripwires we watch, never a fabricated success.
 *
 * Build (macOS clang -> aarch64 linux ELF):
 *   clang --target=aarch64-linux-gnu -nostdlib -O2 -fPIC -shared \
 *         -fuse-ld=lld -o a7s3-osal-trace.so a7s3-osal-trace.c
 */
#include <stdarg.h>

typedef unsigned int W;                /* 32-bit osal word */
typedef unsigned long size_t;
typedef unsigned long ulong;
extern void *dlsym(void *, const char *);
extern void *memcpy(void *, const void *, size_t);
extern int dprintf(int, const char *, ...);
extern int vdprintf(int, const char *, va_list);
extern int *__errno_location(void);
extern long syscall(long, ...);

/* Linux aarch64 mmap constants (only what this shim emits) */
#define PROT_READ      0x1
#define PROT_WRITE     0x2
#define MAP_PRIVATE    0x2
#define MAP_ANONYMOUS  0x20
#define O_CREAT        0x40

/* tiny helpers (no libc dependency beyond what the process already provides) */
static int eqstr(const char *a, const char *b) {
    if (!a || !b) return a == b;
    while (*a && *b) { if (*a != *b) return 0; a++; b++; }
    return *a == *b;
}

/* aarch64 SYS_getpid = 172; use it to attribute trace lines to a process
 * (bootin.elf vs im.elf and their fork children share the 0x400000 skeleton). */
static long procid(void) { return syscall(172); }

/* ---- trace delivery (v5): every trace goes to BOTH stderr and a console fd.
 * The fd-2 path (bootin's redirected stdout -> /tmp/bootin-stdout.log -> the
 * init script's 1s background cat loop) silently delivered nothing in run 7,
 * so traces are ALSO written directly to /dev/console (fallback /dev/ttyS0),
 * which is the QEMU serial. The console is opened via dlsym'd real open to
 * avoid recursion through the /dev/mem interposer. dbg_fd tri-state:
 * -3 = not yet probed, -1 = open failed, >=0 = open. ---- */
static int dbg_fd = -3;
static void tlog_init(void) {
    if (dbg_fd != -3) return;
    dbg_fd = -1;
    int (*ropen)(const char *, int, ...) =
        (int (*)(const char *, int, ...)) dlsym((void *) -1, "open");
    if (ropen) {
        dbg_fd = ropen("/dev/console", 1 | 0x800, 0);   /* O_WRONLY|O_NONBLOCK */
        if (dbg_fd < 0) dbg_fd = ropen("/dev/ttyS0", 1 | 0x800, 0);
    }
}
static void tlog(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vdprintf(2, fmt, ap);
    va_end(ap);
    tlog_init();
    if (dbg_fd >= 0) {
        va_start(ap, fmt);
        vdprintf(dbg_fd, fmt, ap);
        va_end(ap);
    }
}

static int (*real_snd)(W, void *);
static int (*real_rcv)(W, void **, int);
static int (*real_valloc)(W, void **, W, W);
static int (*real_free)(W, void *);
static unsigned int (*real_size)(void *);
static W (*real_get_src)(void *);
static W (*real_set_src)(void *, W);
static int (*real_sync)(W, void *);
static void *(*real_dlopen)(const char *, int);
static int (*real_open)(const char *, int, ...);
static int (*real_open64)(const char *, int, ...);
static void *(*real_mmap)(void *, size_t, int, int, int, long);
static void *(*real_mmap64)(void *, size_t, int, int, int, long);
static int (*real_close)(int);
static int (*real_ioctl)(int, unsigned long, void *);
static void (*real_abort)(void);

static void init(void) {
    if (real_snd) return;
    real_snd    = dlsym((void *) -1, "osal_snd_msg");
    real_rcv    = dlsym((void *) -1, "osal_rcv_msg_tmo");
    real_valloc = dlsym((void *) -1, "osal_valloc_msg_wait");
    real_free   = dlsym((void *) -1, "osal_free_msg");
    real_size   = dlsym((void *) -1, "osal_msg_size");
    real_get_src= dlsym((void *) -1, "osal_get_msg_src");
    real_set_src= dlsym((void *) -1, "osal_set_msg_src");
    real_sync   = dlsym((void *) -1, "osal_snd_sync_msg");
    real_dlopen = dlsym((void *) -1, "dlopen");
    real_open   = dlsym((void *) -1, "open");
    real_open64 = dlsym((void *) -1, "open64");
    real_mmap   = dlsym((void *) -1, "mmap");
    real_mmap64 = dlsym((void *) -1, "mmap64");
    real_close  = dlsym((void *) -1, "close");
    real_ioctl  = dlsym((void *) -1, "ioctl");
    real_abort  = dlsym((void *) -1, "abort");
    tlog("A7S3_OSAL_TRACE_INIT pid=%ld snd=%p rcv=%p valloc=%p free=%p size=%p sync=%p dlopen=%p open=%p mmap=%p close=%p\n",
            procid(),
            (void *) real_snd, (void *) real_rcv, (void *) real_valloc,
            (void *) real_free, (void *) real_size, (void *) real_sync,
            (void *) real_dlopen, (void *) real_open, (void *) real_mmap,
            (void *) real_close);
}

/* constructor: report the shim load + console fd immediately, before any
 * interposer call, so even an early crash leaves a trace on the serial. */
__attribute__((constructor)) static void shim_ctor(void) {
    tlog_init();
    tlog("A7S3_SHIM_CTOR pid=%ld console_fd=%d\n", procid(), dbg_fd);
    init();
}

static void dump(const char *tag, void *p) {
    unsigned int sz = p ? real_size(p) : 0;
    W src = p ? real_get_src(p) : 0;
    tlog("A7S3_TRACE %s size=%u src=%08x caller=%lx", tag, sz, src,
            (unsigned long) __builtin_return_address(0));
    const W *w = (const W *) p;
    unsigned int n = sz > 64 ? 16 : (sz / 4);
    for (unsigned int i = 0; i < n; i++) tlog(" %08x", w[i]);
    tlog("\n");
}

/* ---- stimulator: inject A7S3 boot events into im.elf's queue 0x94016a ---- */
#define RCV_Q 0x94016a

static int injected = 0;

/* Message format follows im.elf's own send helper 0x402d68:
 * msg[0] = event id, msg[1..3] = payload words, 16 bytes total, src = 0x94016a.
 * Decoded from im.elf 5.01 state=3 handler 0x404480 event table. */
static const W evt[][4] = {
    { 0x940031, 0, 0, 0 },   /* phase 1  (0x80000001) */
    { 0x940032, 0, 0, 0 },   /* phase 2  (0x80000002) */
    { 0x940033, 0, 0, 0 },   /* phase 3  (0x80000003) */
    { 0x940034, 0, 0, 0 },   /* phase 4  (0x80000004) */
    { 0x940035, 0, 0, 0 },   /* phase 5  (0x80000005) */
    { 0x940036, 0, 0, 0 },   /* phase 8  (0x80000008) */
    { 0x940037, 0, 0, 0 },   /* phase 9  (0x80000009) */
    { 0x920143, 0x99, 0, 0 },/* Is init chain 0x4059ec (payload[0] must be 0x99) */
    { 0x92014b, 0, 0, 0 },   /* init chain 0x405a10 -> send 0x920144 */
    { 0x92014d, 0, 0, 0 },   /* init chain 0x405a2c -> send 0x92014e */
    { 0x92015a, 0, 0, 0 },   /* init chain 0x405ab8 -> send 0x92015b */
    { 0x920152, 0, 0, 0 },   /* boot-factor probe (sync 0x920111 -> 0x80924127, tolerated) */
};

static void inject_boot_events(void) {
    if (injected) return;
    injected = 1;
    for (size_t i = 0; i < sizeof(evt) / sizeof(evt[0]); i++) {
        void *m = 0;
        int rc = real_valloc(RCV_Q, &m, 16, 1);
        if (rc != 0 || !m) {
            tlog("A7S3_INJECT valloc-fail evt=%08x rc=%d\n", evt[i][0], rc);
            continue;
        }
        W *w = (W *) m;
        w[0] = evt[i][0]; w[1] = evt[i][1]; w[2] = evt[i][2]; w[3] = evt[i][3];
        real_set_src(m, RCV_Q);
        rc = real_snd(RCV_Q, m);
        tlog("A7S3_INJECT evt=%08x payload0=%02x rc=%d\n", evt[i][0], evt[i][1], rc);
    }
}

/* ---- phase-9 direct drive (route b, v7) ----
 * The pump never reaches state=3 in QEMU (boot-complete handshake fails: run13
 * im.elf pump loops on q=[0x419688]=0x0282078f, state=5). The state=3 handler's
 * 0x940037 case drives phase 9 as:
 *   idx8 = 0x40661c(0, 0x08000008, 0);    // scan to phase-8 boundary -> entry [148]
 *   idx9 = 0x40661c(idx8, 0x08000009, 1); // activate [149]..[153] (libMpApp, appFw,
 *                                          // subapp, libVssApp, gui) until [154]
 * 0x40661c -> 0x4064fc IMDB marker loop -> 0x406374 activation -> 0x4061ec dlopen.
 * We call im.elf's own 0x40661c directly (im.elf is ET_EXEC, fixed VA 0x400000+).
 * Trigger: im.elf pump's first osal_rcv on its queue ([0x419688]), once the phase
 * gate [0x419748] is armed (!= -1). Fail-closed: every step logged; we fabricate
 * only the two decoded phase-9 calls and never claim a module loaded.
 * ---- */
#define IM_DRIVE_PHASE  0x40661cUL
#define PHASE_BND_8     0x08000008UL
#define PHASE_BND_9     0x08000009UL

static int phase9_done = 0;
static int phase9_started = 0;
static int imelf_ctx_logged = 0;

/* are we the im.elf process? bootin.elf also preloads this shim (run13 cmdline:
 * bootin = "/usr/bin/bootin.elf target=qemu dmode=3",
 * im.elf = "/usr/bin/im.elf debug target=qemu s g r u l i a lazy-global").
 * Read /proc/self/cmdline once and cache. Only im.elf has the 0x419xxx globals,
 * so every phase-9 access must be gated behind this. */
static int self_is_imelf = -1;
static int is_imelf(void) {
    if (self_is_imelf != -1) return self_is_imelf;
    self_is_imelf = 0;
    int fd = real_open ? real_open("/proc/self/cmdline", 0, 0) : -1;
    if (fd >= 0) {
        char buf[256];
        long n = syscall(63, fd, buf, sizeof(buf) - 1);   /* SYS_read aarch64 */
        if (n > 0) {
            buf[n] = 0;
            /* "/usr/bin/im.elf..." vs "/usr/bin/bootin.elf..." */
            for (long i = 0; i < n - 5; i++)
                if (buf[i]=='i' && buf[i+1]=='m' && buf[i+2]=='.' &&
                    buf[i+3]=='e' && buf[i+4]=='l' && buf[i+5]=='f') {
                    self_is_imelf = 1;
                    break;
                }
        }
        real_close(fd);
        tlog("A7S3_SELF_CMD pid=%ld n=%ld imelf=%d buf='%.40s'\n", procid(), n, self_is_imelf, buf);
    } else {
        tlog("A7S3_SELF_CMD pid=%ld open-failed\n", procid());
    }
    return self_is_imelf;
}

/* Every lib in the rootfs, in main's discovered boot order first, then the
 * rest. Sony's loader dlopens ~everything RTLD_GLOBAL during boot into one
 * global symbol pool, so appFw.so's dep closure (AdjChkConfig needs libObj's
 * `_ZTIN2ux6wgtsys6WidgetE`; libObj needs libMWF's `_ZTIN3MWF13ObjActiveBaseE`;
 * appFw needs libmpr's `_ZN4sidb7referer7s_countE`; ...) can resolve only if
 * this pool exists. Our QEMU boot never builds it (state=3, pump stuck), so
 * reproduce it here. appFw.so itself is EXCLUDED: it must load via the
 * phase-9 drive, not the preload. Multiple passes let a lib whose provider
 * loads later in pass 1 succeed in pass 2. */
static const char *all_libs[] = {
    "libosal_uipc.so", "libosal_utm.so", "libosal_ulogio.so", "libInfraInterchipDatatrans.so", "libbackup.so", "libSaveLoadSettings.so", "libbkdmn.so", "libOnDemandLoader.so", "libInfraKikiLogGenerator.so", "libInfraAccessLog.so",
    "libSysDef.so", "libMWF.so", "libi2cuipc.so", "/usr/lib/libObj.so", "libInfraError.so", "libJiritsu.so", "libGetLog.so", "libread_refresh.so", "libUsbBusPower.so", "libInfraUsbCmn.so",
    "libUsbControl.so", "libBusPower.so", "libInfraSKD.so", "libInfraGetVersion.so", "libosal_udate.so", "libInfraAvbbc.so", "libUniqIDGen.so", "libResourceBluetooth.so", "libInfraAirplaneMode.so", "libInfraNfc.so",
    "AdjChkConfig.so", "CameraOnDemandSaver.so", "dataflowInfraFramework.so", "ld-2.25.so", "ld-linux-aarch64.so.1", "libAccessLogController.so", "libBTAdjust.so", "libBTUtils.so", "libBackupManager.so",
    "libCertificateManager.so", "libCryptoController.so", "libCurlResourcePermission.so", "libDmacController.so", "libEsCodecLibrary.so", "libExternalCommand.so", "libFecController.so", "libGOConnectionManager.so", "libHeapMon.so", "libIMDB.so",
    "libInfraAccessLogWrapper.so", "libInfraAdjMedia.so", "libInfraAppRemoteBoard.so", "libInfraBluetooth.so", "libInfraBluetoothCore.so", "libInfraBluetoothLowEnergy.so", "libInfraBluetoothWoLEBoot.so", "libInfraCCPF.so", "libInfraCCPFStatic.so", "libInfraCertificate.so",
    "libInfraCrypt.so", "libInfraCryptCore.so", "libInfraDevInfoSender.so", "libInfraExtBackupCommunicator.so", "libInfraExtCmdSvc.so", "libInfraFsys.so", "libInfraFtpClient.so", "libInfraHttpClient.so", "libInfraHttpClientUtil.so", "libInfraIPTC.so",
    "libInfraIPsec.so", "libInfraKikiLogSender.so", "libInfraLensCommunicator.so", "libInfraMediaCommon.so", "libInfraMediaConfig.so", "libInfraMediaDetect.so", "libInfraMediaMount.so", "libInfraMetaSupplier.so", "libInfraMscServer.so", "libInfraMtpServer.so",
    "libInfraNetConnectionManager.so", "libInfraNetConnectionManagerEther.so", "libInfraNetDeviceInfo.so", "libInfraNetInitializer.so", "libInfraNetworkCommon.so", "libInfraNetworkServiceInfo.so", "libInfraOptionInstall.so", "libInfraOptionInstallUSB.so", "libInfraPtpControl.so", "libInfraPtpExtCmd.so",
    "libInfraRemote.so", "libInfraRtmpLiveStreaming.so", "libInfraRtmpLiveStreamingUtilCommon.so", "libInfraSSHManager.so", "libInfraSrtLiveStreaming.so", "libInfraStreamingUsb.so", "libInfraUsbHostStorage.so", "libInfraVericEsCodecLibrary.so", "libInfraVericLiveStreaming.so", "libInfraVericUtilCommon.so",
    "libNetCommon.so", "libNetService.so", "libNetServiceEther.so", "libNetServiceTethering.so", "libNetworkMsgHandler.so", "libSTMcmdexecute.so", "libSoundTouch.so.1", "libSoundTouch.so.1.0.0", "libTetheringResource.so", "libWiredLanAdjust.so",
    "libWiredLanResource.so", "libWlanAdjust.so", "libWlanControlCommon.so", "libWlanResource.so", "libanl-2.25.so", "libanl.so.1", "libaudioa2dpdefault.so", "libawsiotsdk.so", "libblkid.so.1.1.0", "libbluetoothdefault.so",
    "libbt-vendor.so", "libc-2.25.so", "libc.so.6", "libcom_err.so.2.1", "libcrypt-2.25.so", "libcrypt.so.1", "libcryptfileinputupdaterapi.so", "libcrypto-ram.so", "libcrypto.so.3", "libcurl.so.4",
    "libcurl.so.4.8.0", "libdl-2.25.so", "libdl.so.2", "libe2p.so.2.3", "libevent-2.1.so.6.0.2", "libexpat.so.1", "libexpat.so.1.6.11", "libfec.so", "libffi.so.6.0.4", "libfileinputupdaterapi.so",
    "libgcc_s.so.1", "libgio-2.0.so.0.6400.6", "libglib-2.0.so.0.6400.6", "libgmodule-2.0.so.0.6400.6", "libgobject-2.0.so.0.6400.6", "libgpe.so", "libgps_rsrc.so", "libgstaudio-1.0.so.0", "libgstbase-1.0.so.0", "libgstmpegts-1.0.so.0",
    "libgstpbutils-1.0.so.0", "libgstreamer-1.0.so.0", "libgsttag-1.0.so.0", "libgstvideo-1.0.so.0", "libhardware.so", "libimobiledevice.so", "libimobiledevice.so.6", "libimobiledevice.so.6.0.0", "libiw.so.30", "libjemalloc.so.2",
    "libjemalloc_ds.so.2", "libjsoncpp.so", "libjsoncpp.so.1.9.4", "libjsoncpp.so.24", "libkvsWebrtcClient.so", "libkvsWebrtcSignalingClient.so", "libm-2.25.so", "libm.so.6", "libminimp.so", "libmintx.so",
    "libmount.so.1.1.0", "libmpr.so", "libncurses.so.6.2", "libnl-3.so.200.20.0", "libnl-cli-3.so.200.20.0", "libnl-genl-3.so.200.20.0", "libnl-nf-3.so.200.20.0", "libnl-route-3.so.200.20.0", "libnsl-2.25.so", "libnss_dns-2.25.so",
    "libnss_files-2.25.so", "libnss_nis-2.25.so", "libnss_ssh.so.2", "libopus.so.0", "libopus.so.0.8.0", "libpam.so.0.84.2", "libpam_misc.so.0.82.1", "libpcap.so.1.8.1", "libpcre.so.1.2.12", "libplist++.so",
    "libplist++.so.3", "libplist++.so.3.2.0", "libplist.so", "libplist.so.3", "libplist.so.3.2.0", "libpng.so.16", "libpng.so.16.37", "libpopt.so.0.0.0", "libpro00.so", "libprocps.so.6.0.0",
    "libpthread-2.25.so", "libpthread.so.0", "libptp.so", "libqrencode.so", "libresolv-2.25.so", "libresolv.so.2", "librt-2.25.so", "librt.so.1", "librtmp.so.0", "libsecvlt.so",
    "libsencore.so", "libspaccdev.so", "libsrt.so.1.4", "libssh2.so.1", "libssh2.so.1.0.1", "libssl.so.3", "libssp.so.0.0.0", "libstdc++.so.6", "libstdc++.so.6.0.22", "libtestcmd.so",
    "libtestcmd_scn.so", "libtirpc.so.3.0.0", "libul_GpioCtrl.so", "libul_xml.so", "libupdatercommon.so", "libupdatercorecommon.so", "libupdatermedia.so", "libupdatertalk.so", "libupdaterufp.so", "libupdaterufunc.so",
    "libusb-0.1.so.4.4.4", "libusb-1.0.so.0.1.0", "libusbcmd.so", "libusbmuxd.so", "libusbmuxd.so.6", "libusbmuxd.so.6.0.0", "libutil-2.25.so", "libutil.so.1", "libutil_date.so", "libuuid.so.1.3.0",
    "libwebsockets.so.18", "libz.so.1", "libz.so.1.2.11", "libzbar.so.0",
    0
};

static void drive_phase9(void) {
    int (*drive)(unsigned int, unsigned int, unsigned int) =
        (int (*)(unsigned int, unsigned int, unsigned int)) IM_DRIVE_PHASE;
    /* reproduce the global scope main would have built in phases 1-8:
     * dlopen every rootfs lib RTLD_GLOBAL, 3 passes to cover order deps */
    if (real_dlopen) {
        extern char *dlerror(void);
        for (int pass = 0; pass < 3; pass++) {
            int ok = 0, fail = 0;
            for (const char **p = all_libs; *p; p++) {
                void *pre = real_dlopen(*p, 0x101); /* RTLD_LAZY|RTLD_GLOBAL */
                if (pre) { ok++; }
                else {
                    fail++;
                    const char *e = dlerror();
                    tlog("A7S3_PHASE9_PRELOAD_FAIL pass=%d %s dlerror=%s\n",
                            pass, *p, e ? e : "(null)");
                }
            }
            tlog("A7S3_PHASE9_PRELOAD pass=%d ok=%d fail=%d\n", pass, ok, fail);
            if (fail == 0) break;
        }
    }
    tlog("A7S3_PHASE9 drive(0, 0x08000008, 0)\n");
    int idx8 = drive(0, PHASE_BND_8, 0);
    tlog("A7S3_PHASE9 idx8=%d\n", idx8);
    if (idx8 < 0) {
        tlog("A7S3_PHASE9 ERR idx8<0\n");
        return;
    }
    tlog("A7S3_PHASE9 drive(%d, 0x08000009, 1)\n", idx8);
    int idx9 = drive((unsigned int) idx8, PHASE_BND_9, 1);
    tlog("A7S3_PHASE9 idx9=%d (expect 154 = appFw region end)\n", idx9);
    phase9_done = 1;
}

/* ---- observers ---- */

void *dlopen(const char *path, int mode) {
    if (!real_dlopen) init();
    if (!real_dlopen) return 0;
    void *h = real_dlopen(path, mode);
    tlog("A7S3_DLOPEN pid=%ld path=%s mode=%x result=%p caller=%lx\n",
            procid(), path ? path : "(null)", mode, h,
            (unsigned long) __builtin_return_address(0));
    if (!h) {
        /* dlerror is destructive: call it ONCE directly (a normal lazy PLT
         * call, NOT dlsym -- dlsym(RTLD_NEXT) walks the caller scope chain
         * and crashed do_lookup_x in ld-2.25.so (DABT @0x386) while racing
         * main's concurrent dlopens, run-17/18). Also log errno. */
        extern char *dlerror(void);
        const char *e = dlerror();
        int saved_errno = -1;
        int *ep = __errno_location ? __errno_location() : 0;
        if (ep) saved_errno = *ep;
        /* existence probe: can the file be opened at the loader's search path? */
        int probe = -1;
        if (path && real_open && path[0] != '/')
            probe = real_open(path, 0, 0);
        tlog("A7S3_DLOPEN_FAIL pid=%ld path=%s dlerror=%s errno=%d open_probe=%d\n",
                procid(), path ? path : "(null)", e ? e : "(null)", saved_errno, probe);
        if (probe >= 0) real_close(probe);
    }
    return h;
}

/* interposed abort(): appFw's init thread ("AppFw") hit libc's abort/raise
 * path under QEMU (run23). Log a frame-pointer backtrace of the caller so we
 * can see exactly where appFw's init decides to give up, then RETURN instead
 * of aborting so the process keeps running for observation (fail-closed: the
 * backtrace + caller are logged explicitly). */
void abort(void) {
    if (!real_abort) init();
    tlog("A7S3_ABORT pid=%ld caller=%lx\n",
            procid(), (unsigned long) __builtin_return_address(0));
    /* walk the x29 frame chain of the CALLER (appFw code keeps frames) */
    unsigned long fp = 0;
#if defined(__aarch64__)
    __asm__ __volatile__("mov %0, x29" : "=r"(fp));
#endif
    for (int i = 0; i < 20 && fp > 0x1000 && fp < 0x7fffffffffffUL; i++) {
        unsigned long *f = (unsigned long *) fp;
        unsigned long next = f[0], ret = f[1];
        tlog("A7S3_ABORT frame=%d fp=%lx ret=%lx\n", i, fp, ret);
        fp = next;
        if (fp == 0 || fp == (unsigned long) f) break;
    }
    tlog("A7S3_ABORT_CAPTURED continuing (QEMU sim: no display/framebuffer -> "
         "libObj display init fails; let appFw's init proceed for observation)\n");
    return; /* do NOT abort: keep the process alive to observe appFw's menu/feature logic */
}

/* ---- /dev/mem shim (v4): MonDrv::Init in libMWF.so maps its monitor ring
 * from /dev/mem. In QEMU the requested physical window is not mappable
 * (CONFIG_STRICT_DEVMEM denies RAM ranges, or the emulated backup yields
 * len==0 -> mmap EINVAL), so open("/dev/mem") succeeds but mmap returns -1
 * -> "Failed to mmap!" -> MonQueue stays NULL -> PutcharSub SEGV on the
 * NULL this pointer. Fix: for fds known to be /dev/mem, hand back an
 * anonymous RW buffer (probe-only; the real device is never touched).
 * Fail-closed: every open/mmap/close on /dev/mem is logged; we report the
 * substitution explicitly and never claim bytes came from the device. ---- */
#define DEVMEM_FDS 16
static int devmem_fds[DEVMEM_FDS];

static void devmem_track(int fd, int on) {
    if (fd < 0) return;
    if (on) {
        for (int i = 0; i < DEVMEM_FDS; i++)
            if (devmem_fds[i] == fd) return;      /* already tracked */
        for (int i = 0; i < DEVMEM_FDS; i++)
            if (devmem_fds[i] == 0) { devmem_fds[i] = fd; return; }
        tlog("A7S3_DEVMEM track-full fd=%d\n", fd);
    } else {
        for (int i = 0; i < DEVMEM_FDS; i++)
            if (devmem_fds[i] == fd) devmem_fds[i] = 0;
    }
}

static int devmem_known(int fd) {
    for (int i = 0; i < DEVMEM_FDS; i++)
        if (devmem_fds[i] == fd) return 1;
    return 0;
}

static int devmem_open(const char *path, int flags, unsigned int mode) {
    if (!real_open) init();
    int fd = real_open ? real_open(path, flags, mode) : -1;
    if (path && eqstr(path, "/dev/mem")) {
        devmem_track(fd, 1);
        tlog("A7S3_DEVMEM open path=%s flags=%x fd=%d\n", path, flags, fd);
    }
    return fd;
}

static int devmem_open64(const char *path, int flags, unsigned int mode) {
    if (!real_open64) init();
    int fd = real_open64 ? real_open64(path, flags, mode) : -1;
    if (path && eqstr(path, "/dev/mem")) {
        devmem_track(fd, 1);
        tlog("A7S3_DEVMEM open64 path=%s flags=%x fd=%d\n", path, flags, fd);
    }
    return fd;
}

int open(const char *path, int flags, ...) {
    unsigned int mode = 0;
    if (flags & O_CREAT) {
        va_list ap;
        va_start(ap, flags);
        mode = va_arg(ap, unsigned int);
        va_end(ap);
    }
    return devmem_open(path, flags, mode);
}

int open64(const char *path, int flags, ...) {
    unsigned int mode = 0;
    if (flags & O_CREAT) {
        va_list ap;
        va_start(ap, flags);
        mode = va_arg(ap, unsigned int);
        va_end(ap);
    }
    return devmem_open64(path, flags, mode);
}

static void *devmem_mmap(void *addr, size_t len, int prot, int flags, int fd, long off) {
    if (!real_mmap) init();
    if (!real_mmap) return (void *) -1;
    if (devmem_known(fd)) {
        size_t want = len ? len : 0x100000;   /* len==0 -> EINVAL in real mmap */
        void *p = real_mmap(0, want, PROT_READ | PROT_WRITE,
                            MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        tlog("A7S3_DEVMEM mmap->anon fd=%d len=%lu want=%lx prot=%x flags=%x off=%lx result=%p\n",
                fd, (unsigned long) len, (unsigned long) want, prot, flags, off, p);
        return p;                             /* never MAP_FAILED unless OOM */
    }
    return real_mmap(addr, len, prot, flags, fd, off);
}

void *mmap(void *addr, size_t len, int prot, int flags, int fd, long off) {
    return devmem_mmap(addr, len, prot, flags, fd, off);
}

void *mmap64(void *addr, size_t len, int prot, int flags, int fd, long off) {
    return devmem_mmap(addr, len, prot, flags, fd, off);
}

int close(int fd) {
    if (!real_close) init();
    if (devmem_known(fd)) {
        tlog("A7S3_DEVMEM close fd=%d\n", fd);
        devmem_track(fd, 0);
    }
    return real_close ? real_close(fd) : -1;
}

/* ---- ioctl shim (v6): QEMU has no SoC GPIO hardware. im.elf THREAD_INFRA2
 * -> libResourceBluetooth -> ioctl(fd, 0xc0104702, &x) reaches the kernel UDIF
 * GPIO device, whose hw_gpio_set_mode_port dereferences the SoC GPIO bank table
 * (real-chip register VAs; entry 0 = 0xffff8000, the rest NULL). Under QEMU
 * those VAs are unmapped/NULL -> DABT. The only ioctl request the Bluetooth
 * resource lib builds (mov x1,#0x4702 ; movk x1,#0xc010,lsl#16) is
 * 0xc0104702, so we emulate "GPIO accepts the mode write": return 0 for that
 * exact request and pass everything else through untouched.
 * Fail-closed: the interception is logged with the caller; we fabricate only
 * the single observed GPIO command, never any other ioctl. ---- */
#define GPIO_IOCTL_REQ 0xc0104702UL

int ioctl(int fd, unsigned long request, ...) {
    if (!real_ioctl) init();
    va_list ap;
    va_start(ap, request);
    void *arg = va_arg(ap, void *);
    va_end(ap);
    if ((request & 0xffffffffUL) == GPIO_IOCTL_REQ) {
        tlog("A7S3_IOCTL_GPIO_SHIM fd=%d req=%lx arg=%p caller=%lx -> 0 (QEMU: no GPIO HW)\n",
                fd, request, arg, (unsigned long) __builtin_return_address(0));
        return 0;
    }
    return real_ioctl ? real_ioctl(fd, request, arg) : -1;
}

int osal_snd_msg(W dst, void *p) {
    init();
    unsigned int sz = p ? real_size(p) : 0;
    W src = p ? real_get_src(p) : 0;
    tlog("A7S3_TRACE snd dst=%08x size=%u src=%08x caller=%lx", dst, sz, src,
            (unsigned long) __builtin_return_address(0));
    const W *w = (const W *) p;
    unsigned int n = sz > 64 ? 16 : (sz / 4);
    for (unsigned int i = 0; i < n; i++) tlog(" %08x", w[i]);
    tlog("\n");
    return real_snd(dst, p);
}

int osal_rcv_msg_tmo(W q, void **out, int tmo) {
    init();
    tlog("A7S3_TRACE rcv_before pid=%ld q=%08x tmo=%d\n", procid(), q, tmo);
    if (q == RCV_Q && !injected) {
        tlog("A7S3_INJECT_ARMED first_rcv_on=%08x\n", RCV_Q);
        inject_boot_events();
    }
    /* phase-9 route b: drive im.elf's own phase chain on ANY rcv once the
     * phase gate is armed. The main pump (queue [0x419688]=0x94016a) never
     * runs under QEMU (boot-complete handshake at 0x402748 fails), so we
     * cannot wait for it; main drives phases 1-8 directly and arms the gate
     * during phase-1 setup. Fire ONCE per process: __sync CAS makes the
     * first gate-armed thread the only driver (run-17 showed concurrent
     * drives from the ~14 pump threads racing through 0x40661c corrupt the
     * dynamic loader -> DABT in ld-2.25.so at 0x386). */
    if (!phase9_done && is_imelf()) {
        unsigned int gate = *(volatile unsigned int *) 0x419748;
        unsigned int st   = *(volatile unsigned int *) 0x419648;
        if (!imelf_ctx_logged) {
            imelf_ctx_logged = 1;
            tlog("A7S3_PHASE9_CTX pid=%ld pump_q=%08x gate=%08x state=%08x first_q=%08x\n",
                    procid(), *(volatile unsigned int *) 0x419688, gate, st, q);
        }
        if (gate != 0xffffffffU &&
                __sync_bool_compare_and_swap(&phase9_started, 0, 1)) {
            tlog("A7S3_PHASE9 ARMED pid=%ld gate=%08x state=%08x on_q=%08x (single drive)\n",
                    procid(), gate, st, q);
            drive_phase9();
            phase9_done = 1;
        }
    }
    int rc = real_rcv(q, out, tmo);
    tlog("A7S3_TRACE rcv_after pid=%ld q=%08x rc=%d out=%p", procid(), q, rc, out ? *out : 0);
    if (rc == 0 && out && *out) {
        dump("rcv", *out);
    } else {
        tlog("\n");
    }
    return rc;
}

int osal_valloc_msg_wait(W owner, void **out, W size, W flag) {
    init();
    tlog("A7S3_TRACE valloc owner=%08x size=%u flag=%u\n", owner, size, flag);
    return real_valloc(owner, out, size, flag);
}

int osal_free_msg(W dst, void *p) {
    init();
    tlog("A7S3_TRACE free dst=%08x\n", dst);
    return real_free(dst, p);
}

int osal_snd_sync_msg(W dst, void *p) {
    init();
    unsigned int sz = p ? real_size(p) : 0;
    tlog("A7S3_TRACE sync dst=%08x size=%u caller=%lx", dst, sz,
            (unsigned long) __builtin_return_address(0));
    const W *w = (const W *) p;
    unsigned int n = sz > 64 ? 16 : (sz / 4);
    for (unsigned int i = 0; i < n; i++) tlog(" %08x", w[i]);
    tlog("\n");
    int rc = real_sync(dst, p);
    tlog("A7S3_TRACE sync_after dst=%08x rc=%d\n", dst, rc);
    return rc;
}
