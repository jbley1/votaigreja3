from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, session
from flask_login import login_required, current_user
from sqlalchemy.exc import IntegrityError
from models import db, Election, Candidate, Vote, User, AuditLog, _now
from utils import save_image
from blueprints.admin import sync_election_statuses
import logging, random, hashlib

logger = logging.getLogger(__name__)
voter_bp = Blueprint('voter', __name__, url_prefix='/votar')


def _candidate_seed(user_id: int, election_id: int) -> int:
    """
    Gera semente determinística por par (eleitor, eleição).
    Mesma semente = mesma ordem para o mesmo eleitor.
    Semente diferente entre eleitores = ordens distintas.
    """
    raw = f"{user_id}:{election_id}:votaigreja"
    return int(hashlib.md5(raw.encode()).hexdigest(), 16)


def _shuffle_candidates(candidates: list, user_id: int, election_id: int) -> list:
    """Embaralha candidatos de forma determinística por eleitor."""
    shuffled = list(candidates)
    rng = random.Random(_candidate_seed(user_id, election_id))
    rng.shuffle(shuffled)
    return shuffled


@voter_bp.route('/dashboard')
@login_required
def dashboard():
    if current_user.is_viewer:
        return redirect(url_for('admin.dashboard'))
    sync_election_statuses()

    date_f = request.args.get('date',     '').strip()
    pos_f  = request.args.get('position', '').strip()
    loc_f  = request.args.get('location', '').strip()

    q = Election.query.filter_by(status='active')
    if date_f:
        try:
            from datetime import datetime
            d = datetime.strptime(date_f, '%Y-%m-%d')
            q = q.filter(Election.start_date <= d, Election.end_date >= d)
        except ValueError:
            pass
    if pos_f: q = q.filter(Election.position.ilike(f'%{pos_f}%'))
    if loc_f: q = q.filter(Election.location.ilike(f'%{loc_f}%'))

    elections = q.order_by(Election.start_date).all()
    voted_ids = {v.election_id for v in
                 Vote.query.filter_by(user_id=current_user.id)
                            .with_entities(Vote.election_id).all()}
    positions = [r[0] for r in db.session.query(Election.position)
                 .filter(Election.status == 'active').distinct().all()]
    locations = [r[0] for r in db.session.query(Election.location)
                 .filter(Election.status == 'active', Election.location.isnot(None)).distinct().all()]

    return render_template('voter/dashboard.html',
        elections=elections, voted_ids=voted_ids,
        positions=positions, locations=locations,
        date_filter=date_f, position_filter=pos_f, location_filter=loc_f)


@voter_bp.route('/eleicao/<int:eid>', methods=['GET', 'POST'])
@login_required
def vote(eid):
    if current_user.is_viewer:
        return redirect(url_for('voter.results', eid=eid))

    e = db.session.get(Election, eid)
    if not e:
        flash('Eleição não encontrada.', 'danger')
        return redirect(url_for('voter.dashboard'))

    cs = e.computed_status
    if cs != e.status:
        e.status = cs; db.session.commit()

    if e.user_has_voted(current_user.id):
        flash('Você já votou nesta eleição.', 'info')
        # Se encerrada ou results_public: vai para resultado
        if e.voter_can_see_results():
            return redirect(url_for('voter.results', eid=eid))
        # Senão: mensagem de aguardo
        return render_template('voter/voted_waiting.html', election=e)

    if e.is_currently_paused:
        flash('Esta votação está temporariamente pausada. Aguarde.', 'warning')
        return render_template('voter/paused.html', election=e)

    if not e.is_active:
        flash('Esta eleição não está ativa no momento.', 'warning')
        return redirect(url_for('voter.dashboard'))

    # ── Ordem aleatória determinística por eleitor ───────────────────────────
    raw_candidates = list(e.candidates.all())
    candidates     = _shuffle_candidates(raw_candidates, current_user.id, eid)
    draft          = session.get(f'draft_vote_{eid}', [])

    if request.method == 'POST':
        vote_type = e.vote_type

        if vote_type == 'single':
            cid           = request.form.get('candidate_id', type=int)
            candidate_ids = [cid] if cid else []
            rank_map      = {}
            if not candidate_ids:
                flash('Selecione um candidato.', 'danger')
                return render_template('voter/vote.html', election=e,
                                       candidates=candidates, draft=draft)

        elif vote_type == 'multiple':
            candidate_ids = request.form.getlist('candidate_ids', type=int)
            rank_map      = {}
            if not candidate_ids:
                flash('Selecione pelo menos um candidato.', 'danger')
                return render_template('voter/vote.html', election=e,
                                       candidates=candidates, draft=draft)
            if len(candidate_ids) > e.max_choices:
                flash(f'Máximo de {e.max_choices} candidato(s).', 'danger')
                return render_template('voter/vote.html', election=e,
                                       candidates=candidates, draft=draft)

        elif vote_type == 'ranking':
            rank_map      = {}
            candidate_ids = []
            for c in raw_candidates:
                pos_str = request.form.get(f'rank_{c.id}', '').strip()
                if pos_str.isdigit():
                    pos = int(pos_str)
                    if 1 <= pos <= e.max_choices:
                        rank_map[c.id]      = pos
                        candidate_ids.append(c.id)
            positions_used = list(rank_map.values())
            if len(positions_used) != len(set(positions_used)):
                flash('Cada posição deve ser atribuída a apenas um candidato.', 'danger')
                return render_template('voter/vote.html', election=e,
                                       candidates=candidates, draft=draft)
            if not candidate_ids:
                flash('Atribua posições aos candidatos.', 'danger')
                return render_template('voter/vote.html', election=e,
                                       candidates=candidates, draft=draft)
        else:
            candidate_ids = []
            rank_map      = {}

        valid_ids = {c.id for c in raw_candidates}
        if not all(cid in valid_ids for cid in candidate_ids):
            flash('Candidato inválido.', 'danger')
            return render_template('voter/vote.html', election=e,
                                   candidates=candidates, draft=draft)

        if not e.is_active or e.is_currently_paused:
            flash('Esta eleição não está mais aceitando votos.', 'warning')
            return redirect(url_for('voter.dashboard'))

        try:
            for cid in candidate_ids:
                db.session.add(Vote(
                    user_id=current_user.id,
                    candidate_id=cid,
                    election_id=eid,
                    weight=1.0,
                    rank_position=rank_map.get(cid),
                ))
            db.session.flush()
            db.session.commit()
            session.pop(f'draft_vote_{eid}', None)
            AuditLog.log('voted', 'election', eid, {'election': e.title})
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash('Você já votou nesta eleição (conflito detectado).', 'warning')
            if e.voter_can_see_results():
                return redirect(url_for('voter.results', eid=eid))
            return render_template('voter/voted_waiting.html', election=e)
        except Exception as exc:
            db.session.rollback()
            logger.error("Erro ao registrar voto: %s", exc)
            flash('Erro ao registrar voto. Tente novamente.', 'danger')
            return render_template('voter/vote.html', election=e,
                                   candidates=candidates, draft=draft)

        flash('Voto registrado! Que Deus abençoe esta escolha. 🙏', 'success')

        # ── Após votar: vai para resultado só se puder ver ───────────────────
        if e.voter_can_see_results():
            return redirect(url_for('voter.results', eid=eid))
        return render_template('voter/voted_waiting.html', election=e)

    return render_template('voter/vote.html', election=e,
                           candidates=candidates, draft=draft)


@voter_bp.route('/eleicao/<int:eid>/draft', methods=['POST'])
@login_required
def save_draft(eid):
    data = request.get_json(silent=True) or {}
    session[f'draft_vote_{eid}'] = data.get('selection', [])
    return jsonify({'ok': True})


@voter_bp.route('/resultados/<int:eid>')
@login_required
def results(eid):
    e = db.session.get(Election, eid)
    if not e:
        flash('Eleição não encontrada.', 'danger')
        return redirect(url_for('voter.dashboard'))

    # Eleitor só vê se pode
    if not current_user.is_viewer and not e.voter_can_see_results():
        if e.user_has_voted(current_user.id):
            return render_template('voter/voted_waiting.html', election=e)
        flash('Os resultados ainda não estão disponíveis.', 'info')
        return redirect(url_for('voter.dashboard'))

    ranking   = e.get_ranking()
    total     = e.total_votes
    user_vote = Vote.query.filter_by(user_id=current_user.id, election_id=eid).first()
    return render_template('voter/results.html', election=e, ranking=ranking,
                           total=total, user_vote=user_vote)


@voter_bp.route('/historico')
@login_required
def history():
    votes = Vote.query.filter_by(user_id=current_user.id).order_by(Vote.voted_at.desc()).all()
    return render_template('voter/history.html', votes=votes)


@voter_bp.route('/perfil', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        action = request.form.get('action', '')
        if action == 'update_info':
            new_name = request.form.get('full_name', '').strip()
            if new_name: current_user.full_name = new_name
            new_email = request.form.get('email', '').strip() or None
            if new_email:
                conflict = User.query.filter(User.email == new_email,
                                             User.id != current_user.id).first()
                if conflict:
                    flash('E-mail já está em uso.', 'danger')
                    return redirect(url_for('voter.profile'))
            current_user.email    = new_email
            current_user.location = request.form.get('location', '').strip() or None
            current_user.church   = request.form.get('church',   '').strip() or None
            current_user.district = request.form.get('district', '').strip() or None
            avatar = request.files.get('avatar')
            if avatar and avatar.filename:
                current_user.avatar_path = save_image(avatar, 'avatars')
            try:
                db.session.commit(); flash('Perfil atualizado!', 'success')
            except Exception:
                db.session.rollback(); flash('Erro ao salvar perfil.', 'danger')

        elif action == 'change_password':
            cur  = request.form.get('current_password', '')
            new  = request.form.get('new_password', '')
            conf = request.form.get('confirm_password', '')
            if not current_user.check_password(cur): flash('Senha atual incorreta.', 'danger')
            elif new != conf: flash('Senhas não coincidem.', 'danger')
            elif len(new) < 6: flash('Senha deve ter no mínimo 6 caracteres.', 'danger')
            else:
                current_user.set_password(new)
                db.session.commit()
                flash('Senha alterada!', 'success')
        return redirect(url_for('voter.profile'))

    vote_count = db.session.query(Vote.election_id).filter_by(
        user_id=current_user.id).distinct().count()
    return render_template('voter/profile.html', vote_count=vote_count)


@voter_bp.route('/eleicao/<int:eid>/resultados-json')
@login_required
def results_json(eid):
    e = db.session.get(Election, eid)
    if not e: return jsonify({'error': 'não encontrado'}), 404
    if not current_user.is_viewer and not e.voter_can_see_results():
        return jsonify({'error': 'não disponível ainda'}), 403
    ranking = e.get_ranking(); total = e.total_votes
    return jsonify({
        'total': total, 'status': e.computed_status, 'is_paused': e.is_paused,
        'ranking': [{'name': c.name, 'votes': c._vote_count,
                     'pct': round(c._vote_count / total * 100, 1) if total else 0,
                     'photo': ('/uploads/' + c.photo_path) if c.photo_path else None} for c in ranking],
    })
