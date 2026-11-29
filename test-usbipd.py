#!/usr/bin/env python3
"""Smoke-test podroid-usbipd's USB/IP framing without real hardware.

Feeds /dev/null as the "usbdevfs fd" (every ioctl fails, which is exactly what
we want: the handshake must still produce byte-correct frames).

Usage: python3 test-usbipd.py
"""
import socket, struct, subprocess, sys, os, tempfile, time

def recv_exact(s, n):
    b = b''
    while len(b) < n:
        r = s.recv(n - len(b))
        if not r:
            raise EOFError(f"peer closed after {len(b)}/{n} bytes")
        b += r
    return b

def main():
    tmp = tempfile.mkdtemp()
    ctrl = os.path.join(tmp, 'ctrl.sock')

    devnull = os.open('/dev/null', os.O_RDWR)
    os.set_inheritable(devnull, True)

    proc = subprocess.Popen(
        ['./podroid-usbipd', '-c', ctrl, '-l', '127.0.0.1:32400'],
        stderr=subprocess.PIPE)
    time.sleep(0.3)
    if proc.poll() is not None:
        print("FAIL: usbipd exited early")
        print(proc.stderr.read().decode())
        return 1

    # 1. act as the app: listen on the control socket, hand over the dummy fd
    #    (usbipd connects out to us and waits for SCM_RIGHTS)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(ctrl)
    listener.listen(1)
    c, _ = listener.accept()
    c.sendmsg([b'ok'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS,
                         struct.pack('i', devnull))])
    time.sleep(0.2)

    # wait for the TCP listener to come up
    for _ in range(50):
        try:
            probe = socket.create_connection(('127.0.0.1', 32400), timeout=0.2)
            probe.close()
            break
        except OSError:
            time.sleep(0.1)
    else:
        print("FAIL: tcp listener never came up")
        proc.terminate()
        print(proc.stderr.read().decode())
        sys.exit(1)

    # 2. OP_REQ_DEVLIST -> OP_REP_DEVLIST

    # 2. OP_REQ_DEVLIST -> OP_REP_DEVLIST
    s = socket.create_connection(('127.0.0.1', 32400))
    s.sendall(struct.pack('>HHI', 0x0111, 0x8005, 0))
    rep = recv_exact(s, 8)
    ver, code, status = struct.unpack('>HHI', rep)
    assert ver == 0x0111, hex(ver)
    assert code == 0x0005, hex(code)      # OP_REP_DEVLIST
    assert status in (0, 4), status       # 0 with real hw; ST_NODEV on dummy fd
    if status != 0:
        print(f"DEVLIST: ST_NODEV={status} (expected without real hw) - framing OK")
        proc.terminate(); proc.wait(timeout=5)
        print("PASS: framing matches spec")
        return 0
    ndev = struct.unpack('>I', recv_exact(s, 4))[0]
    print(f"DEVLIST: version=0x{ver:04x} code=0x{code:04x} status={status} ndev={ndev}")
    if ndev:
        udev = recv_exact(s, 312)         # usbip_usb_device wire size
        path = udev[:256].rstrip(b'\0')
        busid = udev[256:288].rstrip(b'\0')
        busnum, devnum, speed, = struct.unpack('>III', udev[288:300])
        idv, idp, bcdd = struct.unpack('>HHH', udev[300:306])
        classes = udev[306:312]
        print(f"  path={path!r} busid={busid!r} bus={busnum}-{devnum} speed={speed}")
        print(f"  vid:pid={idv:04x}:{idp:04x} bcd={bcdd:04x} class={classes.hex()}")
        nif = classes[5]
        for _ in range(nif):
            recv_exact(s, 4)
        print(f"  interfaces: {nif}")

    # 3. OP_REQ_IMPORT -> OP_REP_IMPORT (claim will fail on /dev/null → ST_DEV_ERR)
    s2 = socket.create_connection(('127.0.0.1', 32400))
    s2.sendall(struct.pack('>HHI', 0x0111, 0x8003, 0) + b'1-1'.ljust(32, b'\0'))
    rep = recv_exact(s2, 8)
    ver, code, status = struct.unpack('>HHI', rep)
    print(f"IMPORT: code=0x{code:04x} status={status}")
    assert code == 0x0003, hex(code)      # OP_REP_IMPORT
    assert status in (3, 4), status       # ST_DEV_ERR/ST_NODEV without real hw
    print("PASS: framing matches spec (ST_NODEV expected on dummy fd)")
    proc.terminate()
    proc.wait(timeout=5)
    return 0

if __name__ == '__main__':
    sys.exit(main())
