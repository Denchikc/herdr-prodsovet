"""Prepare a read-only image or Blender preview within the Herdr asset directory."""
from contextlib import ExitStack
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import sys
from tempfile import NamedTemporaryFile
import zlib


MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".webp": (b"RIFF",),
    ".bmp": (b"BM",),
}


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def embedded_thumbnail(path):
    with ExitStack() as stack:
        stream = stack.enter_context(path.open("rb"))
        magic = stream.read(4)
        stream.seek(0)
        if magic[:2] == b"\x1f\x8b":
            stream = stack.enter_context(gzip.GzipFile(fileobj=stream))
        elif magic == b"\x28\xb5\x2f\xfd":
            try:
                from compression import zstd
            except ImportError:
                try:
                    import zstandard
                except ImportError:
                    return None
                reader = zstandard.ZstdDecompressor(max_window_size=MAX_IMAGE_BYTES)
                try:
                    with reader.stream_reader(stream) as compressed:
                        return read_thumbnail(compressed)
                except zstandard.ZstdError:
                    return None
            else:
                stream = stack.enter_context(zstd.open(
                    stream, options={zstd.DecompressionParameter.window_log_max: 23}))
        return read_thumbnail(stream)


def read_thumbnail(stream):
    header = stream.read(12)
    if not header.startswith(b"BLENDER") or len(header) != 12:
        return None
    if header[7:12] == b"17-01":
        if stream.read(5)[:1] != b"v":
            return None
        block_size, endian, length_at, length_type = 32, "<", 16, "q"
    elif header[7:8] in (b"_", b"-") and header[8:9] in (b"v", b"V"):
        block_size = 20 if header[7:8] == b"_" else 24
        endian = "<" if header[8:9] == b"v" else ">"
        length_at, length_type = 4, "i"
    else:
        return None
    for _ in range(16):
        block = stream.read(block_size)
        if len(block) != block_size:
            return None
        length = struct.unpack_from(endian + length_type, block, length_at)[0]
        if block[:4] == b"REND" and 0 <= length <= 4096:
            stream.read(length)
            continue
        if block[:4] != b"TEST" or not 8 <= length <= MAX_IMAGE_BYTES:
            return None
        dimensions = stream.read(8)
        if len(dimensions) != 8:
            return None
        width, height = struct.unpack(endian + "ii", dimensions)
        size = width * height * 4
        if not (0 < width <= 2048 and 0 < height <= 2048 and size <= length - 8):
            return None
        pixels = stream.read(size)
        if len(pixels) != size:
            return None
        stride = width * 4
        scanlines = b"".join(b"\0" + pixels[i:i + stride] for i in range(size - stride, -1, -stride))
        return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                + png_chunk(b"IDAT", zlib.compress(scanlines)) + png_chunk(b"IEND", b""))
    return None


def image_bytes(path, suffix):
    if not path.is_file() or path.stat().st_size > MAX_IMAGE_BYTES:
        return None
    with path.open("rb") as picture:
        data = picture.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES or not data.startswith(IMAGE_SIGNATURES[suffix]):
        return None
    if suffix == ".webp" and data[8:12] != b"WEBP":
        return None
    return data


def preview(path, app_home):
    if not path.is_absolute() or not path.is_file():
        return None
    suffix = path.suffix.lower()
    source = path.name
    if suffix in IMAGE_SIGNATURES:
        content = image_bytes(path, suffix)
    elif suffix == ".blend":
        for suffix in (".png", ".jpg", ".jpeg"):
            sibling = path.with_suffix(suffix)
            content = image_bytes(sibling, suffix)
            if content:
                source = sibling.name
                break
        else:
            suffix, source, content = ".png", "embedded", embedded_thumbnail(path)
    else:
        return None
    if not content:
        return None
    asset = Path("data/file-preview") / (sha256(content).hexdigest() + suffix)
    target = app_home / asset
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file():
        with NamedTemporaryFile(dir=target.parent, delete=False) as buffer:
            temporary = Path(buffer.name)
            buffer.write(content)
        try:
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return {"asset": asset.as_posix(), "source": source}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(preview(Path(sys.argv[1]), Path(sys.argv[2]))))
    except (OSError, EOFError, ValueError) as error:
        print(json.dumps({"error": type(error).__name__}))
