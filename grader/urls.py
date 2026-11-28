from django.urls import path

from core import accounts, views
from core.admin import site

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('login/', accounts.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('account/password/', accounts.password_change, name='password_change'),
    path('account/2fa/', accounts.two_factor, name='two_factor'),
    path('p/<slug:code>/', views.problem_detail, name='problem'),
    path('p/<slug:code>/starter', views.problem_file, {'kind': 'starter'}, name='problem_starter'),
    path('p/<slug:code>/tests/<str:name>.dzn', views.problem_file, {'kind': 'test'}, name='problem_test'),
    path('s/<uuid:pk>/', views.submission_detail, name='submission'),
    path('s/<uuid:pk>/status', views.submission_status, name='submission_status'),
    path('s/<uuid:pk>/code', views.submission_code, name='submission_code'),
    path('scores/', views.my_scores, name='scores'),
    path('healthz', views.healthz, name='healthz'),
    path('admin/', site.urls),
]
