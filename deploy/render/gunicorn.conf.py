"""Gunicorn settings for Render (Free web service: 0.1 CPU, 512 MB memory).
Render tells the app which port to use in $PORT and sends public traffic to it."""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))   # one process fits in 512 MB
threads = int(os.environ.get("WEB_THREADS", "4"))
worker_class = "gthread"
timeout = 120          # the free instance is slow just after it wakes up
graceful_timeout = 20
keepalive = 5
accesslog = "-"
errorlog = "-"
loglevel = "info"
access_log_format = '%({x-forwarded-for}i)s "%(r)s" %(s)s %(b)s %(M)sms'


def post_worker_init(worker):
    """Render's free plan has no separate background worker, so the job loop (exports, emails, scheduled tasks)
    runs as a thread inside one web process. A lock file makes sure only one process runs it."""
    from django.conf import settings
    if not settings.JOBS_IN_PROCESS:
        return
    import fcntl
    lock = open("/tmp/shop-jobs.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return
    worker._jobs_lock = lock  # held for the life of this process
    from apps.dashboard.jobs import start_thread
    start_thread()
    worker.log.info("Background jobs running in worker %s", worker.pid)
