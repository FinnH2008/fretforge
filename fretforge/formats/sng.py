"""Lesen und Schreiben des Clone-Hero-Containerformats `.sng` (SNGPKG, Version 1).

Spezifikation: https://github.com/mdsitton/SngFileFormat
Alles little-endian. Aufbau: Header, Metadata, FileIndex, FileData.
Dateiinhalte werden mit einer 16-Byte-XOR-Maske maskiert.
"""

from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass, field

import numpy as np

MAGIC = b"SNGPKG"
VERSION = 1

_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(10)} | {f"LPT{i}" for i in range(10)}
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')


def _mask(data: bytes, xor_mask: bytes) -> bytes:
    # xorKey = xorMask[i % 16] ^ (i & 0xFF). Das Muster wiederholt sich alle 256 Bytes,
    # daher den Schlüssel einmal bauen und per int-XOR blockweise anwenden.
    if not data:
        return b""
    key = np.frombuffer(bytes(xor_mask[i % 16] ^ (i & 0xFF) for i in range(256)), dtype=np.uint8)
    arr = np.frombuffer(data, dtype=np.uint8)
    return (arr ^ np.resize(key, arr.shape[0])).tobytes()


def clean_metadata_value(value: str) -> str:
    return value.replace(";", ",").replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()


def validate_filename(name: str) -> None:
    for part in name.split("/"):
        stem = part.split(".")[0].upper()
        if not part or _BAD_CHARS.search(part) or ".." in part or part.endswith((".", " ")) or stem in _RESERVED_NAMES:
            raise ValueError(f"Ungültiger Dateiname im SNG-Container: {name!r}")
    if len(name.encode("utf-8")) > 255:
        raise ValueError(f"Dateiname zu lang: {name!r}")


@dataclass
class SngPackage:
    metadata: dict[str, str] = field(default_factory=dict)
    files: dict[str, bytes] = field(default_factory=dict)

    def to_bytes(self, xor_mask: bytes | None = None) -> bytes:
        xor_mask = xor_mask if xor_mask is not None else os.urandom(16)
        if len(xor_mask) != 16:
            raise ValueError("xor_mask muss 16 Bytes lang sein")

        header = MAGIC + struct.pack("<I", VERSION) + xor_mask

        meta_body = bytearray()
        for key, value in self.metadata.items():
            if any(c in key for c in ";=\r\n"):
                raise ValueError(f"Ungültiger Metadaten-Schlüssel: {key!r}")
            k = key.encode("utf-8")
            v = clean_metadata_value(str(value)).encode("utf-8")
            meta_body += struct.pack("<i", len(k)) + k + struct.pack("<i", len(v)) + v
        meta_section = struct.pack("<Q", len(meta_body) + 8) + struct.pack("<Q", len(self.metadata)) + meta_body

        names = list(self.files)
        for n in names:
            validate_filename(n)
        index_body_len = sum(1 + len(n.encode("utf-8")) + 16 for n in names)
        index_len_total = 8 + 8 + index_body_len
        data_start = len(header) + len(meta_section) + index_len_total + 8  # + fileDataLen-Feld

        index_body = bytearray()
        offset = data_start
        for n in names:
            nb = n.encode("utf-8")
            size = len(self.files[n])
            index_body += struct.pack("<B", len(nb)) + nb + struct.pack("<QQ", size, offset)
            offset += size
        index_section = struct.pack("<Q", index_body_len + 8) + struct.pack("<Q", len(names)) + index_body

        total_data = sum(len(self.files[n]) for n in names)
        out = bytearray(header + meta_section + index_section + struct.pack("<Q", total_data))
        for n in names:
            out += _mask(self.files[n], xor_mask)
        return bytes(out)

    def write(self, path: str | os.PathLike) -> None:
        with open(path, "wb") as fh:
            fh.write(self.to_bytes())

    @classmethod
    def from_bytes(cls, data: bytes) -> "SngPackage":
        if data[:6] != MAGIC:
            raise ValueError("Keine SNG-Datei (SNGPKG-Kennung fehlt)")
        pos = 6
        (version,) = struct.unpack_from("<I", data, pos)
        pos += 4
        if version != VERSION:
            raise ValueError(f"Nicht unterstützte SNG-Version {version}")
        xor_mask = data[pos : pos + 16]
        pos += 16

        (meta_len,) = struct.unpack_from("<Q", data, pos)
        pos += 8
        meta_end = pos + meta_len
        (meta_count,) = struct.unpack_from("<Q", data, pos)
        pos += 8
        metadata: dict[str, str] = {}
        for _ in range(meta_count):
            (kl,) = struct.unpack_from("<i", data, pos)
            pos += 4
            key = data[pos : pos + kl].decode("utf-8")
            pos += kl
            (vl,) = struct.unpack_from("<i", data, pos)
            pos += 4
            metadata[key] = data[pos : pos + vl].decode("utf-8")
            pos += vl
        pos = meta_end

        (index_len,) = struct.unpack_from("<Q", data, pos)
        pos += 8
        index_end = pos + index_len
        (file_count,) = struct.unpack_from("<Q", data, pos)
        pos += 8
        entries = []
        for _ in range(file_count):
            nl = data[pos]
            pos += 1
            name = data[pos : pos + nl].decode("utf-8")
            pos += nl
            size, offset = struct.unpack_from("<QQ", data, pos)
            pos += 16
            entries.append((name, size, offset))
        pos = index_end
        files = {name: _mask(data[off : off + size], xor_mask) for name, size, off in entries}
        return cls(metadata=metadata, files=files)

    @classmethod
    def read(cls, path: str | os.PathLike) -> "SngPackage":
        with open(path, "rb") as fh:
            return cls.from_bytes(fh.read())


def read_info(path: str | os.PathLike) -> tuple[dict[str, str], dict[str, tuple[int, int]], bytes]:
    """Liest nur Kopf, Metadaten und Dateiindex (wenige KB), nicht die Audiodaten.

    Rückgabe: (Metadaten, {Dateiname: (Größe, Offset)}, XOR-Maske)
    """
    with open(path, "rb") as fh:
        head = fh.read(26)
        if head[:6] != MAGIC:
            raise ValueError("Keine SNG-Datei (SNGPKG-Kennung fehlt)")
        (version,) = struct.unpack_from("<I", head, 6)
        if version != VERSION:
            raise ValueError(f"Nicht unterstützte SNG-Version {version}")
        xor_mask = head[10:26]
        (meta_len,) = struct.unpack("<Q", fh.read(8))
        if meta_len > 8 << 20:
            raise ValueError("Metadaten unplausibel groß")
        meta = fh.read(meta_len)
        pos = 0
        (count,) = struct.unpack_from("<Q", meta, pos)
        pos += 8
        metadata: dict[str, str] = {}
        for _ in range(count):
            (kl,) = struct.unpack_from("<i", meta, pos)
            pos += 4
            key = meta[pos : pos + kl].decode("utf-8", errors="replace")
            pos += kl
            (vl,) = struct.unpack_from("<i", meta, pos)
            pos += 4
            metadata[key] = meta[pos : pos + vl].decode("utf-8", errors="replace")
            pos += vl
        (index_len,) = struct.unpack("<Q", fh.read(8))
        if index_len > 8 << 20:
            raise ValueError("Dateiindex unplausibel groß")
        idx = fh.read(index_len)
        pos = 0
        (fcount,) = struct.unpack_from("<Q", idx, pos)
        pos += 8
        entries: dict[str, tuple[int, int]] = {}
        for _ in range(fcount):
            nl = idx[pos]
            pos += 1
            name = idx[pos : pos + nl].decode("utf-8", errors="replace")
            pos += nl
            size, offset = struct.unpack_from("<QQ", idx, pos)
            pos += 16
            entries[name] = (size, offset)
    return metadata, entries, xor_mask


def read_file(path: str | os.PathLike, name: str, max_size: int = 16 << 20) -> bytes | None:
    """Holt eine einzelne Datei (z. B. album.jpg) aus einer .sng, ohne den Rest zu laden."""
    _, entries, xor_mask = read_info(path)
    if name not in entries or entries[name][0] > max_size:
        return None
    size, offset = entries[name]
    with open(path, "rb") as fh:
        fh.seek(offset)
        return _mask(fh.read(size), xor_mask)
