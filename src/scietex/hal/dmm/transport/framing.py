"""Pure SCPI framing helpers.

The helpers move bytes only: no file descriptor, no event loop and no device. A
transport hands one raw read to :func:`split_message`, and prepares a command with
:func:`encode_command`.

The tail returned by :func:`split_message` must be discarded. The kernel
``usbtmc`` driver returns the response padded with uninitialised bytes past the
terminator: the read returns the requested length, not the message length. The
message therefore has to be split on the first terminator, and the read length
must never be assumed equal to the message length.

Modules:
    framing: Command encoding and response splitting.

Exports:
    encode_command: Encode a SCPI command and append its terminator.
    split_message: Split one raw read into the message payload and its tail.
"""

from __future__ import annotations

from ..base.errors import FramingError
from ..base.transport import MAX_MESSAGE_BYTES


def encode_command(text: str, *, terminator: bytes = b"\n") -> bytes:
    """Encode a SCPI command and append its terminator.

    Args:
        text: Command text without a terminator, such as ``":MEAS:VOLT:DC?"``.
        terminator: Bytes appended after the text. The default ``b"\\n"`` is the
            terminator every supported meter expects.

    Returns:
        bytes: ASCII command text followed by ``terminator``.

    Raises:
        UnicodeEncodeError: ``text`` contains a character outside ASCII.
    """
    return text.encode("ascii") + terminator


def split_message(
    data: bytes, *, max_bytes: int = MAX_MESSAGE_BYTES
) -> tuple[bytes, bytes]:
    """
    Split one raw read into the message payload and its discarded tail.

    The message ends at the first ``b"\\n"``. Everything after that terminator is
    returned as the tail so the caller can log or count it, but the caller must
    discard it: the kernel ``usbtmc`` driver pads a response with uninitialised
    bytes, so the tail is not payload. A single trailing ``b"\\r"`` before the
    terminator is stripped as well, which keeps RS-232 framing working even
    though the USBTMC path never produces it.

    Args:
        data: One raw read, terminator and padding included.
        max_bytes: Largest accepted read length. A longer read means the request
            was mis-sized or the device sent garbage, so it is rejected before
            scanning.

    Returns:
        tuple[bytes, bytes]: The payload without its terminator and the discarded
        tail after the first terminator.

    Raises:
        FramingError: ``data`` is longer than ``max_bytes`` or carries no
            terminator.
    """
    if len(data) > max_bytes:
        raise FramingError(
            f"response of {len(data)} bytes exceeds the {max_bytes}-byte limit"
        )
    terminator = data.find(b"\n")
    if terminator < 0:
        raise FramingError(f"response has no terminator: {data!r}")
    payload = data[:terminator]
    if payload.endswith(b"\r"):
        payload = payload[:-1]
    return payload, data[terminator + 1 :]
