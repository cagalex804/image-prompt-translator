"""Read a ZIP member from an HTTP server that supports byte ranges."""

import io
import re
import urllib.request
from zipfile import ZipFile


class _HTTPRangeFile(io.RawIOBase):
    def __init__(self, url: str, max_read: int):
        super().__init__()
        self._url = url
        self._max_read = max_read
        self._position = 0
        self._size = None
        self._get_range(0, 0)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._position

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_CUR:
            offset += self._position
        elif whence == io.SEEK_END:
            offset += self._size
        elif whence != io.SEEK_SET:
            raise ValueError("invalid seek origin")
        if offset < 0:
            raise OSError("cannot seek before the start of the archive")
        self._position = offset
        return offset

    def read(self, size: int = -1) -> bytes:
        remaining = self._size - self._position
        length = remaining if size < 0 else min(size, remaining)
        if length <= 0:
            return b""
        if length > self._max_read:
            raise ValueError("archive read exceeds the download limit")
        data = self._get_range(self._position, self._position + length - 1)
        self._position += length
        return data

    def _get_range(self, start: int, end: int) -> bytes:
        request = urllib.request.Request(
            self._url,
            headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"},
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            content_range = response.headers.get("Content-Range", "")
            span = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", content_range)
            if response.status != 206 or span is None:
                raise OSError("archive server does not support HTTP byte ranges")
            received_start, received_end, total = map(int, span.groups())
            if (received_start, received_end) != (start, end) or total <= end:
                raise OSError("archive server returned a different byte range")
            if self._size is not None and total != self._size:
                raise OSError("remote archive size changed during download")
            expected = end - start + 1
            data = response.read(expected + 1)
            if len(data) != expected:
                raise OSError("incomplete HTTP response for archive range")
            self._size = total
            self._url = response.geturl()
            return data


def read_zip_member(url: str, member_name: str, *, max_member_bytes: int) -> bytes:
    if max_member_bytes <= 0:
        raise ValueError("the ZIP member size limit must be positive")
    # ZIP can read the central directory and its trailing comment in addition to the member.
    with _HTTPRangeFile(url, max(max_member_bytes, 1024 * 1024)) as source:
        with ZipFile(source) as archive:
            member = archive.getinfo(member_name)
            if max(member.file_size, member.compress_size) > max_member_bytes:
                raise ValueError("ZIP member exceeds the download limit")
            return archive.read(member)
