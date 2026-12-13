#!/usr/bin/env python3
# ipac3.py: control the NSM I-PAC 3 interface box (NSM ICON digital jukebox)
# from Linux: standby (screen power), amplifiers, mute, zone volumes, input.
# Protocol: see README.md next to this file.
#
# Copyright (C) 2026  The ipac3.py authors.
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 3 of the License, or (at your option)
# any later version.  It is distributed WITHOUT ANY WARRANTY; see the GNU
# General Public License (the file LICENSE) for details.
#
# Needs only Python 3 (no extra modules).  Run as root, or as a user with
# access to the box's serial port (usually /dev/ttyUSB0, FTDI 0403:6001).
#
# Usage: ipac3.py [-p PORT] [-n] [-v N] COMMAND ...
#   init [MODE] [LEVEL]   NSM's start-up sequence: standby off, audio set-up,
#                         input MODE (default pcstereo), all zones LEVEL
#                         (0..79, default 60), unmute, amplifiers on
#   standby on|off        standby ON cuts the box's video power: screen dark!
#   amps on|off           amplifier 1 and 2 enable
#   mute on|off           audio processor mute
#   volume LEVEL [ZONE]   zone volume 0..79 (79 = 0 dB, 1 dB steps); all
#                         zones, or one zone 1..4
#   amp 1|2 LEVEL         one amplifier's zones (amp 1: zones 1-2, amp 2: 3-4)
#   mode MODE             input: pcstereo, auxstereo, pcmono, auxmono
#   info                  ask the box for its record (firmware version etc.)
#   listen SECONDS        print frames the box sends (button presses)
#   raw HEX...            send one payload, e.g. "raw 31 30" (guarded: see
#                         the README's "never send" list)
# -n: dry run; print the frames instead of opening the port.
# Exit codes: 0 done; 1 crash; 64 usage; 74 port error.

import argparse
import os
import select
import sys
import termios
import time

HEADER = b'RJB'
BOARD = 0x30                    # '0': second payload byte of every frame
I2C = 0x35                      # '5': write bytes to an I2C chip on the box
AMP1, AMP2 = 0x66, 0x67         # 'f', 'g': amplifier enable: 00 = on, FF = off
STANDBY = 0x63                  # 'c': standby: 00 = ON (video power off), FF = off
INFO = 0x79                     # 'y': query the box's record
CHIP_AUDIO = 0x88               # audio processor, registers 0..7
CHIP_ZONES = 0x8A               # zone volumes, registers 0..3 hold 79 - level
MAX_LEVEL = 79
AMP_ZONES = {1: (1, 2), 2: (3, 4)}
AUDIO_INIT = [0x1a, 0x00, 0x58, 0x00, 0x00, 0xff, 0x01, 0xe7]
REG_MODE, REG_MUTE = 1, 6
MODE_BASE = 0x18 | 0x20
MODES = {'pcstereo': 0, 'auxstereo': 1, 'pcmono': 2, 'auxmono': 3}
FORBIDDEN = {0x52: "boot loader ('R' '0', used by NSM's firmware updater)"}
FORBIDDEN.update({c: 'security/GUID record write' for c in (0x74, 0x75, 0x76, 0x77, 0x78, 0x7a)})

verbose = 1


def say(level, *args):
    if verbose >= level:
        print(*args, file = sys.stderr)


def frame(payload, seq):
    """'RJB', payload length + 2, sequence, payload, checksum (sum mod 256)."""
    b = HEADER + bytes([len(payload) + 2, seq]) + bytes(payload)
    return b + bytes([sum(b) & 0xff])


class IPac:
    def __init__(self, port = '/dev/ttyUSB0', dry_run = False):
        self.dry_run = dry_run
        self.seq = 50                   # NSM counts 50..249, then wraps to 50
        self.fd = None
        if dry_run:
            return
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            a = termios.tcgetattr(self.fd)
        except termios.error as e:
            os.close(self.fd)
            raise OSError(f'{port}: not a serial port ({e})') from None
        # NSM used 19200 8N1; the box answers at any rate.
        a[0] = 0; a[1] = 0; a[3] = 0
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[4] = a[5] = termios.B19200
        termios.tcsetattr(self.fd, termios.TCSANOW, a)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)

    def send(self, payload, guard = True):
        if guard and payload and payload[0] in FORBIDDEN:
            raise ValueError(f'refusing to send: {FORBIDDEN[payload[0]]}')
        f = frame(payload, self.seq)
        self.seq = self.seq + 1 if self.seq < 249 else 50
        if self.dry_run:
            print(f.hex(' '))
            return
        say(2, 'sent', f.hex(' '))
        os.write(self.fd, f)
        termios.tcdrain(self.fd)
        time.sleep(0.05)

    def i2c(self, chip, data):
        self.send([I2C, BOARD, len(data) + 1, chip] + list(data))

    def standby(self, on):
        self.send([STANDBY, BOARD, 0x00 if on else 0xff])

    def amps(self, on):
        for amp in (AMP1, AMP2):
            self.send([amp, BOARD, 0x00 if on else 0xff])

    def mute(self, on):
        self.i2c(CHIP_AUDIO, [REG_MUTE, 0 if on else 1])

    def volume(self, level, zones = (1, 2, 3, 4)):
        level = max(0, min(MAX_LEVEL, int(level)))
        for z in zones:
            self.i2c(CHIP_ZONES, [z - 1, MAX_LEVEL - level])

    def mode(self, name):
        self.i2c(CHIP_AUDIO, [REG_MODE, MODE_BASE | MODES[name]])

    def init(self, mode = 'pcstereo', level = 60):
        for reg, val in enumerate(AUDIO_INIT):
            self.i2c(CHIP_AUDIO, [reg, val])
        self.mute(True)
        self.i2c(CHIP_AUDIO, [REG_MODE, 4])
        self.volume(level)
        self.mode(mode)
        self.mute(False)
        self.standby(False)
        self.amps(True)

    def read_frames(self, seconds):
        """Yield checked frames received within the time."""
        buf = b''
        end = time.time() + seconds
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], 0.1)
            if not r:
                continue
            try:
                buf += os.read(self.fd, 4096)
            except BlockingIOError:
                continue
            while True:
                i = buf.find(HEADER)
                if i < 0:
                    buf = buf[-2:]
                    break
                buf = buf[i:]
                if len(buf) < 4 or len(buf) < buf[3] + 4:
                    break
                f, buf = buf[:buf[3] + 4], buf[buf[3] + 4:]
                if sum(f[:-1]) & 0xff == f[-1]:
                    yield f


def main():
    global verbose
    p = argparse.ArgumentParser(description = 'NSM I-PAC 3 control')
    p.add_argument('-p', '--port', default = '/dev/ttyUSB0')
    p.add_argument('-n', '--dry-run', action = 'store_true',
                   help = 'print frames instead of sending them')
    p.add_argument('-v', '--verbose', type = int, default = 1, choices = range(6))
    p.add_argument('command', nargs = '+')
    a = p.parse_args()
    verbose = a.verbose
    cmd, args = a.command[0], a.command[1:]
    try:
        box = IPac(a.port, a.dry_run)
    except OSError as msg:
        say(0, f'ipac3: {msg}')
        return 74
    try:
        if cmd == 'init' and len(args) <= 2 and (not args or args[0] in MODES):
            box.init(args[0] if args else 'pcstereo',
                     int(args[1]) if len(args) == 2 else 60)
        elif cmd == 'standby' and args in (['on'], ['off']):
            box.standby(args[0] == 'on')
        elif cmd == 'amps' and args in (['on'], ['off']):
            box.amps(args[0] == 'on')
        elif cmd == 'mute' and args in (['on'], ['off']):
            box.mute(args[0] == 'on')
        elif cmd == 'volume' and 1 <= len(args) <= 2:
            box.volume(int(args[0]), [int(args[1])] if len(args) == 2 else (1, 2, 3, 4))
        elif cmd == 'amp' and len(args) == 2 and args[0] in ('1', '2'):
            box.volume(int(args[1]), AMP_ZONES[int(args[0])])
        elif cmd == 'mode' and len(args) == 1 and args[0] in MODES:
            box.mode(args[0])
        elif cmd in ('info', 'listen') and a.dry_run:
            say(0, f'ipac3: {cmd} needs the port')
            return 64
        elif cmd == 'info' and not args:
            box.send([INFO, BOARD])
            for f in box.read_frames(1.0):
                print(f.hex(' '))
                print(f[7:-1].decode('ascii', 'replace'))
                break
            else:
                print('no reply')
        elif cmd == 'listen' and len(args) == 1:
            for f in box.read_frames(float(args[0])):
                print(time.strftime('%T'), f.hex(' '))
        elif cmd == 'raw' and args:
            box.send([int(x, 16) for x in args])
        else:
            p.print_usage(sys.stderr)
            return 64
    except (OSError, ValueError) as msg:
        say(0, f'ipac3: {msg}')
        return 74
    finally:
        box.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
