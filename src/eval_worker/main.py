import argparse
import logging
import signal
import threading

from eval_platform.config import Settings, get_settings
from eval_platform.logging import configure_logging
from eval_storage.redis import build_redis_client

from .client import WorkerClient
from .protocol import ProtocolError, TaskMessage
from .scoring import ScoringRunner
from .streams import StreamConsumer

logger = logging.getLogger("eval_worker")


def check_redis(settings: Settings) -> None:
    client = build_redis_client(settings)
    try:
        if client.ping() is not True:
            raise RuntimeError("Redis PING did not return PONG")
    finally:
        client.close()


def _handle(consumer: StreamConsumer, runner: ScoringRunner, entry_id: str,
            fields: dict) -> None:
    try:
        message = TaskMessage.from_stream_fields(fields)
    except ProtocolError as exc:
        consumer.dead_letter(entry_id, fields, str(exc))
        return
    logger.info("scoring_task_started", extra={"run_id": message.run_id,
                                              "batch_id": message.batch_id})
    try:
        state = runner.handle(message)
    except Exception:
        logger.exception("scoring_task_failed", extra={"run_id": message.run_id,
                                                        "batch_id": message.batch_id})
        return
    consumer.ack(entry_id)
    logger.info("scoring_task_completed", extra={"run_id": message.run_id,
                                                 "batch_id": message.batch_id,
                                                 "status": state.get("scoring_status")})


def run(settings: Settings) -> None:
    stop = threading.Event()

    def request_stop(signum, _frame) -> None:
        logger.info("worker_stop_requested", extra={"signal": signum})
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    redis_client = build_redis_client(settings)
    consumer = StreamConsumer(redis_client, settings.eval_queue_stream,
                              settings.eval_queue_group, settings.worker_name,
                              settings.eval_dead_letter_stream)
    consumer.ensure_group()
    runner = ScoringRunner(settings, WorkerClient(settings))
    try:
        while not stop.is_set():
            entries = consumer.read()
            if not entries:
                entries = consumer.autoclaim()
            for entry_id, fields in entries:
                if stop.is_set():
                    break
                _handle(consumer, runner, entry_id, fields)
    finally:
        redis_client.close()
        logger.info("worker_stopped", extra={"worker": settings.worker_name})


def main() -> int:
    parser = argparse.ArgumentParser(description="RAG evaluation worker")
    parser.add_argument("--check", action="store_true",
                        help="verify Redis connectivity, then exit")
    args = parser.parse_args()
    settings = get_settings()
    configure_logging("eval-worker", settings.log_level, settings.env)
    if args.check:
        check_redis(settings)
        logger.info("worker_redis_ok", extra={"worker": settings.worker_name})
        return 0
    run(settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
