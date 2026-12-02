"""Bounded ZIP validation shared by the publisher and the player."""
import ast
from io import BytesIO
from pathlib import PurePosixPath, PureWindowsPath
import re
import stat
import struct
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib

MAX_PAYLOAD = 32 * 1024 * 1024
MAX_EXTRACTED = 128 * 1024 * 1024
MAX_PYTHON = 1024 * 1024
MAX_MEMBERS = 512
CHUNK = 1024 * 1024
SAFE_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_ .-]{0,79}")
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)),
            *(f"LPT{i}" for i in range(10))}


class ArchiveError(ValueError):
    pass


def safe_parts(name):
    parts = name.split("/")
    if not name or len(name) > 180 or len(parts) > 12 or any(
        not SAFE_PART.fullmatch(part) or part.endswith((".", " "))
        or part.split(".", 1)[0].rstrip().upper() in RESERVED
        for part in parts
    ):
        raise ArchiveError("Use short, portable relative paths without links or Windows device names.")
    return tuple(parts)


def validate_entry(kind, name):
    parts = safe_parts(name)
    suffix = PurePosixPath(name).suffix.lower()
    if kind == "python" and (len(parts) != 1 or suffix != ".py"):
        raise ArchiveError("A single Python upload needs a .py entry filename.")
    if kind == "zip" and suffix not in {".py", ".exe"}:
        raise ArchiveError("An archive entry point must be a .py or .exe file.")
    return parts


def _members(archive):
    entries = {}
    names = {}
    directory_paths = set()
    total = 0
    infos = archive.infolist()
    if not 0 < len(infos) <= MAX_MEMBERS:
        raise ArchiveError("The game ZIP must have 1 to 512 entries.")
    for info in infos:
        name = info.orig_filename
        directory = name.endswith("/")
        parts = safe_parts(name[:-1] if directory else name)
        mode = stat.S_IFMT(info.external_attr >> 16)
        if (mode not in {0, stat.S_IFDIR if directory else stat.S_IFREG}
                or info.external_attr & 0x400 or info.flag_bits & 1
                or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or (directory and info.file_size)):
            raise ArchiveError("ZIP entries must be regular, unencrypted files or directories.")
        normalized = tuple(part.lower() for part in parts)
        if normalized in entries:
            raise ArchiveError("The ZIP contains duplicate or case-conflicting paths.")
        entries[normalized] = (info, parts)
        for depth in range(1, len(parts) + 1):
            prefix, spelling = normalized[:depth], parts[:depth]
            if names.setdefault(prefix, spelling) != spelling:
                raise ArchiveError("The ZIP contains duplicate or case-conflicting paths.")
            if depth < len(parts) or directory:
                directory_paths.add(prefix)
        total += info.file_size
        if total > MAX_EXTRACTED:
            raise ArchiveError("The ZIP exceeds the 128 MiB extraction limit.")
    if any(key in directory_paths and not info.is_dir()
           for key, (info, _) in entries.items()):
        raise ArchiveError("The ZIP uses a file as a directory.")
    return entries.values()


def validate_python(source):
    if not 0 < len(source) <= MAX_PYTHON:
        raise ArchiveError("The Python entry must be non-empty and no larger than 1 MiB.")
    try:
        ast.parse(source, filename="<game entry>")
    except (SyntaxError, RecursionError, ValueError) as exc:
        raise ArchiveError("The Python entry could not be parsed.") from exc


def _check_exe(archive, info):
    with archive.open(info) as stream:
        header = stream.read(64)
        if len(header) == 64 and header.startswith(b"MZ"):
            offset = struct.unpack_from("<I", header, 60)[0]
            if 64 <= offset <= min(info.file_size - 24, 8192):
                stream.seek(offset)
                pe = stream.read(24)
                if len(pe) == 24 and pe.startswith(b"PE\0\0") and not struct.unpack_from("<H", pe, 22)[0] & 0x2000:
                    return
    raise ArchiveError("The .exe entry must be a Windows PE executable.")


def process_game_zip(data, entry, destination=None):
    """Validate every entry and its CRC. Extract only into a new private temp directory."""
    entry_parts = validate_entry("zip", entry)
    if len(data) > MAX_PAYLOAD:
        raise ArchiveError("The game ZIP exceeds the 32 MiB upload limit.")
    try:
        with ZipFile(BytesIO(data)) as archive:
            members = _members(archive)
            target = next((info for info, parts in members
                           if parts == entry_parts and not info.is_dir()), None)
            if target is None:
                raise ArchiveError("The entry point must exactly match a file in the ZIP.")
            if PureWindowsPath(entry).suffix.lower() == ".exe":
                _check_exe(archive, target)
            else:
                with archive.open(target) as script:
                    validate_python(script.read(MAX_PYTHON + 1))
            consumed = 0
            for info, parts in members:
                path = destination.joinpath(*parts) if destination is not None else None
                if info.is_dir():
                    if path is not None:
                        path.mkdir(parents=True, exist_ok=True)
                    continue
                if path is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as stream:
                    output = path.open("xb") if path is not None else None
                    try:
                        count = 0
                        while chunk := stream.read(CHUNK):
                            count += len(chunk)
                            consumed += len(chunk)
                            if count > info.file_size or consumed > MAX_EXTRACTED:
                                raise ArchiveError("The ZIP exceeded its declared extraction size.")
                            if output is not None:
                                output.write(chunk)
                        if count != info.file_size:
                            raise ArchiveError("A ZIP entry has an incorrect size.")
                    finally:
                        if output is not None:
                            output.close()
    except (BadZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error) as exc:
        raise ArchiveError("The game ZIP is corrupt or uses unsupported features.") from exc
    return destination.joinpath(*entry_parts) if destination is not None else None
