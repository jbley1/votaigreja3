from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timezone, timedelta
import secrets, json, re

db = SQLAlchemy()

# Horário de Brasília (UTC-3) — usado em todos os timestamps do sistema
BRT = timezone(timedelta(hours=-3))


def _now():
    """Retorna datetime atual no horário de Brasília (sem tzinfo para compatibilidade com SQLite)."""
    return datetime.now(BRT).replace(tzinfo=None)


def _normalize_cpf(cpf: str) -> str:
    """Remove formatação do CPF, deixa só dígitos."""
    return re.sub(r'\D', '', cpf or '')


ROLES = ('admin', 'operator', 'viewer', 'voter')
ROLE_LABELS = {
    'admin':    'Administrador',
    'operator': 'Operador/Secretaria',
    'viewer':   'Visualizador',
    'voter':    'Eleitor',
}
VOTE_TYPES = ('single', 'multiple', 'ranking')


class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id            = db.Column(db.Integer, primary_key=True)
    username      = db.Column(db.String(80),  unique=True, nullable=False, index=True)
    email         = db.Column(db.String(120), nullable=True)
    password_hash = db.Column(db.String(256), nullable=False)
    full_name     = db.Column(db.String(150), nullable=False)
    role          = db.Column(db.String(20),  default='voter', nullable=False, index=True)
    location      = db.Column(db.String(150), nullable=True)
    church        = db.Column(db.String(150), nullable=True)
    district      = db.Column(db.String(150), nullable=True)

    # ── CPF como credencial de login para eleitores ──────────────────────────
    cpf           = db.Column(db.String(11), nullable=True, unique=True, index=True)
    # (armazenado sem formatação: só 11 dígitos)

    avatar_path   = db.Column(db.String(256), nullable=True)
    is_active     = db.Column(db.Boolean, default=True, nullable=False)

    # ── Rastreamento de acesso ────────────────────────────────────────────────
    first_access_at = db.Column(db.DateTime, nullable=True)   # primeiro login real
    last_login_at   = db.Column(db.DateTime, nullable=True)   # último login
    login_count     = db.Column(db.Integer,  default=0, nullable=False)

    # ── Reset de senha ────────────────────────────────────────────────────────
    reset_token     = db.Column(db.String(64), nullable=True, index=True)
    reset_token_exp = db.Column(db.DateTime,   nullable=True)

    created_at  = db.Column(db.DateTime, default=_now)
    created_by  = db.Column(db.Integer,  db.ForeignKey('users.id'), nullable=True)

    votes   = db.relationship('Vote',        backref='voter',   lazy='dynamic',
                               foreign_keys='Vote.user_id')
    invites = db.relationship('InviteToken', backref='creator', lazy='dynamic',
                               foreign_keys='InviteToken.created_by')

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def set_cpf(self, cpf: str):
        """Normaliza e armazena CPF (só dígitos)."""
        self.cpf = _normalize_cpf(cpf) or None

    def check_cpf(self, cpf_input: str) -> bool:
        if not self.cpf:
            return False
        return self.cpf == _normalize_cpf(cpf_input)

    @property
    def cpf_formatted(self) -> str:
        """Retorna CPF formatado (999.999.999-99) para exibição."""
        c = self.cpf or ''
        if len(c) == 11:
            return f'{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}'
        return c

    @property
    def never_logged(self) -> bool:
        return self.first_access_at is None

    def record_login(self):
        """Registra login: atualiza contadores e first_access se for o primeiro."""
        now = _now()
        if self.first_access_at is None:
            self.first_access_at = now
        self.last_login_at = now
        self.login_count = (self.login_count or 0) + 1

    def generate_reset_token(self) -> str:
        self.reset_token     = secrets.token_urlsafe(32)
        self.reset_token_exp = _now() + timedelta(hours=2)
        return self.reset_token

    @property
    def is_admin(self)    -> bool: return self.role == 'admin'
    @property
    def is_operator(self) -> bool: return self.role in ('admin', 'operator')
    @property
    def is_viewer(self)   -> bool: return self.role in ('admin', 'operator', 'viewer')
    @property
    def can_vote(self)    -> bool: return self.role == 'voter'

    def __repr__(self): return f'<User {self.username} [{self.role}]>'


class Election(db.Model):
    __tablename__ = 'elections'
    id          = db.Column(db.Integer, primary_key=True)
    title       = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text,        nullable=True)
    position    = db.Column(db.String(150), nullable=False, index=True)
    location    = db.Column(db.String(150), nullable=True,  index=True)
    start_date  = db.Column(db.DateTime,    nullable=False, index=True)
    end_date    = db.Column(db.DateTime,    nullable=False)
    status      = db.Column(db.String(20),  default='pending', nullable=False, index=True)
    cover_image = db.Column(db.String(256), nullable=True)
    created_by  = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at  = db.Column(db.DateTime, default=_now)

    vote_type   = db.Column(db.String(20), default='single', nullable=False)
    max_choices = db.Column(db.Integer,    default=1,        nullable=False)
    num_winners = db.Column(db.Integer,    default=1,        nullable=False)
    is_paused   = db.Column(db.Boolean,    default=False,    nullable=False)
    paused_at   = db.Column(db.DateTime,   nullable=True)
    pause_reason = db.Column(db.String(300), nullable=True)
    round_number = db.Column(db.Integer, default=1, nullable=False)
    parent_election_id = db.Column(db.Integer, db.ForeignKey('elections.id'), nullable=True)

    # ── Visibilidade: eleitores só veem resultados APÓS encerrar ─────────────
    results_public = db.Column(db.Boolean, default=False, nullable=False)
    # False = só após encerrar | True = em tempo real

    creator    = db.relationship('User',      backref='elections_created', foreign_keys=[created_by])
    candidates = db.relationship('Candidate', backref='election', lazy='dynamic',
                                 cascade='all, delete-orphan', order_by='Candidate.name')
    votes      = db.relationship('Vote',      backref='election', lazy='dynamic',
                                 cascade='all, delete-orphan')
    child_elections = db.relationship('Election',
                                      backref=db.backref('parent', remote_side=[id]),
                                      lazy='dynamic')

    @property
    def total_votes(self) -> int:
        return db.session.query(Vote.user_id).filter_by(election_id=self.id).distinct().count()

    @property
    def total_vote_records(self) -> int:
        return self.votes.count()

    @property
    def is_currently_paused(self) -> bool:
        return self.is_paused and self.status == 'active'

    @property
    def is_active(self) -> bool:
        now = _now()
        return (self.start_date <= now <= self.end_date
                and self.status not in ('finished', 'pending')
                and not self.is_paused)

    @property
    def computed_status(self) -> str:
        if self.status == 'finished': return 'finished'
        if self.is_paused and self.status == 'active': return 'paused'
        now = _now()
        if now < self.start_date: return 'pending'
        if now > self.end_date:   return 'finished'
        return 'active'

    def voter_can_see_results(self) -> bool:
        """
        Eleitor vê resultado APENAS se:
        - results_public=True (tempo real), OU
        - eleição já encerrou (computed_status == 'finished')
        """
        if self.computed_status == 'finished':
            return True
        return self.results_public

    def get_ranking(self):
        from sqlalchemy import func
        if self.vote_type == 'ranking':
            rows = (
                db.session.query(
                    Candidate,
                    func.coalesce(
                        func.sum(func.cast(self.max_choices + 1, db.Integer) - Vote.rank_position),
                        0
                    ).label('score')
                )
                .outerjoin(Vote, Vote.candidate_id == Candidate.id)
                .filter(Candidate.election_id == self.id)
                .group_by(Candidate.id)
                .order_by(db.text('score DESC'), Candidate.name.asc())
                .all()
            )
            result = []
            for c, score in rows:
                c._vote_count = int(score)
                result.append(c)
        else:
            rows = (
                db.session.query(
                    Candidate,
                    func.coalesce(func.count(Vote.id), 0).label('vc')
                )
                .outerjoin(Vote, Vote.candidate_id == Candidate.id)
                .filter(Candidate.election_id == self.id)
                .group_by(Candidate.id)
                .order_by(func.count(Vote.id).desc(), Candidate.name.asc())
                .all()
            )
            result = []
            for c, vc in rows:
                c._vote_count = int(vc)
                result.append(c)
        return result

    def user_has_voted(self, user_id: int) -> bool:
        return Vote.query.filter_by(election_id=self.id, user_id=user_id).first() is not None

    def __repr__(self): return f'<Election {self.title}>'


class Candidate(db.Model):
    __tablename__ = 'candidates'
    id          = db.Column(db.Integer, primary_key=True)
    election_id = db.Column(db.Integer, db.ForeignKey('elections.id'), nullable=False, index=True)
    name        = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text,        nullable=True)
    photo_path  = db.Column(db.String(256), nullable=True)
    age         = db.Column(db.Integer,     nullable=True)
    district    = db.Column(db.String(150), nullable=True)
    church      = db.Column(db.String(150), nullable=True)
    order_num   = db.Column(db.Integer,     default=0)
    created_at  = db.Column(db.DateTime, default=_now)

    votes = db.relationship('Vote', backref='candidate', lazy='dynamic',
                            cascade='all, delete-orphan')

    @property
    def vote_count(self) -> int:
        return self.votes.count()

    def __repr__(self): return f'<Candidate {self.name}>'


class Vote(db.Model):
    __tablename__ = 'votes'
    id           = db.Column(db.Integer, primary_key=True)
    user_id      = db.Column(db.Integer, db.ForeignKey('users.id'),      nullable=False, index=True)
    candidate_id = db.Column(db.Integer, db.ForeignKey('candidates.id'), nullable=False, index=True)
    election_id  = db.Column(db.Integer, db.ForeignKey('elections.id'),  nullable=False, index=True)
    voted_at     = db.Column(db.DateTime, default=_now)
    weight       = db.Column(db.Float, default=1.0, nullable=False)
    rank_position = db.Column(db.Integer, nullable=True)

    __table_args__ = (
        db.Index('ix_vote_user_election', 'user_id', 'election_id'),
        db.UniqueConstraint('user_id', 'candidate_id', name='uq_vote_user_candidate'),
    )


class InviteToken(db.Model):
    __tablename__ = 'invite_tokens'
    id         = db.Column(db.Integer, primary_key=True)
    token      = db.Column(db.String(64), unique=True, nullable=False, index=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    used_by    = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=_now)
    used_at    = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    is_used    = db.Column(db.Boolean,  default=False, nullable=False)
    label      = db.Column(db.String(100), nullable=True)

    used_by_user = db.relationship('User', foreign_keys=[used_by],
                                   backref='registered_via_invite')

    @staticmethod
    def generate() -> str: return secrets.token_urlsafe(32)

    @property
    def is_valid(self) -> bool:
        if self.is_used: return False
        if self.expires_at and _now() > self.expires_at: return False
        return True


class AuditLog(db.Model):
    __tablename__ = 'audit_logs'
    id          = db.Column(db.Integer, primary_key=True)
    user_id     = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    action      = db.Column(db.String(100), nullable=False, index=True)
    target_type = db.Column(db.String(50),  nullable=True)
    target_id   = db.Column(db.Integer,     nullable=True)
    detail      = db.Column(db.Text,        nullable=True)
    ip_address  = db.Column(db.String(45),  nullable=True)
    created_at  = db.Column(db.DateTime, default=_now, index=True)

    user = db.relationship('User', backref='audit_logs', foreign_keys=[user_id])

    @staticmethod
    def log(action: str, target_type=None, target_id=None,
            detail=None, user_id=None, ip=None):
        from flask_login import current_user
        from flask import request as freq
        uid = user_id
        if uid is None:
            try:
                if current_user.is_authenticated:
                    uid = current_user.id
            except Exception:
                pass
        ip_addr = ip
        if ip_addr is None:
            try: ip_addr = freq.remote_addr
            except Exception: pass
        entry = AuditLog(
            user_id=uid, action=action,
            target_type=target_type, target_id=target_id,
            detail=json.dumps(detail, ensure_ascii=False)
                   if detail and not isinstance(detail, str) else detail,
            ip_address=ip_addr,
        )
        db.session.add(entry)


class AppSetting(db.Model):
    __tablename__ = 'app_settings'
    id    = db.Column(db.Integer, primary_key=True)
    key   = db.Column(db.String(80), unique=True, nullable=False)
    value = db.Column(db.Text, nullable=True)
