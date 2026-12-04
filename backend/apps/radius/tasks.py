from celery import shared_task

from . import sessions


@shared_task(name="radius.usage_rollup")
def usage_rollup() -> dict:
    return sessions.usage_rollup()


@shared_task(name="radius.close_stale_sessions")
def close_stale_sessions() -> int:
    return sessions.close_stale_sessions()


@shared_task(name="radius.ensure_partitions")
def ensure_partitions() -> list[str]:
    return sessions.ensure_partitions()
