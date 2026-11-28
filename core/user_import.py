"""Account import from CSV: email, student_id, full_name, section[, role]. Existing users are updated.

New users get a random initial password (returned once, never stored in clear) that they must change.
"""
import csv
import io

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

from .accounts import set_initial_password
from .models import User

COLUMNS = ['email', 'student_id', 'full_name', 'section', 'role']


@transaction.atomic
def import_users(text):
    rows = list(csv.DictReader(io.StringIO(text.lstrip('﻿'))))
    if rows and 'email' not in rows[0]:
        raise ValueError('CSV must have a header row with at least: email')
    created = updated = 0
    errors, credentials = [], []
    for n, row in enumerate(rows, start=2):
        email = (row.get('email') or '').strip().lower()
        try:
            validate_email(email)
        except ValidationError:
            errors.append(f'line {n}: invalid email {email!r}')
            continue
        role = (row.get('role') or '').strip().lower() or None
        if role and role not in User.Role.values:
            errors.append(f'line {n}: unknown role {role!r}')
            continue
        user = User.objects.filter(email=email).first()
        new = user is None
        if new:
            user = User(email=email, is_active=True)
            created += 1
        else:
            updated += 1
        for f in ('student_id', 'full_name', 'section'):
            if (row.get(f) or '').strip():
                setattr(user, f, row[f].strip())
        if role:
            user.role = role
        sid = user.student_id
        if sid and User.objects.filter(student_id=sid).exclude(email=email).exists():
            errors.append(f'line {n}: student_id {sid} already belongs to another account')
            continue
        user.save()
        if new:
            credentials.append((user, set_initial_password(user)))
    if errors:
        transaction.set_rollback(True)
        return 0, 0, errors, []
    return created, updated, [], credentials


def write_credentials(out, credentials):
    """CSV of initial passwords for handing out (the only place they ever appear)."""
    w = csv.writer(out)
    w.writerow(['student_id', 'full_name', 'section', 'login', 'initial_password'])
    for user, pw in credentials:
        w.writerow([f'="{user.student_id}"' if user.student_id else '', user.full_name, user.section,
                    user.student_id or user.email, pw])
