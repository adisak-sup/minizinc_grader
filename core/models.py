import hashlib
import uuid
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import AbstractUser, UserManager as BaseUserManager
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra):
        email = self.normalize_email(email).lower()
        extra.setdefault('username', email)
        extra.setdefault('must_change_password', False)   # chose their own password (e.g. createsuperuser)
        user = self.model(email=email, **extra)
        user.set_password(password) if password else user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, email=None, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True, role=User.Role.ADMIN)
        return self.create_user(email or extra.pop('username'), password, **extra)


class User(AbstractUser):
    """People allowed to sign in (admin-created accounts). Log in with student ID or email + password."""

    class Role(models.TextChoices):
        STUDENT = 'student', 'Student'
        TA = 'ta', 'TA'
        ADMIN = 'admin', 'Admin'

    email = models.EmailField(unique=True)
    student_id = models.CharField(max_length=20, blank=True)
    full_name = models.CharField(max_length=200, blank=True)
    section = models.CharField(max_length=20, blank=True)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.STUDENT)
    must_change_password = models.BooleanField(default=True, help_text='set when an admin assigns a password')

    objects = UserManager()
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []

    class Meta:
        ordering = ['student_id', 'email']
        constraints = [models.UniqueConstraint(fields=['student_id'], condition=~models.Q(student_id=''),
                                               name='unique_student_id')]

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        self.username = self.email
        if self.role == self.Role.ADMIN:
            self.is_staff = self.is_superuser = True
        elif self.role == self.Role.TA:
            self.is_staff = True
            self.is_superuser = False
        else:
            self.is_staff = self.is_superuser = False
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.student_id} {self.full_name or self.email}'.strip()

    @property
    def is_grader_staff(self):
        return self.role in (self.Role.ADMIN, self.Role.TA)


class RunProfile(models.Model):
    """How MiniZinc is invoked (DESIGN 4A). Only typed, validated fields — never free-form arguments."""
    name = models.CharField(max_length=60, unique=True)
    solver = models.CharField(max_length=40, default='gecode',
                              validators=[RegexValidator(r'^[A-Za-z0-9_.-]+$', 'solver id only (no paths)')])
    time_limit_ms = models.PositiveIntegerField(default=10000,
                                                validators=[MinValueValidator(1000), MaxValueValidator(600000)])
    threads = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(2)])
    seed = models.IntegerField(null=True, blank=True)
    free_search = models.BooleanField(default=False)
    opt_level = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MaxValueValidator(5)],
                                                 help_text='-O0 … -O5 (blank = MiniZinc default)')
    statistics = models.BooleanField(default=False)
    memory_mb = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(128)],
                                            help_text='blank = system default')

    def __str__(self):
        return self.name


class Week(models.Model):
    number = models.PositiveSmallIntegerField(unique=True)
    title = models.CharField(max_length=200, blank=True)
    is_visible = models.BooleanField(default=True)
    run_profile = models.ForeignKey(RunProfile, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ['number']

    def __str__(self):
        return f'Week {self.number}' + (f': {self.title}' if self.title else '')


class Problem(models.Model):
    class Type(models.TextChoices):
        SATISFY = 'satisfy', 'satisfy'
        OPTIMAL = 'optimal', 'optimal'

    week = models.ForeignKey(Week, on_delete=models.PROTECT, related_name='problems')
    code = models.SlugField(max_length=60, unique=True)
    title = models.CharField(max_length=200)
    statement = models.TextField(blank=True, help_text='Markdown')
    type = models.CharField(max_length=20, choices=Type.choices, default=Type.SATISFY)
    required_filename = models.CharField(max_length=100,
                                         validators=[RegexValidator(r'^[A-Za-z0-9_-]+\.mzn$', 'name.mzn')])
    output_vars = models.TextField(help_text='variables the checker needs, comma or newline separated')
    checker = models.TextField(help_text='checker model (.mzc.mzn); prints [check] lines and SCORE: a/b')
    checker_data = models.TextField(blank=True, help_text='extra .dzn given only to the checker, e.g. nc = 4;')
    solution = models.TextField(blank=True, help_text='reference solution (never shown to students)')
    starter = models.TextField(blank=True)
    max_score = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal('10'))
    run_profile = models.ForeignKey(RunProfile, null=True, blank=True, on_delete=models.SET_NULL,
                                    help_text='blank = week profile')
    open_at = models.DateTimeField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    close_at = models.DateTimeField(null=True, blank=True, help_text='late submissions accepted until this time')
    late_penalty_pct = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)])
    is_published = models.BooleanField(default=False)
    max_submissions = models.PositiveIntegerField(null=True, blank=True)
    cooldown_sec = models.PositiveIntegerField(default=60)
    version = models.PositiveIntegerField(default=1, editable=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['week__number', 'order', 'code']

    def __str__(self):
        return f'{self.code}: {self.title}'

    def output_var_list(self):
        return [v for v in (x.strip() for x in self.output_vars.replace(',', '\n').splitlines()) if v]

    def effective_profile(self):
        return self.run_profile or self.week.run_profile

    def visible_to_students(self, now=None):
        now = now or timezone.now()
        return self.is_published and self.week.is_visible and (self.open_at is None or self.open_at <= now)

    def deadlines_for(self, user):
        ext = self.extensions.filter(user=user).first() if user else None
        due = ext.due_at if ext else self.due_at
        close = self.close_at
        if ext and (close is None or (ext.due_at and ext.due_at > close)):
            close = ext.due_at
        return due, close


class TestCase(models.Model):
    class Visibility(models.TextChoices):
        PUBLIC = 'public', 'public'
        HIDDEN = 'hidden', 'hidden'

    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='tests')
    name = models.CharField(max_length=60)
    data = models.TextField(blank=True, help_text='.dzn content (blank = model has no data file)')
    visibility = models.CharField(max_length=10, choices=Visibility.choices, default=Visibility.PUBLIC)
    weight = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal('1'))
    time_limit_ms = models.PositiveIntegerField(null=True, blank=True, help_text='override (blank = profile)',
                                                validators=[MinValueValidator(1000), MaxValueValidator(600000)])
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['order', 'id']
        unique_together = [('problem', 'name')]

    def __str__(self):
        return f'{self.problem.code}/{self.name}'

    @property
    def is_public(self):
        return self.visibility == self.Visibility.PUBLIC

    @property
    def data_filename(self):
        return f'{self.name}.dzn' if self.data.strip() else None


class Extension(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name='extensions')
    due_at = models.DateTimeField()
    reason = models.CharField(max_length=200)

    class Meta:
        unique_together = [('user', 'problem')]


class Submission(models.Model):
    class Status(models.TextChoices):
        QUEUED = 'queued', 'รอคิว'
        RUNNING = 'running', 'กำลังตรวจ'
        DONE = 'done', 'ตรวจแล้ว'
        ERROR = 'error', 'ระบบขัดข้อง'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='submissions')
    problem = models.ForeignKey(Problem, on_delete=models.PROTECT, related_name='submissions')
    problem_version = models.PositiveIntegerField()
    code = models.TextField()
    sha256 = models.CharField(max_length=64)
    submitted_at = models.DateTimeField(default=timezone.now, db_index=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    is_late = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True,
                                help_text='raw score before late penalty')
    final_score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    judged_at = models.DateTimeField(null=True, blank=True)
    judge_message = models.TextField(blank=True)
    locked_by = models.CharField(max_length=60, blank=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['-submitted_at']

    def save(self, *args, **kwargs):
        if not self.sha256:
            self.sha256 = hashlib.sha256(self.code.encode()).hexdigest()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.user} {self.problem.code} {self.submitted_at:%Y-%m-%d %H:%M}'


class TestResult(models.Model):
    class Status(models.TextChoices):
        PASS = 'PASS'
        PARTIAL = 'PARTIAL'
        FAIL = 'FAIL'
        UNSAT = 'UNSAT'
        NO_SOLUTION = 'NO_SOLUTION'
        TLE = 'TLE'
        MLE = 'MLE'
        COMPILE_ERROR = 'COMPILE_ERROR'
        RUNTIME_ERROR = 'RUNTIME_ERROR'
        MISSING_VAR = 'MISSING_VAR'
        SYSTEM_ERROR = 'SYSTEM_ERROR'

    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name='results')
    testcase = models.ForeignKey(TestCase, null=True, on_delete=models.SET_NULL)
    test_name = models.CharField(max_length=60)
    is_public = models.BooleanField()
    order = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=20, choices=Status.choices)
    score = models.DecimalField(max_digits=7, decimal_places=2, default=Decimal('0'))
    max_score = models.DecimalField(max_digits=7, decimal_places=2)
    solve_time_ms = models.PositiveIntegerField(null=True, blank=True)
    solver_status = models.CharField(max_length=40, blank=True)
    command = models.TextField(blank=True)
    checker_output = models.TextField(blank=True)
    stderr_excerpt = models.TextField(blank=True)

    class Meta:
        ordering = ['order', 'id']


class Announcement(models.Model):
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True, help_text='Markdown')
    published_at = models.DateTimeField(default=timezone.now)
    is_visible = models.BooleanField(default=True)

    class Meta:
        ordering = ['-published_at']

    def __str__(self):
        return self.title


class AuditLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=60)
    target = models.CharField(max_length=200, blank=True)
    detail = models.TextField(blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-at']

    @classmethod
    def log(cls, request, action, target='', detail=''):
        actor = request.user if request and request.user.is_authenticated else None
        ip = client_ip(request) if request else None
        return cls.objects.create(actor=actor, action=action, target=str(target)[:200], detail=detail, ip=ip)


def client_ip(request):
    # Caddy sets X-Forwarded-For; only the last hop is trustworthy
    fwd = request.META.get('HTTP_X_FORWARDED_FOR', '')
    ip = fwd.split(',')[-1].strip() if fwd else request.META.get('REMOTE_ADDR')
    return ip or None
