# USBTMC device notes (Linux)

Practical notes for driving a USBTMC instrument through the kernel `usbtmc`
driver. Written for the RIGOL DM3058E but the transport class is model-agnostic.

## Device node

The kernel `usbtmc` driver exposes one character device per instrument:

```
crw------- 1 root root 180, 176 Dec  5 10:12 /dev/usbtmc0
```

Check enumeration:

```
lsusb | grep -i rigol          # 1ab1:09c4 Rigol Technologies DM3000 SERIES
ls -l /sys/class/usbmisc/      # usbtmc0 -> ../../devices/.../usb3/3-2/3-2:1.0/usbmisc/usbtmc0
```

## Non-root access

The node is root-only by default. Add a udev rule instead of running the
driver as root:

```
# /etc/udev/rules.d/99-usbtmc.rules
SUBSYSTEM=="usbmisc", KERNEL=="usbtmc[0-9]*", MODE="0660", GROUP="plugdev"
```

```
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=usbmisc
```

Replug the instrument, then confirm the mode changed. `EACCES` from the driver
means this rule is not in effect.

## Why there is no select()

`select()`/`poll()` never report the node readable. The USB bulk-IN transfer is
only requested by the read syscall itself, so a readiness loop waits forever.
The transport therefore issues a **blocking `os.read()`** from a worker thread
and bounds it with a timeout, which is the only correct pattern on this driver.

## Timeouts and the wedged-endpoint trap

The kernel times out a read after roughly 5 s and returns `EAGAIN`-style
`OSError` errno 110 (`ETIMEDOUT`). That is not a recoverable hiccup: the
endpoint is left in a state where every later read fails until the USB device
is re-enumerated.

`UsbtmcDevice` guards reads at 4.5 s by default. On expiry it marks the
transport dead and raises `TransportTimeout`; it never retries silently.

Recovery drill, confirmed working on the DM3058E:

```sh
echo 0 | sudo tee /sys/bus/usb/devices/3-2/authorized
sleep 1
echo 1 | sudo tee /sys/bus/usb/devices/3-2/authorized
```

The `authorized` file lives on the USB **device** (`3-2`), while
`/sys/class/usbmisc/usbtmc0/device` links to the **interface** (`3-2:1.0`), so
the transport resolves the symlink and takes its parent directory. The node
reappears within a second or two; wait for it before reopening.

`UsbtmcDevice.reset(reenumerate=True)` performs exactly this sequence and then
reopens the node.

## Failure and recovery contract

Any terminal condition marks the transport dead and sets a re-enumeration flag:
the user-space read guard expiring, the kernel timeout (errno 110), EOF, a fatal
descriptor error (`EIO`/`ENXIO`/`ENODEV`), a definite-length block reply, or a
reply with no terminator. Descriptor-level errors (`EBADF` and similar) mark the
transport dead without the flag, since no transfer reached the wire and recovery
is a plain reopen. While dead, `query()` and `write()` raise
`TransportClosed` until `reset()` or `open()` is called. A cancelled `query()`
also marks the transport dead: the command is already on the wire, and its
unconsumed reply must not be read by the next query.

Because an overrun wedges the endpoint, `reset()` and `open()` on a dead
transport power-cycle the USB device through the `authorized` file before
reopening the same node (drill above). This needs write permission on
`/sys/bus/usb/devices/<bus>-<port>/authorized`; without it recovery fails with
an explicit error instead of silently reopening an endpoint that is still
unusable. `reset()` on a never-opened or cleanly closed transport raises
`TransportClosed`; a dead transport stays resettable, so `recover()` works.

`close()` waits up to 6 s for an in-flight transfer. If the transfer is still blocked it
keeps the descriptor and the worker alive, marks the transport dead and raises
`TransportError`; call `reset()` afterwards rather than retrying `close()`.

## Framing quirks

- Commands are ASCII, one message per `write()`, terminated with `\n`.
- Replies end with `\n`.
- Reads can return **padding past the terminator** — uninitialised bytes from
  the previous transfer. Observed: a 58-byte identification string followed by
  `\n` plus 6 garbage bytes when reading 4096 at a time; in another session the
  same read returned exactly the 59 expected bytes. Never assume the read length
  equals the message length: split on the first `\n` and discard the tail.
- A USBTMC message can exceed one read chunk. The transport keeps reading until
  it sees the terminator, bounded by a maximum message size and a maximum number
  of reads, so a long reply cannot desynchronise the next query.

## Throughput

One `:MEASure:VOLT:DC?` round trip runs at about 124 readings per second on the
DM3058E, which equals the instrument's FAST rate. Per-reading queries are
therefore not a bottleneck in the driver; buffered acquisition buys nothing at
this rate.

## Permissions failures

| Symptom | Cause | Fix |
|---|---|---|
| `PermissionError: [Errno 13]` on open | no udev rule | install the rule above |
| `FileNotFoundError: /dev/usbtmc0` | instrument unplugged, or another process claimed the node | replug, check `lsusb` |
| `OSError: [Errno 16] EBUSY` on open | a VISA/other client holds the device | close it |
| errno 110 on every read after one timeout | endpoint wedged | re-enumeration drill above |
