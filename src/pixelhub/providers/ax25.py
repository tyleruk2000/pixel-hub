"""KISS deframing and AX.25 UI-frame decoding, for a receive-only TNC link.

KISS (K. Chepponis and P. Karn, 1987): frames are delimited by FEND (0xC0);
FESC (0xDB) followed by TFEND (0xDC) or TFESC (0xDD) stands for a literal 0xC0
or 0xDB. The first byte of a frame is the command: the low nibble 0 is a data
frame, the high nibble the TNC port. Nothing is ever sent to the TNC.

AX.25 v2.2 address field: 7 bytes per address, six callsign characters
shifted left one bit (space padded) and an SSID byte (SSID in bits 1-4, the
"has been repeated" H bit 0x80 on digipeaters, bit 0 set on the last address).
APRS uses UI frames: control 0x03, PID 0xF0. A decoded frame is returned as
the TNC2 text line ``SRC>DST,DIGI*,...:info`` that ``aprs_packet`` parses.
"""

from __future__ import annotations

FEND = 0xC0
FESC = 0xDB
TFEND = 0xDC
TFESC = 0xDD
MAX_FRAME = 512
"""Longer frames are dropped (an AX.25 UI frame carries at most 256 info bytes)."""
UI_CONTROL = 0x03
NO_LAYER3 = 0xF0
ADDRESS_LEN = 7
MAX_DIGIS = 8
LAST_ADDRESS = 0x01
REPEATED = 0x80


class KissDecoder:
    """Turns a TCP byte stream into KISS data frames (bounded; bad escapes drop the frame)."""

    def __init__(self, max_frame: int = MAX_FRAME) -> None:
        self._max = max_frame
        self._buffer = bytearray()
        self._escape = False
        self._overflow = False

    def feed(self, data: bytes) -> list[bytes]:
        """Frames completed by ``data``: AX.25 bytes of data frames only (port and
        command byte removed)."""
        frames: list[bytes] = []
        for byte in data:
            if byte == FEND:
                if self._buffer and not self._overflow:
                    frame = bytes(self._buffer)
                    if frame[0] & 0x0F == 0 and len(frame) > 1:  # data frame on any port
                        frames.append(frame[1:])
                self._buffer.clear()
                self._escape = self._overflow = False
                continue
            if self._escape:
                self._escape = False
                if byte == TFEND:
                    byte = FEND  # noqa: PLW2901 - unescaped value
                elif byte == TFESC:
                    byte = FESC  # noqa: PLW2901
                else:
                    self._overflow = True  # protocol error: discard this frame
                    continue
            elif byte == FESC:
                self._escape = True
                continue
            if len(self._buffer) >= self._max:
                self._overflow = True
                continue
            self._buffer.append(byte)
        return frames


def kiss_frame(ax25: bytes, port: int = 0) -> bytes:
    """Encode a KISS data frame (used by tests to build what a TNC would send)."""
    body = bytearray([port << 4])
    for byte in ax25:
        if byte == FEND:
            body += bytes([FESC, TFEND])
        elif byte == FESC:
            body += bytes([FESC, TFESC])
        else:
            body.append(byte)
    return bytes([FEND, *body, FEND])


def _address(chunk: bytes) -> tuple[str, bool, bool]:
    """(CALL-SSID, H bit, last address) of one 7-byte address."""
    call = "".join(chr(b >> 1) for b in chunk[:6]).rstrip()
    if not call or not all(c.isalnum() for c in call):
        raise ValueError("bad AX.25 address")
    ssid_byte = chunk[6]
    ssid = (ssid_byte >> 1) & 0x0F
    text = f"{call}-{ssid}" if ssid else call
    return text, bool(ssid_byte & REPEATED), bool(ssid_byte & LAST_ADDRESS)


def encode_address(text: str, *, last: bool = False, repeated: bool = False) -> bytes:
    """One AX.25 address (for tests)."""
    call, _, ssid = text.partition("-")
    padded = call.upper().ljust(6)[:6]
    out = bytearray(ord(c) << 1 for c in padded)
    out.append(0x60 | (int(ssid or 0) << 1) | (REPEATED if repeated else 0) | int(last))
    return bytes(out)


def ui_frame_to_tnc2(frame: bytes) -> str:
    """The TNC2 text of an AX.25 UI frame; ``ValueError`` if it is not an APRS UI frame."""
    addresses: list[tuple[str, bool]] = []
    offset = 0
    while True:
        if offset + ADDRESS_LEN > len(frame) or len(addresses) > MAX_DIGIS + 2:
            raise ValueError("truncated AX.25 address field")
        call, repeated, last = _address(frame[offset : offset + ADDRESS_LEN])
        addresses.append((call, repeated))
        offset += ADDRESS_LEN
        if last:
            break
    if len(addresses) < 2:  # noqa: PLR2004
        raise ValueError("AX.25 frame needs a destination and a source")
    if frame[offset : offset + 2] != bytes([UI_CONTROL, NO_LAYER3]):
        raise ValueError("not a UI frame with no layer 3")
    info = frame[offset + 2 :].decode("utf-8", errors="replace")
    (dest, _), (source, _) = addresses[0], addresses[1]
    digis = addresses[2:]
    # TNC2 marks the last digipeater that has repeated the frame with "*".
    last_repeated = max((i for i, (_, h) in enumerate(digis) if h), default=-1)
    path = [f"{call}*" if i == last_repeated else call for i, (call, _) in enumerate(digis)]
    return f"{source}>{','.join([dest, *path])}:{info.rstrip(chr(13) + chr(10))}"
