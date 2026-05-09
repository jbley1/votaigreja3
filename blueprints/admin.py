from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, current_app
from flask_login import login_required, current_user
from models import db, User, Election, Candidate, Vote, InviteToken, AuditLog, _now, ROLE_LABELS, VOTE_TYPES
from utils import (save_image, delete_image, copy_image_for_candidate,
                   import_users_from_excel, import_candidates_from_excel,
                   import_people_from_excel)
from datetime import timedelta
from functools import wraps
import os, tempfile, logging

logger = logging.getLogger(__name__)
admin_bp = Blueprint('admin', __name__, url_prefix='/admin')


def admin_required(f):
    @wraps(f)
    @login_required
    def dec(*a, **kw):
        if not current_user.is_admin:
            flash('Acesso restrito a administradores.', 'danger')
            return redirect(url_for('auth.login'))
        return f(*a, **kw)
    return dec

def operator_required(f):
    @wraps(f)
    @login_required
    def dec(*a, **kw):
        if not current_user.is_operator:
            flash('Acesso restrito a operadores.', 'danger')
            return redirect(url_for('auth.login'))
        return f(*a, **kw)
    return dec

def viewer_required(f):
    @wraps(f)
    @login_required
    def dec(*a, **kw):
        if not current_user.is_viewer:
            flash('Acesso não autorizado.', 'danger')
            return redirect(url_for('auth.login'))
        return f(*a, **kw)
    return dec


def sync_election_statuses(elections=None):
    if elections is None:
        elections = Election.query.filter(Election.status.notin_(['finished'])).all()
    changed = False
    now = _now()
    for e in elections:
        # Eleição pausada com data de término já passada → encerra automaticamente
        if e.is_paused and e.end_date < now:
            e.status    = 'finished'
            e.is_paused = False
            changed = True
            continue
        cs = e.computed_status
        if cs != e.status and not e.is_paused:
            e.status = cs
            changed = True
    if changed:
        try: db.session.commit()
        except Exception as exc:
            db.session.rollback(); logger.error("sync status: %s", exc)


# ── DASHBOARD ────────────────────────────────────────────────────────────────
@admin_bp.route('/dashboard')
@viewer_required
def dashboard():
    sync_election_statuses()
    total_users      = User.query.filter_by(role='voter').count()
    total_elections  = Election.query.count()
    active_elections = Election.query.filter_by(status='active').count()
    paused_elections = Election.query.filter_by(is_paused=True).count()
    total_votes      = db.session.query(Vote.user_id).distinct().count()
    never_logged     = User.query.filter_by(role='voter', first_access_at=None, is_active=True).count()
    recent_elections = Election.query.order_by(Election.created_at.desc()).limit(6).all()
    recent_logs      = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(8).all()
    return render_template('admin/dashboard.html',
        total_users=total_users, total_elections=total_elections,
        active_elections=active_elections, paused_elections=paused_elections,
        total_votes=total_votes, never_logged=never_logged,
        recent_elections=recent_elections, recent_logs=recent_logs)


# ── ELEIÇÕES ─────────────────────────────────────────────────────────────────
@admin_bp.route('/eleicoes')
@viewer_required
def elections():
    sf = request.args.get('status', '').strip()
    q  = Election.query.order_by(Election.created_at.desc())
    if sf: q = q.filter_by(status=sf)
    els = q.all()
    sync_election_statuses(els)
    return render_template('admin/elections.html', elections=els, status_filter=sf)


@admin_bp.route('/eleicoes/criar', methods=['GET', 'POST'])
@operator_required
def create_election():
    if request.method == 'POST':
        title     = request.form.get('title',    '').strip()
        position  = request.form.get('position', '').strip()
        start_str = request.form.get('start_date', '').strip()
        end_str   = request.form.get('end_date',   '').strip()
        vote_type = request.form.get('vote_type',  'single')
        max_choices = request.form.get('max_choices', 1, type=int)
        num_winners = request.form.get('num_winners', 1, type=int)

        errors = []
        if not title:     errors.append('Título é obrigatório.')
        if not position:  errors.append('Cargo/Posição é obrigatório.')
        if not start_str: errors.append('Data de início é obrigatória.')
        if not end_str:   errors.append('Data de término é obrigatória.')
        if vote_type not in VOTE_TYPES: errors.append('Tipo de votação inválido.')

        start_date = end_date = None
        if start_str and end_str:
            try:
                from datetime import datetime
                start_date = datetime.strptime(start_str, '%Y-%m-%dT%H:%M')
                end_date   = datetime.strptime(end_str,   '%Y-%m-%dT%H:%M')
                if end_date <= start_date:
                    errors.append('Data de término deve ser posterior à de início.')
            except ValueError:
                errors.append('Formato de data inválido.')

        if errors:
            for e in errors: flash(e, 'danger')
            return render_template('admin/create_election.html', vote_types=VOTE_TYPES)

        description    = request.form.get('description', '').strip() or None
        location       = request.form.get('location',    '').strip() or None
        results_public = request.form.get('results_public') == 'on'
        cover          = save_image(request.files.get('cover_image'), 'elections')

        # Calcula status inicial levando em conta start E end date
        now = _now()
        if start_date > now:
            initial_status = 'pending'
        elif end_date <= now:
            initial_status = 'finished'
        else:
            initial_status = 'active'

        election = Election(
            title=title, description=description, position=position,
            location=location, start_date=start_date, end_date=end_date,
            created_by=current_user.id, cover_image=cover,
            vote_type=vote_type, max_choices=max(1, max_choices),
            num_winners=max(1, num_winners),
            results_public=results_public,
            status=initial_status,
        )
        db.session.add(election)
        try:
            db.session.flush()
        except Exception:
            db.session.rollback()
            flash('Erro ao criar eleição.', 'danger')
            return render_template('admin/create_election.html', vote_types=VOTE_TYPES)

        names    = request.form.getlist('candidate_name[]')
        descs    = request.form.getlist('candidate_desc[]')
        photos   = request.files.getlist('candidate_photo[]')
        churches = request.form.getlist('candidate_church[]')
        districts= request.form.getlist('candidate_district[]')
        ages     = request.form.getlist('candidate_age[]')
        mids     = request.form.getlist('candidate_member_id[]')  # IDs de membros vinculados

        for i, name in enumerate(names):
            name = name.strip()
            if not name: continue
            photo      = photos[i] if i < len(photos) else None
            mid_raw    = mids[i].strip() if i < len(mids) else ''
            member     = db.session.get(User, int(mid_raw)) if mid_raw.isdigit() else None
            photo_path = None
            if member and member.avatar_path and (not photo or not photo.filename):
                photo_path = copy_image_for_candidate(member.avatar_path)
            elif photo and photo.filename:
                photo_path = save_image(photo, 'candidates')
            db.session.add(Candidate(
                election_id=election.id, name=name,
                description=(descs[i].strip() if i < len(descs) else None) or None,
                photo_path=photo_path,
                church=(churches[i].strip() if i < len(churches) else None) or None,
                district=(districts[i].strip() if i < len(districts) else None) or None,
                age=int(ages[i]) if i < len(ages) and str(ages[i]).isdigit() else None,
            ))

        db.session.commit()
        AuditLog.log('election_created', 'election', election.id, {'title': election.title})
        db.session.commit()
        flash(f'Eleição "{title}" criada!', 'success')
        return redirect(url_for('admin.election_detail', eid=election.id))

    return render_template('admin/create_election.html', vote_types=VOTE_TYPES)


@admin_bp.route('/eleicoes/<int:eid>')
@viewer_required
def election_detail(eid):
    e = db.session.get(Election, eid)
    if not e: flash('Não encontrada.', 'danger'); return redirect(url_for('admin.elections'))
    return render_template('admin/election_detail.html',
                           election=e, ranking=e.get_ranking(), total=e.total_votes)


@admin_bp.route('/eleicoes/<int:eid>/editar', methods=['GET', 'POST'])
@operator_required
def edit_election(eid):
    e = db.session.get(Election, eid)
    if not e: flash('Não encontrada.', 'danger'); return redirect(url_for('admin.elections'))
    if request.method == 'POST':
        title    = request.form.get('title',    '').strip()
        position = request.form.get('position', '').strip()
        if not title or not position:
            flash('Título e Cargo são obrigatórios.', 'danger')
            return render_template('admin/edit_election.html', election=e, vote_types=VOTE_TYPES)
        try:
            from datetime import datetime
            e.start_date = datetime.strptime(request.form.get('start_date',''), '%Y-%m-%dT%H:%M')
            e.end_date   = datetime.strptime(request.form.get('end_date',''),   '%Y-%m-%dT%H:%M')
        except (ValueError, TypeError):
            flash('Data inválida.', 'danger')
            return render_template('admin/edit_election.html', election=e, vote_types=VOTE_TYPES)
        if e.end_date <= e.start_date:
            flash('Data de término deve ser posterior ao início.', 'danger')
            return render_template('admin/edit_election.html', election=e, vote_types=VOTE_TYPES)
        e.title          = title
        e.position       = position
        e.description    = request.form.get('description','').strip() or None
        e.location       = request.form.get('location','').strip()    or None
        e.vote_type      = request.form.get('vote_type', e.vote_type)
        e.max_choices    = request.form.get('max_choices', e.max_choices, type=int)
        e.num_winners    = max(1, request.form.get('num_winners', e.num_winners, type=int))
        e.results_public = request.form.get('results_public') == 'on'
        new_cover = request.files.get('cover_image')
        if new_cover and new_cover.filename:
            delete_image(e.cover_image)
            e.cover_image = save_image(new_cover, 'elections')
        action = request.form.get('status_action','')
        if action == 'finish': e.status = 'finished'
        elif action == 'reopen': e.status = e.computed_status; e.is_paused = False
        try:
            db.session.commit()
            AuditLog.log('election_edited', 'election', e.id)
            db.session.commit()
            flash('Eleição atualizada.', 'success')
        except Exception:
            db.session.rollback(); flash('Erro ao salvar.', 'danger')
        return redirect(url_for('admin.election_detail', eid=e.id))
    return render_template('admin/edit_election.html', election=e, vote_types=VOTE_TYPES)


# ── EMERGENCY CONTROLS ────────────────────────────────────────────────────────
@admin_bp.route('/eleicoes/<int:eid>/pausar', methods=['POST'])
@operator_required
def pause_election(eid):
    e = db.session.get(Election, eid)
    if e and e.status == 'active':
        e.is_paused    = True
        e.paused_at    = _now()
        e.pause_reason = request.form.get('reason','').strip() or 'Pausa manual'
        db.session.commit()
        AuditLog.log('election_paused', 'election', eid, {'reason': e.pause_reason})
        db.session.commit()
        flash('Votação pausada.', 'warning')
    return redirect(url_for('admin.election_detail', eid=eid))


@admin_bp.route('/eleicoes/<int:eid>/retomar', methods=['POST'])
@operator_required
def resume_election(eid):
    e = db.session.get(Election, eid)
    if e and e.is_paused:
        e.is_paused    = False
        e.pause_reason = None
        e.paused_at    = None
        db.session.commit()
        AuditLog.log('election_resumed', 'election', eid)
        db.session.commit()
        flash('Votação retomada.', 'success')
    return redirect(url_for('admin.election_detail', eid=eid))


@admin_bp.route('/eleicoes/<int:eid>/estender', methods=['POST'])
@operator_required
def extend_election(eid):
    e = db.session.get(Election, eid)
    minutes = request.form.get('minutes', 0, type=int)
    if e and minutes > 0:
        e.end_date += timedelta(minutes=minutes)
        if e.status == 'finished': e.status = 'active'
        db.session.commit()
        AuditLog.log('election_extended', 'election', eid, {'minutes': minutes})
        db.session.commit()
        flash(f'Votação estendida em {minutes} minuto(s).', 'success')
    return redirect(url_for('admin.election_detail', eid=eid))


@admin_bp.route('/eleicoes/<int:eid>/encerrar', methods=['POST'])
@operator_required
def finish_election(eid):
    e = db.session.get(Election, eid)
    if e:
        e.status = 'finished'; e.is_paused = False
        db.session.commit()
        AuditLog.log('election_finished', 'election', eid)
        db.session.commit()
        flash('Eleição encerrada.', 'success')
    return redirect(url_for('admin.election_detail', eid=eid))


@admin_bp.route('/eleicoes/<int:eid>/toggle-votos', methods=['POST'])
@operator_required
def toggle_results_public(eid):
    """Liga/desliga a exibição de votos em tempo real no telão e para eleitores."""
    e = db.session.get(Election, eid)
    if e:
        e.results_public = not e.results_public
        db.session.commit()
        AuditLog.log('election_toggle_results_public', 'election', eid,
                     {'results_public': e.results_public})
        db.session.commit()
        status = 'visível' if e.results_public else 'oculta'
        flash(f'Contagem de votos agora está {status} no telão.', 'success')
    return redirect(url_for('admin.election_detail', eid=eid))


@admin_bp.route('/eleicoes/<int:eid>/excluir', methods=['POST'])
@operator_required
def delete_election(eid):
    e = db.session.get(Election, eid)
    if not e: flash('Não encontrada.', 'warning'); return redirect(url_for('admin.elections'))

    # Coleta paths de fotos usados por outras eleições (ex: 2º turno) — não deletar esses
    protected_paths: set[str] = set()
    child_ids = [c.id for c in e.child_elections.all()]
    for cid in child_ids:
        ce = db.session.get(Election, cid)
        if ce:
            for cc in ce.candidates.all():
                if cc.photo_path: protected_paths.add(cc.photo_path)

    delete_image(e.cover_image)
    for c in e.candidates.all():
        if c.photo_path and c.photo_path not in protected_paths:
            delete_image(c.photo_path)
    title = e.title
    db.session.delete(e); db.session.commit()
    AuditLog.log('election_deleted', detail={'title': title})
    db.session.commit()
    flash('Eleição excluída.', 'warning')
    return redirect(url_for('admin.elections'))


@admin_bp.route('/eleicoes/<int:eid>/segundo-turno', methods=['POST'])
@operator_required
def create_second_round(eid):
    e = db.session.get(Election, eid)
    if not e: flash('Não encontrada.', 'danger'); return redirect(url_for('admin.elections'))
    ranking = e.get_ranking()
    if len(ranking) < 2:
        flash('Precisa de pelo menos 2 candidatos.', 'danger')
        return redirect(url_for('admin.election_detail', eid=eid))
    from datetime import datetime
    try:
        start = datetime.strptime(request.form.get('start_date',''), '%Y-%m-%dT%H:%M')
        end   = datetime.strptime(request.form.get('end_date',''),   '%Y-%m-%dT%H:%M')
    except (ValueError, TypeError):
        flash('Datas do 2º turno inválidas.', 'danger')
        return redirect(url_for('admin.election_detail', eid=eid))
    now2 = _now()
    if start > now2:
        sr_status = 'pending'
    elif end <= now2:
        sr_status = 'finished'
    else:
        sr_status = 'active'
    e2 = Election(
        title=f'{e.title} — 2º Turno', description=e.description,
        position=e.position, location=e.location,
        start_date=start, end_date=end, created_by=current_user.id,
        vote_type='single', max_choices=1, results_public=e.results_public,
        round_number=2, parent_election_id=e.id,
        status=sr_status,
    )
    db.session.add(e2); db.session.flush()
    keep_ids = request.form.getlist('candidate_ids', type=int) or [ranking[0].id, ranking[1].id]
    for c in e.candidates.filter(Candidate.id.in_(keep_ids)).all():
        from utils import copy_image_for_candidate
        db.session.add(Candidate(election_id=e2.id, name=c.name, description=c.description,
                                  photo_path=copy_image_for_candidate(c.photo_path),
                                  church=c.church, district=c.district, age=c.age))
    db.session.commit()
    AuditLog.log('second_round_created', 'election', e2.id, {'parent': eid})
    db.session.commit()
    flash(f'2º Turno criado!', 'success')
    return redirect(url_for('admin.election_detail', eid=e2.id))


# ── API: busca de membros votantes para auto-preenchimento de candidatos ──────
@admin_bp.route('/api/voters')
@operator_required
def api_voters():
    q = request.args.get('q', '').strip()
    query = User.query.filter_by(role='voter', is_active=True)
    if q:
        query = query.filter(
            User.full_name.ilike(f'%{q}%') | User.cpf.ilike(f'%{q}%')
        )
    voters = query.order_by(User.full_name).limit(25).all()
    return jsonify([{
        'id':         v.id,
        'full_name':  v.full_name,
        'cpf':        v.cpf_formatted,
        'church':     v.church    or '',
        'district':   v.district  or '',
        'avatar_path': v.avatar_path or '',
    } for v in voters])


# ── CANDIDATOS ────────────────────────────────────────────────────────────────
@admin_bp.route('/eleicoes/<int:eid>/candidatos/adicionar', methods=['POST'])
@operator_required
def add_candidate(eid):
    e = db.session.get(Election, eid)
    if not e: flash('Eleição não encontrada.', 'danger'); return redirect(url_for('admin.elections'))

    # ── Tenta puxar dados de um membro votante ──────────────────────────────
    member_user_id = request.form.get('member_user_id', type=int)
    use_avatar     = request.form.get('use_avatar', '') == '1'
    member         = db.session.get(User, member_user_id) if member_user_id else None

    if member:
        name     = member.full_name
        church   = member.church
        district = member.district
    else:
        name     = request.form.get('name', '').strip()
        church   = request.form.get('church',    '').strip() or None
        district = request.form.get('district',  '').strip() or None

    if not name:
        flash('Nome é obrigatório.', 'danger')
        return redirect(url_for('admin.election_detail', eid=eid))

    age_raw = request.form.get('age', '').strip()

    # ── Foto: usa avatar do membro ou upload manual ─────────────────────────
    photo_path = None
    if member and use_avatar and member.avatar_path:
        photo_path = copy_image_for_candidate(member.avatar_path)
    else:
        photo_file = request.files.get('photo')
        if photo_file and photo_file.filename:
            photo_path = save_image(photo_file, 'candidates')

    db.session.add(Candidate(
        election_id=eid, name=name,
        description=request.form.get('description', '').strip() or None,
        photo_path=photo_path,
        church=church,
        district=district,
        age=int(age_raw) if age_raw.isdigit() else None,
    ))
    db.session.commit()
    flash(f'Candidato "{name}" adicionado.', 'success')
    return redirect(url_for('admin.election_detail', eid=eid))


@admin_bp.route('/candidatos/<int:cid>/excluir', methods=['POST'])
@operator_required
def delete_candidate(cid):
    c = db.session.get(Candidate, cid)
    if not c: flash('Não encontrado.', 'warning'); return redirect(url_for('admin.elections'))
    eid = c.election_id
    delete_image(c.photo_path)
    db.session.delete(c); db.session.commit()
    flash('Candidato removido.', 'warning')
    return redirect(url_for('admin.election_detail', eid=eid))


# ── USUÁRIOS ──────────────────────────────────────────────────────────────────
@admin_bp.route('/usuarios')
@operator_required
def users():
    search   = request.args.get('q',    '').strip()
    role_f   = request.args.get('role', '').strip()
    access_f = request.args.get('access', '').strip()   # 'never' | 'already' | ''

    q = User.query.order_by(User.created_at.desc())
    if search:
        q = q.filter(User.full_name.ilike(f'%{search}%') |
                     User.username.ilike(f'%{search}%') |
                     User.cpf.ilike(f'%{search}%'))
    if role_f:
        q = q.filter_by(role=role_f)
    if access_f == 'never':
        q = q.filter(User.first_access_at.is_(None), User.role == 'voter')
    elif access_f == 'already':
        q = q.filter(User.first_access_at.isnot(None))

    users_list = q.all()
    never_count   = User.query.filter_by(role='voter', is_active=True).filter(User.first_access_at.is_(None)).count()
    already_count = User.query.filter_by(role='voter').filter(User.first_access_at.isnot(None)).count()

    return render_template('admin/users.html', users=users_list,
                           search=search, role_filter=role_f, access_filter=access_f,
                           role_labels=ROLE_LABELS,
                           never_count=never_count, already_count=already_count)


@admin_bp.route('/usuarios/exportar')
@operator_required
def export_users():
    """Exporta lista de membros como CSV (UTF-8 BOM para Excel)."""
    import csv, io
    from flask import Response

    search   = request.args.get('q',      '').strip()
    role_f   = request.args.get('role',   '').strip()
    access_f = request.args.get('access', '').strip()

    q = User.query.order_by(User.full_name.asc())
    if search:
        q = q.filter(User.full_name.ilike(f'%{search}%') |
                     User.username.ilike(f'%{search}%') |
                     User.cpf.ilike(f'%{search}%'))
    if role_f:
        q = q.filter_by(role=role_f)
    if access_f == 'never':
        q = q.filter(User.first_access_at.is_(None), User.role == 'voter')
    elif access_f == 'already':
        q = q.filter(User.first_access_at.isnot(None))

    users_list = q.all()

    output = io.StringIO()
    # BOM para compatibilidade com Excel
    output.write('\ufeff')
    writer = csv.writer(output, delimiter=';', quoting=csv.QUOTE_ALL)
    writer.writerow([
        'Nome Completo', 'CPF', 'Usuário', 'E-mail',
        'Tipo', 'Igreja', 'Distrito', 'Localização',
        'Ativo', '1º Acesso', 'Último Acesso', 'Qtd. Logins', 'Cadastrado em'
    ])
    for u in users_list:
        writer.writerow([
            u.full_name,
            u.cpf_formatted if u.cpf else '',
            u.username if not u.cpf else '',
            u.email or '',
            ROLE_LABELS.get(u.role, u.role),
            u.church    or '',
            u.district  or '',
            u.location  or '',
            'Sim' if u.is_active else 'Não',
            u.first_access_at.strftime('%d/%m/%Y %H:%M') if u.first_access_at else 'Nunca',
            u.last_login_at.strftime('%d/%m/%Y %H:%M')   if u.last_login_at   else '—',
            u.login_count or 0,
            u.created_at.strftime('%d/%m/%Y') if u.created_at else '',
        ])

    csv_bytes = output.getvalue().encode('utf-8-sig')
    return Response(
        csv_bytes,
        mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition': 'attachment; filename="membros_votaigreja.csv"'},
    )



@operator_required
@admin_bp.route('/usuarios/criar', methods=['GET', 'POST'])
@operator_required
def create_user():
    if request.method == 'POST':
        username  = request.form.get('username',  '').strip()
        full_name = request.form.get('full_name', '').strip()
        email     = request.form.get('email',     '').strip() or None
        password  = request.form.get('password',  '')
        role      = request.form.get('role',      'voter')
        location  = request.form.get('location',  '').strip() or None
        church    = request.form.get('church',    '').strip() or None
        district  = request.form.get('district',  '').strip() or None
        cpf_input = request.form.get('cpf',       '').strip()

        from models import _normalize_cpf
        cpf_clean = _normalize_cpf(cpf_input) or None

        errors = []
        if not full_name: errors.append('Nome completo é obrigatório.')
        if not password:  errors.append('Senha é obrigatória.')
        elif len(password) < 6: errors.append('Senha deve ter no mínimo 6 caracteres.')
        if role == 'voter':
            # Eleitores: username automático via CPF
            if not cpf_clean: errors.append('CPF é obrigatório para eleitores.')
            elif len(cpf_clean) != 11: errors.append('CPF deve ter 11 dígitos.')
            elif User.query.filter_by(cpf=cpf_clean).first():
                errors.append('Este CPF já está cadastrado.')
            else:
                username = f'cpf_{cpf_clean}'
        else:
            # Admins/operadores: precisam de username
            if not username: errors.append('Usuário é obrigatório para admins/operadores.')
            elif User.query.filter_by(username=username).first():
                errors.append('Este nome de usuário já existe.')
        if email and User.query.filter(User.email == email).first():
            errors.append('Este e-mail já está cadastrado.')
        if role == 'admin' and not current_user.is_admin:
            errors.append('Somente admins podem criar outros admins.')

        if errors:
            for e in errors: flash(e, 'danger')
            return render_template('admin/create_user.html', role_labels=ROLE_LABELS)

        u = User(username=username, full_name=full_name, email=email, role=role,
                 location=location, church=church, district=district,
                 created_by=current_user.id)
        u.set_password(password)
        if cpf_clean: u.set_cpf(cpf_clean)
        db.session.add(u); db.session.commit()
        AuditLog.log('user_created', 'user', u.id, {'full_name': full_name, 'role': role})
        db.session.commit()
        flash(f'Usuário "{full_name}" criado!', 'success')
        return redirect(url_for('admin.users'))

    return render_template('admin/create_user.html', role_labels=ROLE_LABELS)


@admin_bp.route('/usuarios/<int:uid>/alterar-tipo', methods=['POST'])
@operator_required
def change_role(uid):
    u = db.session.get(User, uid)
    if not u:
        flash('Usuário não encontrado.', 'danger')
        return redirect(url_for('admin.users'))
    if u.id == current_user.id:
        flash('Você não pode alterar o seu próprio tipo.', 'danger')
        return redirect(url_for('admin.users'))

    new_role = request.form.get('new_role', '').strip()
    from models import ROLES
    if new_role not in ROLES:
        flash('Tipo de usuário inválido.', 'danger')
        return redirect(url_for('admin.users'))

    # Apenas admins podem promover/rebaixar para/de admin
    if (new_role == 'admin' or u.role == 'admin') and not current_user.is_admin:
        flash('Apenas administradores podem alterar contas de administrador.', 'danger')
        return redirect(url_for('admin.users'))

    old_role = u.role
    u.role   = new_role

    # Se eleitor virou admin/operador, username pode precisar de ajuste
    if old_role == 'voter' and new_role in ('admin', 'operator', 'viewer'):
        if u.username.startswith('cpf_') and u.cpf:
            # Gera um username legível baseado no nome
            base = u.full_name.lower().replace(' ', '.').encode('ascii', 'ignore').decode()[:20] or f'user{u.id}'
            candidate_un = base
            suffix = 1
            while User.query.filter(User.username == candidate_un, User.id != u.id).first():
                candidate_un = f'{base}{suffix}'; suffix += 1
            u.username = candidate_un

    try:
        db.session.commit()
        AuditLog.log('role_changed', 'user', uid,
                     {'old_role': old_role, 'new_role': new_role, 'user': u.full_name})
        db.session.commit()
        flash(f'Tipo de "{u.full_name}" alterado para {ROLE_LABELS.get(new_role, new_role)}.', 'success')
    except Exception:
        db.session.rollback()
        flash('Erro ao alterar tipo.', 'danger')
    return redirect(url_for('admin.users'))


@admin_bp.route('/usuarios/<int:uid>/toggle', methods=['POST'])
@operator_required
def toggle_user(uid):
    u = db.session.get(User, uid)
    if not u: flash('Não encontrado.', 'danger'); return redirect(url_for('admin.users'))
    if u.id == current_user.id:
        flash('Você não pode desativar sua própria conta.', 'danger')
    else:
        u.is_active = not u.is_active; db.session.commit()
        AuditLog.log('user_toggled', 'user', uid, {'active': u.is_active})
        db.session.commit()
        flash(f'Usuário {"ativado" if u.is_active else "desativado"}.', 'info')
    return redirect(url_for('admin.users'))


@admin_bp.route('/usuarios/<int:uid>/excluir', methods=['POST'])
@operator_required
def delete_user(uid):
    u = db.session.get(User, uid)
    if not u: flash('Não encontrado.', 'danger'); return redirect(url_for('admin.users'))
    if u.id == current_user.id:
        flash('Você não pode excluir sua própria conta.', 'danger')
        return redirect(url_for('admin.users'))
    if u.is_admin and not current_user.is_admin:
        flash('Somente admins podem excluir outros admins.', 'danger')
        return redirect(url_for('admin.users'))
    name = u.full_name
    # Limpar avatar
    if u.avatar_path: delete_image(u.avatar_path)
    # Remover votos do usuário (não queremos deixar órfãos)
    Vote.query.filter_by(user_id=uid).delete()
    # Limpar convites usados por ele
    InviteToken.query.filter_by(used_by=uid).update({'used_by': None})
    db.session.delete(u); db.session.commit()
    AuditLog.log('user_deleted', detail={'full_name': name, 'uid': uid})
    db.session.commit()
    flash(f'Usuário "{name}" excluído permanentemente.', 'warning')
    return redirect(url_for('admin.users'))


@admin_bp.route('/usuarios/<int:uid>/reset-senha', methods=['POST'])
@operator_required
def reset_password(uid):
    u = db.session.get(User, uid)
    if not u: flash('Não encontrado.', 'danger'); return redirect(url_for('admin.users'))
    new_pass = request.form.get('new_password', '').strip()
    if len(new_pass) < 6:
        flash('Senha muito curta (mínimo 6 caracteres).', 'danger')
    else:
        u.set_password(new_pass); db.session.commit()
        AuditLog.log('password_reset', 'user', uid)
        db.session.commit()
        flash('Senha redefinida.', 'success')
    return redirect(url_for('admin.users'))


# ── CONVITES ──────────────────────────────────────────────────────────────────
@admin_bp.route('/convites')
@operator_required
def invites():
    inv = InviteToken.query.filter_by(created_by=current_user.id).order_by(InviteToken.created_at.desc()).all()
    return render_template('admin/invites.html', invites=inv)


@admin_bp.route('/convites/gerar', methods=['POST'])
@operator_required
def generate_invite():
    label = request.form.get('label','').strip() or None
    days  = request.form.get('expires_days','').strip()
    expires_at = _now() + timedelta(days=int(days)) if days.isdigit() and int(days) > 0 else None
    inv = InviteToken(token=InviteToken.generate(), created_by=current_user.id,
                      label=label, expires_at=expires_at)
    db.session.add(inv); db.session.commit()
    flash('Link de convite gerado!', 'success')
    return redirect(url_for('admin.invites'))


@admin_bp.route('/convites/<int:iid>/excluir', methods=['POST'])
@operator_required
def delete_invite(iid):
    inv = db.session.get(InviteToken, iid)
    if inv and inv.created_by == current_user.id:
        db.session.delete(inv); db.session.commit()
        flash('Convite removido.', 'warning')
    return redirect(url_for('admin.invites'))


# ── IMPORTAR ──────────────────────────────────────────────────────────────────
@admin_bp.route('/importar', methods=['GET', 'POST'])
@operator_required
def import_data():
    elections_list = Election.query.order_by(Election.created_at.desc()).all()
    if request.method == 'POST':
        import_type = request.form.get('import_type','').strip()
        file        = request.files.get('file')
        if not file or not file.filename or not file.filename.lower().endswith(('.xlsx','.xls')):
            flash('Envie um arquivo .xlsx ou .xls.', 'danger')
            return render_template('admin/import.html', elections=elections_list)
        tmppath = None
        try:
            with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tmp:
                file.save(tmp); tmppath = tmp.name
            if import_type == 'users':
                r = import_users_from_excel(tmppath, current_user.id)
                flash(f'{r["created"]} criados, {r["skipped"]} ignorados.', 'success')
                for e in r['errors'][:10]: flash(e, 'warning')
                AuditLog.log('import_users', detail={'created': r['created']})
                db.session.commit()
            elif import_type == 'candidates':
                eid = request.form.get('election_id', type=int)
                if not eid: flash('Selecione uma eleição.', 'danger')
                else:
                    r = import_candidates_from_excel(tmppath, eid)
                    flash(f'{r["created"]} candidatos importados.', 'success')
                    for e in r['errors'][:10]: flash(e, 'warning')
            elif import_type == 'people':
                eid = request.form.get('election_id', type=int) or None
                r = import_people_from_excel(tmppath, current_user.id, election_id=eid)
                parts = []
                if r['voters_created']:    parts.append(f'{r["voters_created"]} eleitores criados')
                if r['candidates_created']:parts.append(f'{r["candidates_created"]} candidatos criados')
                if r['skipped']:           parts.append(f'{r["skipped"]} ignorados')
                flash(', '.join(parts) + '.' if parts else 'Nada importado.', 'success')
                for e in r['errors'][:10]: flash(e, 'warning')
                AuditLog.log('import_people', detail={
                    'voters': r['voters_created'], 'candidates': r['candidates_created']})
                db.session.commit()
            else:
                flash('Tipo inválido.', 'danger')
        except Exception as exc:
            logger.error("Erro importação: %s", exc)
            flash(f'Erro ao processar: {type(exc).__name__}', 'danger')
        finally:
            if tmppath and os.path.exists(tmppath): os.unlink(tmppath)
        return redirect(url_for('admin.import_data'))
    return render_template('admin/import.html', elections=elections_list)


# ── AUDITORIA ─────────────────────────────────────────────────────────────────
@admin_bp.route('/auditoria')
@operator_required
def audit_log():
    page     = request.args.get('page', 1, type=int)
    action_f = request.args.get('action', '').strip()
    q        = AuditLog.query.order_by(AuditLog.created_at.desc())
    if action_f: q = q.filter(AuditLog.action.ilike(f'%{action_f}%'))
    logs    = q.paginate(page=page, per_page=50, error_out=False)
    actions = [r[0] for r in db.session.query(AuditLog.action).distinct().all()]
    return render_template('admin/audit_log.html', logs=logs, action_filter=action_f, actions=actions)


# ── HISTÓRICO ─────────────────────────────────────────────────────────────────
@admin_bp.route('/historico')
@viewer_required
def history():
    els = Election.query.filter_by(status='finished').order_by(Election.end_date.desc()).all()
    return render_template('admin/history.html', elections=els)


# ── JSON API ──────────────────────────────────────────────────────────────────
@admin_bp.route('/eleicoes/<int:eid>/resultados-json')
@viewer_required
def election_results_json(eid):
    e = db.session.get(Election, eid)
    if not e: return jsonify({'error': 'não encontrado'}), 404
    ranking = e.get_ranking(); total = e.total_votes
    return jsonify({
        'election': {'id': e.id, 'title': e.title, 'status': e.computed_status,
                     'total_votes': total, 'is_paused': e.is_paused, 'vote_type': e.vote_type},
        'ranking':  [{'rank': i+1, 'id': c.id, 'name': c.name, 'votes': c._vote_count,
                      'pct': round(c._vote_count/total*100,1) if total else 0,
                      'photo': c.photo_path, 'church': c.church, 'district': c.district}
                     for i, c in enumerate(ranking)],
    })
