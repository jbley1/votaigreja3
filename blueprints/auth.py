from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_user, logout_user, login_required, current_user
from urllib.parse import urlparse
from models import db, User, InviteToken, AuditLog, _now, _normalize_cpf

auth_bp = Blueprint('auth', __name__)


def _safe_next(n):
    if not n: return None
    p = urlparse(n)
    return None if (p.scheme or p.netloc) else n


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('admin.dashboard') if current_user.is_viewer
                        else url_for('voter.dashboard'))

    if request.method == 'POST':
        login_input = request.form.get('login_input', '').strip()   # CPF ou usuário
        password    = request.form.get('password', '')
        remember    = request.form.get('remember') == 'on'

        # Normaliza se parecer CPF (só dígitos, 11 chars)
        normalized = _normalize_cpf(login_input)
        user = None

        if len(normalized) == 11:
            # Tenta por CPF
            user = User.query.filter_by(cpf=normalized, is_active=True).first()

        if user is None:
            # Fallback: tenta por username (para admins/operadores que não têm CPF)
            user = User.query.filter_by(username=login_input, is_active=True).first()

        if user and user.check_password(password):
            user.record_login()
            db.session.commit()
            login_user(user, remember=remember)
            AuditLog.log('login', 'user', user.id, user_id=user.id)
            db.session.commit()
            next_page = _safe_next(request.args.get('next'))
            if user.is_viewer:
                return redirect(next_page or url_for('admin.dashboard'))
            return redirect(next_page or url_for('voter.dashboard'))

        flash('CPF/usuário ou senha incorretos.', 'danger')
        AuditLog.log('login_failed', detail={'login': login_input[:20]})
        db.session.commit()

    return render_template('auth/login.html')


@auth_bp.route('/logout')
@login_required
def logout():
    AuditLog.log('logout', user_id=current_user.id)
    db.session.commit()
    logout_user()
    flash('Você saiu do sistema.', 'info')
    return redirect(url_for('auth.login'))


@auth_bp.route('/registrar/<token>', methods=['GET', 'POST'])
def register(token):
    """
    Links/QR codes de convite agora redirecionam para o login.
    Eleitores são cadastrados diretamente pelo administrador.
    """
    invite = InviteToken.query.filter_by(token=token).first()

    if not invite or not invite.is_valid:
        flash('Este link é inválido ou já foi utilizado.', 'danger')
        return redirect(url_for('auth.login'))

    if current_user.is_authenticated:
        return redirect(url_for('voter.dashboard') if not current_user.is_viewer
                        else url_for('admin.dashboard'))

    flash('Acesse com seu CPF e a senha fornecida pelo administrador da sua igreja.', 'info')
    return redirect(url_for('auth.login'))


@auth_bp.route('/esqueci-senha', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        cpf_input = request.form.get('cpf', '').strip()
        cpf_clean = _normalize_cpf(cpf_input)
        user = User.query.filter_by(cpf=cpf_clean, is_active=True).first()
        if not user:
            # fallback para username (admins)
            user = User.query.filter_by(username=cpf_input, is_active=True).first()
        if user:
            token = user.generate_reset_token()
            db.session.commit()
            from utils import get_app_base_url
            reset_url = get_app_base_url(request) + url_for('auth.reset_password_view', token=token)
            flash(f'Link de redefinição gerado. Leve ao administrador: {reset_url}', 'info')
            AuditLog.log('password_reset_requested', 'user', user.id, user_id=user.id)
            db.session.commit()
        else:
            flash('Se o CPF/usuário existir, um link será gerado.', 'info')
    return render_template('auth/forgot_password.html')


@auth_bp.route('/redefinir-senha/<token>', methods=['GET', 'POST'])
def reset_password_view(token):
    user = User.query.filter_by(reset_token=token).first()
    if not user or not user.reset_token_exp or _now() > user.reset_token_exp:
        flash('Link de redefinição inválido ou expirado.', 'danger')
        return redirect(url_for('auth.login'))
    if request.method == 'POST':
        new_pass = request.form.get('password', '')
        confirm  = request.form.get('confirm', '')
        if len(new_pass) < 6:
            flash('Senha deve ter no mínimo 6 caracteres.', 'danger')
        elif new_pass != confirm:
            flash('Senhas não coincidem.', 'danger')
        else:
            user.set_password(new_pass)
            user.reset_token     = None
            user.reset_token_exp = None
            db.session.commit()
            AuditLog.log('password_reset_done', 'user', user.id, user_id=user.id)
            db.session.commit()
            flash('Senha redefinida com sucesso!', 'success')
            return redirect(url_for('auth.login'))
    return render_template('auth/reset_password.html', token=token)
