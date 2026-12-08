from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()

class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    telegram_id = db.Column(db.String(50), unique=True, nullable=True)
    balance = db.Column(db.Float, default=0.0)
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class LotteryRound(db.Model):
    __tablename__ = 'lottery_rounds'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)        # ለምሳሌ: ዙር 1 - 55 ኢንች ስማርት ቲቪ
    prize_name = db.Column(db.String(150), nullable=False)   # ሽልማቱ
    prize_image = db.Column(db.String(300), nullable=True)   # የሽልማቱ ፎቶ ሊንክ
    ticket_price = db.Column(db.Float, default=100.0)        # የአንድ ቁጥር ዋጋ (100 ብር)
    total_numbers = db.Column(db.Integer, default=1000)      # ከ 1 እስከ 1000
    status = db.Column(db.String(20), default='active')      # 'active' ወይም 'completed'
    winning_number = db.Column(db.Integer, nullable=True)    # አሸናፊው ቁጥር
    winner_name = db.Column(db.String(100), nullable=True)   # የአሸናፊው ሙሉ ስም
    winner_phone = db.Column(db.String(20), nullable=True)   # የአሸናፊው ስልክ ቁጥር
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Ticket(db.Model):
    __tablename__ = 'tickets'
    id = db.Column(db.Integer, primary_key=True)
    round_id = db.Column(db.Integer, db.ForeignKey('lottery_rounds.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    number = db.Column(db.Integer, nullable=False)           # ከ 1 እስከ 1000 የተመረጠው ቁጥር
    purchased_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # በአንድ ዙር ውስጥ አንድ ቁጥር ሁለት ጊዜ እንዳይያዝ የሚከለክል ህግ
    __table_args__ = (db.UniqueConstraint('round_id', 'number', name='_round_number_uc'),)

class Transaction(db.Model):
    __tablename__ = 'transactions'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    tx_type = db.Column(db.String(20), nullable=False)       # 'deposit' ወይም 'withdraw'
    method = db.Column(db.String(50), nullable=False)        # 'Telebirr' ወይም 'CBE'
    amount = db.Column(db.Float, nullable=False)
    tx_reference = db.Column(db.String(100), nullable=True)  # የደረሰኝ ቁጥር (ለ Deposit) ወይም የባንክ አካውንት (ለ Withdraw)
    status = db.Column(db.String(20), default='pending')     # 'pending', 'approved', 'rejected'
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
