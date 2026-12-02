#!/usr/bin/env python3
"""
PMCA wrapper for macOS — based on ArcaneLantern kit's proven approach:
1. Load bundled libusb via libusb_package (no Homebrew needed)
2. Patch detach_kernel_driver (macOS doesn't need it)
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

# Patch detach_kernel_driver — macOS has no Linux-style kernel driver
import usb.core
usb.core.Device.detach_kernel_driver = lambda self, intf: None

os.chdir(pmca_dir)
sys.argv = ['pmca-console.py', 'serviceshell']
exec(open(os.path.join(pmca_dir, 'pmca-console.py')).read(),
     {'__name__': '__main__', '__file__': os.path.join(pmca_dir, 'pmca-console.py')})
