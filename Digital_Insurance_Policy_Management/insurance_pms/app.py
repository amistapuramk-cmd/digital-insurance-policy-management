"""Digital Insurance Policy Management - Flask + SQLite."""
import os, secrets, sqlite3
from datetime import date, timedelta
from functools import wraps
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(16)
app.config["DATABASE"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "insurance.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL,
  email TEXT UNIQUE NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'customer');
CREATE TABLE IF NOT EXISTS policies(id INTEGER PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL,
  premium REAL NOT NULL, coverage REAL NOT NULL, years INTEGER NOT NULL, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS purchases(id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id),
  policy_id INTEGER REFERENCES policies(id), start_date TEXT, end_date TEXT);
CREATE TABLE IF NOT EXISTS claims(id INTEGER PRIMARY KEY, purchase_id INTEGER REFERENCES purchases(id),
  amount REAL NOT NULL, reason TEXT NOT NULL, status TEXT DEFAULT 'Pending', filed_on TEXT);
"""

def db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

@app.teardown_appcontext
def close_db(_):
    if "db" in g:
        g.pop("db").close()

def init_db():
    with app.app_context():
        d = db()
        d.executescript(SCHEMA)
        if not d.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
            d.execute("INSERT INTO users(name,email,password,role) VALUES(?,?,?,'admin')",
                      ("Admin", "admin@example.com", generate_password_hash("admin123")))
            d.executemany("INSERT INTO policies(name,type,premium,coverage,years) VALUES(?,?,?,?,?)", [
                ("Family Health Cover", "Health", 12000, 500000, 1),
                ("Term Life Secure", "Life", 9000, 5000000, 20),
                ("Car Protect", "Vehicle", 7500, 400000, 1)])
        d.commit()

@app.before_request
def csrf():
    session.setdefault("csrf", secrets.token_hex(16))
    if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
        abort(400)

def login_required(role):
    def wrap(view):
        @wraps(view)
        def inner(*a, **kw):
            if "uid" not in session:
                return redirect(url_for("login"))
            if session["role"] != role:
                abort(403)
            return view(*a, **kw)
        return inner
    return wrap

@app.route("/")
def index():
    rows = db().execute("SELECT * FROM policies WHERE active=1 ORDER BY type").fetchall()
    return render_template("index.html", policies=rows)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        pw = request.form["password"]
        if not name or not email or len(pw) < 6:
            flash("Fill in all fields. The password needs at least 6 characters.")
        else:
            try:
                db().execute("INSERT INTO users(name,email,password) VALUES(?,?,?)",
                             (name, email, generate_password_hash(pw)))
                db().commit()
                flash("Account created. Please log in.")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("That email is already registered.")
    return render_template("auth.html", register=True)

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = db().execute("SELECT * FROM users WHERE email=?",
                         (request.form["email"].strip().lower(),)).fetchone()
        if u and check_password_hash(u["password"], request.form["password"]):
            session.clear()
            session.update(uid=u["id"], name=u["name"], role=u["role"])
            return redirect(url_for("admin" if u["role"] == "admin" else "dashboard"))
        flash("Wrong email or password.")
    return render_template("auth.html", register=False)

@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.post("/buy/<int:pid>")
@login_required("customer")
def buy(pid):
    p = db().execute("SELECT * FROM policies WHERE id=? AND active=1", (pid,)).fetchone() or abort(404)
    if db().execute("SELECT 1 FROM purchases WHERE user_id=? AND policy_id=? AND end_date>=?",
                    (session["uid"], pid, date.today().isoformat())).fetchone():
        flash("You already hold this policy.")
    else:
        end = date.today() + timedelta(days=365 * p["years"])
        db().execute("INSERT INTO purchases(user_id,policy_id,start_date,end_date) VALUES(?,?,?,?)",
                     (session["uid"], pid, date.today().isoformat(), end.isoformat()))
        db().commit()
        flash("Policy purchased (demo, no payment taken).")
    return redirect(url_for("dashboard"))

@app.route("/dashboard")
@login_required("customer")
def dashboard():
    mine = db().execute("""SELECT pu.*, p.name, p.type, p.premium, p.coverage FROM purchases pu
        JOIN policies p ON p.id=pu.policy_id WHERE pu.user_id=?""", (session["uid"],)).fetchall()
    claims = db().execute("""SELECT c.*, p.name FROM claims c JOIN purchases pu ON pu.id=c.purchase_id
        JOIN policies p ON p.id=pu.policy_id WHERE pu.user_id=? ORDER BY c.id DESC""",
        (session["uid"],)).fetchall()
    return render_template("dashboard.html", mine=mine, claims=claims, today=date.today().isoformat())

@app.post("/claim/<int:purchase_id>")
@login_required("customer")
def claim(purchase_id):
    pu = db().execute("""SELECT pu.end_date, p.coverage FROM purchases pu JOIN policies p
        ON p.id=pu.policy_id WHERE pu.id=? AND pu.user_id=?""",
        (purchase_id, session["uid"])).fetchone() or abort(404)
    amount = request.form.get("amount", type=float)
    reason = request.form.get("reason", "").strip()
    used = db().execute("SELECT COALESCE(SUM(amount),0) FROM claims WHERE purchase_id=? AND status!='Rejected'",
                        (purchase_id,)).fetchone()[0]
    if pu["end_date"] < date.today().isoformat():
        flash("This policy has expired.")
    elif not amount or not reason or not 0 < amount <= pu["coverage"] - used:
        flash("Enter a reason and an amount within your remaining coverage.")
    else:
        db().execute("INSERT INTO claims(purchase_id,amount,reason,filed_on) VALUES(?,?,?,?)",
                     (purchase_id, amount, reason, date.today().isoformat()))
        db().commit()
        flash("Claim submitted.")
    return redirect(url_for("dashboard"))

@app.route("/admin")
@login_required("admin")
def admin():
    policies = db().execute("SELECT * FROM policies ORDER BY id").fetchall()
    claims = db().execute("""SELECT c.*, p.name, u.name AS customer FROM claims c
        JOIN purchases pu ON pu.id=c.purchase_id JOIN policies p ON p.id=pu.policy_id
        JOIN users u ON u.id=pu.user_id ORDER BY c.id DESC""").fetchall()
    return render_template("admin.html", policies=policies, claims=claims)

@app.post("/admin/policy")
@login_required("admin")
def add_policy():
    f = request.form
    name, kind = f.get("name", "").strip(), f.get("type", "").strip()
    premium, coverage = f.get("premium", type=float), f.get("coverage", type=float)
    years = f.get("years", type=int)
    if name and kind and premium and premium > 0 and coverage and coverage > 0 and years and 0 < years <= 50:
        db().execute("INSERT INTO policies(name,type,premium,coverage,years) VALUES(?,?,?,?,?)",
                     (name, kind, premium, coverage, years))
        db().commit()
        flash("Policy added.")
    else:
        flash("Check the policy details and try again.")
    return redirect(url_for("admin"))

@app.post("/admin/policy/<int:pid>/toggle")
@login_required("admin")
def toggle(pid):
    db().execute("UPDATE policies SET active = 1 - active WHERE id=?", (pid,))
    db().commit()
    return redirect(url_for("admin"))

@app.post("/admin/claim/<int:cid>/<status>")
@login_required("admin")
def decide(cid, status):
    if status not in ("Approved", "Rejected"):
        abort(400)
    db().execute("UPDATE claims SET status=? WHERE id=? AND status='Pending'", (status, cid))
    db().commit()
    return redirect(url_for("admin"))

init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
