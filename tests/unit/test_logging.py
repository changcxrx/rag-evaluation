import json
import logging

from eval_platform.logging import configure_logging, get_logger


def test_json_logging_includes_structured_fields(capsys):
    configure_logging("eval-test", "INFO", "test")
    get_logger("unit.test").info(
        "dependency_check",
        extra={"dependency": "mysql", "duration_ms": 3.2, "password": "must-not-leak"},
    )

    line = capsys.readouterr().out.strip().splitlines()[-1]
    payload = json.loads(line)

    assert payload["service"] == "eval-test"
    assert payload["level"] == "INFO"
    assert payload["message"] == "dependency_check"
    assert payload["dependency"] == "mysql"
    assert payload["duration_ms"] == 3.2
    assert "password" not in payload
    assert "must-not-leak" not in line
    logging.getLogger().handlers.clear()
