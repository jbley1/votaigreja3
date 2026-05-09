from flask import Blueprint, render_template, jsonify
from flask_login import login_required, current_user
from models import db, Election, Vote

telao_bp = Blueprint('telao', __name__, url_prefix='/telao')


@telao_bp.route('/<int:eid>')
@login_required
def show(eid):
    """Tela de telão — otimizada para projetor, TV ou tela grande."""
    e = db.session.get(Election, eid)
    if not e:
        return "Eleição não encontrada", 404
    ranking = e.get_ranking()
    total   = e.total_votes
    # Votos visíveis no telão apenas se results_public=True OU eleição já encerrada
    show_votes = e.results_public or e.computed_status == 'finished'
    return render_template('telao/show.html', election=e, ranking=ranking,
                           total=total, show_votes=show_votes)


@telao_bp.route('/publico/<int:eid>')
def public(eid):
    """Versão pública sem login — apenas se results_public=True."""
    e = db.session.get(Election, eid)
    if not e or not e.results_public:
        return render_template('telao/unavailable.html'), 403
    ranking = e.get_ranking()
    total   = e.total_votes
    show_votes = e.results_public or e.computed_status == 'finished'
    return render_template('telao/show.html', election=e, ranking=ranking,
                           total=total, public_mode=True, show_votes=show_votes)


@telao_bp.route('/dados/<int:eid>')
def live_data(eid):
    """Endpoint JSON para atualização em tempo real no telão."""
    e = db.session.get(Election, eid)
    if not e: return jsonify({'error': 'não encontrado'}), 404
    ranking    = e.get_ranking()
    total      = e.total_votes
    show_votes = e.results_public or e.computed_status == 'finished'
    return jsonify({
        'total': total,
        'status': e.computed_status,
        'is_paused': e.is_paused,
        'show_votes': show_votes,
        'title': e.title,
        'position': e.position,
        'num_winners': e.num_winners,
        'ranking': [
            {
                'rank': i + 1,
                'name': c.name,
                # Votos retornados como None quando não devem ser exibidos
                'votes': c._vote_count if show_votes else None,
                'pct': round(c._vote_count / total * 100, 1) if (total and show_votes) else 0,
                'photo': c.photo_path,
                'church': c.church,
                'district': c.district,
            }
            for i, c in enumerate(ranking)
        ],
    })
