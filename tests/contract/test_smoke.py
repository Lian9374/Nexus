import json
from pathlib import Path

from nexus.bootstrap.smoke import run_smoke
from nexus.core.events import Event, EventType
from nexus.core.state import RunState
from nexus.core.stream import StreamAssembler, StreamEvent


def test_foundation_smoke_reproducible_and_stream_fixture_reusable(tmp_path):
    assert run_smoke(tmp_path).state is RunState.COMPLETED
    reference = Path(__file__).resolve().parents[2] / "evidence" / "p1-1"
    for name in ("P1_1_SMOKE_TRACE.jsonl", "P1_1_STREAM_FIXTURE.jsonl", "P1_1_MESSAGES.json"):
        assert (tmp_path / name).read_bytes() == (reference / name).read_bytes()
    events = [
        Event.from_json(row)
        for row in (tmp_path / "P1_1_SMOKE_TRACE.jsonl").read_text().splitlines()
    ]
    assert [event.sequence for event in events] == list(range(len(events)))
    assert sum(event.type is EventType.RUN_COMPLETED for event in events) == 1
    assert all(event.trace == events[0].trace for event in events)
    assembler = StreamAssembler()
    for row in (tmp_path / "P1_1_STREAM_FIXTURE.jsonl").read_text().splitlines():
        assembled = assembler.push(StreamEvent.from_json(row))
    assert assembled is not None and len(assembled.tool_calls) == 1
    data = json.loads((tmp_path / "P1_1_MESSAGES.json").read_text())
    assert data["run"]["state"] == "completed"
    assert data["budget"]["tokens_left"] == 59_984
