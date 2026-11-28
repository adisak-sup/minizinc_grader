from datetime import timedelta

import markdown
import nh3
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from .judge.command import display_command
from .models import Announcement, Problem, Submission, Week, client_ip
from .scores import best_scores, best_submission_ids


def site_context(request):
    return {'MINIZINC_VERSION': settings.MINIZINC_VERSION}


def render_md(text):
    html = markdown.markdown(text or '', extensions=['fenced_code', 'tables'])
    return mark_safe(nh3.clean(html))


def visible_problem(request, code):
    """404 for anything a student may not see (unpublished, future, other week hidden)."""
    problem = get_object_or_404(Problem.objects.select_related('week'), code=code)
    if not request.user.is_grader_staff and not problem.visible_to_students():
        raise Http404
    return problem


def own_submission(request, pk):
    """Object-level check: students only ever reach their own submissions (IDOR → 404)."""
    sub = get_object_or_404(Submission.objects.select_related('problem', 'user'), pk=pk)
    if sub.user_id != request.user.id and not request.user.is_grader_staff:
        raise Http404
    return sub


@require_POST
def logout_view(request):
    logout(request)
    return redirect('login')


def healthz(request):
    from django.db import connection
    connection.ensure_connection()
    return HttpResponse('ok', content_type='text/plain')


@login_required
def dashboard(request):
    now = timezone.now()
    weeks = Week.objects.prefetch_related('problems').order_by('number')
    if not request.user.is_grader_staff:
        weeks = weeks.filter(is_visible=True)
    best = best_scores(users=[request.user])
    rows = []
    for w in weeks:
        probs = [p for p in w.problems.all() if request.user.is_grader_staff or p.visible_to_students(now)]
        if probs:
            items = []
            for p in probs:
                due, close = p.deadlines_for(request.user)
                items.append({'p': p, 'best': best.get((request.user.id, p.id)), 'due': due, 'close': close})
            rows.append((w, items))
    news = Announcement.objects.filter(is_visible=True, published_at__lte=now)[:5]
    return render(request, 'core/dashboard.html', {'weeks': rows, 'news': news, 'now': now})


@login_required
def problem_detail(request, code):
    problem = visible_problem(request, code)
    if request.method == 'POST':
        return submit(request, problem)
    due, close = problem.deadlines_for(request.user)
    subs = problem.submissions.filter(user=request.user)
    tests = list(problem.tests.all())
    public = [t for t in tests if t.is_public]
    commands = sorted({display_command(problem, t) for t in tests} or {display_command(problem)})
    return render(request, 'core/problem.html', {
        'problem': problem, 'statement': render_md(problem.statement), 'due': due, 'close': close,
        'submissions': subs[:50], 'starred': best_submission_ids(request.user, problem),
        'best': best_scores([request.user], [problem]).get((request.user.id, problem.id)),
        'public_tests': [t for t in public if t.data_filename], 'n_tests': len(tests), 'n_hidden': len(tests) - len(public),
        'commands': commands, 'used': subs.count(), 'accepting': accepting(problem, request.user)[0],
    })


def accepting(problem, user, now=None):
    """(ok, reason, is_late)"""
    now = now or timezone.now()
    due, close = problem.deadlines_for(user)
    if problem.open_at and now < problem.open_at:
        return False, 'ยังไม่เปิดรับ', False
    limit = close or due
    if limit and now > limit:
        return False, 'ปิดรับแล้ว', False
    return True, '', bool(due and now > due)


def submit(request, problem):
    user = request.user
    ok, reason, is_late = accepting(problem, user)
    if not ok and not user.is_grader_staff:
        messages.error(request, reason)
        return redirect('problem', code=problem.code)
    mine = problem.submissions.filter(user=user)
    if not user.is_grader_staff:
        if problem.max_submissions and mine.count() >= problem.max_submissions:
            messages.error(request, f'ส่งครบ {problem.max_submissions} ครั้งแล้ว')
            return redirect('problem', code=problem.code)
        last = mine.order_by('-submitted_at').first()
        if last and timezone.now() - last.submitted_at < timedelta(seconds=problem.cooldown_sec):
            wait = problem.cooldown_sec - int((timezone.now() - last.submitted_at).total_seconds())
            messages.error(request, f'ส่งได้อีกครั้งในอีก {wait} วินาที')
            return redirect('problem', code=problem.code)
        if mine.filter(status__in=[Submission.Status.QUEUED, Submission.Status.RUNNING]).exists():
            messages.error(request, 'รอให้ครั้งก่อนตรวจเสร็จก่อน')
            return redirect('problem', code=problem.code)
    upload = request.FILES.get('file')
    if upload:
        if upload.size > settings.MAX_SUBMISSION_BYTES:
            messages.error(request, 'ไฟล์ใหญ่เกินไป')
            return redirect('problem', code=problem.code)
        if not upload.name.endswith('.mzn'):
            messages.error(request, 'ต้องเป็นไฟล์ .mzn')
            return redirect('problem', code=problem.code)
        raw = upload.read()
    else:
        raw = request.POST.get('code', '').encode('utf-8')
    if len(raw) > settings.MAX_SUBMISSION_BYTES:
        messages.error(request, 'ไฟล์ใหญ่เกินไป')
        return redirect('problem', code=problem.code)
    try:
        code = raw.decode('utf-8').lstrip('﻿').replace('\r\n', '\n')
    except UnicodeDecodeError:
        messages.error(request, 'ไฟล์ต้องเป็น UTF-8')
        return redirect('problem', code=problem.code)
    if not code.strip() or '\x00' in code:
        messages.error(request, 'ไม่พบโค้ด')
        return redirect('problem', code=problem.code)
    sub = Submission.objects.create(user=user, problem=problem, problem_version=problem.version, code=code,
                                    ip=client_ip(request), is_late=is_late)
    return redirect('submission', pk=sub.pk)


@login_required
def submission_detail(request, pk):
    sub = own_submission(request, pk)
    staff = request.user.is_grader_staff
    results = list(sub.results.all())
    return render(request, 'core/submission.html', {
        'sub': sub, 'results': results, 'staff': staff,
        'pending': sub.status in (Submission.Status.QUEUED, Submission.Status.RUNNING),
        'queue_pos': queue_position(sub),
        'starred': sub.pk in best_submission_ids(sub.user, sub.problem),
    })


def queue_position(sub):
    if sub.status != Submission.Status.QUEUED:
        return None
    return Submission.objects.filter(status=Submission.Status.QUEUED, submitted_at__lte=sub.submitted_at).count()


@login_required
def submission_status(request, pk):
    sub = own_submission(request, pk)
    return JsonResponse({'status': sub.status, 'queue': queue_position(sub)})


@login_required
def submission_code(request, pk):
    sub = own_submission(request, pk)
    resp = HttpResponse(sub.code, content_type='text/plain; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{sub.problem.required_filename}"'
    return resp


@login_required
def problem_file(request, code, kind, name=None):
    problem = visible_problem(request, code)
    if kind == 'starter' and problem.starter:
        text, fname = problem.starter, problem.required_filename.replace('.mzn', '_starter.mzn')
    elif kind == 'test':
        t = problem.tests.filter(name=name, visibility='public').first()
        if t is None or not t.data_filename:
            raise Http404
        text, fname = t.data, t.data_filename
    else:
        raise Http404
    resp = HttpResponse(text, content_type='text/plain; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{fname}"'
    return resp


@login_required
def my_scores(request):
    problems = [p for p in Problem.objects.select_related('week')
                if request.user.is_grader_staff or p.visible_to_students()]
    best = best_scores([request.user], problems)
    rows = [{'p': p, 'best': best.get((request.user.id, p.id))} for p in problems]
    total = sum((r['best'] or 0) for r in rows)
    max_total = sum(p.max_score for p in problems)
    return render(request, 'core/scores.html', {'rows': rows, 'total': total, 'max_total': max_total})
