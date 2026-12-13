# NSM I-PAC 3: controlling the interface box without NSM's software

The **I-PAC 3** is the interface box in NSM Music's **ICON** digital jukebox (label "I-PAC 3", NSM Music Ltd). The jukebox's PC motherboard sits inside it. The box carries the amplifier ribbons (AMP 1, AMP 2), aux in and out, LED lighting audio, the wired and IR remote inputs, coin and bill mechanisms, coin meter, mic, video power and a fan.

If you replace NSM's software, for example with Linux and your own player, you'll find:
- **the amplifiers stay silent**: the box keeps them muted until the PC sets it up;
- **the screen may stay lit**: neither the graphics driver nor ACPI controls the backlight on this board, but the I-PAC can cut the display's power.

This document describes the box's serial protocol, so you can do both from your own software. `ipac3.py` is a small command-line tool that implements it (Python 3, no extra modules).

**How this was found:** a capture of the box's own messages, then reading NSM's original programs to learn the command set. Most commands below were then **tested on a real unit** (firmware "0001.200"). Each is marked: **tested** = confirmed by its effect on the hardware; **decoded** = taken from NSM's code, not yet tried.

## The link

- The box appears as a **USB serial port**: FTDI 0403:6001, usually `/dev/ttyUSB0` on Linux. It's inside the box, so there's no cable to find.
- NSM's software opened it as `19200,n,8,1`, DTR and RTS off. In practice the box answers **at any baud rate**, and DTR/RTS don't matter.
- **Debian/Ubuntu trap:** the `brltty` package (braille display support) grabs FTDI serial adapters a few seconds after boot, and `/dev/ttyUSB0` disappears. Remove it (`apt purge brltty`) unless you need a braille display.
- Only one program should read the port at a time: whichever reads first takes the box's replies.

## Frames

Both directions use the same frame:

| Bytes | Content |
|---|---|
| 0–2 | `52 4A 42`: ASCII "RJB" |
| 3 | payload length + 2 |
| 4 | sequence number. NSM's software counts 50…249 and wraps to 50; the box echoes it in replies. Frames from the box on its own carry 0. |
| 5… | payload: command byte, then `30` (ASCII '0', apparently the board address), then arguments |
| last | checksum: the sum of all preceding bytes, modulo 256 |

Example (tested): standby off is payload `63 30 FF`, so the frame is `52 4A 42 05 32 63 30 FF A7` (with sequence `32`).

The box **never acknowledges** a write. It does answer queries.

## Commands (PC → box)

| Payload | Meaning | Status |
|---|---|---|
| `63 30 vv` | **Standby**: `00` = ON, `FF` = off. Standby ON **cuts the video power**: the screen goes completely dark, backlight included. A touch on the touchscreen still registers, so you can wake it again in software. **Beware:** `00` means *on*. | tested |
| `66 30 vv` / `67 30 vv` | Amplifier 1 / 2 enable: `00` = on, `FF` = off | decoded (sent in the tested start-up) |
| `35 30 nn cc dd…` | Write `nn − 1` bytes `dd…` to the I²C chip at address `cc` on the box | tested |
| `35 30 03 88 06 vv` | **Mute**: `00` = muted, `01` = sound | tested |
| `35 30 03 8A zz vv` | **Zone volume**, zone `zz` = 0…3 (zones 1–4): `vv` = 79 − level, level 0…79, **1 dB per step** (79 = 0 dB) | tested; measured 10 steps = 10 dB |
| `35 30 03 88 01 vv` | Input: `0x38 + mode`, mode 0 = PC stereo, 1 = aux stereo, 2 = PC mono (NSM's default), 3 = aux mono | tested (small audible effect) |
| `35 30 03 88 00…07 vv` | Audio processor registers: see the start-up sequence | tested as a whole |
| `35 30 02 86 rr` | **Video** switch, `out << 3 \| in` (NSM's "IN1…IN4 to all outputs"). Not audio. | decoded. If you experiment here, you may lose the picture. |
| `31 30` | Query; the box answers `31 30 00 00 00 00` | tested |
| `79 30` | Query; the box answers with an ASCII record: dates, board GUID, firmware version, counters | tested |

### Never send

| Payload | Why |
|---|---|
| `52 30 …` ('R' '0') | NSM's **firmware updater** sends it first, probably "enter boot loader". |
| `74`…`78`, `7A` `30 …` (32-byte payloads) | Writes to the box's **security record** (dates, boot counters, board GUID). Not needed, and possibly what decides whether NSM's software still runs. |

`ipac3.py` refuses both, even in `raw` mode.

## Making it play: NSM's start-up sequence

From NSM's software, in this order (`ipac3.py init` replays it):

1. Audio processor (chip 0x88), registers 0…7: `1A 00 58 00 00 FF 01 E7`
2. Mute (register 6 = 0); register 1 = 4
3. Zone volumes (chip 0x8A, registers 0…3)
4. Input: register 1 = `0x38 + mode`
5. Unmute (register 6 = 1)
6. Standby off (`63 30 FF`)
7. Amplifiers on (`66 30 00`, `67 30 00`)

Tested: after this, sound comes out of the amplifiers.

**Zone map (measured on one unit):** zone 2 → amplifier 1, zone 4 → amplifier 2. Zones 1 and 3 changed neither measured side, so they're presumably each amplifier's other channel.

**Hiss:** idle amplifiers hiss audibly. Mute when nothing is playing, and unmute when playback starts.

**LED lighting:** the box's **LED LIGHTING AUDIO** socket stayed silent in every test: start-up sequence, all zones at 0 dB, every input mode. The LED controller itself works: plugged into one of the PC's audio jacks (e.g. the headphone jack), it follows the music. Whatever enables the I-PAC's LED output hasn't been decoded. The simple fix is to feed the LED controller from a PC jack.

## Events (box → PC)

The box sends frames on its own when something happens. Tested: holding the red button on the panel (J9) sends, about 5 times a second while held:

```
52 4A 42 08 00 62 30 01 00 00 00 79      'b' '0' 01 00 00 00: button
```

NSM's software also knows these events: the F1–F4, Reject, Standby, Up and Down buttons, the service and calibrate switches, coin and bill channels, and aux/mic detection. They aren't decoded here.

## The tool

```
ipac3.py [-p PORT] [-n] [-v N] COMMAND ...
  init [MODE] [LEVEL]   start-up sequence (default: pcstereo, level 60)
  standby on|off        on = screen dark!
  amps on|off
  mute on|off
  volume LEVEL [ZONE]   0..79, all zones or zone 1..4
  amp 1|2 LEVEL         one amplifier's zones
  mode MODE             pcstereo, auxstereo, pcmono, auxmono
  info                  query the box's record
  listen SECONDS        print frames the box sends
  raw HEX...            send one payload, e.g. raw 31 30 (guarded)
  -n                    dry run: print the frames, don't open the port
```

Run it as root, or give your user access to the port, e.g. with a udev rule:

```
SUBSYSTEM=="tty", ATTRS{idVendor}=="0403", ATTRS{idProduct}=="6001", GROUP="audio", MODE="0660", SYMLINK+="ipac"
```

If the screen ever stays dark after experimenting, the box is probably in standby: `ipac3.py standby off` over SSH.

## Licence

`ipac3.py` and this document: GPL v3 or later (see `LICENSE`). Nothing from NSM's software is included; this is the protocol as observed and decoded, for interoperability.
