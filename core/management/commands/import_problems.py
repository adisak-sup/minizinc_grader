"""Import grader.yaml from a folder, a file, or a tar on stdin (`-`).

    tar -C 69_2/week01/workshop -c . | ssh grader 'docker compose -f /srv/grader/compose.yaml exec -T web \\
        python manage.py import_problems -'
"""
import sys
import tarfile
import tempfile
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from core.models import AuditLog
from core.problem_import import ImportError_, import_file


class Command(BaseCommand):
    help = 'Import problems from grader.yaml'

    def add_arguments(self, parser):
        parser.add_argument('source', help='folder or grader.yaml path, or - for a tar stream on stdin')

    def handle(self, source, **opts):
        try:
            if source == '-':
                with tempfile.TemporaryDirectory() as tmp:
                    with tarfile.open(fileobj=sys.stdin.buffer, mode='r|*') as tar:
                        tar.extractall(tmp, filter='data')
                    report = import_file(Path(tmp) / 'grader.yaml')
            else:
                p = Path(source)
                report = import_file(p / 'grader.yaml' if p.is_dir() else p)
        except (ImportError_, KeyError, ValueError, OSError) as e:
            raise CommandError(f'import failed: {e!r}')
        AuditLog.objects.create(action='import_problems', target=source, detail='\n'.join(report))
        for line in report:
            self.stdout.write(line)
