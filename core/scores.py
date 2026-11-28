"""Best-submission scoring (DESIGN 5): a problem's score is the best final_score of judged submissions."""
from django.db.models import Max

from .models import Problem, Submission, User


def best_scores(users=None, problems=None):
    """{(user_id, problem_id): best final_score}"""
    qs = Submission.objects.filter(status=Submission.Status.DONE, final_score__isnull=False)
    if users is not None:
        qs = qs.filter(user__in=users)
    if problems is not None:
        qs = qs.filter(problem__in=problems)
    rows = qs.values('user_id', 'problem_id').annotate(best=Max('final_score'))
    return {(r['user_id'], r['problem_id']): r['best'] for r in rows}


def best_submission_ids(user, problem):
    best = (Submission.objects.filter(user=user, problem=problem, status=Submission.Status.DONE,
                                      final_score__isnull=False)
            .order_by('-final_score', 'submitted_at').values_list('pk', flat=True).first())
    return {best} if best else set()


def score_matrix():
    students = list(User.objects.filter(role=User.Role.STUDENT).order_by('section', 'student_id', 'email'))
    problems = list(Problem.objects.select_related('week').order_by('week__number', 'order', 'code'))
    best = best_scores(students, problems)
    return students, problems, best
