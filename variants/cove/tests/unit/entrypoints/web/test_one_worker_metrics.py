"""What `/metrics` shows of the one web worker (LOG-13): its state, and no bounds of a number."""

from app.entrypoints.web.metrics import _server
from app.platform.serve_state import ServeState


def test_the_one_web_worker_has_no_least_and_no_most() -> None:
    state = ServeState(cores=4, workers=1, workers_by_cores=1, threads_limit=16)
    lines = [line for line in _server("myprog", state) if not line.startswith("#")]
    shown = {line.split(" ")[0] for line in lines if line.startswith("myprog_web_workers")}
    assert shown == {"myprog_web_workers", "myprog_web_workers_draining"}
