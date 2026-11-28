from django.core.management.base import BaseCommand, CommandError

from core.models import AuditLog
from core.user_import import import_users, write_credentials


class Command(BaseCommand):
    help = 'Import/update the user whitelist from CSV (email,student_id,full_name,section[,role]); - = stdin'

    def add_arguments(self, parser):
        parser.add_argument('csv_path')

    def handle(self, csv_path, **opts):
        import sys
        text = sys.stdin.read() if csv_path == '-' else open(csv_path, encoding='utf-8-sig').read()
        created, updated, errors, credentials = import_users(text)
        if errors:
            raise CommandError('nothing imported:\n' + '\n'.join(errors))
        AuditLog.objects.create(action='import_users', target=csv_path, detail=f'{created} new, {updated} updated')
        self.stderr.write(f'{created} created, {updated} updated; initial passwords of new users on stdout (CSV)')
        write_credentials(self.stdout, credentials)
