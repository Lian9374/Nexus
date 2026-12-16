"""Incremental SSE frame decoding, independent of HTTP or provider."""

import codecs
import re
from collections.abc import Iterator
from dataclasses import dataclass

from .errors import GatewayError

_NEWLINE = re.compile(r"[\r\n]")


@dataclass(frozen=True, slots=True)
class Frame:
    data: str
    event: str = "message"
    event_id: str = ""


class SSEParser:
    def __init__(self, max_event_chars: int = 256_000) -> None:
        if max_event_chars < 1:
            raise ValueError("Event limit must be positive")
        self._decoder = codecs.getincrementaldecoder("utf-8-sig")()
        self._limit = max_event_chars
        self._line: list[str] = []
        self._line_size = 0
        self._data_size = 0
        self._data: list[str] = []
        self._event = ""
        self._id = ""
        self._cr = False

    def feed(self, chunk: bytes) -> Iterator[Frame]:
        try:
            text = self._decoder.decode(chunk)
        except UnicodeDecodeError:
            raise GatewayError("SSE_INVALID_UTF8") from None
        start = 0
        for match in _NEWLINE.finditer(text):
            index = match.start()
            if match.group() == "\n" and self._cr and index == start:
                self._cr = False
                start = index + 1
                continue
            self._append(text[start:index])
            frame = self._line_end()
            self._cr = match.group() == "\r"
            start = index + 1
            if frame is not None:
                yield frame
        if start < len(text):
            self._cr = False
            self._append(text[start:])

    def finish(self) -> None:
        try:
            self._decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            raise GatewayError("SSE_INVALID_UTF8") from None
        if self._line or self._data or self._event:
            raise GatewayError("SSE_INCOMPLETE_FRAME", stage="stream", retryable=True)

    def _append(self, piece: str) -> None:
        self._line_size += len(piece)
        if self._line_size + self._data_size > self._limit:
            raise GatewayError("SSE_EVENT_LIMIT")
        if piece:
            self._line.append(piece)

    def _line_end(self) -> Frame | None:
        line = "".join(self._line)
        self._line.clear()
        self._line_size = 0
        if not line:
            frame = (
                Frame("\n".join(self._data), self._event or "message", self._id)
                if self._data
                else None
            )
            self._data.clear()
            self._data_size = 0
            self._event = ""
            return frame
        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "data":
            self._data.append(value)
            self._data_size += len(value) + 1
        elif field == "event":
            self._event = value
        elif field == "id" and "\x00" not in value:
            self._id = value
        return None
