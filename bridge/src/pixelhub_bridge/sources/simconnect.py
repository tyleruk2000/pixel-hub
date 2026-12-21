"""A minimal SimConnect client over ``ctypes``, against the SimConnect.dll the owner
already has (docs/flight-sim.md).

Why not a wrapper library: the established ``SimConnect`` package
(Python-SimConnect) is AGPL-3.0 and ``pysimconnect`` (MIT) ships a copy of
Microsoft's SimConnect.dll, whose redistribution terms we could not confirm.
This bridge bundles no Microsoft binary: it loads the DLL from the MSFS SDK
install (or a path the owner gives) at run time.

Only the calls the bridge needs are bound: ``SimConnect_Open``, ``_Close``,
``_AddToDataDefinition``, ``_RequestDataOnSimObject``,
``_SubscribeToSystemEvent`` and ``_GetNextDispatch``. Structure layouts and
enum values follow the MSFS SDK documentation (docs.flightsimulator.com,
"SimConnect API Reference"), checked 2026-11-29. **Unverified against a running
simulator**: there was no Windows machine to try it on.
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

# SIMCONNECT_RECV_ID (sequential from 0)
RECV_NULL = 0
RECV_EXCEPTION = 1
RECV_OPEN = 2
RECV_QUIT = 3
RECV_EVENT = 4
RECV_SIMOBJECT_DATA = 8

# SIMCONNECT_DATATYPE
INT32 = 1
INT64 = 2
FLOAT32 = 3
FLOAT64 = 4
STRING8 = 5
STRING32 = 6
STRING64 = 7
STRING128 = 8
STRING256 = 9
STRING260 = 10
SIZES = {
    INT32: 4,
    INT64: 8,
    FLOAT32: 4,
    FLOAT64: 8,
    STRING8: 8,
    STRING32: 32,
    STRING64: 64,
    STRING128: 128,
    STRING256: 256,
    STRING260: 260,
}
FORMATS = {INT32: "<i", INT64: "<q", FLOAT32: "<f", FLOAT64: "<d"}

# SIMCONNECT_PERIOD
PERIOD_NEVER = 0
PERIOD_ONCE = 1
PERIOD_VISUAL_FRAME = 2
PERIOD_SIM_FRAME = 3
PERIOD_SECOND = 4

FLAG_CHANGED = 0x1
OBJECT_ID_USER = 0
RECV_HEADER = struct.Struct("<III")  # dwSize, dwVersion, dwID
SIMOBJECT_HEADER = struct.Struct("<IIIIIII")  # request, object, define, flags, entry, outof, count
DATA_OFFSET = RECV_HEADER.size + SIMOBJECT_HEADER.size
E_FAIL = 0x80004005

DLL_ENV = "PIXELHUB_SIMCONNECT_DLL"
SDK_ENVS = ("MSFS2024_SDK", "MSFS_SDK")
DEFAULT_DLLS = (
    r"C:\MSFS 2024 SDK\SimConnect SDK\lib\SimConnect.dll",
    r"C:\MSFS SDK\SimConnect SDK\lib\SimConnect.dll",
)


class SimConnectApi(Protocol):
    def open(self, name: str) -> None:
        """Connect to a running simulator; ``OSError`` if none answers."""
        ...

    def add_to_data_definition(
        self, define_id: int, datum: str, units: str, datatype: int
    ) -> None: ...

    def request_data_on_sim_object(
        self, request_id: int, define_id: int, period: int, flags: int = 0, interval: int = 0
    ) -> None: ...

    def subscribe_to_system_event(self, event_id: int, name: str) -> None: ...

    def get_next_dispatch(self) -> tuple[int, bytes] | None:
        """The next received structure (its ``dwID`` and raw bytes), or None."""
        ...

    def close(self) -> None: ...


def find_dll(configured: str | None = None) -> Path | None:
    """SimConnect.dll from the configured path, ``PIXELHUB_SIMCONNECT_DLL``, the MSFS SDK
    environment variables, or the SDK's default install folders."""
    candidates = [Path(v) for v in (configured, os.environ.get(DLL_ENV)) if v]
    candidates += [
        Path(root) / "SimConnect SDK" / "lib" / "SimConnect.dll"
        for env in SDK_ENVS
        if (root := os.environ.get(env))
    ]
    candidates.extend(Path(p) for p in DEFAULT_DLLS)
    return next((p for p in candidates if p.is_file()), None)


class CtypesSimConnect:
    """``SimConnectApi`` over the native DLL (Windows only)."""

    def __init__(self, dll_path: Path) -> None:
        if sys.platform != "win32":
            raise OSError("SimConnect requires Windows")
        self._dll: Any = ctypes.WinDLL(str(dll_path))
        self._handle: ctypes.c_void_p = ctypes.c_void_p()
        hresult = ctypes.c_long
        dll = self._dll
        dll.SimConnect_Open.restype = hresult
        dll.SimConnect_Open.argtypes = [
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_char_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        dll.SimConnect_Close.restype = hresult
        dll.SimConnect_Close.argtypes = [ctypes.c_void_p]
        dll.SimConnect_AddToDataDefinition.restype = hresult
        dll.SimConnect_AddToDataDefinition.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_float,
            ctypes.c_uint32,
        ]
        dll.SimConnect_RequestDataOnSimObject.restype = hresult
        dll.SimConnect_RequestDataOnSimObject.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
        ]
        dll.SimConnect_SubscribeToSystemEvent.restype = hresult
        dll.SimConnect_SubscribeToSystemEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_char_p,
        ]
        dll.SimConnect_GetNextDispatch.restype = hresult
        dll.SimConnect_GetNextDispatch.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_uint32),
        ]

    def _check(self, result: int, call: str) -> None:
        if result < 0:
            raise OSError(f"{call} failed (HRESULT 0x{result & 0xFFFFFFFF:08x})")

    def open(self, name: str) -> None:
        result = self._dll.SimConnect_Open(
            ctypes.byref(self._handle), name.encode(), None, 0, None, 0
        )
        self._check(result, "SimConnect_Open")

    def add_to_data_definition(self, define_id: int, datum: str, units: str, datatype: int) -> None:
        unit = units.encode() if units else None
        result = self._dll.SimConnect_AddToDataDefinition(
            self._handle, define_id, datum.encode(), unit, datatype, 0.0, 0xFFFFFFFF
        )
        self._check(result, f"AddToDataDefinition({datum})")

    def request_data_on_sim_object(
        self, request_id: int, define_id: int, period: int, flags: int = 0, interval: int = 0
    ) -> None:
        result = self._dll.SimConnect_RequestDataOnSimObject(
            self._handle, request_id, define_id, OBJECT_ID_USER, period, flags, 0, interval, 0
        )
        self._check(result, "RequestDataOnSimObject")

    def subscribe_to_system_event(self, event_id: int, name: str) -> None:
        result = self._dll.SimConnect_SubscribeToSystemEvent(self._handle, event_id, name.encode())
        self._check(result, f"SubscribeToSystemEvent({name})")

    def get_next_dispatch(self) -> tuple[int, bytes] | None:
        pointer = ctypes.c_void_p()
        size = ctypes.c_uint32()
        result = self._dll.SimConnect_GetNextDispatch(
            self._handle, ctypes.byref(pointer), ctypes.byref(size)
        )
        if result < 0 or not pointer.value or size.value < RECV_HEADER.size:
            return None  # E_FAIL: nothing waiting
        raw = ctypes.string_at(pointer.value, size.value)
        return RECV_HEADER.unpack_from(raw)[2], raw

    def close(self) -> None:
        if self._handle.value:
            self._dll.SimConnect_Close(self._handle)
            self._handle = ctypes.c_void_p()


@dataclass(frozen=True, slots=True)
class Datum:
    key: str
    name: str
    units: str
    datatype: int = FLOAT64


def decode(data: bytes, offset: int, datums: tuple[Datum, ...]) -> dict[str, Any]:
    """The values of one definition, packed in order (SimConnect adds no padding)."""
    out: dict[str, Any] = {}
    for datum in datums:
        size = SIZES[datum.datatype]
        chunk = data[offset : offset + size]
        if len(chunk) < size:
            break
        if datum.datatype in FORMATS:
            out[datum.key] = struct.unpack(FORMATS[datum.datatype], chunk)[0]
        else:
            out[datum.key] = chunk.split(b"\0", 1)[0].decode("utf-8", "replace").strip()
        offset += size
    return out


def encode(values: dict[str, Any], datums: tuple[Datum, ...]) -> bytes:
    """The inverse of ``decode``: how the fake simulator packs data."""
    out = bytearray()
    for datum in datums:
        value = values.get(datum.key)
        if datum.datatype in FORMATS:
            number = 0 if value is None else value
            if datum.datatype in (INT32, INT64):
                number = int(number)
            out += struct.pack(FORMATS[datum.datatype], number)
        else:
            text = str(value or "").encode()[: SIZES[datum.datatype] - 1]
            out += text.ljust(SIZES[datum.datatype], b"\0")
    return bytes(out)
