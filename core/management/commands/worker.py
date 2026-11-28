"""Judge queue worker: takes queued submissions with SELECT … FOR UPDATE SKIP LOCKED."""
import logging
import os
import signal
import socket
import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import close_old_connections, transaction
from django.utils import timezone

from core.judge.pipeline import judge
from core.models import Submission

log = logging.getLogger('worker')
STALE_AFTER = timedelta(minutes=30)
MAX_ATTEMPTS = 3


def claim(worker_id):
    with transaction.atomic():
        sub = (Submission.objects.select_for_update(skip_locked=True)
               .filter(status=Submission.Status.QUEUED).order_by('submitted_at').first())
        if sub is None:
            return None
        sub.status = Submission.Status.RUNNING
        sub.locked_by, sub.locked_at = worker_id, timezone.now()
        sub.attempts += 1
        sub.save(update_fields=['status', 'locked_by', 'locked_at', 'attempts'])
        return sub


def requeue_stale():
    """Submissions left RUNNING by a crashed worker, and system errors, go back to the queue."""
    cutoff = timezone.now() - STALE_AFTER
    Submission.objects.filter(status=Submission.Status.RUNNING, locked_at__lt=cutoff,
                              attempts__lt=MAX_ATTEMPTS).update(status=Submission.Status.QUEUED, locked_by='')
    Submission.objects.filter(status=Submission.Status.ERROR, attempts__lt=MAX_ATTEMPTS,
                              judged_at__lt=timezone.now() - timedelta(minutes=2)).update(
        status=Submission.Status.QUEUED)


class Command(BaseCommand):
    help = 'Run the judge worker loop'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='judge at most one submission and exit')
        parser.add_argument('--poll', type=float, default=2.0)

    def handle(self, *args, once=False, poll=2.0, **opts):
        worker_id = f'{socket.gethostname()}:{os.getpid()}'
        stop = {'flag': False}

        def on_term(*_):
            log.info('stop requested; finishing current job')
            stop['flag'] = True

        signal.signal(signal.SIGTERM, on_term)
        signal.signal(signal.SIGINT, on_term)
        log.info('worker %s started', worker_id)
        last_maint = 0.0
        while not stop['flag']:
            close_old_connections()
            if time.monotonic() - last_maint > 60:
                requeue_stale()
                last_maint = time.monotonic()
            sub = claim(worker_id)
            if sub is None:
                if once:
                    return
                time.sleep(poll)
                continue
            log.info('judging %s (%s, %s)', sub.pk, sub.problem.code, sub.user.email)
            try:
                judge(sub)
                log.info('done %s score=%s', sub.pk, sub.score)
            except Exception:
                log.exception('judge crashed on %s', sub.pk)
                Submission.objects.filter(pk=sub.pk).update(status=Submission.Status.ERROR,
                                                            judged_at=timezone.now(), locked_by='')
            if once:
                return
