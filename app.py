import os, logging
from flask import Flask, redirect, url_for, render_template, request, flash, send_from_directory, Response
from flask_login import LoginManager, login_required, current_user
from pathlib import Path

BASE_DIR = Path(__file__).parent
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')


def create_app(db_url: str = None):
    app = Flask(__name__)

    if db_url is None:
        # Render/Supabase injetam DATABASE_URL como variável de ambiente
        db_url = os.environ.get('DATABASE_URL')
        if db_url and db_url.startswith('postgres://'):
            # SQLAlchemy exige postgresql:// (não postgres://)
            db_url = db_url.replace('postgres://', 'postgresql+psycopg2://', 1)
        if not db_url:
            from config import load_db_config, build_db_url
            cfg    = load_db_config()
            db_url = build_db_url(cfg) if cfg else f'sqlite:///{BASE_DIR / "votacao.db"}'

    from config import get_flask_config
    app.config.update(get_flask_config(db_url))
    Path(app.config['UPLOAD_FOLDER']).mkdir(parents=True, exist_ok=True)

    from models import db, User
    db.init_app(app)
    _is_sqlite = db_url.startswith('sqlite')

    from flask_login import LoginManager
    lm = LoginManager()
    lm.login_view          = 'auth.login'
    lm.login_message       = 'Faça login para continuar.'
    lm.login_message_category = 'warning'
    lm.init_app(app)

    @lm.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    from blueprints.auth     import auth_bp
    from blueprints.admin    import admin_bp
    from blueprints.voter    import voter_bp
    from blueprints.telao    import telao_bp
    from blueprints.reports  import reports_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(voter_bp)
    app.register_blueprint(telao_bp)
    app.register_blueprint(reports_bp)

    @app.context_processor
    def inject_globals():
        from models import _now, ROLE_LABELS
        from utils import get_app_base_url
        return {'now': _now(), 'ROLE_LABELS': ROLE_LABELS,
                'app_base_url': get_app_base_url(request)}

    @app.route('/')
    def index():
        if current_user.is_authenticated:
            if current_user.is_viewer:
                return redirect(url_for('admin.dashboard'))
            return redirect(url_for('voter.dashboard'))
        return redirect(url_for('auth.login'))

    @app.route('/setup', methods=['GET', 'POST'])
    @login_required
    def setup():
        if not current_user.is_admin:
            flash('Acesso restrito a administradores.', 'danger')
            return redirect(url_for('voter.dashboard'))
        from config import load_db_config, save_db_config, build_db_url
        if request.method == 'POST':
            db_type = request.form.get('db_type', 'sqlite')
            if db_type == 'sqlite':
                sqlite_path = request.form.get('sqlite_path', '').strip() or str(BASE_DIR / 'votacao.db')
                cfg = {'type': 'sqlite', 'sqlite_path': sqlite_path}
            elif db_type in ('postgresql', 'mysql'):
                host = request.form.get('host', '').strip()
                port = request.form.get('port', '').strip()
                database = request.form.get('database', '').strip()
                user = request.form.get('user', '').strip()
                password = request.form.get('password', '').strip()
                if not all([host, database, user]):
                    flash('Host, banco e usuário são obrigatórios.', 'danger')
                    return render_template('setup.html', current_cfg=load_db_config(),
                                           safe_cfg=_safe_cfg(load_db_config()))
                cfg = {'type': db_type, 'host': host, 'port': port,
                       'database': database, 'user': user, 'password': password}
            else:
                flash('Tipo de banco inválido.', 'danger')
                return render_template('setup.html', current_cfg=load_db_config(),
                                       safe_cfg=_safe_cfg(load_db_config()))
            try:
                new_url = build_db_url(cfg)
                from sqlalchemy import create_engine, text as sa_text
                engine = create_engine(new_url,
                    connect_args={'check_same_thread': False} if db_type == 'sqlite' else {})
                with engine.connect() as conn:
                    conn.execute(sa_text('SELECT 1'))
                engine.dispose()
                save_db_config(cfg)
                app.config['SQLALCHEMY_DATABASE_URI'] = new_url
                db.engine.dispose()
                with app.app_context():
                    db.create_all()
                    _create_default_admin_if_needed()
                flash('Banco configurado com sucesso! Reinicie o servidor para aplicar.', 'success')
                return redirect(url_for('setup'))
            except Exception as exc:
                app.logger.error("Erro config banco: %s", exc)
                flash(f'Erro ao conectar: {type(exc).__name__} — verifique os dados.', 'danger')
        current_cfg = load_db_config()
        return render_template('setup.html', current_cfg=current_cfg, safe_cfg=_safe_cfg(current_cfg))

    def _safe_cfg(cfg):
        if not cfg: return None
        c = dict(cfg); c.pop('password', None); return c

    @app.route('/uploads/<path:filename>')
    def uploaded_file(filename):
        safe = filename.replace('..', '').lstrip('/')
        return send_from_directory(app.config['UPLOAD_FOLDER'], safe)

    @app.route('/qrcode/<token>')
    def qrcode_invite(token):
        from utils import generate_qr_code, get_app_base_url
        base = get_app_base_url(request)
        url  = base + url_for('auth.register', token=token)
        data = generate_qr_code(url)
        return Response(data, mimetype='image/png')

    @app.errorhandler(404)
    def not_found(e):   return render_template('errors/404.html'), 404
    @app.errorhandler(403)
    def forbidden(e):   return render_template('errors/403.html'), 403
    @app.errorhandler(500)
    def server_error(e):
        db.session.rollback()
        return render_template('errors/500.html'), 500

    with app.app_context():
        if _is_sqlite:
            from sqlalchemy import event as sa_event
            def _pragma(dbapi_conn, _):
                dbapi_conn.execute('PRAGMA journal_mode=WAL')
                dbapi_conn.execute('PRAGMA synchronous=NORMAL')
                dbapi_conn.execute('PRAGMA cache_size=-64000')
                dbapi_conn.execute('PRAGMA temp_store=MEMORY')
                dbapi_conn.execute('PRAGMA mmap_size=268435456')
            sa_event.listen(db.engine, 'connect', _pragma)
        db.create_all()
        _create_default_admin_if_needed()

    return app


def _create_default_admin_if_needed():
    from models import db, User
    if not User.query.filter_by(role='admin').first():
        admin = User(username='admin', full_name='Administrador',
                     email='admin@igreja.local', role='admin')
        admin.set_password('Admin@123')
        db.session.add(admin)
        db.session.commit()
        print("=" * 55)
        print("  ADMIN CRIADO: admin / Admin@123")
        print("  ⚠  ALTERE A SENHA NO PRIMEIRO ACESSO!")
        print("=" * 55)


if __name__ == '__main__':
    app = create_app()
    app.run(debug=True, host='0.0.0.0', port=5000, use_reloader=False)
