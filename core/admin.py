import csv
import io
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html
from django_otp.admin import OTPAdminSite

from .models import (Announcement, AuditLog, Extension, Problem, RunProfile, Submission, TestCase, TestResult,
                     User, Week)
from .accounts import set_initial_password
from .scores import score_matrix
from .user_import import import_users, write_credentials


class GraderAdminSite(OTPAdminSite):
    """Staff need a TOTP-verified session for /admin/ (set up at /account/2fa/, then log in at /admin/login/)."""
    site_header = 'MiniZinc Grader — admin'
    site_title = 'MiniZinc Grader'
    index_title = 'จัดการระบบ'
    index_template = 'admin/grader_index.html'

    def has_permission(self, request):
        user = request.user
        if not (user.is_active and user.is_staff):
            return False
        return user.is_verified() or not settings.ADMIN_REQUIRE_OTP

    def get_urls(self):
        return [
            path('export-scores.csv', self.admin_view(export_scores), name='export_scores'),
            path('import-users/', self.admin_view(import_users_view), name='import_users'),
        ] + super().get_urls()

    def index(self, request, extra_context=None):
        counts = Submission.objects.aggregate(
            queued=Count('pk', filter=Q(status=Submission.Status.QUEUED)),
            running=Count('pk', filter=Q(status=Submission.Status.RUNNING)),
            errors=Count('pk', filter=Q(status=Submission.Status.ERROR)),
            today=Count('pk', filter=Q(submitted_at__gte=timezone.now() - timedelta(days=1))))
        return super().index(request, {**(extra_context or {}), 'queue': counts})


site = GraderAdminSite(name='admin')


def superuser_only(view):
    def wrapped(request, *a, **kw):
        if not request.user.is_superuser:
            messages.error(request, 'admin only')
            return redirect('admin:index')
        return view(request, *a, **kw)
    return wrapped


@superuser_only
def export_scores(request):
    students, problems, best = score_matrix()
    AuditLog.log(request, 'export_scores', 'csv', f'{len(students)} students × {len(problems)} problems')
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="scores-{timezone.localdate():%Y%m%d}.csv"'
    resp.write('﻿')  # Excel opens UTF-8 (Thai names) correctly with a BOM
    w = csv.writer(resp)
    w.writerow(['student_id', 'full_name', 'email', 'section'] + [p.code for p in problems] + ['total'])
    w.writerow(['', '', '', 'max'] + [p.max_score for p in problems] + [sum(p.max_score for p in problems)])
    for s in students:
        vals = [best.get((s.id, p.id)) for p in problems]
        # ="..." keeps leading zeros of student ids in Excel
        w.writerow([f'="{s.student_id}"', s.full_name, s.email, s.section]
                   + [v if v is not None else '' for v in vals] + [sum(v or 0 for v in vals)])
    return resp


class ImportUsersForm(forms.Form):
    file = forms.FileField(help_text='CSV header: email,student_id,full_name,section[,role]')


@superuser_only
def import_users_view(request):
    form = ImportUsersForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        try:
            text = form.cleaned_data['file'].read().decode('utf-8-sig')
            created, updated, errors, credentials = import_users(text)
        except (UnicodeDecodeError, ValueError) as e:
            errors, created, updated, credentials = [str(e)], 0, 0, []
        if errors:
            for e in errors[:20]:
                messages.error(request, e)
        else:
            AuditLog.log(request, 'import_users', form.cleaned_data['file'].name, f'{created} new, {updated} updated')
            if credentials:
                return credentials_csv(credentials, 'initial-passwords')
            messages.success(request, f'ปรับปรุง {updated} คน (ไม่มีบัญชีใหม่)')
            return redirect('admin:core_user_changelist')
    return render(request, 'admin/import_users.html', {**site.each_context(request), 'form': form,
                                                       'title': 'Import users'})


def credentials_csv(credentials, name):
    """Initial passwords go straight to a download; they are never stored or shown again."""
    buf = io.StringIO()
    write_credentials(buf, credentials)
    resp = HttpResponse('\ufeff' + buf.getvalue(), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{name}-{timezone.localdate():%Y%m%d}.csv"'
    resp['Cache-Control'] = 'no-store'
    return resp


@admin.register(User, site=site)
class UserAdmin(admin.ModelAdmin):
    list_display = ('student_id', 'full_name', 'email', 'section', 'role', 'is_active', 'must_change_password',
                    'last_login')
    list_filter = ('role', 'section', 'is_active', 'must_change_password')
    search_fields = ('email', 'student_id', 'full_name')
    fields = ('email', 'student_id', 'full_name', 'section', 'role', 'is_active', 'must_change_password', 'last_login')
    readonly_fields = ('must_change_password', 'last_login')
    actions = ['reset_password']

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        AuditLog.log(request, 'user_change' if change else 'user_add', obj.email,
                     f'role={obj.role} active={obj.is_active}')

    def response_add(self, request, obj, post_url_continue=None):
        # a new account gets its initial password right away, as a one-time download
        return credentials_csv([(obj, set_initial_password(obj))], f'password-{obj.student_id or obj.pk}')

    @admin.action(description='รีเซ็ตรหัสผ่าน (สุ่มใหม่ → ดาวน์โหลด CSV)')
    def reset_password(self, request, queryset):
        if not request.user.is_superuser:
            messages.error(request, 'admin only')
            return None
        creds = [(u, set_initial_password(u)) for u in queryset]
        AuditLog.log(request, 'password_reset', ','.join(u.email for u in queryset)[:200], f'{len(creds)} users')
        return credentials_csv(creds, 'reset-passwords')


@admin.register(RunProfile, site=site)
class RunProfileAdmin(admin.ModelAdmin):
    list_display = ('name', 'solver', 'time_limit_ms', 'threads', 'seed', 'free_search', 'opt_level', 'statistics')


@admin.register(Week, site=site)
class WeekAdmin(admin.ModelAdmin):
    list_display = ('number', 'title', 'is_visible', 'run_profile')
    list_editable = ('is_visible',)


class TestCaseInline(admin.StackedInline):
    model = TestCase
    extra = 0
    fields = (('name', 'visibility', 'weight', 'time_limit_ms', 'order'), 'data')


def queue_rejudge(request, subs, why):
    n = subs.update(status=Submission.Status.QUEUED, attempts=0, locked_by='')
    AuditLog.log(request, 'rejudge', why, f'{n} submissions')
    return n


@admin.register(Problem, site=site)
class ProblemAdmin(admin.ModelAdmin):
    list_display = ('code', 'title', 'week', 'type', 'is_published', 'due_at', 'version', 'n_tests', 'n_subs')
    list_editable = ('is_published',)
    list_filter = ('week', 'is_published', 'type')
    search_fields = ('code', 'title')
    inlines = [TestCaseInline]
    actions = ['validate_solution', 'rejudge_all', 'publish', 'unpublish']
    readonly_fields = ('version',)
    fieldsets = (
        (None, {'fields': ('week', 'code', 'title', 'type', 'order', 'is_published', 'version')}),
        ('เวลา/การส่ง', {'fields': ('open_at', 'due_at', 'close_at', 'late_penalty_pct', 'max_submissions',
                                    'cooldown_sec', 'max_score')}),
        ('การตรวจ', {'fields': ('run_profile', 'required_filename', 'output_vars', 'checker', 'checker_data')}),
        ('เนื้อหา', {'fields': ('statement', 'starter', 'solution')}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_tests=Count('tests', distinct=True),
                                                      _subs=Count('submissions', distinct=True))

    @admin.display(description='tests', ordering='_tests')
    def n_tests(self, obj):
        return obj._tests

    @admin.display(description='submissions', ordering='_subs')
    def n_subs(self, obj):
        url = reverse('admin:core_submission_changelist') + f'?problem__id__exact={obj.pk}'
        return format_html('<a href="{}">{}</a>', url, obj._subs)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        if change and (form.has_changed() or any(fs.has_changed() for fs in formsets)):
            obj = form.instance
            obj.version += 1
            obj.save(update_fields=['version'])
            messages.warning(request, f'{obj.code} เปลี่ยนเป็น v{obj.version} — ถ้าแก้ test/checker '
                                      'ให้ใช้ action "Rejudge" กับโจทย์นี้')
        AuditLog.log(request, 'problem_change' if change else 'problem_add', form.instance.code)

    @admin.action(description='ลองรันเฉลย (reference solution) กับทุก test')
    def validate_solution(self, request, queryset):
        for p in queryset:
            if not p.solution.strip():
                messages.error(request, f'{p.code}: ไม่มีเฉลย')
                continue
            sub = Submission.objects.create(user=request.user, problem=p, problem_version=p.version,
                                            code=p.solution)
            messages.info(request, format_html('{}: ส่งเฉลยเข้าคิวแล้ว — <a href="{}">ดูผล</a>', p.code,
                                               reverse('submission', args=[sub.pk])))

    @admin.action(description='Rejudge ทุก submission ของโจทย์ที่เลือก')
    def rejudge_all(self, request, queryset):
        n = queue_rejudge(request, Submission.objects.filter(problem__in=queryset),
                          ','.join(p.code for p in queryset))
        messages.success(request, f'rejudge {n} submissions')

    @admin.action(description='เปิด (publish)')
    def publish(self, request, queryset):
        queryset.update(is_published=True)
        AuditLog.log(request, 'publish', ','.join(p.code for p in queryset))

    @admin.action(description='ปิด (unpublish)')
    def unpublish(self, request, queryset):
        queryset.update(is_published=False)
        AuditLog.log(request, 'unpublish', ','.join(p.code for p in queryset))


class TestResultInline(admin.TabularInline):
    model = TestResult
    extra = 0
    can_delete = False
    fields = ('test_name', 'is_public', 'status', 'score', 'max_score', 'solve_time_ms', 'solver_status',
              'checker_output', 'stderr_excerpt')
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Submission, site=site)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ('submitted_at', 'user', 'problem', 'status', 'score', 'final_score', 'is_late', 'view')
    list_filter = ('status', 'problem__week', 'problem', 'is_late')
    search_fields = ('user__email', 'user__student_id', 'user__full_name', 'sha256')
    date_hierarchy = 'submitted_at'
    readonly_fields = ('id', 'user', 'problem', 'problem_version', 'submitted_at', 'ip', 'is_late', 'status',
                       'score', 'final_score', 'judged_at', 'judge_message', 'sha256', 'attempts', 'locked_by',
                       'code')
    exclude = ('locked_at',)
    inlines = [TestResultInline]
    actions = ['rejudge']
    list_select_related = ('user', 'problem')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    @admin.display(description='')
    def view(self, obj):
        return format_html('<a href="{}">เปิด</a>', reverse('submission', args=[obj.pk]))

    @admin.action(description='Rejudge')
    def rejudge(self, request, queryset):
        n = queue_rejudge(request, queryset, 'selected')
        messages.success(request, f'rejudge {n} submissions')


@admin.register(Extension, site=site)
class ExtensionAdmin(admin.ModelAdmin):
    list_display = ('user', 'problem', 'due_at', 'reason')
    autocomplete_fields = ('user',)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        AuditLog.log(request, 'extension', f'{obj.user.email} {obj.problem.code}', f'{obj.due_at} {obj.reason}')


@admin.register(Announcement, site=site)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ('title', 'published_at', 'is_visible')


@admin.register(AuditLog, site=site)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('at', 'actor', 'action', 'target', 'ip')
    list_filter = ('action',)
    search_fields = ('target', 'detail', 'actor__email')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
