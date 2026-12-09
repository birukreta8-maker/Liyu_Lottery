import json
import os
import random
import re
import urllib.request
import uuid
from flask import Flask, render_template, request, jsonify, session
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash
from models import db, User, LotteryRound, Ticket, Transaction

app = Flask(__name__)

# Secret Key & Session Config
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'liyu-eta-secret-key-2026')
is_production = bool(os.environ.get('RENDER') or os.environ.get('DATABASE_URL'))
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'None' if is_production else 'Lax'
app.config['SESSION_COOKIE_SECURE'] = is_production

# Database Config (Render PostgreSQL - liyu-lottery-db)
DEFAULT_PG_URL = (
    'postgresql://liyu_lottery_db_user:7atFo7HTeIoREk8qHjjk7gTzcOvhczbl'
    '@dpg-dcckr368bjmc73fuksug-a/liyu_lottery_db'
)
database_url = (os.environ.get('DATABASE_URL') or DEFAULT_PG_URL).strip()
if database_url.startswith('postgres://'):
    database_url = database_url.replace('postgres://', 'postgresql://', 1)

app.config['SQLALCHEMY_DATABASE_URI'] = database_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'pool_pre_ping': True,
    'pool_recycle': 300,
}

# Merchant Payment Accounts (Telebirr & CBE)
PAYMENT_ACCOUNTS = {
    'telebirr': os.environ.get('TELEBIRR_MERCHANT', '609446'),
    'cbe': os.environ.get('CBE_MERCHANT', '901389')
}

TELEGRAM_BOT_TOKEN = (os.environ.get('TELEGRAM_BOT_TOKEN') or '').strip()
SMS_FORWARDER_SECRET = (os.environ.get('SMS_FORWARDER_SECRET') or '').strip()

db.init_app(app)


class Broadcast(db.Model):
    __tablename__ = 'broadcasts'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    sent_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, server_default=db.func.now())


class SupportTicket(db.Model):
    __tablename__ = 'support_tickets'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=True)
    user_name = db.Column(db.String(120), nullable=False)
    subject = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    reply = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(30), default='open')
    created_at = db.Column(db.DateTime, server_default=db.func.now())


class PasswordResetRequest(db.Model):
    __tablename__ = 'password_reset_requests'
    id = db.Column(db.Integer, primary_key=True)
    identifier = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(30), default='pending')
    created_at = db.Column(db.DateTime, server_default=db.func.now())


class SmsPaymentLog(db.Model):
    __tablename__ = 'sms_payment_logs'
    id = db.Column(db.Integer, primary_key=True)
    sender = db.Column(db.String(120), nullable=True)
    provider = db.Column(db.String(40), nullable=True)
    tx_reference = db.Column(db.String(120), unique=True, nullable=True)
    amount = db.Column(db.Float, nullable=True)
    raw_message = db.Column(db.Text, nullable=False)
    matched = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, server_default=db.func.now())


def ensure_schema_updates():
    """Safely add 2nd/3rd prize and user active status columns if upgrading."""
    alter_statements = [
        "ALTER TABLE lottery_rounds ADD COLUMN second_prize_name VARCHAR(150)",
        "ALTER TABLE lottery_rounds ADD COLUMN second_prize_cash FLOAT DEFAULT 20000.0",
        "ALTER TABLE lottery_rounds ADD COLUMN third_prize_name VARCHAR(150)",
        "ALTER TABLE lottery_rounds ADD COLUMN third_prize_cash FLOAT DEFAULT 5000.0",
        "ALTER TABLE lottery_rounds ADD COLUMN second_winning_number INTEGER",
        "ALTER TABLE lottery_rounds ADD COLUMN second_winner_name VARCHAR(120)",
        "ALTER TABLE lottery_rounds ADD COLUMN second_winner_phone VARCHAR(30)",
        "ALTER TABLE lottery_rounds ADD COLUMN third_winning_number INTEGER",
        "ALTER TABLE lottery_rounds ADD COLUMN third_winner_name VARCHAR(120)",
        "ALTER TABLE lottery_rounds ADD COLUMN third_winner_phone VARCHAR(30)",
        "ALTER TABLE users ADD COLUMN is_active BOOLEAN DEFAULT TRUE",
    ]
    for stmt in alter_statements:
        try:
            db.session.execute(text(stmt))
            db.session.commit()
        except Exception:
            db.session.rollback()


def init_db_and_defaults():
    db.create_all()
    ensure_schema_updates()

    admin_phone = (os.environ.get('ADMIN_PHONE') or '0911000000').strip()
    admin_pass = os.environ.get('ADMIN_PASSWORD') or 'admin123'

    admin_user = User.query.filter_by(phone=admin_phone).first()
    if not admin_user:
        admin_user = User(
            full_name='System Admin',
            phone=admin_phone,
            password_hash=generate_password_hash(admin_pass),
            balance=0.0,
            is_admin=True
        )
        db.session.add(admin_user)
    else:
        admin_user.is_admin = True
        if hasattr(admin_user, 'is_active') and admin_user.is_active is None:
            admin_user.is_active = True

    active_round = LotteryRound.query.filter_by(status='active').first()
    if not active_round and LotteryRound.query.count() == 0:
        first_round = LotteryRound(
            title='ዙር 1 • ልዩ እጣ',
            prize_name='43 inch television',
            second_prize_name='20,000 ብር',
            second_prize_cash=20000.0,
            third_prize_name='5,000 ብር',
            third_prize_cash=5000.0,
            ticket_price=100.0,
            total_numbers=1000,
            status='active'
        )
        db.session.add(first_round)
    elif active_round:
        active_round.prize_name = active_round.prize_name or '43 inch television'
        active_round.second_prize_name = active_round.second_prize_name or '20,000 ብር'
        active_round.second_prize_cash = active_round.second_prize_cash or 20000.0
        active_round.third_prize_name = active_round.third_prize_name or '5,000 ብር'
        active_round.third_prize_cash = active_round.third_prize_cash or 5000.0

    db.session.commit()


with app.app_context():
    init_db_and_defaults()


def is_user_active(user):
    if not user:
        return False
    val = getattr(user, 'is_active', True)
    return True if val is None else bool(val)


def get_current_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    return db.session.get(User, user_id)


def serialize_user(user):
    if not user:
        return None
    return {
        'id': user.id,
        'full_name': user.full_name,
        'phone': user.phone,
        'telegram_id': user.telegram_id,
        'balance': round(float(user.balance or 0), 2),
        'is_admin': bool(user.is_admin),
        'is_active': is_user_active(user)
    }


def build_tg_display_name(first_name='', last_name='', username='', tg_id=''):
    parts = [p.strip() for p in [first_name or '', last_name or ''] if p and p.strip()]
    if parts:
        return ' '.join(parts)[:120]
    if username and username.strip():
        return f"@{username.strip().lstrip('@')}"[:120]
    return f"Telegram User {tg_id}"[:120]


def get_or_create_telegram_user(tg_id, first_name='', last_name='', username=''):
    clean_tg_id = str(tg_id or '').strip()
    if not clean_tg_id or not clean_tg_id.lstrip('-').isdigit():
        return None, False

    existing = User.query.filter_by(telegram_id=clean_tg_id).first()
    if existing:
        updated_name = build_tg_display_name(first_name, last_name, username, clean_tg_id)
        if existing.full_name.startswith('Telegram User ') and not updated_name.startswith('Telegram User '):
            existing.full_name = updated_name
            db.session.commit()
        return existing, False

    placeholder_phone = f"tg_{clean_tg_id}"
    if User.query.filter_by(phone=placeholder_phone).first():
        placeholder_phone = f"tg_{clean_tg_id}_{uuid.uuid4().hex[:6]}"

    full_name = build_tg_display_name(first_name, last_name, username, clean_tg_id)
    random_secret = uuid.uuid4().hex

    new_user = User(
        full_name=full_name,
        phone=placeholder_phone,
        password_hash=generate_password_hash(random_secret),
        telegram_id=clean_tg_id,
        balance=0.0,
        is_admin=False
    )
    if hasattr(new_user, 'is_active'):
        new_user.is_active = True

    try:
        db.session.add(new_user)
        db.session.commit()
        return new_user, True
    except IntegrityError:
        db.session.rollback()
        existing = User.query.filter_by(telegram_id=clean_tg_id).first()
        return existing, False


def parse_sms_payment_details(message_text, sender=''):
    text_body = (message_text or '').strip()
    sender_lower = (sender or '').lower()
    body_lower = text_body.lower()

    provider = 'Unknown'
    if 'telebirr' in body_lower or 'telebirr' in sender_lower or PAYMENT_ACCOUNTS['telebirr'] in text_body:
        provider = 'Telebirr'
    elif 'cbe' in body_lower or 'commercial bank' in body_lower or 'cbe' in sender_lower or PAYMENT_ACCOUNTS['cbe'] in text_body:
        provider = 'CBE'

    tx_ref = None
    ref_patterns = [
        r'(?:transaction\s*(?:id|no|number|#)?|tx\s*(?:id|ref)?|ref(?:erence)?\s*(?:no|number|id)?|receipt\s*(?:no|number)?)\s*[:#\-]?\s*([A-Za-z0-9]{6,25})',
        r'\b(FT[A-Za-z0-9]{8,20})\b',
        r'\b(CE[A-Za-z0-9]{8,20})\b',
    ]
    for pat in ref_patterns:
        m = re.search(pat, text_body, flags=re.IGNORECASE)
        if m:
            candidate = m.group(1).strip().upper()
            if candidate not in {'ETB', 'BIRR', 'MERCHANT', 'ACCOUNT', 'RECEIVED', 'CREDITED', 'DEBITED'}:
                tx_ref = candidate
                break

    amount_val = None
    amt_patterns = [
        r'(?:etb|birr|ብር)\s*[:\-]?\s*([0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)',
        r'([0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)\s*(?:etb|birr|ብር)',
    ]
    for pat in amt_patterns:
        m = re.search(pat, text_body, flags=re.IGNORECASE)
        if m:
            try:
                amount_val = float(m.group(1).replace(',', ''))
                break
            except ValueError:
                pass

    return provider, tx_ref, amount_val


def try_auto_approve_deposit(tx_reference, amount=None):
    clean_ref = (tx_reference or '').strip()
    if not clean_ref:
        return False

    pending_tx = Transaction.query.filter(
        Transaction.tx_type == 'deposit',
        Transaction.status == 'pending',
        db.func.lower(Transaction.tx_reference) == clean_ref.lower()
    ).first()

    if not pending_tx:
        return False

    if amount is not None and float(amount) > 0:
        if abs(float(pending_tx.amount) - float(amount)) > 0.01:
            return False

    user = db.session.get(User, pending_tx.user_id)
    if not user:
        return False

    pending_tx.status = 'approved'
    user.balance = float(user.balance or 0) + float(pending_tx.amount)
    db.session.commit()
    return True


def send_telegram_message(chat_id, text_body):
    if not TELEGRAM_BOT_TOKEN or not chat_id:
        return False
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = json.dumps({
            'chat_id': str(chat_id),
            'text': text_body,
            'parse_mode': 'HTML'
        }).encode('utf-8')
        req = urllib.request.Request(
            url,
            data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            return resp.status == 200
    except Exception:
        return False


def draw_winner_for_round(round_obj):
    tickets = Ticket.query.filter_by(round_id=round_obj.id).all()
    if not tickets:
        return False

    sample_count = min(3, len(tickets))
    winners = random.sample(tickets, sample_count)

    # 1st Winner
    t1 = winners[0]
    u1 = db.session.get(User, t1.user_id)
    round_obj.winning_number = t1.number
    round_obj.winner_name = u1.full_name if u1 else 'አሸናፊ 1'
    round_obj.winner_phone = u1.phone if u1 else ''

    # 2nd Winner
    if sample_count >= 2:
        t2 = winners[1]
        u2 = db.session.get(User, t2.user_id)
        round_obj.second_winning_number = t2.number
        round_obj.second_winner_name = u2.full_name if u2 else 'አሸናፊ 2'
        round_obj.second_winner_phone = u2.phone if u2 else ''
        if u2 and round_obj.second_prize_cash:
            u2.balance = float(u2.balance) + float(round_obj.second_prize_cash)

    # 3rd Winner
    if sample_count >= 3:
        t3 = winners[2]
        u3 = db.session.get(User, t3.user_id)
        round_obj.third_winning_number = t3.number
        round_obj.third_winner_name = u3.full_name if u3 else 'አሸናፊ 3'
        round_obj.third_winner_phone = u3.phone if u3 else ''
        if u3 and round_obj.third_prize_cash:
            u3.balance = float(u3.balance) + float(round_obj.third_prize_cash)

    round_obj.status = 'completed'
    db.session.commit()
    return True


def require_admin():
    user = get_current_user()
    if not user:
        return None, (jsonify({'success': False, 'message': 'Unauthorized'}), 401)
    if not user.is_admin:
        return None, (jsonify({'success': False, 'message': 'Admin access required'}), 403)
    return user, None


# ==================== PAGES ====================

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/admin')
def admin_page():
    return render_template('admin.html')


@app.route('/admin/login')
def admin_login_page():
    return render_template('admin_login.html')


# ==================== SMS FORWARDER APK WEBHOOK ====================

@app.route('/api/sms_forward', methods=['POST'])
@app.route('/api/webhook/sms', methods=['POST'])
def api_sms_forward():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = request.form.to_dict() if request.form else {}

    if SMS_FORWARDER_SECRET:
        provided_secret = (
            request.headers.get('X-SMS-Secret')
            or request.headers.get('Authorization', '').replace('Bearer ', '').strip()
            or str(payload.get('secret') or '').strip()
        )
        if provided_secret != SMS_FORWARDER_SECRET:
            return jsonify({'success': False, 'message': 'Invalid SMS secret'}), 401

    sender = str(
        payload.get('sender')
        or payload.get('from')
        or payload.get('address')
        or ''
    ).strip()

    raw_message = str(
        payload.get('message')
        or payload.get('body')
        or payload.get('text')
        or payload.get('sms')
        or ''
    ).strip()

    if not raw_message:
        return jsonify({'success': False, 'message': 'SMS message body is required'}), 400

    provider, parsed_ref, parsed_amount = parse_sms_payment_details(raw_message, sender)

    explicit_ref = str(
        payload.get('tx_reference')
        or payload.get('transaction_id')
        or payload.get('reference')
        or ''
    ).strip().upper()

    tx_ref = explicit_ref or parsed_ref

    amount_val = parsed_amount
    if payload.get('amount') is not None and str(payload.get('amount')).strip() != '':
        try:
            amount_val = float(str(payload.get('amount')).replace(',', '').strip())
        except ValueError:
            pass

    existing_log = None
    if tx_ref:
        existing_log = SmsPaymentLog.query.filter(
            db.func.lower(SmsPaymentLog.tx_reference) == tx_ref.lower()
        ).first()

    if existing_log:
        matched_now = False
        if not existing_log.matched:
            matched_now = try_auto_approve_deposit(existing_log.tx_reference, existing_log.amount)
            if matched_now:
                existing_log.matched = True
                db.session.commit()
        return jsonify({
            'success': True,
            'duplicate': True,
            'matched': existing_log.matched or matched_now,
            'tx_reference': existing_log.tx_reference
        })

    matched = try_auto_approve_deposit(tx_ref, amount_val)

    log_entry = SmsPaymentLog(
        sender=sender[:120] if sender else None,
        provider=provider,
        tx_reference=tx_ref,
        amount=amount_val,
        raw_message=raw_message,
        matched=matched
    )
    db.session.add(log_entry)
    db.session.commit()

    return jsonify({
        'success': True,
        'matched': matched,
        'provider': provider,
        'tx_reference': tx_ref,
        'amount': amount_val
    })


# ==================== TELEGRAM AUTO-REGISTER & STATE APIs ====================

@app.route('/api/telegram_auth', methods=['POST'])
def api_telegram_auth():
    data = request.get_json() or {}
    tg_id = data.get('telegram_id')
    first_name = data.get('first_name') or ''
    last_name = data.get('last_name') or ''
    username = data.get('username') or ''

    user, created = get_or_create_telegram_user(tg_id, first_name, last_name, username)
    if not user:
        return jsonify({'success': False, 'message': 'የቴሌግራም ተጠቃሚ መረጃ አልተገኘም።'}), 400

    if not is_user_active(user) and not user.is_admin:
        return jsonify({'success': False, 'message': 'መለያዎ ለጊዜው ታግዷል።'}), 403

    session['user_id'] = user.id
    return jsonify({
        'success': True,
        'created': created,
        'message': (
            f'እንኳን ደህና መጡ {user.full_name}! በቴሌግራም መለያዎ በራስ-ሰር ተመዝግበዋል።'
            if created else
            f'እንኳን በደህና ተመለሱ {user.full_name}!'
        ),
        'user': serialize_user(user)
    })


@app.route('/api/state')
def api_state():
    tg_id = request.args.get('telegram_id')
    first_name = request.args.get('first_name') or ''
    last_name = request.args.get('last_name') or ''
    username = request.args.get('username') or ''

    user = get_current_user()
    auto_registered = False

    if tg_id:
        tg_user, created = get_or_create_telegram_user(tg_id, first_name, last_name, username)
        if tg_user and (is_user_active(tg_user) or tg_user.is_admin):
            session['user_id'] = tg_user.id
            user = tg_user
            auto_registered = created

    current_round = LotteryRound.query.filter_by(status='active').order_by(LotteryRound.id.desc()).first()
    if not current_round:
        current_round = LotteryRound.query.order_by(LotteryRound.id.desc()).first()

    taken_numbers = []
    my_numbers = []

    if current_round:
        round_tickets = Ticket.query.filter_by(round_id=current_round.id).all()
        taken_numbers = [t.number for t in round_tickets]
        if user:
            my_numbers = [t.number for t in round_tickets if t.user_id == user.id]

    latest_broadcasts = Broadcast.query.order_by(Broadcast.id.desc()).limit(5).all()

    return jsonify({
        'payment_accounts': PAYMENT_ACCOUNTS,
        'auto_registered': auto_registered,
        'user': serialize_user(user),
        'round': {
            'id': current_round.id,
            'title': current_round.title,
            'prize_name': current_round.prize_name,
            'second_prize_name': current_round.second_prize_name or '20,000 ብር',
            'third_prize_name': current_round.third_prize_name or '5,000 ብር',
            'prize_image': current_round.prize_image,
            'ticket_price': current_round.ticket_price,
            'total_numbers': current_round.total_numbers,
            'status': current_round.status,
            'winning_number': current_round.winning_number,
            'winner_name': current_round.winner_name,
            'winner_phone': current_round.winner_phone,
            'second_winning_number': current_round.second_winning_number,
            'second_winner_name': current_round.second_winner_name,
            'second_winner_phone': current_round.second_winner_phone,
            'third_winning_number': current_round.third_winning_number,
            'third_winner_name': current_round.third_winner_name,
            'third_winner_phone': current_round.third_winner_phone
        } if current_round else None,
        'taken_numbers': taken_numbers,
        'my_numbers': my_numbers,
        'broadcasts': [
            {
                'id': b.id,
                'title': b.title,
                'message': b.message,
                'created_at': b.created_at.strftime('%Y-%m-%d %H:%M') if b.created_at else ''
            } for b in latest_broadcasts
        ]
    })


@app.route('/api/register', methods=['POST'])
def api_register():
    data = request.get_json() or {}
    full_name = (data.get('full_name') or '').strip()
    phone = (data.get('phone') or '').strip()
    password = data.get('password') or ''
    telegram_id = data.get('telegram_id')

    if not full_name or not phone or not password:
        return jsonify({'success': False, 'message': 'እባክዎ ሙሉ ስም፣ ስልክ ቁጥር እና የይለፍ ቃል ያስገቡ።'}), 400

    clean_tg_id = str(telegram_id).strip() if telegram_id else None

    current_user = get_current_user()
    if current_user and current_user.telegram_id and str(current_user.phone).startswith('tg_'):
        phone_owner = User.query.filter_by(phone=phone).first()
        if phone_owner and phone_owner.id != current_user.id:
            return jsonify({'success': False, 'message': 'ይህ ስልክ ቁጥር ቀድሞ ተመዝግቧል። እባክዎ Login ይበሉ።'}), 400
        current_user.full_name = full_name
        current_user.phone = phone
        current_user.password_hash = generate_password_hash(password)
        db.session.commit()
        session['user_id'] = current_user.id
        return jsonify({'success': True, 'message': f'መለያዎ በተሳካ ሁኔታ ተዘምኗል {full_name}!'})

    if User.query.filter_by(phone=phone).first():
        return jsonify({'success': False, 'message': 'ይህ ስልክ ቁጥር ቀድሞ ተመዝግቧል። እባክዎ Login ይበሉ።'}), 400

    if clean_tg_id and User.query.filter_by(telegram_id=clean_tg_id).first():
        clean_tg_id = None

    new_user = User(
        full_name=full_name,
        phone=phone,
        password_hash=generate_password_hash(password),
        telegram_id=clean_tg_id,
        balance=0.0,
        is_admin=False
    )
    if hasattr(new_user, 'is_active'):
        new_user.is_active = True

    db.session.add(new_user)
    db.session.commit()

    session['user_id'] = new_user.id
    return jsonify({'success': True, 'message': f'እንኳን ደህና መጡ {full_name}! በተሳካ ሁኔታ ተመዝግበዋል።'})


@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.get_json() or {}
    phone = (data.get('phone') or '').strip()
    password = data.get('password') or ''

    user = User.query.filter_by(phone=phone).first()
    if not user or not check_password_hash(user.password_hash, password):
        return jsonify({'success': False, 'message': 'ስልክ ቁጥር ወይም የይለፍ ቃል የተሳሳተ ነው።'}), 401

    if not is_user_active(user) and not user.is_admin:
        return jsonify({'success': False, 'message': 'መለያዎ ለጊዜው ታግዷል። እባክዎ አድሚኑን ያነጋግሩ።'}), 403

    session['user_id'] = user.id
    return jsonify({
        'success': True,
        'message': f'እንኳን በደህና ተመለሱ {user.full_name}!',
        'user': serialize_user(user)
    })


@app.route('/api/logout', methods=['POST'])
def api_logout():
    session.pop('user_id', None)
    return jsonify({'success': True, 'message': 'ወጥተዋል።'})


@app.route('/api/buy_ticket', methods=['POST'])
def api_buy_ticket():
    user = get_current_user()
    if not user:
        return jsonify({'success': False, 'message': 'ቁጥር ለመያዝ መጀመሪያ ይመዝገቡ ወይም ይግቡ።'}), 401

    if not is_user_active(user):
        return jsonify({'success': False, 'message': 'መለያዎ አክቲቭ አይደለም።'}), 403

    data = request.get_json() or {}
    try:
        number = int(data.get('number'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'ትክክለኛ ቁጥር ይምረጡ።'}), 400

    active_round = LotteryRound.query.filter_by(status='active').order_by(LotteryRound.id.desc()).first()
    if not active_round:
        return jsonify({'success': False, 'message': 'በአሁኑ ሰዓት ክፍት የእጣ ዙር የለም።'}), 400

    if number < 1 or number > active_round.total_numbers:
        return jsonify({'success': False, 'message': f'ቁጥሩ ከ 1 እስከ {active_round.total_numbers} መሆን አለበት።'}), 400

    if Ticket.query.filter_by(round_id=active_round.id, number=number).first():
        return jsonify({'success': False, 'message': f'ቁጥር #{number} በሌላ ሰው ተይዟል።'}), 400

    price = float(active_round.ticket_price)
    if float(user.balance) < price:
        return jsonify({
            'success': False,
            'message': f'በቂ ሂሳብ የለዎትም። የሚያስፈልገው: {price:.2f} ብር፣ ያለዎት: {float(user.balance):.2f} ብር።'
        }), 400

    try:
        user.balance = float(user.balance) - price
        ticket = Ticket(
            round_id=active_round.id,
            user_id=user.id,
            number=number
        )
        db.session.add(ticket)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({'success': False, 'message': f'ቁጥር #{number} ገና አሁን በሌላ ሰው ተይዟል።'}), 409

    sold_count = Ticket.query.filter_by(round_id=active_round.id).count()
    if sold_count >= active_round.total_numbers:
        draw_winner_for_round(active_round)
        return jsonify({
            'success': True,
            'message': f'ቁጥር #{number} ተይዟል! {active_round.total_numbers} ቁጥሮች ስለተጠናቀቁ 1ኛ፣ 2ኛ እና 3ኛ አሸናፊዎች ወጥተዋል!'
        })

    return jsonify({'success': True, 'message': f'ቁጥር #{number} በተሳካ ሁኔታ ተይዟል!'})


@app.route('/api/deposit', methods=['POST'])
def api_deposit():
    user = get_current_user()
    if not user:
        return jsonify({'success': False, 'message': 'መጀመሪያ ይግቡ።'}), 401

    if not is_user_active(user):
        return jsonify({'success': False, 'message': 'መለያዎ አክቲቭ አይደለም።'}), 403

    data = request.get_json() or {}
    method = (data.get('method') or '').strip()
    tx_reference = (data.get('tx_reference') or '').strip().upper()
    try:
        amount = float(data.get('amount'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'ትክክለኛ የብር መጠን ያስገቡ።'}), 400

    if amount <= 0 or not tx_reference:
        return jsonify({'success': False, 'message': 'የብር መጠን እና Transaction Number ማስገባት ግድ ነው።'}), 400

    if Transaction.query.filter(
        Transaction.tx_type == 'deposit',
        db.func.lower(Transaction.tx_reference) == tx_reference.lower()
    ).first():
        return jsonify({'success': False, 'message': 'ይህ Transaction Number ቀድሞ ገብቷል።'}), 400

    # Check if SMS forwarder already received this transaction reference
    sms_log = SmsPaymentLog.query.filter(
        db.func.lower(SmsPaymentLog.tx_reference) == tx_reference.lower()
    ).first()

    sms_matches = False
    if sms_log and not sms_log.matched:
        if sms_log.amount is None or abs(float(sms_log.amount) - amount) <= 0.01:
            sms_matches = True
            sms_log.matched = True

    tx = Transaction(
        user_id=user.id,
        tx_type='deposit',
        method=method or 'Telebirr',
        amount=amount,
        tx_reference=tx_reference,
        status='approved' if sms_matches else 'pending'
    )
    db.session.add(tx)

    if sms_matches:
        user.balance = float(user.balance or 0) + amount
        db.session.commit()
        return jsonify({
            'success': True,
            'auto_approved': True,
            'message': f'እንኳን ደስ አለዎት! Transaction Number ({tx_reference}) በSMS ተረጋግጦ {amount:.2f} ብር ወደ ሂሳብዎ ገብቷል።'
        })

    db.session.commit()
    return jsonify({
        'success': True,
        'auto_approved': False,
        'message': 'የDeposit ጥያቄዎ ተልኳል። የSMS ማረጋገጫ ሲደርስ በራስ-ሰር ወይም በአድሚን ይጸድቃል።'
    })


@app.route('/api/withdraw', methods=['POST'])
def api_withdraw():
    user = get_current_user()
    if not user:
        return jsonify({'success': False, 'message': 'መጀመሪያ ይግቡ።'}), 401

    if not is_user_active(user):
        return jsonify({'success': False, 'message': 'መለያዎ አክቲቭ አይደለም።'}), 403

    data = request.get_json() or {}
    method = (data.get('method') or '').strip()
    tx_reference = (data.get('tx_reference') or '').strip()
    try:
        amount = float(data.get('amount'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'ትክክለኛ የብር መጠን ያስገቡ።'}), 400

    if amount <= 0 or not tx_reference:
        return jsonify({'success': False, 'message': 'የብር መጠን እና መቀበያ አካውንት ያስገቡ።'}), 400

    if float(user.balance) < amount:
        return jsonify({
            'success': False,
            'message': f'በቂ ቀሪ ሂሳብ የለዎትም። ያለዎት: {float(user.balance):.2f} ብር።'
        }), 400

    user.balance = float(user.balance) - amount
    tx = Transaction(
        user_id=user.id,
        tx_type='withdraw',
        method=method or 'Telebirr',
        amount=amount,
        tx_reference=tx_reference,
        status='pending'
    )
    db.session.add(tx)
    db.session.commit()

    return jsonify({'success': True, 'message': 'የገንዘብ ማውጫ (Withdraw) ጥያቄዎ በተሳካ ሁኔታ ተልኳል።'})


@app.route('/api/history')
def api_history():
    user = get_current_user()
    if not user:
        return jsonify({'tickets': [], 'transactions': []}), 401

    user_tickets = Ticket.query.filter_by(user_id=user.id).order_by(Ticket.id.desc()).all()
    tickets_data = []
    for t in user_tickets:
        r = db.session.get(LotteryRound, t.round_id)
        tickets_data.append({
            'number': t.number,
            'round_title': r.title if r else f'ዙር #{t.round_id}',
            'date': t.purchased_at.strftime('%Y-%m-%d %H:%M') if t.purchased_at else ''
        })

    user_txs = Transaction.query.filter_by(user_id=user.id).order_by(Transaction.id.desc()).all()
    tx_data = [{
        'type': tx.tx_type,
        'method': tx.method,
        'amount': tx.amount,
        'ref': tx.tx_reference,
        'status': tx.status
    } for tx in user_txs]

    return jsonify({'tickets': tickets_data, 'transactions': tx_data})


# ==================== ADMIN APIs ====================

@app.route('/api/admin/dashboard')
def admin_dashboard():
    _, err = require_admin()
    if err:
        return err

    current_round = LotteryRound.query.filter_by(status='active').order_by(LotteryRound.id.desc()).first()
    if not current_round:
        current_round = LotteryRound.query.order_by(LotteryRound.id.desc()).first()

    taken_tickets_data = []
    if current_round:
        round_tickets = Ticket.query.filter_by(round_id=current_round.id).order_by(Ticket.number.asc()).all()
        for t in round_tickets:
            u = db.session.get(User, t.user_id)
            taken_tickets_data.append({
                'number': t.number,
                'user_name': u.full_name if u else 'Unknown',
                'user_phone': u.phone if u else ''
            })

    sold_count = len(taken_tickets_data)

    def serialize_tx(tx):
        u = db.session.get(User, tx.user_id)
        sms_match = SmsPaymentLog.query.filter(
            db.func.lower(SmsPaymentLog.tx_reference) == str(tx.tx_reference or '').lower()
        ).first()
        return {
            'id': tx.id,
            'user_id': tx.user_id,
            'user_name': u.full_name if u else 'Unknown',
            'user_phone': u.phone if u else '',
            'method': tx.method,
            'amount': tx.amount,
            'tx_reference': tx.tx_reference,
            'status': tx.status,
            'sms_found': bool(sms_match)
        }

    pending_deposits = [
        serialize_tx(tx) for tx in
        Transaction.query.filter_by(tx_type='deposit', status='pending').order_by(Transaction.id.asc()).all()
    ]
    pending_withdraws = [
        serialize_tx(tx) for tx in
        Transaction.query.filter_by(tx_type='withdraw', status='pending').order_by(Transaction.id.asc()).all()
    ]

    approved_deposits = Transaction.query.filter_by(tx_type='deposit', status='approved').all()
    approved_withdraws = Transaction.query.filter_by(tx_type='withdraw', status='approved').all()
    total_revenue = sum(float(tx.amount or 0) for tx in approved_deposits)
    total_withdraws = sum(float(tx.amount or 0) for tx in approved_withdraws)

    all_users = User.query.order_by(User.id.desc()).all()
    users_list = []
    for u in all_users:
        u_tickets = Ticket.query.filter_by(user_id=u.id).order_by(Ticket.id.desc()).all()
        ticket_history = []
        for tk in u_tickets:
            rnd = db.session.get(LotteryRound, tk.round_id)
            ticket_history.append({
                'number': tk.number,
                'round_title': rnd.title if rnd else f'ዙር #{tk.round_id}',
                'date': tk.purchased_at.strftime('%Y-%m-%d %H:%M') if tk.purchased_at else ''
            })

        u_txs = Transaction.query.filter_by(user_id=u.id).order_by(Transaction.id.desc()).all()
        tx_history = [{
            'type': tx.tx_type,
            'method': tx.method,
            'amount': round(float(tx.amount), 2),
            'ref': tx.tx_reference,
            'status': tx.status,
            'date': tx.created_at.strftime('%Y-%m-%d %H:%M') if getattr(tx, 'created_at', None) else ''
        } for tx in u_txs]

        users_list.append({
            'id': u.id,
            'full_name': u.full_name,
            'phone': u.phone,
            'telegram_id': u.telegram_id or '-',
            'balance': round(float(u.balance), 2),
            'is_admin': bool(u.is_admin),
            'is_active': is_user_active(u),
            'created_at': u.created_at.strftime('%Y-%m-%d %H:%M') if getattr(u, 'created_at', None) else '-',
            'tickets_count': len(ticket_history),
            'ticket_history': ticket_history,
            'tx_history': tx_history
        })

    broadcasts_list = [
        {
            'id': b.id,
            'title': b.title,
            'message': b.message,
            'sent_count': b.sent_count,
            'created_at': b.created_at.strftime('%Y-%m-%d %H:%M') if b.created_at else ''
        } for b in Broadcast.query.order_by(Broadcast.id.desc()).limit(15).all()
    ]

    support_list = [
        {
            'id': t.id,
            'user_name': t.user_name,
            'subject': t.subject,
            'message': t.message,
            'status': t.status
        } for t in SupportTicket.query.filter_by(status='open').order_by(SupportTicket.id.desc()).all()
    ]

    resets_list = [
        {
            'id': r.id,
            'identifier': r.identifier,
            'status': r.status,
            'created_at': r.created_at.strftime('%Y-%m-%d %H:%M') if r.created_at else ''
        } for r in PasswordResetRequest.query.filter_by(status='pending').order_by(PasswordResetRequest.id.desc()).all()
    ]

    sms_logs_list = [
        {
            'id': s.id,
            'provider': s.provider or 'SMS',
            'tx_reference': s.tx_reference or '-',
            'amount': s.amount,
            'matched': bool(s.matched),
            'raw_message': s.raw_message,
            'created_at': s.created_at.strftime('%Y-%m-%d %H:%M') if s.created_at else ''
        } for s in SmsPaymentLog.query.order_by(SmsPaymentLog.id.desc()).limit(20).all()
    ]

    return jsonify({
        'payment_accounts': PAYMENT_ACCOUNTS,
        'round': {
            'id': current_round.id,
            'title': current_round.title,
            'prize_name': current_round.prize_name,
            'second_prize_name': current_round.second_prize_name or '20,000 ብር',
            'third_prize_name': current_round.third_prize_name or '5,000 ብር',
            'ticket_price': current_round.ticket_price,
            'total_numbers': current_round.total_numbers,
            'status': current_round.status,
            'winning_number': current_round.winning_number,
            'winner_name': current_round.winner_name,
            'winner_phone': current_round.winner_phone,
            'second_winning_number': current_round.second_winning_number,
            'second_winner_name': current_round.second_winner_name,
            'second_winner_phone': current_round.second_winner_phone,
            'third_winning_number': current_round.third_winning_number,
            'third_winner_name': current_round.third_winner_name,
            'third_winner_phone': current_round.third_winner_phone
        } if current_round else None,
        'sold_count': sold_count,
        'taken_tickets': taken_tickets_data,
        'pending_deposits': pending_deposits,
        'pending_withdraws': pending_withdraws,
        'total_revenue': round(total_revenue, 2),
        'total_withdraws': round(total_withdraws, 2),
        'users': users_list,
        'broadcasts': broadcasts_list,
        'support_tickets': support_list,
        'password_resets': resets_list,
        'sms_logs': sms_logs_list,
        'telegram_bot_configured': bool(TELEGRAM_BOT_TOKEN)
    })


@app.route('/api/admin/create_round', methods=['POST'])
def admin_create_round():
    _, err = require_admin()
    if err:
        return err

    data = request.get_json() or {}
    title = (data.get('title') or '').strip()
    prize_name = (data.get('prize_name') or '43 inch television').strip()
    second_prize_name = (data.get('second_prize_name') or '20,000 ብር').strip()
    third_prize_name = (data.get('third_prize_name') or '5,000 ብር').strip()

    try:
        ticket_price = float(data.get('ticket_price', 100))
        total_numbers = int(data.get('total_numbers', 1000))
        second_prize_cash = float(data.get('second_prize_cash', 20000))
        third_prize_cash = float(data.get('third_prize_cash', 5000))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'ዋጋ እና የቁጥር ብዛት ትክክለኛ መሆን አለባቸው።'}), 400

    if not title or not prize_name or ticket_price <= 0 or total_numbers < 3:
        return jsonify({'success': False, 'message': 'እባክዎ ሁሉንም መረጃ በትክክል ይሙሉ (ቢያንስ 3 ቁጥር)።'}), 400

    for r in LotteryRound.query.filter_by(status='active').all():
        r.status = 'completed'

    new_round = LotteryRound(
        title=title,
        prize_name=prize_name,
        second_prize_name=second_prize_name,
        second_prize_cash=second_prize_cash,
        third_prize_name=third_prize_name,
        third_prize_cash=third_prize_cash,
        ticket_price=ticket_price,
        total_numbers=total_numbers,
        status='active'
    )
    db.session.add(new_round)
    db.session.commit()

    return jsonify({'success': True, 'message': f'አዲስ የእጣ ዙር "{title}" በተሳካ ሁኔታ ተከፍቷል!'})


@app.route('/api/admin/transaction', methods=['POST'])
def admin_handle_transaction():
    _, err = require_admin()
    if err:
        return err

    data = request.get_json() or {}
    tx_id = data.get('tx_id')
    action = data.get('action')

    tx = db.session.get(Transaction, tx_id)
    if not tx or tx.status != 'pending':
        return jsonify({'success': False, 'message': 'ትክክለኛ የሚጠበቅ ክፍያ አልተገኘም።'}), 404

    user = db.session.get(User, tx.user_id)
    if not user:
        return jsonify({'success': False, 'message': 'ተጠቃሚው አልተገኘም።'}), 404

    if action == 'approve':
        tx.status = 'approved'
        if tx.tx_type == 'deposit':
            user.balance = float(user.balance) + float(tx.amount)
        db.session.commit()
        return jsonify({'success': True, 'message': 'ክፍያው በተሳካ ሁኔታ ጸድቋል።'})

    elif action == 'reject':
        tx.status = 'rejected'
        if tx.tx_type == 'withdraw':
            user.balance = float(user.balance) + float(tx.amount)
        db.session.commit()
        return jsonify({'success': True, 'message': 'ጥያቄው ተሰርዟል።'})

    return jsonify({'success': False, 'message': 'ያልታወቀ ትዕዛዝ።'}), 400


@app.route('/api/admin/draw_winner', methods=['POST'])
def admin_draw_winner():
    _, err = require_admin()
    if err:
        return err

    data = request.get_json() or {}
    round_id = data.get('round_id')
    round_obj = db.session.get(LotteryRound, round_id)

    if not round_obj:
        return jsonify({'success': False, 'message': 'የእጣ ዙሩ አልተገኘም።'}), 404

    if round_obj.status == 'completed':
        return jsonify({'success': False, 'message': 'የዚህ ዙር አሸናፊ ቀድሞ ወጥቷል።'}), 400

    if not draw_winner_for_round(round_obj):
        return jsonify({'success': False, 'message': 'እስካሁን የተያዘ ቁጥር የለም።'}), 400

    return jsonify({
        'success': True,
        'message': f'1ኛ: #{round_obj.winning_number} ({round_obj.winner_name}) | 2ኛ: #{round_obj.second_winning_number or "-"} | 3ኛ: #{round_obj.third_winning_number or "-"}'
    })


@app.route('/api/admin/user_status', methods=['POST'])
def admin_toggle_user_status():
    admin_user, err = require_admin()
    if err:
        return err

    data = request.get_json() or {}
    user_id = data.get('user_id')
    target_user = db.session.get(User, user_id)
    if not target_user:
        return jsonify({'success': False, 'message': 'ተጠቃሚው አልተገኘም።'}), 404

    if target_user.id == admin_user.id:
        return jsonify({'success': False, 'message': 'የራስዎን አድሚን ስታተስ መቀየር አይችሉም።'}), 400

    new_status = not is_user_active(target_user)
    if hasattr(target_user, 'is_active'):
        target_user.is_active = new_status
        db.session.commit()

    status_label = 'Active' if new_status else 'Suspended'
    return jsonify({'success': True, 'message': f'የ {target_user.full_name} ሁኔታ ወደ {status_label} ተቀይሯል።'})


@app.route('/api/admin/broadcast', methods=['POST'])
def admin_send_broadcast():
    _, err = require_admin()
    if err:
        return err

    data = request.get_json() or {}
    title = (data.get('title') or '').strip()
    message = (data.get('message') or '').strip()

    if not title or not message:
        return jsonify({'success': False, 'message': 'እባክዎ የብሮድካስት ርዕስ እና መልዕክት ያስገቡ።'}), 400

    users_with_tg = User.query.filter(User.telegram_id.isnot(None)).all()
    tg_sent = 0
    formatted_msg = f"📢 <b>{title}</b>\n\n{message}"

    for u in users_with_tg:
        if u.telegram_id and is_user_active(u):
            if send_telegram_message(u.telegram_id, formatted_msg):
                tg_sent += 1

    total_users = User.query.count()
    recorded_count = tg_sent if tg_sent > 0 else total_users

    b = Broadcast(
        title=title,
        message=message,
        sent_count=recorded_count
    )
    db.session.add(b)
    db.session.commit()

    if TELEGRAM_BOT_TOKEN:
        msg_out = f'ብሮድካስት ተልኳል! በቴሌግራም የደረሳቸው: {tg_sent} ተጠቃሚዎች (በድረ-ገጹ ላይ ለሁሉም ታትሟል)።'
    else:
        msg_out = 'ብሮድካስት በተሳካ ሁኔታ ተመዝግቦ በሲስተሙ ተሰራጭቷል። (የቴሌግራም Bot ለመላክ TELEGRAM_BOT_TOKEN ያስገቡ)።'

    return jsonify({'success': True, 'message': msg_out})


@app.route('/api/admin/support/resolve', methods=['POST'])
def admin_resolve_support():
    _, err = require_admin()
    if err:
        return err

    data = request.get_json() or {}
    ticket = db.session.get(SupportTicket, data.get('ticket_id'))
    if not ticket:
        return jsonify({'success': False, 'message': 'የድጋፍ ጥያቄው አልተገኘም።'}), 404

    ticket.reply = (data.get('reply') or '').strip()
    ticket.status = 'resolved'
    db.session.commit()
    return jsonify({'success': True, 'message': 'የድጋፍ ጥያቄው ምላሽ ተሰጥቶበት ተዘግቷል።'})


@app.route('/api/admin/password_reset/approve', methods=['POST'])
def admin_approve_password_reset():
    _, err = require_admin()
    if err:
        return err

    data = request.get_json() or {}
    req_obj = db.session.get(PasswordResetRequest, data.get('reset_id'))
    new_password = data.get('new_password') or ''
    if not req_obj or not new_password:
        return jsonify({'success': False, 'message': 'ትክክለኛ መረጃ ያስገቡ።'}), 400

    target_user = User.query.filter_by(phone=req_obj.identifier).first()
    if target_user:
        target_user.password_hash = generate_password_hash(new_password)

    req_obj.status = 'approved'
    db.session.commit()
    return jsonify({'success': True, 'message': 'አዲስ የይለፍ ቃል በተሳካ ሁኔታ ተዘጋጅቷል።'})


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=True)
