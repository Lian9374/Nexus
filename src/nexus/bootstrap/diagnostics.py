"""A minimal JSON Lines logging adapter. Only validated LogRecords are accepted."""

from typing import TextIO

from ..core.errors import LogRecord


def write_log(target: TextIO, record: LogRecord) -> None:
    """Write a diagnostic and report output failures separately from execution."""
    line = record.model_dump_json() + "\n"
    if target.write(line) != len(line):
        raise OSError("Incomplete Nexus log write")
    target.flush()
