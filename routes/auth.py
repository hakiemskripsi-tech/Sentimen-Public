from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_user, logout_user, login_required, current_user
from models import db, User
from datetime import datetime

auth_bp = Blueprint('auth', __name__)

# ── Register ──────────────────────────────────────────────
@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('user.beranda'))

    error = None
    if request.method == 'POST':
        name     = request.form.get('name', '').strip()
        username = request.form.get('username', '').strip().lower()
        email    = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        confirm  = request.form.get('confirm_password', '')

        if not all([name, username, password, confirm]):
            error = 'Semua field wajib diisi.'
        elif len(username) < 4:
            error = 'Username minimal 4 karakter.'
        elif len(password) < 8:
            error = 'Password minimal 8 karakter.'
        elif password != confirm:
            error = 'Konfirmasi password tidak cocok.'
        elif User.query.filter_by(username=username).first():
            error = 'Username sudah digunakan.'
        else:
            new_user = User(
                name     = name,
                username = username,
                email    = email if email else f'{username}@noemail.com',
                role     = 'User'
            )
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()
            flash('Registrasi berhasil! Silakan login.', 'success')
            return redirect(url_for('auth.login'))

    return render_template('register.html', error=error)


# ── Login ─────────────────────────────────────────────────
@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        if current_user.role == 'User':
            return redirect(url_for('user.beranda'))
        return redirect(url_for('dashboard.index'))

    error = None
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')
        remember = request.form.get('remember_me') == 'on'

        if not username or not password:
            error = 'Username dan password wajib diisi.'
        else:
            user = User.query.filter_by(username=username).first()
            if user and user.check_password(password):
                if not user.is_active:
                    error = 'Akun Anda dinonaktifkan.'
                else:
                    login_user(user, remember=remember)
                    user.last_login = datetime.utcnow()
                    db.session.commit()
                    flash(f'Selamat datang, {user.name}!', 'success')
                    if user.role == 'User':
                        return redirect(url_for('user.beranda'))
                    return redirect(url_for('dashboard.index'))
            else:
                error = 'Username atau password salah.'

    return render_template('login.html', error=error)


# ── Lupa Password ─────────────────────────────────────────
@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    error   = None
    success = None

    if request.method == 'POST':
        username     = request.form.get('username', '').strip().lower()
        new_password = request.form.get('new_password', '')
        confirm      = request.form.get('confirm_password', '')

        if not all([username, new_password, confirm]):
            error = 'Semua field wajib diisi.'
        elif len(new_password) < 8:
            error = 'Password minimal 8 karakter.'
        elif new_password != confirm:
            error = 'Konfirmasi password tidak cocok.'
        else:
            user = User.query.filter_by(username=username).first()
            if not user:
                error = 'Username tidak ditemukan.'
            else:
                user.set_password(new_password)
                db.session.commit()
                success = 'Password berhasil diubah! Silakan login.'

    return render_template('forgot_password.html', error=error, success=success)


# ── Logout ────────────────────────────────────────────────
@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Anda telah keluar dari sistem.', 'info')
    return redirect(url_for('auth.login'))