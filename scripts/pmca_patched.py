#!/usr/bin/env python3
"""
PMCA wrapper for macOS — based on ArcaneLantern kit's proven approach:
1. Load bundled libusb via libusb_package (no Homebrew needed)
2. Detach Apple's mass-storage driver from interface 0 (root required) — this
   is the step that makes macOS hand the camera over to PMCA. It must NOT be
   disabled: macOS keeps its own driver on the camera's USB connection, and
   libusb can claim the interface only once that driver lets go (see
   a7siii-open-gate-test windows/tools/.../ct1_stage2_service.py
   take_over_from_macos). Requires MSC mode, not MTP.
3. Run pmca-console serviceshell

Must be run under sudo (the run_camera.command wrapper does this).
"""
import sys
import os

pmca_dir = os.environ.get('PMCA_DIR', os.getcwd())
sys.path.insert(0, pmca_dir)

# Load bundled libusb FIRST so pyusb caches this backend
import libusb_package
libusb_package.get_libusb1_backend()

import usb.core


def _detach_kernel_driver(self, intf):
    """Real detach, as the ArcaneLantern kit does on macOS. Root only; if the
    backend lacks detach support (NotImplementedError), fall back to a reset
    which PMCA-RE's UsbBackend uses to make the driver let go."""
    try:
        if self.is_kernel_driver_active(intf):
            return usb.core.Device.detach_kernel_driver_original(self, intf)
        return None
    except NotImplementedError:
        return None


usb.core.Device.detach_kernel_driver_original = usb.core.Device.detach_kernel_driver
usb.core.Device.detach_kernel_driver = _detach_kernel_driver

os.chdir(pmca_dir)
sys.argv = ['pmca-console.py', 'serviceshell']
exec(open(os.path.join(pmca_dir, 'pmca-console.py')).read(),
     {'__name__': '__main__', '__file__': os.path.join(pmca_dir, 'pmca-console.py')})
