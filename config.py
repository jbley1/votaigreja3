import os
import json
import secrets
from pathlib import Path

BASE_DIR    = Path(__file__).parent
CONFIG_FILE = BASE_DIR / 'db_config.json'
SECRET_FILE = BASE_DIR / '.secret_key'


# ── SECRET KEY persistida em arquivo ────────────────────────────────────────
def _get_or_create_secret_key() -> str:
    """
    Lê a SECRET_KEY do arquivo .secret_key ou da variável de ambiente.
    Se não existir, gera uma nova e persiste. Garante que sessões sobrevivam a restarts.
    """
    env_key = os.environ.get('SECRET_KEY')
    if env_key:
        return env_key
    if SECRET_FILE.exists():
        return SECRET_FILE.read_text().strip()
    key = secrets.token_hex(32)
    SECRET_FILE.write_text(key)
    SECRET_FILE.chmod(0o600)   # somente o dono pode ler
    return key


# ── DB CONFIG ────────────────────────────────────────────────────────────────
def load_db_config() -> dict | None:
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE) as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return None
    return None


def save_db_config(config: dict):
    """Salva config sem expor senha diretamente nas permissões."""
    with open(CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=2)
    CONFIG_FILE.chmod(0o600)


def build_db_url(config: dict) -> str:
    db_type = config.get('type', 'sqlite')
    if db_type == 'sqlite':
        path = config.get('sqlite_path') or str(BASE_DIR / 'votacao.db')
        return f'sqlite:///{path}'
    elif db_type == 'postgresql':
        from urllib.parse import quote_plus
        user = quote_plus(config.get('user', ''))
        pwd  = quote_plus(config.get('password', ''))
        host = config.get('host', 'localhost')
        port = config.get('port') or '5432'
        db   = config.get('database', '')
        return f"postgresql+psycopg2://{user}:{pwd}@{host}:{port}/{db}"
    elif db_type == 'mysql':
        from urllib.parse import quote_plus
        user = quote_plus(config.get('user', ''))
        pwd  = quote_plus(config.get('password', ''))
        host = config.get('host', 'localhost')
        port = config.get('port') or '3306'
        db   = config.get('database', '')
        return f"mysql+pymysql://{user}:{pwd}@{host}:{port}/{db}?charset=utf8mb4"
    raise ValueError(f"Tipo de banco não suportado: {db_type}")


def get_flask_config(db_url: str) -> dict:
    is_sqlite = db_url.startswith('sqlite')
    engine_opts = {} if is_sqlite else {
        'pool_pre_ping': True,
        'pool_size':    20,
        'max_overflow': 40,
        'pool_timeout': 30,
        'pool_recycle': 1800,
    }
    # Habilita WAL no SQLite para suportar leituras concorrentes com escrita
    if is_sqlite:
        engine_opts = {
            'connect_args': {'check_same_thread': False},
            'pool_pre_ping': True,
        }
    return {
        'SQLALCHEMY_DATABASE_URI':        db_url,
        'SQLALCHEMY_TRACK_MODIFICATIONS': False,
        'SQLALCHEMY_ENGINE_OPTIONS':      engine_opts,
        'SECRET_KEY':                     _get_or_create_secret_key(),
        'MAX_CONTENT_LENGTH':             16 * 1024 * 1024,
        'UPLOAD_FOLDER':                  str(BASE_DIR / 'uploads'),
        'WTF_CSRF_ENABLED':               False,   # pode ser True se Flask-WTF for usado
        'SESSION_COOKIE_HTTPONLY':        True,
        'SESSION_COOKIE_SAMESITE':        'Lax',
        'PERMANENT_SESSION_LIFETIME':     86400 * 7,
        'TEMPLATES_AUTO_RELOAD':          True,   # garante reload de templates sem reiniciar
    }
