"""Password login (admin-issued initial passwords, users change their own) — DESIGN 2."""
import base64
import secrets

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, update_session_auth_hash
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core.cache import cache
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.debug import sensitive_post_parameters
from django_otp import login as otp_login
from django_otp.plugins.otp_totp.models import TOTPDevice

from .models import AuditLog, User, client_ip

# no 0/O, 1/l/I: initial passwords are read off a printout
ALPHABET = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'


def generate_password(length=10):
    return ''.join(secrets.choice(ALPHABET) for _ in range(length))


def set_initial_password(user):
    """Give the user a fresh random password they must change at first login; returns it (shown once)."""
    pw = generate_password()
    user.set_password(pw)
    user.must_change_password = True
    user.save()
    return pw


class StudentIdOrEmailBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        ident = (username or kwargs.get('email') or '').strip()
        if not ident or not password:
            return None
        user = User.objects.filter(Q(email__iexact=ident) | Q(student_id=ident)).first()
        if user is None:
            User().set_password(password)  # same work either way: no timing hint whether the account exists
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None


def _keys(ident, ip):
    return f'loginfail:u:{ident.lower()}', f'loginfail:ip:{ip}'


def locked_out(ident, ip):
    ku, ki = _keys(ident, ip)
    return (cache.get(ku, 0) >= settings.LOGIN_MAX_FAILURES
            or cache.get(ki, 0) >= settings.LOGIN_MAX_FAILURES * 5)


def record_failure(ident, ip):
    for k in _keys(ident, ip):
        cache.add(k, 0, settings.LOGIN_LOCKOUT_SEC)
        try:
            cache.incr(k)
        except ValueError:
            cache.set(k, 1, settings.LOGIN_LOCKOUT_SEC)


class LoginForm(forms.Form):
    username = forms.CharField(label='รหัสนิสิต หรืออีเมล', max_length=254,
                               widget=forms.TextInput(attrs={'autofocus': True, 'autocomplete': 'username'}))
    password = forms.CharField(label='รหัสผ่าน', strip=False,
                               widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))


@sensitive_post_parameters('password')
def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    form = LoginForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        ident, ip = form.cleaned_data['username'].strip(), client_ip(request) or '-'
        if locked_out(ident, ip):
            messages.error(request, 'ลองผิดหลายครั้งเกินไป กรุณารอ 15 นาทีแล้วลองใหม่')
        else:
            user = authenticate(request, username=ident, password=form.cleaned_data['password'])
            if user is None:
                record_failure(ident, ip)
                AuditLog.log(request, 'login_failed', ident[:100])
                messages.error(request, 'รหัสนิสิต/อีเมล หรือรหัสผ่านไม่ถูกต้อง')
            else:
                login(request, user)
                nxt = request.GET.get('next', '')
                if url_has_allowed_host_and_scheme(nxt, {request.get_host()}, require_https=request.is_secure()):
                    return redirect(nxt)
                return redirect('dashboard')
    return render(request, 'core/login.html', {'form': form})


@sensitive_post_parameters()
@login_required
def password_change(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    for f in form.fields.values():
        f.help_text = ''
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        user.must_change_password = False
        user.save(update_fields=['must_change_password'])
        update_session_auth_hash(request, user)
        AuditLog.log(request, 'password_change', user.email)
        messages.success(request, 'เปลี่ยนรหัสผ่านแล้ว')
        return redirect('dashboard')
    return render(request, 'core/password_change.html', {'form': form, 'forced': request.user.must_change_password})


class ForcePasswordChangeMiddleware:
    """Users holding an admin-issued password may only change it (or log out) until they do."""
    ALLOWED = ('password_change', 'logout', 'login')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        u = getattr(request, 'user', None)
        if u is not None and u.is_authenticated and u.must_change_password:
            allowed = [reverse(n) for n in self.ALLOWED]
            if request.path not in allowed and not request.path.startswith('/' + settings.STATIC_URL.lstrip('/')):
                return redirect('password_change')
        return self.get_response(request)


class TotpConfirmForm(forms.Form):
    token = forms.CharField(label='รหัส 6 หลักจากแอป', max_length=6, min_length=6,
                            widget=forms.TextInput(attrs={'inputmode': 'numeric', 'autocomplete': 'one-time-code'}))


@login_required
def two_factor(request):
    """Staff set up TOTP here (Google Authenticator, Microsoft Authenticator, …) before using /admin/."""
    if not request.user.is_grader_staff:
        return redirect('dashboard')
    confirmed = TOTPDevice.objects.filter(user=request.user, confirmed=True).first()
    if confirmed:
        return render(request, 'core/two_factor.html', {'done': True})
    dev = TOTPDevice.objects.filter(user=request.user, confirmed=False).first() or \
        TOTPDevice.objects.create(user=request.user, name='authenticator', confirmed=False)
    form = TotpConfirmForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        if dev.verify_token(form.cleaned_data['token']):
            dev.confirmed = True
            dev.save()
            otp_login(request, dev)
            AuditLog.log(request, 'totp_enabled', request.user.email)
            messages.success(request, 'เปิดใช้ 2FA แล้ว')
            return redirect('admin:index')
        messages.error(request, 'รหัสไม่ถูกต้อง ลองใหม่ (ตรวจว่าเวลาในโทรศัพท์ตรง)')
    key = base64.b32encode(dev.bin_key).decode()
    return render(request, 'core/two_factor.html', {
        'form': form, 'key': ' '.join(key[i:i + 4] for i in range(0, len(key), 4)), 'url': dev.config_url})
