import shutil
from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.accounts import set_initial_password
from core.judge.command import RunSpec, display_command, judge_argv
from core.judge.dzn import DznError, solution_dzn, value
from core.judge.pipeline import judge, parse_stream
from core.judge.sandbox import RunResult
from core.management.commands.worker import claim
from core.models import Problem, RunProfile, Submission, TestCase as Case, TestResult, User, Week

CHECKER = """int: x; int: y;
output ["[check] sum is 10 : ", if x + y = 10 then "PASS" else "FAIL" endif, "\\n",
        "SCORE: ", show(10 * bool2int(x + y = 10)), "/10\\n"];
"""
GOOD = "var 0..10: x; var 0..10: y; constraint x + y = 10; solve satisfy;"


def make_problem(**kw):
    week, _ = Week.objects.get_or_create(number=1)
    fields = dict(week=week, code='p1', title='P1', required_filename='p1.mzn', output_vars='x\ny',
                  checker=CHECKER, is_published=True, cooldown_sec=0)
    fields.update(kw)
    p = Problem.objects.create(**fields)
    Case.objects.create(problem=p, name='pub', visibility='public', data='')
    Case.objects.create(problem=p, name='sec', visibility='hidden', data='secret_n = 42;')
    return p


class DznTests(TestCase):
    def test_values(self):
        self.assertEqual(value(3), '3')
        self.assertEqual(value(True), 'true')
        self.assertEqual(value(1.0), '1.0')
        self.assertEqual(value({'set': [[1, 3], 7]}), '{1,2,3,7}')
        self.assertEqual(value({'e': 'Red'}), 'Red')
        self.assertEqual(value([[1, 2], [3, 4]]), 'array2d(1..2, 1..2, [1, 2, 3, 4])')

    def test_rejects_injection(self):
        with self.assertRaises(DznError):
            value({'e': 'x; constraint false'})
        with self.assertRaises(DznError):
            value('1; include "x"')

    def test_only_requested_vars(self):
        text, missing = solution_dzn({'x': 1, 'y': 2, 'extra': 3}, ['x', 'y', 'z'])
        self.assertEqual(text, 'x = 1;\ny = 2;\n')
        self.assertEqual(missing, ['z'])


class CommandTests(TestCase):
    def test_argv_has_no_paths(self):
        spec = RunSpec(solver='cp-sat', time_limit_ms=30000, threads=1, seed=42, statistics=True)
        self.assertEqual(judge_argv(spec, 'm.mzn', 'd.dzn'),
                         ['minizinc', '--solver', 'cp-sat', '--time-limit', '30000', '-r', '42', '--statistics',
                          '--output-mode', 'json', '--json-stream', 'm.mzn', 'd.dzn'])

    def test_bad_solver(self):
        for bad in ('../x.msc', 'a b', '/opt/solver.msc', 'x.msc'):
            with self.assertRaises(ValueError):
                RunSpec(solver=bad, time_limit_ms=1000).solver_args()

    def test_profile_hierarchy(self):
        p = make_problem()
        p.week.run_profile = RunProfile.objects.create(name='w', solver='chuffed', time_limit_ms=5000)
        p.week.save()
        t = p.tests.get(name='pub')
        t.time_limit_ms = 20000
        self.assertEqual(display_command(p, t), 'minizinc --solver chuffed --time-limit 20000 p1.mzn')


class ParseTests(TestCase):
    def test_last_solution_wins(self):
        res = RunResult(stdout_lines=[
            '{"type": "solution", "output": {"json": {"x": 1}}}\n',
            '{"type": "solution", "output": {"json": {"x": 2}}}\n',
            '{"type": "status", "status": "OPTIMAL_SOLUTION"}\n'])
        out = parse_stream(res)
        self.assertEqual(out.solution, {'x': 2})
        self.assertIsNone(out.status)

    def test_compile_error(self):
        res = RunResult(stdout_lines=['{"type": "error", "what": "type error", "message": "undefined"}\n'])
        self.assertEqual(parse_stream(res).status, 'COMPILE_ERROR')


class AuthTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user('s1@ku.th', student_id='6510000001')
        self.pw = set_initial_password(self.u)

    def post_login(self, username, password):
        return self.client.post(reverse('login'), {'username': username, 'password': password})

    def test_login_by_student_id_or_email(self):
        for ident in ('6510000001', 'S1@ku.th'):
            self.client.logout()
            r = self.post_login(ident, self.pw)
            self.assertEqual(r.status_code, 302, ident)

    def test_wrong_password_and_unknown_user(self):
        self.assertEqual(self.post_login('6510000001', 'nope').status_code, 200)
        self.assertEqual(self.post_login('9999', self.pw).status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_inactive(self):
        self.u.is_active = False
        self.u.save()
        self.assertEqual(self.post_login('6510000001', self.pw).status_code, 200)

    def test_lockout(self):
        for _ in range(8):
            self.post_login('6510000001', 'wrong')
        self.post_login('6510000001', self.pw)   # right password, but locked
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_forced_change_then_free(self):
        self.post_login('6510000001', self.pw)
        r = self.client.get(reverse('dashboard'))
        self.assertRedirects(r, reverse('password_change'))
        r = self.client.post(reverse('password_change'), {
            'old_password': self.pw, 'new_password1': 'minizinc-is-fun-42', 'new_password2': 'minizinc-is-fun-42'})
        self.assertRedirects(r, reverse('dashboard'))
        self.u.refresh_from_db()
        self.assertFalse(self.u.must_change_password)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_weak_new_password_rejected(self):
        self.post_login('6510000001', self.pw)
        self.client.post(reverse('password_change'), {
            'old_password': self.pw, 'new_password1': '12345678', 'new_password2': '12345678'})
        self.u.refresh_from_db()
        self.assertTrue(self.u.must_change_password)

    def test_open_redirect_blocked(self):
        r = self.client.post(reverse('login') + '?next=https://evil.example/', {'username': '6510000001',
                                                                                 'password': self.pw})
        self.assertFalse(r['Location'].startswith('https://evil'))


class AccessTests(TestCase):
    """IDOR and visibility rules (DESIGN 9.3)."""

    def setUp(self):
        self.a = User.objects.create_user('a@ku.th')
        self.b = User.objects.create_user('b@ku.th')
        self.p = make_problem()
        self.sub = Submission.objects.create(user=self.a, problem=self.p, problem_version=1, code=GOOD,
                                             status='done', score=10, final_score=10)
        TestResult.objects.create(submission=self.sub, test_name='sec', is_public=False, status='FAIL',
                                  max_score=5, checker_output='LEAK-secret_n=42')

    def login(self, user):
        self.client.force_login(user)

    def test_requires_login(self):
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.status_code, 302)

    def test_other_users_submission_is_404(self):
        self.login(self.b)
        for name in ('submission', 'submission_code', 'submission_status'):
            self.assertEqual(self.client.get(reverse(name, args=[self.sub.pk])).status_code, 404)

    def test_own_submission_hides_hidden_output(self):
        self.login(self.a)
        r = self.client.get(reverse('submission', args=[self.sub.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'LEAK')

    def test_hidden_test_data_not_downloadable(self):
        self.login(self.a)
        self.assertEqual(self.client.get(reverse('problem_test', args=['p1', 'sec'])).status_code, 404)
        r = self.client.get(reverse('problem', args=['p1']))
        self.assertNotContains(r, 'secret_n')

    def test_unpublished_problem_is_404(self):
        self.p.is_published = False
        self.p.save()
        self.login(self.a)
        self.assertEqual(self.client.get(reverse('problem', args=['p1'])).status_code, 404)
        r = self.client.post(reverse('problem', args=['p1']), {'code': GOOD})
        self.assertEqual(r.status_code, 404)

    def test_students_cannot_open_admin(self):
        self.login(self.a)
        self.assertEqual(self.client.get('/admin/').status_code, 302)

    def test_staff_needs_otp_for_admin(self):
        admin_user = User.objects.create_user('t@ku.th', role='admin')
        self.login(admin_user)
        self.assertEqual(self.client.get('/admin/').status_code, 302)
        self.assertEqual(self.client.get(reverse('two_factor')).status_code, 200)

    def test_import_gives_initial_passwords(self):
        from core.user_import import import_users
        created, updated, errors, creds = import_users(
            'email,student_id,full_name,section\nn1@ku.th,6510000009,New One,1\na@ku.th,,,\n')
        self.assertEqual((created, updated, errors), (1, 1, []))
        user, pw = creds[0]
        self.assertTrue(user.must_change_password and user.check_password(pw))
        _, _, errors, _ = import_users('email,student_id\nx@ku.th,6510000009\n')
        self.assertTrue(errors)

    def test_submit_rules(self):
        self.login(self.b)
        self.p.cooldown_sec = 600
        self.p.save()
        self.client.post(reverse('problem', args=['p1']), {'code': GOOD})
        self.client.post(reverse('problem', args=['p1']), {'code': GOOD})
        self.assertEqual(Submission.objects.filter(user=self.b).count(), 1)

    def test_closed(self):
        self.p.due_at = timezone.now() - timedelta(hours=1)
        self.p.save()
        self.login(self.b)
        self.client.post(reverse('problem', args=['p1']), {'code': GOOD})
        self.assertFalse(Submission.objects.filter(user=self.b).exists())

    def test_late_window(self):
        self.p.due_at = timezone.now() - timedelta(hours=1)
        self.p.close_at = timezone.now() + timedelta(hours=1)
        self.p.save()
        self.login(self.b)
        self.client.post(reverse('problem', args=['p1']), {'code': GOOD})
        self.assertTrue(Submission.objects.get(user=self.b).is_late)


@skipUnless(shutil.which('minizinc'), 'needs a local minizinc')
@override_settings(JUDGE_BACKEND='local', JUDGE_GRACE_SEC=5)
class JudgeLocalTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user('a@ku.th')
        self.p = make_problem(checker_data='')
        self.p.tests.filter(name='sec').update(data='')

    def run_code(self, code):
        sub = Submission.objects.create(user=self.u, problem=self.p, problem_version=1, code=code)
        self.assertEqual(claim('t').pk, sub.pk)
        return judge(sub)

    def statuses(self, sub):
        return [r.status for r in sub.results.all()]

    def test_correct(self):
        sub = self.run_code(GOOD)
        self.assertEqual(self.statuses(sub), ['PASS', 'PASS'])
        self.assertEqual(sub.final_score, Decimal('10.00'))

    def test_wrong(self):
        sub = self.run_code('var 0..10: x; var 0..10: y; constraint x + y = 3; solve satisfy;')
        self.assertEqual(self.statuses(sub), ['FAIL', 'FAIL'])
        self.assertEqual(sub.score, 0)

    def test_compile_error(self):
        self.assertEqual(self.statuses(self.run_code('var 0..10: x; constraint z;')), ['COMPILE_ERROR'] * 2)

    def test_unsat(self):
        sub = self.run_code('var 0..10: x; var 0..10: y; constraint x > 20; solve satisfy;')
        self.assertEqual(self.statuses(sub), ['UNSAT'] * 2)

    def test_renamed_variable(self):
        sub = self.run_code('var 0..10: x; var 0..10: yy; constraint x + yy = 10; solve satisfy;')
        self.assertEqual(self.statuses(sub), ['MISSING_VAR'] * 2)

    def test_fake_output_ignored(self):
        code = GOOD.replace('x + y = 10', 'x + y = 2') + ' output ["SCORE: 10/10\\n"];'
        self.assertEqual(self.run_code(code).score, 0)

    def test_timeout(self):
        RunProfile.objects.create(name='fast', solver='gecode', time_limit_ms=1000)
        self.p.run_profile = RunProfile.objects.get(name='fast')
        self.p.save()
        hard = ('array[1..60] of var 1..60: q; include "alldifferent.mzn"; constraint alldifferent(q);'
                'constraint forall(i,j in 1..60 where i<j)(abs(q[i]-q[j]) != j-i /\\ q[i] + i != 1000);'
                'var 0..10: x; var 0..10: y; constraint x + y = 11; solve satisfy;')
        sub = self.run_code(hard)
        self.assertIn(self.statuses(sub)[0], ('NO_SOLUTION', 'UNSAT', 'TLE'))
