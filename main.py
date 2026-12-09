import os
import random
from flask import Flask, render_template, request, jsonify, session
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

# Database Config (PostgreSQL via DATABASE_URL or local SQLite fallback)
database_url = os.environ.get('DATABASE_URL', 'sqlite:///liyu_eta.db')
if database_url.startswith('postgres://'):
    database_url = database_url.replace('postgres://', 'postgresql://', 1)

app.config['SQLALCHEMY_DATABASE_URI'] = database_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Payment account details shown on Deposit modal (update via environment variables)
PAYMENT_ACCOUNTS = {
    'telebirr': os.environ.get('TELEBIRR_ACCOUNT', '0911000000 (የቴሌብር ስም ያስገቡ)'),
    'cbe': os.environ.get('CBE_ACCOUNT', '1000123456789 (የንግድ ባንክ ስም ያስገቡ)')
}

db.init_app(app)


def init_db_and_defaults():
    db.create_all()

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
    elif not admin_user.is_admin:
        admin_user.is_admin = True

    active_round = LotteryRound.query.filter_by(status='active').first()
    if not active_round and LotteryRound.query.count() == 0:
        first_round = LotteryRound(
            title='ዙር 1 • ልዩ እጣ',
            prize_name='43 ኢንች ስማርት ቴሌቪዥን',
            ticket_price=100.0,
            total_numbers=1000,
            status='active'
        )
        db.session.add(first_round)

    db.session.commit()


with app.app_context():
    init_db_and_defaults()


def get_current_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    return db.session.get(User, user_id)


def draw_winner_for_round(round_obj):
    tickets = Ticket.query.filter_by(round_id=round_obj.id).all()
    if not tickets:
        return False

    winning_ticket = random.choice(tickets)
    winner_user = db.session.get(User, winning_ticket.user_id)

    round_obj.status = 'completed'
    round_obj.winning_number = winning_ticket.number
    round_obj.winner_name = winner_user.full_name if winner_user else 'አሸናፊ'
    round_obj.winner_phone = winner_user.phone if winner_user else ''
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


# ==================== USER & ROUND APIs ====================

@app.route('/api/state')
def api_state():
    tg_id = request.args.get('telegram_id')
    user = get_current_user()

    # Auto-login if opened inside Telegram Mini App and telegram_id matches a registered user
    if not user and tg_id:
        tg_user = User.query.filter_by(telegram_id=str(tg_id)).first()
        if tg_user:
            session['user_id'] = tg_user.id
            user = tg_user

    # Show active round; if none active, show latest round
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

    return jsonify({
        'payment_accounts': PAYMENT_ACCOUNTS,
        'user': {
            'id': user.id,
            'full_name': user.full_name,
            'phone': user.phone,
            'balance': round(float(user.balance), 2),
            'is_admin': user.is_admin
        } if user else None,
        'round': {
            'id': current_round.id,
            'title': current_round.title,
            'prize_name': current_round.prize_name,
            'prize_image': current_round.prize_image,
            'ticket_price': current_round.ticket_price,
            'total_numbers': current_round.total_numbers,
            'status': current_round.status,
            'winning_number': current_round.winning_number,
            'winner_name': current_round.winner_name,
            'winner_phone': current_round.winner_phone
        } if current_round else None,
        'taken_numbers': taken_numbers,
        'my_numbers': my_numbers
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

    if User.query.filter_by(phone=phone).first():
        return jsonify({'success': False, 'message': 'ይህ ስልክ ቁጥር ቀድሞ ተመዝግቧል። እባክዎ Login ይበሉ።'}), 400

    clean_tg_id = str(telegram_id).strip() if telegram_id else None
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

    session['user_id'] = user.id
    return jsonify({
        'success': True,
        'message': f'እንኳን በደህና ተመለሱ {user.full_name}!',
        'user': {
            'id': user.id,
            'full_name': user.full_name,
            'phone': user.phone,
            'balance': round(float(user.balance), 2),
            'is_admin': user.is_admin
        }
    })


@app.route('/api/buy_ticket', methods=['POST'])
def api_buy_ticket():
    user = get_current_user()
    if not user:
        return jsonify({'success': False, 'message': 'ቁጥር ለመያዝ መጀመሪያ ይመዝገቡ ወይም ይግቡ።'}), 401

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

    # Auto-draw winner once all round numbers (e.g., 1,000) are sold
    sold_count = Ticket.query.filter_by(round_id=active_round.id).count()
    if sold_count >= active_round.total_numbers:
        draw_winner_for_round(active_round)
        return jsonify({
            'success': True,
            'message': f'ቁጥር #{number} ተይዟል! {active_round.total_numbers} ቁጥሮች ስለተጠናቀቁ አሸናፊው ወጥቷል!'
        })

    return jsonify({'success': True, 'message': f'ቁጥር #{number} በተሳካ ሁኔታ ተይዟል!'})


@app.route('/api/deposit', methods=['POST'])
def api_deposit():
    user = get_current_user()
    if not user:
        return jsonify({'success': False, 'message': 'መጀመሪያ ይግቡ።'}), 401

    data = request.get_json() or {}
    method = (data.get('method') or '').strip()
    tx_reference = (data.get('tx_reference') or '').strip()
    try:
        amount = float(data.get('amount'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'ትክክለኛ የብር መጠን ያስገቡ።'}), 400

    if amount <= 0 or not tx_reference:
        return jsonify({'success': False, 'message': 'የብር መጠን እና Transaction Number ማስገባት ግድ ነው።'}), 400

    if Transaction.query.filter_by(tx_reference=tx_reference, tx_type='deposit').first():
        return jsonify({'success': False, 'message': 'ይህ Transaction Number ቀድሞ ገብቷል።'}), 400

    tx = Transaction(
        user_id=user.id,
        tx_type='deposit',
        method=method or 'Telebirr',
        amount=amount,
        tx_reference=tx_reference,
        status='pending'
    )
    db.session.add(tx)
    db.session.commit()

    return jsonify({
        'success': True,
        'message': 'የDeposit ጥያቄዎ ተልኳል። አድሚኑ Transaction Number ሲያረጋግጥ ወደ ሂሳብዎ ይገባል።'
    })


@app.route('/api/withdraw', methods=['POST'])
def api_withdraw():
    user = get_current_user()
    if not user:
        return jsonify({'success': False, 'message': 'መጀመሪያ ይግቡ።'}), 401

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
            'date': t.purchased_at.strftime('%Y-%m-%d %H:%M')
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

    sold_count = Ticket.query.filter_by(round_id=current_round.id).count() if current_round else 0

    def serialize_tx(tx):
        u = db.session.get(User, tx.user_id)
        return {
            'id': tx.id,
            'user_name': u.full_name if u else 'Unknown',
            'user_phone': u.phone if u else '',
            'method': tx.method,
            'amount': tx.amount,
            'tx_reference': tx.tx_reference,
            'status': tx.status
        }

    pending_deposits = [
        serialize_tx(tx) for tx in
        Transaction.query.filter_by(tx_type='deposit', status='pending').order_by(Transaction.id.asc()).all()
    ]
    pending_withdraws = [
        serialize_tx(tx) for tx in
        Transaction.query.filter_by(tx_type='withdraw', status='pending').order_by(Transaction.id.asc()).all()
    ]

    return jsonify({
        'round': {
            'id': current_round.id,
            'title': current_round.title,
            'prize_name': current_round.prize_name,
            'ticket_price': current_round.ticket_price,
            'total_numbers': current_round.total_numbers,
            'status': current_round.status,
            'winning_number': current_round.winning_number,
            'winner_name': current_round.winner_name,
            'winner_phone': current_round.winner_phone
        } if current_round else None,
        'sold_count': sold_count,
        'pending_deposits': pending_deposits,
        'pending_withdraws': pending_withdraws
    })


@app.route('/api/admin/create_round', methods=['POST'])
def admin_create_round():
    _, err = require_admin()
    if err:
        return err

    data = request.get_json() or {}
    title = (data.get('title') or '').strip()
    prize_name = (data.get('prize_name') or '').strip()

    try:
        ticket_price = float(data.get('ticket_price', 100))
        total_numbers = int(data.get('total_numbers', 1000))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'ዋጋ እና የቁጥር ብዛት ትክክለኛ መሆን አለባቸው።'}), 400

    if not title or not prize_name or ticket_price <= 0 or total_numbers < 2:
        return jsonify({'success': False, 'message': 'እባክዎ ሁሉንም መረጃ በትክክል ይሙሉ።'}), 400

    for r in LotteryRound.query.filter_by(status='active').all():
        r.status = 'completed'

    new_round = LotteryRound(
        title=title,
        prize_name=prize_name,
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
        'message': f'አሸናፊ ቁጥር #{round_obj.winning_number} ({round_obj.winner_name}) ወጥቷል!'
    })


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=True)
