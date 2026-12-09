from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class User(db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    telegram_id = db.Column(db.String(64), unique=True, nullable=True, index=True)
    balance = db.Column(db.Float, default=0.0, nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    tickets = db.relationship('Ticket', backref='user', lazy=True, cascade='all, delete-orphan')
    transactions = db.relationship('Transaction', backref='user', lazy=True, cascade='all, delete-orphan')

    def __repr__(self):
        return f'<User {self.full_name} ({self.phone})>'


class LotteryRound(db.Model):
    __tablename__ = 'lottery_rounds'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    # 1st, 2nd, 3rd Prizes
    prize_name = db.Column(db.String(150), nullable=False)        # 1st Prize (e.g., 43 inch television)
    second_prize_name = db.Column(db.String(150), nullable=True)  # 2nd Prize (e.g., 20,000 ብር)
    second_prize_cash = db.Column(db.Float, default=20000.0)
    third_prize_name = db.Column(db.String(150), nullable=True)   # 3rd Prize (e.g., 5,000 ብር)
    third_prize_cash = db.Column(db.Float, default=5000.0)

    prize_image = db.Column(db.String(300), nullable=True)
    ticket_price = db.Column(db.Float, default=100.0, nullable=False)
    total_numbers = db.Column(db.Integer, default=1000, nullable=False)
    status = db.Column(db.String(20), default='active', nullable=False)  # 'active' or 'completed'

    # 1st Winner
    winning_number = db.Column(db.Integer, nullable=True)
    winner_name = db.Column(db.String(120), nullable=True)
    winner_phone = db.Column(db.String(30), nullable=True)

    # 2nd Winner
    second_winning_number = db.Column(db.Integer, nullable=True)
    second_winner_name = db.Column(db.String(120), nullable=True)
    second_winner_phone = db.Column(db.String(30), nullable=True)

    # 3rd Winner
    third_winning_number = db.Column(db.Integer, nullable=True)
    third_winner_name = db.Column(db.String(120), nullable=True)
    third_winner_phone = db.Column(db.String(30), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    tickets = db.relationship('Ticket', backref='lottery_round', lazy=True, cascade='all, delete-orphan')

    def __repr__(self):
        return f'<LotteryRound #{self.id} - {self.title} ({self.status})>'


class Ticket(db.Model):
    __tablename__ = 'tickets'

    id = db.Column(db.Integer, primary_key=True)
    round_id = db.Column(db.Integer, db.ForeignKey('lottery_rounds.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    number = db.Column(db.Integer, nullable=False)
    purchased_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint('round_id', 'number', name='uq_round_ticket_number'),
    )

    def __repr__(self):
        return f'<Ticket Round={self.round_id} Num={self.number} User={self.user_id}>'


class Transaction(db.Model):
    __tablename__ = 'transactions'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    tx_type = db.Column(db.String(20), nullable=False)       # 'deposit' or 'withdraw'
    method = db.Column(db.String(50), nullable=False)        # 'Telebirr' or 'CBE'
    amount = db.Column(db.Float, nullable=False)
    tx_reference = db.Column(db.String(120), nullable=True)
    status = db.Column(db.String(20), default='pending', nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f'<Transaction #{self.id} {self.tx_type} {self.amount} ({self.status})>'
