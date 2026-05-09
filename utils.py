import os, uuid, json, logging, tempfile, shutil
from pathlib import Path
from flask import current_app

logger = logging.getLogger(__name__)
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}


def _upload_root() -> Path:
    return Path(current_app.config['UPLOAD_FOLDER'])


def allowed_file(filename: str) -> bool:
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def save_image(file, subfolder: str = 'candidates') -> str | None:
    if not file or not file.filename or not allowed_file(file.filename):
        return None
    upload_dir = _upload_root() / subfolder
    upload_dir.mkdir(parents=True, exist_ok=True)
    ext      = file.filename.rsplit('.', 1)[1].lower()
    filename = f"{uuid.uuid4().hex}.{ext}"
    filepath = upload_dir / filename
    try:
        from PIL import Image
        file.stream.seek(0)
        img = Image.open(file.stream)
        img = img.convert('RGB')
        img.thumbnail((800, 800), Image.LANCZOS)
        img.save(filepath, quality=85, optimize=True)
    except Exception as exc:
        logger.warning("Pillow falhou (%s); salvando raw.", exc)
        try:
            file.stream.seek(0)
            filepath.write_bytes(file.stream.read())
        except Exception as exc2:
            logger.error("Falha ao salvar imagem: %s", exc2)
            return None
    return f"{subfolder}/{filename}"


def delete_image(relative_path: str | None):
    if not relative_path:
        return
    try:
        (_upload_root() / relative_path).unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Não foi possível remover imagem %s: %s", relative_path, exc)


def copy_image_for_candidate(src_relative: str | None) -> str | None:
    """Copia uma imagem existente (ex: avatar de membro) para a pasta 'candidates'.
    Retorna o caminho relativo do arquivo copiado, ou None se falhar."""
    if not src_relative:
        return None
    try:
        src = _upload_root() / src_relative
        if not src.exists():
            return None
        ext = src.suffix.lstrip('.').lower()
        if ext not in ALLOWED_EXTENSIONS:
            return None
        filename = f"{uuid.uuid4().hex}.{ext}"
        dst_dir = _upload_root() / 'candidates'
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / filename
        shutil.copy2(src, dst)
        return f"candidates/{filename}"
    except Exception as exc:
        logger.warning("copy_image_for_candidate falhou: %s", exc)
        return None


# ── URL BASE DA REDE ─────────────────────────────────────────────────────────

def get_app_base_url(request) -> str:
    """
    Retorna a URL base correta para gerar links que funcionem em outros
    dispositivos da rede.
    Prioridade:
    1. Variável de ambiente APP_BASE_URL (configuração manual)
    2. Host da requisição, SE não for localhost/127.0.0.1
    3. IP LAN detectado automaticamente (quando acessado via localhost)
    """
    import os, socket

    env_url = os.environ.get('APP_BASE_URL', '').strip().rstrip('/')
    if env_url:
        return env_url

    host = request.host  # ex: "192.168.1.10:5000" ou "localhost:5000"
    hostname = host.split(':')[0]
    port_part = ':' + host.split(':')[1] if ':' in host else ''

    if hostname not in ('localhost', '127.0.0.1', '::1'):
        # Já foi acessado com IP/hostname externo — use direto
        scheme = request.scheme
        return f"{scheme}://{host}"

    # Acessado via localhost → tenta detectar o IP LAN
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        lan_ip = s.getsockname()[0]
        s.close()
    except Exception:
        lan_ip = hostname  # fallback para localhost mesmo

    scheme = request.scheme
    return f"{scheme}://{lan_ip}{port_part}"


# ── QR CODE ─────────────────────────────────────────────────────────────────

def generate_qr_code(data: str) -> bytes:
    """Retorna bytes de um PNG com o QR Code."""
    import qrcode
    from io import BytesIO
    qr = qrcode.QRCode(version=1, box_size=10, border=4,
                       error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color='#1a2744', back_color='white')
    buf = BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


# ── EXCEL IMPORT ─────────────────────────────────────────────────────────────

def _cell_str(value) -> str:
    if value is None: return ''
    return str(value).strip()

def _get_headers(ws) -> list[str]:
    first = next(ws.iter_rows(min_row=1, max_row=1))
    return [_cell_str(c.value).lower() for c in first]


def import_users_from_excel(filepath: str, created_by_id: int) -> dict:
    import openpyxl
    from models import db, User, _normalize_cpf
    wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
    ws = wb.active
    headers = _get_headers(ws)
    results = {'created': 0, 'skipped': 0, 'errors': []}
    seen_emails: set[str] = set()
    seen_cpfs:   set[str] = set()

    for row in ws.iter_rows(min_row=2, values_only=True):
        if not any(v is not None for v in row): continue
        data      = {headers[i]: row[i] if i < len(row) else None for i in range(len(headers))}
        full_name = _cell_str(data.get('nome') or data.get('name') or data.get('full_name'))
        raw_pwd   = data.get('senha') or data.get('password')
        password  = _cell_str(raw_pwd) if raw_pwd is not None else 'Mudar@123'
        if not password: password = 'Mudar@123'
        email     = _cell_str(data.get('email'))   or None
        location  = _cell_str(data.get('local')    or data.get('location') or data.get('cidade')) or None
        church    = _cell_str(data.get('igreja')   or data.get('church'))  or None
        district  = _cell_str(data.get('distrito') or data.get('district')) or None

        # Determina username e CPF: CPF tem prioridade para eleitores
        raw_cpf          = _cell_str(data.get('cpf')) or ''
        cpf_clean        = _normalize_cpf(raw_cpf) or None
        manual_username  = _cell_str(
            data.get('usuario') or data.get('username') or data.get('login')
        ) or None

        if cpf_clean:
            if len(cpf_clean) != 11:
                results['errors'].append(f"CPF inválido '{raw_cpf}' para '{full_name}' — ignorado.")
                results['skipped'] += 1; continue
            username = f'cpf_{cpf_clean}'
        elif manual_username:
            username  = manual_username
            cpf_clean = None
        else:
            results['errors'].append(
                f"Linha sem CPF nem coluna 'usuario' (nome: '{full_name}') — ignorada.")
            results['skipped'] += 1; continue

        if not full_name:
            results['skipped'] += 1; continue

        # Verificações de duplicidade
        if User.query.filter_by(username=username).first():
            results['errors'].append(f"'{full_name}' já cadastrado (usuário '{username}') — ignorado.")
            results['skipped'] += 1; continue
        if cpf_clean:
            if cpf_clean in seen_cpfs:
                results['errors'].append(f"CPF duplicado na planilha para '{full_name}' — ignorado.")
                results['skipped'] += 1; continue
            if User.query.filter_by(cpf=cpf_clean).first():
                results['errors'].append(f"CPF '{raw_cpf}' já cadastrado ('{full_name}') — ignorado.")
                results['skipped'] += 1; continue
            seen_cpfs.add(cpf_clean)
        if email:
            if email in seen_emails or User.query.filter_by(email=email).first():
                results['errors'].append(f"E-mail '{email}' duplicado para '{full_name}' — ignorado.")
                results['skipped'] += 1; continue
            seen_emails.add(email)

        try:
            u = User(username=username, full_name=full_name, email=email,
                     location=location, church=church, district=district,
                     role='voter', created_by=created_by_id)
            u.set_password(password)
            if cpf_clean:
                u.set_cpf(cpf_clean)   # normaliza e armazena só dígitos
            db.session.add(u)
            db.session.flush()
            results['created'] += 1
        except Exception as exc:
            db.session.rollback()
            results['errors'].append(f"Erro em '{full_name}': {exc}")
            results['skipped'] += 1

    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        results['errors'].append(f"Erro ao salvar lote: {exc}")
    wb.close()
    return results



def import_people_from_excel(filepath: str, created_by_id: int,
                             election_id: int | None = None) -> dict:
    """Importação unificada: classifica automaticamente cada linha como
    membro votante (CPF presente) e/ou candidato (election_id fornecido).

    Regras:
    - Linha com CPF → cria membro votante (role='voter')
    - election_id fornecido → cria candidato para a eleição
      (dados puxados do membro quando CPF presente)
    - Linha sem CPF e sem election_id → ignorada
    """
    import openpyxl
    from models import db, User, Candidate, _normalize_cpf

    wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
    ws = wb.active
    headers = _get_headers(ws)
    results = {'voters_created': 0, 'candidates_created': 0,
               'skipped': 0, 'errors': []}
    seen_emails: set[str] = set()
    seen_cpfs:   set[str] = set()

    for row in ws.iter_rows(min_row=2, values_only=True):
        if not any(v is not None for v in row):
            continue
        data = {headers[i]: row[i] if i < len(row) else None for i in range(len(headers))}

        full_name = _cell_str(
            data.get('nome') or data.get('name') or data.get('full_name')
        )
        if not full_name:
            results['skipped'] += 1
            continue

        raw_cpf   = _cell_str(data.get('cpf')) or ''
        cpf_clean = _normalize_cpf(raw_cpf) or None
        email     = _cell_str(data.get('email'))   or None
        location  = _cell_str(data.get('local') or data.get('location') or data.get('cidade')) or None
        church    = _cell_str(data.get('igreja')   or data.get('church'))   or None
        district  = _cell_str(data.get('distrito') or data.get('district')) or None
        age_raw   = data.get('idade') or data.get('age')
        age       = int(age_raw) if age_raw and str(age_raw).isdigit() else None
        desc      = _cell_str(
            data.get('descricao') or data.get('description') or data.get('bio')
        ) or None

        user_obj = None  # referência ao User criado/encontrado nesta linha

        # ── Classificar como eleitor se tiver CPF ──────────────────────────
        if cpf_clean:
            if len(cpf_clean) != 11:
                results['errors'].append(
                    f"CPF inválido \'{raw_cpf}\' para \'{full_name}\' — ignorado.")
                results['skipped'] += 1
                continue

            username = f'cpf_{cpf_clean}'
            raw_pwd  = data.get('senha') or data.get('password')
            password = _cell_str(raw_pwd) if raw_pwd is not None else 'Mudar@123'
            if not password:
                password = 'Mudar@123'

            existing = User.query.filter_by(cpf=cpf_clean).first()
            if existing:
                results['errors'].append(
                    f"CPF \'{raw_cpf}\' já cadastrado (\'{full_name}\') — eleitor ignorado.")
                user_obj = existing
            elif cpf_clean in seen_cpfs:
                results['errors'].append(
                    f"CPF duplicado na planilha para \'{full_name}\' — ignorado.")
                results['skipped'] += 1
                continue
            elif User.query.filter_by(username=username).first():
                results['errors'].append(
                    f"\'{full_name}\' já cadastrado (usuário \'{username}\') — ignorado.")
                results['skipped'] += 1
                continue
            else:
                if email:
                    if email in seen_emails or User.query.filter_by(email=email).first():
                        results['errors'].append(
                            f"E-mail \'{email}\' duplicado para \'{full_name}\' — ignorado.")
                        results['skipped'] += 1
                        continue
                    seen_emails.add(email)
                seen_cpfs.add(cpf_clean)
                try:
                    u = User(username=username, full_name=full_name, email=email,
                             location=location, church=church, district=district,
                             role='voter', created_by=created_by_id)
                    u.set_password(password)
                    u.set_cpf(cpf_clean)
                    db.session.add(u)
                    db.session.flush()
                    results['voters_created'] += 1
                    user_obj = u
                except Exception as exc:
                    db.session.rollback()
                    results['errors'].append(f"Erro ao criar eleitor \'{full_name}\': {exc}")
                    results['skipped'] += 1
                    continue

        # ── Classificar como candidato se election_id fornecido ────────────
        if election_id:
            c_church   = user_obj.church   if user_obj else church
            c_district = user_obj.district if user_obj else district
            c_photo    = None
            if user_obj and user_obj.avatar_path:
                c_photo = copy_image_for_candidate(user_obj.avatar_path)
            try:
                c = Candidate(election_id=election_id, name=full_name,
                              description=desc, church=c_church,
                              district=c_district, age=age, photo_path=c_photo)
                db.session.add(c)
                db.session.flush()
                results['candidates_created'] += 1
            except Exception as exc:
                db.session.rollback()
                results['errors'].append(f"Erro ao criar candidato \'{full_name}\': {exc}")
        elif not cpf_clean:
            results['errors'].append(
                f"\'{full_name}\' sem CPF e sem eleição selecionada — ignorado.")
            results['skipped'] += 1

    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        results['errors'].append(f"Erro ao salvar lote: {exc}")
    wb.close()
    return results

def import_candidates_from_excel(filepath: str, election_id: int) -> dict:
    import openpyxl
    from models import db, Candidate
    wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
    ws = wb.active
    headers = _get_headers(ws)
    results = {'created': 0, 'errors': []}

    for row in ws.iter_rows(min_row=2, values_only=True):
        if not any(v is not None for v in row): continue
        data = {headers[i]: row[i] if i < len(row) else None for i in range(len(headers))}
        name = _cell_str(data.get('nome') or data.get('name'))
        if not name: continue
        desc     = _cell_str(data.get('descricao') or data.get('description') or data.get('bio')) or None
        church   = _cell_str(data.get('igreja')    or data.get('church'))  or None
        district = _cell_str(data.get('distrito')  or data.get('district')) or None
        age_raw  = data.get('idade') or data.get('age')
        age      = int(age_raw) if age_raw and str(age_raw).isdigit() else None
        try:
            c = Candidate(election_id=election_id, name=name, description=desc,
                          church=church, district=district, age=age)
            db.session.add(c)
            db.session.flush()
            results['created'] += 1
        except Exception as exc:
            db.session.rollback()
            results['errors'].append(f"Erro '{name}': {exc}")

    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        results['errors'].append(f"Erro ao salvar: {exc}")
    wb.close()
    return results


# ── EXPORT EXCEL ──────────────────────────────────────────────────────────────

def export_election_excel(election) -> bytes:
    """Gera relatório Excel completo de uma eleição."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from io import BytesIO

    wb   = openpyxl.Workbook()
    ranking = election.get_ranking()
    total   = election.total_votes

    # ── Aba 1: Resultado ────────────────────────────────────────────────
    ws1 = wb.active
    ws1.title = 'Resultado'
    navy   = '1a2744'
    gold   = 'c9922a'
    white  = 'FFFFFF'
    gray   = 'F5F5F5'

    def hdr(ws, row, col, text, bg=navy, fg=white, bold=True):
        c = ws.cell(row=row, column=col, value=text)
        c.font      = Font(bold=bold, color=fg, size=11)
        c.fill      = PatternFill('solid', fgColor=bg)
        c.alignment = Alignment(horizontal='center', vertical='center')
        return c

    # Título
    ws1.merge_cells('A1:F1')
    t = ws1.cell(row=1, column=1, value=f'📋 {election.title}')
    t.font = Font(bold=True, size=14, color=navy); t.alignment = Alignment(horizontal='center')
    ws1.merge_cells('A2:F2')
    sub = ws1.cell(row=2, column=1,
                   value=f'{election.position} | {election.location or ""} | Total: {total} votos')
    sub.font = Font(size=10, color='666666'); sub.alignment = Alignment(horizontal='center')

    headers = ['Posição', 'Candidato', 'Igreja', 'Distrito', 'Votos', '% dos Votos']
    for ci, h in enumerate(headers, 1):
        hdr(ws1, 3, ci, h)

    medals = {1: '🥇', 2: '🥈', 3: '🥉'}
    for ri, cand in enumerate(ranking, 1):
        row = ri + 3
        pct = round(cand._vote_count / total * 100, 1) if total else 0
        vals = [f'{medals.get(ri,"#"+str(ri))} {ri}', cand.name,
                cand.church or '—', cand.district or '—', cand._vote_count, f'{pct}%']
        fill = PatternFill('solid', fgColor=gray if ri % 2 == 0 else white)
        for ci, v in enumerate(vals, 1):
            c = ws1.cell(row=row, column=ci, value=v)
            c.fill = fill
            c.alignment = Alignment(horizontal='center' if ci in (1, 5, 6) else 'left')
            if ci == 5:
                c.font = Font(bold=True, color=navy)

    for ci, width in enumerate([10, 30, 25, 20, 10, 12], 1):
        ws1.column_dimensions[get_column_letter(ci)].width = width

    # ── Aba 2: Participação ─────────────────────────────────────────────
    ws2 = wb.create_sheet('Participação')
    hdr(ws2, 1, 1, 'Usuário');  hdr(ws2, 1, 2, 'Nome Completo')
    hdr(ws2, 1, 3, 'Igreja');   hdr(ws2, 1, 4, 'Data/Hora do Voto')

    from models import Vote, User
    votes = (Vote.query.filter_by(election_id=election.id)
             .join(User, User.id == Vote.user_id)
             .with_entities(User.username, User.full_name, User.church, Vote.voted_at)
             .order_by(Vote.voted_at)
             .all())
    for ri, v in enumerate(votes, 2):
        ws2.cell(row=ri, column=1, value=v.username)
        ws2.cell(row=ri, column=2, value=v.full_name)
        ws2.cell(row=ri, column=3, value=v.church or '—')
        ws2.cell(row=ri, column=4, value=v.voted_at.strftime('%d/%m/%Y %H:%M') if v.voted_at else '')
    for ci, w in enumerate([20, 30, 25, 20], 1):
        ws2.column_dimensions[get_column_letter(ci)].width = w

    buf = BytesIO(); wb.save(buf); return buf.getvalue()


# ── EXPORT PDF ────────────────────────────────────────────────────────────────

def export_election_pdf(election) -> bytes:
    """Gera relatório PDF de resultado."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles    import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units     import cm
    from reportlab.lib           import colors
    from reportlab.platypus      import (SimpleDocTemplate, Paragraph, Spacer,
                                          Table, TableStyle, HRFlowable)
    from reportlab.lib.enums     import TA_CENTER, TA_LEFT
    from io import BytesIO

    buf     = BytesIO()
    doc     = SimpleDocTemplate(buf, pagesize=A4,
                                 leftMargin=2*cm, rightMargin=2*cm,
                                 topMargin=2*cm, bottomMargin=2*cm)
    styles  = getSampleStyleSheet()
    navy    = colors.HexColor('#1a2744')
    gold    = colors.HexColor('#c9922a')
    story   = []

    # Título
    title_style = ParagraphStyle('t', parent=styles['Title'],
                                 fontSize=18, textColor=navy, spaceAfter=4, alignment=TA_CENTER)
    story.append(Paragraph(election.title, title_style))
    sub_style = ParagraphStyle('s', parent=styles['Normal'],
                               fontSize=10, textColor=colors.grey, alignment=TA_CENTER)
    story.append(Paragraph(
        f'{election.position} | {election.location or ""} | '
        f'{election.start_date.strftime("%d/%m/%Y")} → {election.end_date.strftime("%d/%m/%Y")}',
        sub_style))
    story.append(Spacer(1, 0.4*cm))
    story.append(HRFlowable(width='100%', color=gold, thickness=2))
    story.append(Spacer(1, 0.4*cm))

    ranking = election.get_ranking()
    total   = election.total_votes

    # Tabela de ranking
    data = [['Pos.', 'Candidato', 'Igreja', 'Distrito', 'Votos', '%']]
    medals = {1: '🥇', 2: '🥈', 3: '🥉'}
    for i, c in enumerate(ranking, 1):
        pct = round(c._vote_count / total * 100, 1) if total else 0
        data.append([
            f'{medals.get(i,"#"+str(i))} {i}', c.name,
            c.church or '—', c.district or '—',
            str(c._vote_count), f'{pct}%'
        ])

    t = Table(data, colWidths=[1.8*cm, 6*cm, 4*cm, 3.5*cm, 1.8*cm, 1.8*cm])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), navy),
        ('TEXTCOLOR',  (0,0), (-1,0), colors.white),
        ('FONTNAME',   (0,0), (-1,0), 'Helvetica-Bold'),
        ('FONTSIZE',   (0,0), (-1,-1), 9),
        ('ALIGN',      (0,0), (-1,-1), 'CENTER'),
        ('ALIGN',      (1,1), (1,-1), 'LEFT'),
        ('ALIGN',      (2,1), (3,-1), 'LEFT'),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, colors.HexColor('#f8f9fa')]),
        ('GRID',       (0,0), (-1,-1), 0.5, colors.HexColor('#dee2e6')),
        ('TOPPADDING', (0,0), (-1,-1), 5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 5),
    ]))
    story.append(t)
    story.append(Spacer(1, 0.5*cm))

    # Rodapé
    story.append(HRFlowable(width='100%', color=colors.HexColor('#dee2e6'), thickness=1))
    from models import _now
    footer = ParagraphStyle('f', parent=styles['Normal'], fontSize=8,
                            textColor=colors.grey, alignment=TA_CENTER)
    story.append(Paragraph(
        f'Total de participantes: {total} | Gerado em: {_now().strftime("%d/%m/%Y %H:%M")} | VotaIgreja',
        footer))

    doc.build(story)
    return buf.getvalue()
