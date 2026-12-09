"""A small database-backed job queue and scheduler.

It works the same on Windows and on a Linux server, needs no extra services, and each job is claimed with a
conditional UPDATE, so several workers never run the same job twice.
Local: the server started by start.bat runs one worker thread. Production: run "python manage.py run_worker".
"""
import logging
import threading
import time
from datetime import timedelta

from django.db import close_old_connections, transaction
from django.utils import timezone

from .models import Job

log = logging.getLogger(__name__)
HANDLERS = {}


def handler(kind):
    def register(fn):
        HANDLERS[kind] = fn
        return fn
    return register


def enqueue(kind, params=None, user=None, delay=0):
    job = Job(kind=kind, params=params or {}, created_by=user if user is not None and user.is_authenticated else None,
              run_after=timezone.now() + timedelta(seconds=delay))
    transaction.on_commit(job.save) if transaction.get_connection().in_atomic_block else job.save()
    return job


def claim():
    for job in Job.objects.filter(status=Job.Status.QUEUED, run_after__lte=timezone.now()).order_by("id")[:5]:
        if Job.objects.filter(pk=job.pk, status=Job.Status.QUEUED).update(
                status=Job.Status.RUNNING, started_at=timezone.now()):
            job.refresh_from_db()
            return job
    return None


def run(job):
    fn = HANDLERS.get(job.kind)
    try:
        if fn is None:
            raise ValueError(f"Unknown job {job.kind}")
        outcome = fn(job) or ""
        job.status, job.result = Job.Status.DONE, str(outcome)[:500]
    except Exception as exc:
        log.exception("Job %s failed", job.pk)
        job.status, job.result = Job.Status.FAILED, f"{type(exc).__name__}: {exc}"[:500]
    job.finished_at = timezone.now()
    job.save(update_fields=["status", "result", "finished_at", "file"])


def run_due(limit=20):
    done = 0
    while done < limit and (job := claim()):
        run(job)
        done += 1
    return done


# --- Scheduled work: (name, every N seconds) ---
SCHEDULE = [("promotions", 60), ("expire_unpaid", 600), ("sync_shipments", 1800), ("cleanup", 3600),
            ("daily_backup", 3600)]


def tick(last_run):
    now = time.monotonic()
    for name, every in SCHEDULE:
        if now - last_run.get(name, -every) >= every:
            last_run[name] = now
            try:
                result = HANDLERS[name](None)
                if result:
                    log.info("%s: %s", name, result)
            except Exception:
                log.exception("Scheduled task %s failed", name)
            finally:
                close_old_connections()


def worker_loop(stop_event=None, sleep=2):
    """Run jobs and scheduled tasks until stopped."""
    last_run = {}
    recover_stuck()
    while stop_event is None or not stop_event.is_set():
        close_old_connections()
        try:
            tick(last_run)
            if not run_due():
                time.sleep(sleep)
        except Exception:  # the database may be briefly locked; try again shortly
            log.exception("Worker error")
            time.sleep(5)


def recover_stuck():
    """Jobs left 'running' by a stopped server are tried again."""
    Job.objects.filter(status=Job.Status.RUNNING, started_at__lt=timezone.now() - timedelta(minutes=30)).update(
        status=Job.Status.QUEUED)


def start_thread():
    stop = threading.Event()
    thread = threading.Thread(target=worker_loop, args=(stop,), name="jobs", daemon=True)
    thread.start()
    return stop


# --- The jobs ---

@handler("promotions")
def _promotions(job):
    from apps.marketing.services import run_schedule
    return run_schedule()


@handler("expire_unpaid")
def _expire(job):
    from django.core.management import call_command
    call_command("expire_unpaid_orders", verbosity=0)
    return ""


@handler("sync_shipments")
def _sync(job):
    from apps.couriers.services import sync_open
    return sync_open()


@handler("send_sms")
def _sms(job):
    from apps.marketing.models import SmsMessage
    from apps.marketing.sms import send
    message = SmsMessage.objects.filter(pk=job.params["id"], status=SmsMessage.Status.QUEUED).first()
    return send(message) if message else "Already handled"


@handler("campaign")
def _campaign(job):
    from apps.marketing.services import send_campaign
    return send_campaign(job.params["id"])


@handler("export")
def _export(job):
    from .exports import build_export_file
    job.file = build_export_file(job)
    return "Ready to download"


@handler("backup")
def _backup(job):
    from .backup import make_backup
    return f"Saved {make_backup().name}"


@handler("daily_backup")
def _daily_backup(job):
    from django.conf import settings

    from .backup import backup_due, make_backup
    if settings.PREVIEW_MODE:  # a preview holds demo data only, and its host may have no pg_dump
        return ""
    return f"Saved {make_backup().name}" if backup_due() else ""


@handler("cleanup")
def _cleanup(job):
    from .exports import delete_old_exports
    old = Job.objects.filter(finished_at__lt=timezone.now() - timedelta(days=30)).delete()[0]
    return f"{delete_old_exports()} old export(s) and {old} old job record(s) removed"
