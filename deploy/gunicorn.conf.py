"""Gunicorn settings for the server (started by systemd: deploy/systemd/shop-web.service)."""
import multiprocessing
import os

bind = "unix:/run/shop/gunicorn.sock"  # only Nginx talks to Gunicorn; nothing is open to the internet
umask = 0o007                            # socket and uploads readable by the shop group (Nginx is a member)
workers = int(os.environ.get("WEB_WORKERS", min(max(2 * multiprocessing.cpu_count() + 1, 3), 9)))
threads = int(os.environ.get("WEB_THREADS", 2))
worker_class = "gthread"
timeout = 60             # a request taking longer is stopped (exports and reports run as background jobs)
graceful_timeout = 30
keepalive = 5
max_requests = 1000      # workers are replaced now and then, so memory cannot creep up
max_requests_jitter = 100
accesslog = "-"          # to the systemd journal: journalctl -u shop-web
errorlog = "-"
loglevel = "info"
access_log_format = '%({x-forwarded-for}i)s "%(r)s" %(s)s %(b)s %(M)sms "%(a)s"'
proc_name = "shop-web"
