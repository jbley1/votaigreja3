from flask import Blueprint, send_file, flash, redirect, url_for, abort
from flask_login import login_required, current_user
from models import db, Election, AuditLog
from utils import export_election_excel, export_election_pdf
from io import BytesIO
import logging

logger = logging.getLogger(__name__)
reports_bp = Blueprint('reports', __name__, url_prefix='/relatorios')


def _require_viewer():
    if not current_user.is_authenticated or not current_user.is_viewer:
        abort(403)


@reports_bp.route('/eleicao/<int:eid>/excel')
@login_required
def election_excel(eid):
    _require_viewer()
    e = db.session.get(Election, eid)
    if not e:
        flash('Eleição não encontrada.', 'danger')
        return redirect(url_for('admin.history'))
    try:
        data = export_election_excel(e)
        AuditLog.log('export_excel', 'election', eid, {'title': e.title})
        db.session.commit()
        filename = f"resultado_{e.id}_{e.title[:30].replace(' ','_')}.xlsx"
        return send_file(
            BytesIO(data),
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename,
        )
    except Exception as exc:
        logger.error("Erro ao gerar Excel: %s", exc)
        flash('Erro ao gerar relatório Excel.', 'danger')
        return redirect(url_for('admin.election_detail', eid=eid))


@reports_bp.route('/eleicao/<int:eid>/pdf')
@login_required
def election_pdf(eid):
    _require_viewer()
    e = db.session.get(Election, eid)
    if not e:
        flash('Eleição não encontrada.', 'danger')
        return redirect(url_for('admin.history'))
    try:
        data = export_election_pdf(e)
        AuditLog.log('export_pdf', 'election', eid, {'title': e.title})
        db.session.commit()
        filename = f"resultado_{e.id}_{e.title[:30].replace(' ','_')}.pdf"
        return send_file(
            BytesIO(data),
            mimetype='application/pdf',
            as_attachment=True,
            download_name=filename,
        )
    except Exception as exc:
        logger.error("Erro ao gerar PDF: %s", exc)
        flash('Erro ao gerar relatório PDF.', 'danger')
        return redirect(url_for('admin.election_detail', eid=eid))
