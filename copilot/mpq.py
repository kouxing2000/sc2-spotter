"""Writing an MPQ archive (a .SC2Map), for maps made in code (copilot/team_maps.py), and reading
one: mpyq parses the header and the tables, read_file reads the files (mpyq's own reading takes a
full sector stored as it is for a compressed one; 2026-11-27).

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

import bz2
import struct
import zlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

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


Store = Callable[[bytes], tuple[bytes, int]]  # a file's contents -> stored bytes, block flags


def single_unit(data: bytes, level: int = 9) -> tuple[bytes, int]:
    """Whole, zlib-compressed when that is smaller (how this writes every file)."""
    packed = bytes([ZLIB]) + zlib.compress(data, level)
    if len(packed) < len(data):
        return packed, FILE_EXISTS | FILE_SINGLE_UNIT | FILE_COMPRESS
    return data, FILE_EXISTS | FILE_SINGLE_UNIT


def pack(files: Mapping[str, bytes], store: Store = single_unit) -> bytes:
    """The archive's bytes: `files` (name -> contents, in this order) and a (listfile).
    `store`: how each file is stored (tests write sectors, as the map editor does)."""
    names = [n for n in files if n != LISTFILE]
    contents = [files[n] for n in names]
    names.append(LISTFILE)
    contents.append(("\r\n".join(names[:-1]) + "\r\n").encode("utf-8"))
    body = bytearray()
    blocks = []
    for data in contents:
        stored, flags = store(data)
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


def write(path: Path, files: Mapping[str, bytes], level: int = 9) -> None:
    """The archive at `path` (written whole, then renamed into place). `level`: zlib's, 9 the
    smallest; a team map's launch copy takes 1 (copilot/start_pins.py: 0.3 s, not 1.8)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    partial.write_bytes(pack(files, lambda data: single_unit(data, level)))
    partial.replace(path)


def read_all(path: Path) -> dict[str, bytes]:
    """Every file an archive lists ((listfile)), in its order; the (listfile) and (attributes)
    themselves are left out (a new archive writes its own list). mpyq parses the header and
    the tables; the files are read here (read_file). Raises ValueError, naming the file, for
    one this cannot read (copilot maps says it, no crash)."""
    import mpyq

    try:
        archive = mpyq.MPQArchive(str(path), listfile=False)
    except Exception as e:  # not an MPQ, a damaged one: mpyq's own errors
        raise ValueError(f"{path.name}: not an archive this reads ({e})") from e
    listed = read_file(archive, LISTFILE, path.name).decode("utf-8")
    out: dict[str, bytes] = {}
    for name in listed.splitlines():
        if name and name not in (LISTFILE, "(attributes)"):
            out[name] = read_file(archive, name, path.name)
    return out


FILE_IMPLODE = 0x00000100  # PKWARE's implode, the oldest compression (not in SC2 maps seen)
FILE_ENCRYPTED = 0x00010000
FILE_SECTOR_CRC = 0x04000000  # a checksum per sector after the sectors (not checked here)
BZIP2 = 0x10
# The compression byte's names (StormLib's; masks combine: 0x22 is zlib after sparse)
COMPRESSIONS = {
    0x01: "Huffman",
    ZLIB: "zlib",
    0x08: "PKWARE implode",
    BZIP2: "bzip2",
    0x12: "LZMA",
    0x20: "sparse",
    0x40: "ADPCM mono",
    0x80: "ADPCM stereo",
}


def read_file(archive: Any, name: str, where: str) -> bytes:
    """One file of an mpyq MPQArchive, by the format's rule: a file of several sectors keeps a
    table of where each starts, and a sector is compressed only when it is stored shorter than
    it is (its own length, a whole sector but the last). mpyq compares with what is left of the
    whole file instead, so it "decompresses" a full sector stored as it is: the JPG screenshots
    of the 2026 ladder's 2v2 maps (Yellowjacket, FieldsofDeathCE, UndercurrentLE: "Unsupported
    compression type", 2026-11-27). Compressed: zlib or bzip2; anything else is named."""
    entry = archive.get_hash_table_entry(name)
    if entry is None:
        raise ValueError(f"{where}: {name} is listed but not in the archive")
    block = archive.block_table[entry.block_table_index]
    if not block.flags & FILE_EXISTS:
        raise ValueError(f"{where}: {name} is listed but deleted")
    if block.size == 0:
        return b""
    for flag, what in ((FILE_ENCRYPTED, "encrypted"), (FILE_IMPLODE, "PKWARE-imploded")):
        if block.flags & flag:
            raise ValueError(f"{where}: {name} is {what}, which this does not read")
    archive.file.seek(block.offset + archive.header["offset"])
    data: bytes = archive.file.read(block.archived_size)
    if not block.flags & FILE_COMPRESS:  # stored as it is, sectors or not
        return data[: block.size]
    if block.flags & FILE_SINGLE_UNIT:
        return _unpack(data, f"{name}", where) if len(data) < block.size else data
    sector = 512 << archive.header["sector_size_shift"]
    count = -(-block.size // sector)
    table = count + 1 + (1 if block.flags & FILE_SECTOR_CRC else 0)
    starts = struct.unpack(f"<{table}I", data[: 4 * table])
    out = bytearray()
    for i in range(count):
        part = data[starts[i] : starts[i + 1]]
        whole = min(sector, block.size - i * sector)
        out += _unpack(part, f"{name} sector {i}", where) if len(part) < whole else part
    if len(out) != block.size:
        raise ValueError(f"{where}: {name} reads as {len(out)} bytes, not {block.size}")
    return bytes(out)


def _unpack(data: bytes, what: str, where: str) -> bytes:
    """A compressed sector (or file): its compression byte, then the stream."""
    kind = data[0] if data else -1
    if kind == ZLIB:
        return zlib.decompress(data[1:])
    if kind == BZIP2:
        return bz2.decompress(data[1:])
    bits = [n for k, n in COMPRESSIONS.items() if k != 0x12 and kind > 0 and kind & k == k]
    named = COMPRESSIONS.get(kind) or " + ".join(bits) or "unknown"
    raise ValueError(
        f"{where}: {what} is compressed with {kind:#04x} ({named}); this reads zlib and bzip2"
    )
