"""Judge one submission: run the student model per test case, then the checker (DESIGN 4.1)."""
import json
import logging
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import Submission, TestResult
from . import sandbox
from .command import display_command, judge_argv, spec_for
from .dzn import DznError, solution_dzn

log = logging.getLogger(__name__)

SCORE_RE = re.compile(r'^\s*SCORE:\s*(-?\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*$', re.M)
COMPILE_ERRORS = {'syntax error', 'type error', 'include error', 'cyclic include error',
                  'multiple syntax errors', 'multiple type errors'}
TWO = Decimal('0.01')
Status = TestResult.Status


@dataclass
class ModelOutcome:
    status: str | None = None          # a TestResult status if the run already decides the result
    solution: dict | None = None
    solver_status: str = ''
    message: str = ''                  # shown to students only for public tests


def parse_stream(res):
    """Read the --json-stream output: last complete solution, final status, first error."""
    out = ModelOutcome()
    error = None
    for line in ''.join(res.stdout_lines).splitlines():
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        kind = obj.get('type')
        if kind == 'solution':
            sol = obj.get('output', {}).get('json')
            if isinstance(sol, dict):
                out.solution = sol
        elif kind == 'status':
            out.solver_status = str(obj.get('status', ''))
        elif kind == 'error' and error is None:
            error = obj
    if error is not None:
        what = str(error.get('what', 'error'))
        loc = error.get('location') or {}
        where = f" (line {loc.get('firstLine')})" if loc.get('firstLine') else ''
        out.message = f"{what}{where}: {error.get('message', '')}"[:2000]
        if out.solution is None:
            out.status = Status.COMPILE_ERROR if what.lower() in COMPILE_ERRORS else Status.RUNTIME_ERROR
    return out


def run_model(sub, test, spec):
    model = sub.problem.required_filename
    files = {model: sub.code}
    if test.data_filename:
        files[test.data_filename] = test.data
    timeout = spec.time_limit_ms / 1000 + settings.JUDGE_GRACE_SEC
    res = sandbox.run(judge_argv(spec, model, test.data_filename), files, timeout,
                      memory_mb=spec.memory_mb, cpus=max(1, spec.threads))
    out = parse_stream(res)
    if out.status:
        return out, res
    if out.solution is None:
        if 'bad_alloc' in res.stderr or res.killed:
            out.status, out.message = Status.MLE, 'ใช้หน่วยความจำเกินกำหนด'
        elif res.timed_out:
            out.status, out.message = Status.TLE, 'หมดเวลา'
        elif out.solver_status == 'UNSATISFIABLE':
            out.status, out.message = Status.UNSAT, 'UNSATISFIABLE'
        elif out.solver_status in ('UNKNOWN', '') and res.exit_code == 0:
            out.status, out.message = Status.NO_SOLUTION, 'ไม่พบคำตอบภายในเวลาที่กำหนด'
        else:
            out.status = Status.RUNTIME_ERROR
            out.message = out.message or f'minizinc exited with code {res.exit_code}'
    return out, res


def run_checker(problem, test, sol_text):
    files = {'checker.mzn': problem.checker, 'solution.dzn': sol_text}
    argv = ['minizinc', '--solver', 'gecode', 'checker.mzn']
    if test.data_filename:
        files['data.dzn'] = test.data
        argv.append('data.dzn')
    argv.append('solution.dzn')
    if problem.checker_data.strip():
        files['checker_data.dzn'] = problem.checker_data
        argv.append('checker_data.dzn')
    res = sandbox.run(argv, files, settings.JUDGE_CHECKER_TIME_LIMIT_SEC)
    text = ''.join(res.stdout_lines)
    matches = SCORE_RE.findall(text)
    if res.exit_code != 0 or not matches:
        return None, text, res.stderr
    got, total = (Decimal(x) for x in matches[-1])
    report = '\n'.join(l for l in text.splitlines() if l.strip() and set(l.strip()) - set('-='))
    return (got, total), report, res.stderr


def judge_test(sub, test, max_points):
    spec = spec_for(sub.problem, test)
    r = TestResult(submission=sub, testcase=test, test_name=test.name, is_public=test.is_public,
                   order=test.order, max_score=max_points, command=display_command(sub.problem, test))
    out, res = run_model(sub, test, spec)
    r.solve_time_ms = res.elapsed_ms
    r.solver_status = out.solver_status
    r.stderr_excerpt = (out.message + '\n' + res.stderr).strip()[:4000]
    if out.status:
        r.status = out.status
        r.checker_output = out.message
        return r
    try:
        sol_text, missing = solution_dzn(out.solution, sub.problem.output_var_list())
    except DznError as e:
        r.status, r.checker_output = Status.MISSING_VAR, f'ค่าตัวแปรอยู่ในรูปแบบที่ตรวจไม่ได้: {e}'
        return r
    if missing:
        r.status = Status.MISSING_VAR
        r.checker_output = 'ไม่พบตัวแปร: ' + ', '.join(missing) + ' (ห้ามเปลี่ยนชื่อตัวแปร)'
        return r
    score, report, cerr = run_checker(sub.problem, test, sol_text)
    if score is None:
        # checker could not read the solution (wrong type/range) or the checker itself is broken
        r.status = Status.FAIL
        r.checker_output = 'checker อ่านคำตอบไม่ได้ (ชนิด/ช่วงค่าของตัวแปรไม่ตรงกับที่กำหนด)'
        r.stderr_excerpt = (r.stderr_excerpt + '\n[checker]\n' + cerr + report)[:4000]
        return r
    got, total = score
    frac = max(Decimal(0), min(Decimal(1), got / total)) if total else Decimal(0)
    r.score = (max_points * frac).quantize(TWO, ROUND_HALF_UP)
    r.status = Status.PASS if frac == 1 else Status.PARTIAL if frac > 0 else Status.FAIL
    r.checker_output = report[:4000]
    return r


def judge(sub):
    problem = sub.problem
    tests = list(problem.tests.all())
    total_w = sum((t.weight for t in tests), Decimal(0))
    results = []
    for t in tests:
        pts = (problem.max_score * t.weight / total_w).quantize(TWO, ROUND_HALF_UP) if total_w else Decimal(0)
        try:
            results.append(judge_test(sub, t, pts))
        except Exception as e:  # infrastructure failure: never count against the student
            log.exception('judge failed for %s/%s', sub.pk, t.name)
            results.append(TestResult(submission=sub, testcase=t, test_name=t.name, is_public=t.is_public,
                                      order=t.order, max_score=pts, status=Status.SYSTEM_ERROR,
                                      stderr_excerpt=repr(e)[:2000]))
    system_error = any(r.status == Status.SYSTEM_ERROR for r in results)
    score = sum((r.score for r in results), Decimal(0)).quantize(TWO)
    with transaction.atomic():
        sub.results.all().delete()
        TestResult.objects.bulk_create(results)
        sub.score = None if system_error else score
        sub.final_score = None if system_error else late_adjusted(sub, score)
        sub.status = Submission.Status.ERROR if system_error else Submission.Status.DONE
        sub.judge_message = 'ระบบตรวจขัดข้อง จะตรวจใหม่อัตโนมัติ' if system_error else ''
        sub.judged_at = timezone.now()
        sub.locked_by = ''
        sub.save()
    return sub


def late_adjusted(sub, score):
    if sub.is_late and sub.problem.late_penalty_pct:
        return (score * (100 - sub.problem.late_penalty_pct) / 100).quantize(TWO, ROUND_HALF_UP)
    return score
