"""Import problems from a `grader.yaml` in a course folder (DESIGN 8A.3).

    week: 1
    title: Intro to MiniZinc
    run: {solver: gecode, time_limit_ms: 10000}
    problems:
      - code: ws01b_wifi
        title: จัดช่อง Wi-Fi ชั้น 4
        type: optimal
        required_filename: ws01b_wifi.mzn
        statement: HOMEWORK01.md          # file, or statement_text: "..."
        starter: ws01b_wifi_starter.mzn
        solution: ws01b_wifi_solution.mzn
        checker: ws01b_wifi.mzc.mzn
        checker_data: ""                  # extra .dzn for the checker only
        outputs: [lobby, lab1, top]
        max_score: 10
        due_at: 2026-12-08T09:00:00+07:00
        run: {time_limit_ms: 20000}       # optional, overrides the week
        tests:
          - {name: default}               # no data file: the model carries its own data
          - {name: big, file: data/hidden/big.dzn, visibility: hidden, weight: 2, time_limit_ms: 60000}

Imported problems keep their published flag; new ones start as drafts (DESIGN 8A.3).
"""
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import yaml
from django.db import transaction
from django.utils import timezone

from .models import Problem, RunProfile, TestCase, Week

RUN_FIELDS = {'solver', 'time_limit_ms', 'threads', 'seed', 'free_search', 'opt_level', 'statistics', 'memory_mb'}
PROBLEM_KEYS = {'code', 'title', 'type', 'required_filename', 'statement', 'statement_text', 'starter', 'solution',
                'checker', 'checker_data', 'outputs', 'max_score', 'open_at', 'due_at', 'close_at',
                'late_penalty_pct', 'max_submissions', 'cooldown_sec', 'run', 'tests', 'order'}
TEST_KEYS = {'name', 'file', 'visibility', 'weight', 'time_limit_ms'}


class ImportError_(ValueError):
    pass


def read(base, rel):
    p = (base / rel).resolve()
    if base.resolve() not in p.parents:
        raise ImportError_(f'{rel}: path escapes the problem folder')
    if not p.is_file():
        raise ImportError_(f'{rel}: file not found')
    return p.read_text(encoding='utf-8')


def when(v):
    if v in (None, ''):
        return None
    dt = v if isinstance(v, datetime) else datetime.fromisoformat(str(v))
    return dt if timezone.is_aware(dt) else timezone.make_aware(dt)


def profile(name, run, base=None):
    unknown = set(run) - RUN_FIELDS
    if unknown:
        raise ImportError_(f'run: unknown keys {sorted(unknown)}')
    fields = {}
    if base:
        fields.update({f: getattr(base, f) for f in RUN_FIELDS})
    fields.update(run)
    prof, _ = RunProfile.objects.update_or_create(name=name, defaults=fields)
    prof.full_clean()
    return prof


@transaction.atomic
def import_file(path):
    path = Path(path)
    base = path.parent
    cfg = yaml.safe_load(path.read_text(encoding='utf-8'))
    if not isinstance(cfg, dict) or 'week' not in cfg:
        raise ImportError_('grader.yaml must have a "week" key')
    wn = int(cfg['week'])
    week, _ = Week.objects.get_or_create(number=wn, defaults={'title': cfg.get('title', ''), 'is_visible': True})
    if cfg.get('title'):
        week.title = cfg['title']
    if cfg.get('run'):
        week.run_profile = profile(f'week{wn:02d}', cfg['run'])
    week.save()
    report = []
    for i, p in enumerate(cfg.get('problems') or []):
        unknown = set(p) - PROBLEM_KEYS
        if unknown:
            raise ImportError_(f'{p.get("code")}: unknown keys {sorted(unknown)}')
        report.append(import_problem(base, week, p, i))
    return report


def import_problem(base, week, p, index):
    code = p['code']
    fields = {
        'week': week,
        'title': p['title'],
        'type': p.get('type', 'satisfy'),
        'required_filename': p['required_filename'],
        'statement': p.get('statement_text') or (read(base, p['statement']) if p.get('statement') else ''),
        'starter': read(base, p['starter']) if p.get('starter') else '',
        'solution': read(base, p['solution']) if p.get('solution') else '',
        'checker': read(base, p['checker']),
        'checker_data': p.get('checker_data', ''),
        'output_vars': '\n'.join(p['outputs']),
        'max_score': Decimal(str(p.get('max_score', 10))),
        'open_at': when(p.get('open_at')),
        'due_at': when(p.get('due_at')),
        'close_at': when(p.get('close_at')),
        'late_penalty_pct': int(p.get('late_penalty_pct', 0)),
        'max_submissions': p.get('max_submissions'),
        'cooldown_sec': int(p.get('cooldown_sec', 60)),
        'order': int(p.get('order', index)),
        'run_profile': profile(code, p['run'], week.run_profile) if p.get('run') else None,
    }
    prob = Problem.objects.filter(code=code).first()
    created = prob is None
    if created:
        prob = Problem(code=code, is_published=False)
    changed = created or any(getattr(prob, k) != v for k, v in fields.items())
    for k, v in fields.items():
        setattr(prob, k, v)
    prob.full_clean()
    prob.save()

    names = []
    for j, t in enumerate(p.get('tests') or [{'name': 'default'}]):
        unknown = set(t) - TEST_KEYS
        if unknown:
            raise ImportError_(f'{code}/{t.get("name")}: unknown keys {sorted(unknown)}')
        tf = {
            'data': read(base, t['file']) if t.get('file') else '',
            'visibility': t.get('visibility', 'public'),
            'weight': Decimal(str(t.get('weight', 1))),
            'time_limit_ms': t.get('time_limit_ms'),
            'order': j,
        }
        tc = TestCase.objects.filter(problem=prob, name=t['name']).first()
        if tc is None or any(getattr(tc, k) != v for k, v in tf.items()):
            changed = True
            tc, _ = TestCase.objects.update_or_create(problem=prob, name=t['name'], defaults=tf)
            tc.full_clean()
        names.append(t['name'])
    removed, _ = prob.tests.exclude(name__in=names).delete()
    if changed or removed:
        if not created:
            prob.version += 1
        prob.save(update_fields=['version'])
    state = 'created (draft)' if created else ('updated' if changed or removed else 'unchanged')
    return f'{code}: {state}, {len(names)} test(s), v{prob.version}'
