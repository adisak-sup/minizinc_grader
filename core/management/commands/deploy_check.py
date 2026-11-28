"""Deploy freeze (DESIGN 8A.2): exit 1 if a deadline is near or the judge queue is busy."""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import Problem, Submission


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument('--hours', type=float, default=6)

    def handle(self, hours, **opts):
        now = timezone.now()
        soon = Problem.objects.filter(is_published=True, due_at__gt=now - timedelta(hours=1),
                                      due_at__lt=now + timedelta(hours=hours)).values_list('code', flat=True)
        busy = Submission.objects.filter(status__in=['queued', 'running']).count()
        reasons = [f'deadline within {hours}h: {", ".join(soon)}'] if soon else []
        if busy:
            reasons.append(f'{busy} submission(s) queued/running')
        if reasons:
            self.stderr.write('FREEZE: ' + '; '.join(reasons))
            raise SystemExit(1)
        self.stdout.write('ok to deploy')
