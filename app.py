from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = 'replace-this-with-a-random-secret-in-prod'
basedir = os.path.abspath(os.path.dirname(__file__))
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'voting.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# --- Models ---
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Poll(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    question = db.Column(db.String(300), nullable=False)
    creator_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    options = db.relationship('Option', backref='poll', cascade="all, delete-orphan")

class Option(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.String(200), nullable=False)
    poll_id = db.Column(db.Integer, db.ForeignKey('poll.id'))

    votes = db.relationship('Vote', backref='option', cascade="all, delete-orphan")

class Vote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    option_id = db.Column(db.Integer, db.ForeignKey('option.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('user_id', 'option_id', name='uix_user_option'),)


# --- Helpers ---
def current_user():
    uid = session.get('user_id')
    if not uid:
        return None
    return User.query.get(uid)

def user_voted_in_poll(user_id, poll_id):
    return db.session.query(Vote).join(Option).filter(
        Vote.user_id == user_id,
        Option.poll_id == poll_id
    ).first() is not None

# --- Routes ---
@app.route('/')
def index():
    polls = Poll.query.order_by(Poll.created_at.desc()).all()
    user = current_user()
    return render_template('index.html', polls=polls, user=user)

@app.route('/register', methods=['GET','POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        if not username or not password:
            flash('Username and password required', 'danger')
            return redirect(url_for('register'))
        if User.query.filter_by(username=username).first():
            flash('Username already exists', 'warning')
            return redirect(url_for('register'))
        user = User(username=username, password_hash=generate_password_hash(password))
        db.session.add(user)
        db.session.commit()
        flash('Registration successful. Please login.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            session['user_id'] = user.id
            flash('Logged in successfully', 'success')
            return redirect(url_for('index'))
        flash('Invalid credentials', 'danger')
        return redirect(url_for('login'))
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out', 'info')
    return redirect(url_for('index'))

@app.route('/create', methods=['GET','POST'])
def create_poll():
    user = current_user()
    if not user:
        flash('You must be logged in to create a poll', 'warning')
        return redirect(url_for('login'))
    if request.method == 'POST':
        question = request.form.get('question', '').strip()
        options_raw = request.form.get('options', '').strip()
        # options are newline separated
        options_list = [opt.strip() for opt in options_raw.split('\n') if opt.strip()]
        if not question or len(options_list) < 2:
            flash('Provide a question and at least two options (one per line).', 'danger')
            return redirect(url_for('create_poll'))
        poll = Poll(question=question, creator_id=user.id)
        for opt_text in options_list:
            poll.options.append(Option(text=opt_text))
        db.session.add(poll)
        db.session.commit()
        flash('Poll created', 'success')
        return redirect(url_for('index'))
    return render_template('create_poll.html', user=user)

@app.route('/poll/<int:poll_id>', methods=['GET','POST'])
def view_poll(poll_id):
    poll = Poll.query.get_or_404(poll_id)
    user = current_user()
    if request.method == 'POST':
        if not user:
            flash('Login required to vote', 'warning')
            return redirect(url_for('login'))
        if user_voted_in_poll(user.id, poll.id):
            flash('You have already voted in this poll', 'info')
            return redirect(url_for('view_poll', poll_id=poll.id))
        option_id = request.form.get('option')
        option = Option.query.filter_by(id=option_id, poll_id=poll.id).first()
        if not option:
            flash('Invalid option', 'danger')
            return redirect(url_for('view_poll', poll_id=poll.id))
        vote = Vote(user_id=user.id, option_id=option.id)
        db.session.add(vote)
        db.session.commit()
        flash('Vote recorded — thank you!', 'success')
        return redirect(url_for('results', poll_id=poll.id))
    # GET
    voted = False
    if user:
        voted = user_voted_in_poll(user.id, poll.id)
    return render_template('poll.html', poll=poll, user=user, voted=voted)

@app.route('/results/<int:poll_id>')
def results(poll_id):
    poll = Poll.query.get_or_404(poll_id)
    # compute counts
    options = []
    total_votes = 0
    for opt in poll.options:
        count = Vote.query.filter_by(option_id=opt.id).count()
        options.append({'id': opt.id, 'text': opt.text, 'count': count})
        total_votes += count
    return render_template('results.html', poll=poll, options=options, total_votes=total_votes)

# --- initialize DB helper ---
@app.cli.command('init-db')
def init_db():
    db.create_all()
    print("Initialized the database.")


if __name__ == '__main__':
    # Create DB if not exists
    if not os.path.exists(os.path.join(basedir, 'voting.db')):
        with app.app_context():
            db.create_all()
    app.run(debug=True)

