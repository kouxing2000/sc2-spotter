"""Writing an MPQ archive (a .SC2Map), for maps made in code (copilot/team_maps.py).

mpyq (burnysc2's dependency) reads MPQs but cannot write them, so this writes the oldest and
simplest form, format 1 (a 32-byte header), which every MPQ reader takes:

  header      "MPQ\\x1a", header size 32, archive size, format 0, sector size shift
  files       each one whole ("single unit"), zlib-compressed (a 0x02 byte, then the zlib
              stream) when that is smaller, else stored as it is; nothing encrypted
  hash table  where each name is: two hashes of the name, its locale (0) and its block; a
              power of two long, found from a third hash, linear probing; encrypted
  block table each file's offset, stored size, size and flags; encrypted

plus a "(listfile)" naming the files, so mpyq and the editor can list them. The hashes and the
encryption are the standard ones (the same table mpyq decrypts with; tests check that). SC2
refuses an unpacked map folder ("InvalidMapPath"), so a map made in code is written this way.
Names use backslashes, as inside SC2 maps (enUS.SC2Data\\LocalizedData\\GameStrings.txt).
"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Mapping
from pathlib import Path

MAGIC = b"MPQ\x1a"
HEADER_SIZE = 32
SECTOR_SHIFT = 3  # 512 << 3 = 4096-byte sectors (single-unit files do not use them)
FILE_EXISTS = 0x80000000
FILE_SINGLE_UNIT = 0x01000000
FILE_COMPRESS = 0x00000200
ZLIB = 0x02  # the compression byte before a zlib stream
HASH_OFFSET, HASH_A, HASH_B, HASH_TABLE = 0, 1, 2, 3
FREE = 0xFFFFFFFF
LISTFILE = "(listfile)"
MASK = 0xFFFFFFFF


def _encryption_table() -> list[int]:
    seed = 0x00100001
    table = [0] * 0x500
    for i in range(0x100):
        index = i
        for _ in range(5):
            seed = (seed * 125 + 3) % 0x2AAAAB
            high = (seed & 0xFFFF) << 0x10
            seed = (seed * 125 + 3) % 0x2AAAAB
            table[index] = high | (seed & 0xFFFF)
            index += 0x100
    return table


TABLE = _encryption_table()


def mpq_hash(name: str, kind: int) -> int:
    """The MPQ hash of a file name (case does not matter; / is \\)."""
    seed1, seed2 = 0x7FED7FED, 0xEEEEEEEE
    for ch in name.replace("/", "\\").upper().encode("utf-8"):
        value = TABLE[(kind << 8) + ch]
        seed1 = (value ^ (seed1 + seed2)) & MASK
        seed2 = (ch + seed1 + seed2 + (seed2 << 5) + 3) & MASK
    return seed1


def encrypt(data: bytes, key: int) -> bytes:
    """The MPQ table encryption (data a multiple of 4 bytes)."""
    seed1, seed2 = key, 0xEEEEEEEE
    out = bytearray()
    for (value,) in struct.iter_unpack("<I", data):
        seed2 = (seed2 + TABLE[0x400 + (seed1 & 0xFF)]) & MASK
        out += struct.pack("<I", (value ^ (seed1 + seed2)) & MASK)
        seed1 = ((((~seed1) << 0x15) + 0x11111111) | (seed1 >> 0x0B)) & MASK
        seed2 = (value + seed2 + (seed2 << 5) + 3) & MASK
    return bytes(out)


def pack(files: Mapping[str, bytes]) -> bytes:
    """The archive's bytes: `files` (name -> contents, in this order) and a (listfile)."""
    names = [n for n in files if n != LISTFILE]
    contents = [files[n] for n in names]
    names.append(LISTFILE)
    contents.append(("\r\n".join(names[:-1]) + "\r\n").encode("utf-8"))
    body = bytearray()
    blocks = []
    for data in contents:
        packed = bytes([ZLIB]) + zlib.compress(data, 9)
        if len(packed) < len(data):
            stored, flags = packed, FILE_EXISTS | FILE_SINGLE_UNIT | FILE_COMPRESS
        else:
            stored, flags = data, FILE_EXISTS | FILE_SINGLE_UNIT
        blocks.append((HEADER_SIZE + len(body), len(stored), len(data), flags))
        body += stored
    size = 16
    while size < 2 * len(names):  # at most half full: short probes
        size *= 2
    slots: list[tuple[int, int, int, int, int]] = [(FREE, FREE, 0xFFFF, 0xFFFF, FREE)] * size
    for index, name in enumerate(names):
        at = mpq_hash(name, HASH_OFFSET) & (size - 1)
        while slots[at][4] != FREE:
            at = (at + 1) % size
        slots[at] = (mpq_hash(name, HASH_A), mpq_hash(name, HASH_B), 0, 0, index)
    hash_table = b"".join(struct.pack("<IIHHI", *s) for s in slots)
    block_table = b"".join(struct.pack("<IIII", *b) for b in blocks)
    hash_at = HEADER_SIZE + len(body)
    block_at = hash_at + len(hash_table)
    total = block_at + len(block_table)
    header = struct.pack(
        "<4sIIHHIIII",
        MAGIC,
        HEADER_SIZE,
        total,
        0,
        SECTOR_SHIFT,
        hash_at,
        block_at,
        size,
        len(blocks),
    )
    return (
        header
        + bytes(body)
        + encrypt(hash_table, mpq_hash("(hash table)", HASH_TABLE))
        + encrypt(block_table, mpq_hash("(block table)", HASH_TABLE))
    )


def write(path: Path, files: Mapping[str, bytes]) -> None:
    """The archive at `path` (written whole, then renamed into place)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    partial.write_bytes(pack(files))
    partial.replace(path)


def read_all(path: Path) -> dict[str, bytes]:
    """Every file an archive lists ((listfile)), in its order, read with mpyq; the (listfile)
    and (attributes) themselves are left out (a new archive writes its own list)."""
    import mpyq

    archive = mpyq.MPQArchive(str(path))
    out: dict[str, bytes] = {}
    for raw in archive.files or []:
        name = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        if name in (LISTFILE, "(attributes)"):
            continue
        data = archive.read_file(name)
        if data is None:  # mpyq gives None for a missing file and for an empty one
            entry = archive.get_hash_table_entry(name)
            if entry is None or archive.block_table[entry.block_table_index].size != 0:
                raise ValueError(f"{path.name}: {name} is listed but cannot be read")
            data = b""
        out[name] = data
    return out
