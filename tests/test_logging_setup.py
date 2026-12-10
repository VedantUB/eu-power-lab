import logging

from eupl.logging_setup import setup_logging


def test_logs_go_to_file_and_calling_twice_does_not_duplicate(tmp_path):
    setup_logging(tmp_path, "unit")
    log = setup_logging(tmp_path, "unit")  # second call must replace, not add, handlers
    log.info("hello")
    for h in logging.getLogger().handlers:
        h.flush()
    lines = (tmp_path / "unit.log").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and lines[0].endswith("unit: hello")
    assert len(logging.getLogger().handlers) == 2
