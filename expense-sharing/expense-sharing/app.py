"""Expense Sharing App - Flask + SQLite."""
import sqlite3
from decimal import Decimal, InvalidOperation
from pathlib import Path

from flask import Flask, flash, g, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-key-for-local-demo"
app.config["DATABASE"] = str(Path(__file__).with_name("expenses.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    amount INTEGER NOT NULL,          -- stored in paise
    paid_by INTEGER NOT NULL REFERENCES users(id),
    split_type TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS splits (
    expense_id INTEGER NOT NULL REFERENCES expenses(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    share INTEGER NOT NULL            -- stored in paise
);
CREATE TABLE IF NOT EXISTS settlements (
    id INTEGER PRIMARY KEY,
    payer INTEGER NOT NULL REFERENCES users(id),
    receiver INTEGER NOT NULL REFERENCES users(id),
    amount INTEGER NOT NULL,
    created_at TEXT DEFAULT (datetime('now', 'localtime'))
);
"""


def db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.executescript(SCHEMA)
    return g.db


@app.teardown_appcontext
def close_db(_error):
    conn = g.pop("db", None)
    if conn:
        conn.close()


@app.template_filter("rupees")
def rupees(paise):
    return f"₹{paise / 100:,.2f}"


def to_paise(text):
    """Convert '120.50' to 12050. Raise ValueError for bad input."""
    try:
        value = Decimal(text.strip())
        if not value.is_finite() or value < 0 or value > 10_000_000:
            raise ValueError("Enter a valid amount.")
        if value != value.quantize(Decimal("0.01")):
            raise ValueError("Use at most 2 decimal places.")
    except InvalidOperation:
        raise ValueError("Enter a valid amount.")
    return int(value * 100)


def equal_split(total, user_ids):
    """Split paise equally; leftover paise go to the first few users."""
    base, extra = divmod(total, len(user_ids))
    return {uid: base + (1 if i < extra else 0) for i, uid in enumerate(user_ids)}


def get_users():
    return db().execute("SELECT * FROM users ORDER BY name").fetchall()


def net_balances():
    """Positive = should receive money. Negative = owes money."""
    net = {u["id"]: 0 for u in get_users()}
    for e in db().execute("SELECT paid_by, amount FROM expenses"):
        net[e["paid_by"]] += e["amount"]
    for s in db().execute("SELECT user_id, share FROM splits"):
        net[s["user_id"]] -= s["share"]
    for p in db().execute("SELECT payer, receiver, amount FROM settlements"):
        net[p["payer"]] += p["amount"]
        net[p["receiver"]] -= p["amount"]
    return net


def who_owes_whom(net):
    """Greedy matching of debtors with creditors."""
    debtors = [[uid, -v] for uid, v in net.items() if v < 0]
    creditors = [[uid, v] for uid, v in net.items() if v > 0]
    result = []
    while debtors and creditors:
        d, c = debtors[0], creditors[0]
        pay = min(d[1], c[1])
        result.append((d[0], c[0], pay))
        d[1] -= pay
        c[1] -= pay
        if d[1] == 0:
            debtors.pop(0)
        if c[1] == 0:
            creditors.pop(0)
    return result


@app.route("/")
def index():
    users = get_users()
    names = {u["id"]: u["name"] for u in users}
    net = net_balances()
    expenses = db().execute(
        "SELECT e.*, u.name AS payer FROM expenses e "
        "JOIN users u ON u.id = e.paid_by ORDER BY e.id DESC").fetchall()
    shares = {}
    for s in db().execute("SELECT * FROM splits"):
        shares.setdefault(s["expense_id"], []).append((names[s["user_id"]], s["share"]))
    return render_template("index.html", users=users, names=names, net=net,
                           debts=who_owes_whom(net), expenses=expenses, shares=shares)


@app.post("/users")
def add_user():
    name = request.form.get("name", "").strip()
    if not name:
        flash("Name is required.")
    else:
        try:
            with db():
                db().execute("INSERT INTO users (name) VALUES (?)", (name,))
            flash(f"{name} added.")
        except sqlite3.IntegrityError:
            flash("That user already exists.")
    return redirect(url_for("index"))


@app.post("/expenses")
def add_expense():
    form = request.form
    try:
        valid_ids = {u["id"] for u in get_users()}
        description = form.get("description", "").strip()
        amount = to_paise(form.get("amount", ""))
        paid_by = int(form.get("paid_by", 0))
        members = list(dict.fromkeys(int(x) for x in form.getlist("members")))
        split_type = form.get("split_type")
        if not description or amount <= 0:
            raise ValueError("Description and an amount above 0 are required.")
        if paid_by not in valid_ids or not members or not set(members) <= valid_ids:
            raise ValueError("Select who paid and who shares the expense.")
        if split_type == "equal":
            shares = equal_split(amount, members)
        elif split_type == "custom":
            shares = {uid: to_paise(form.get(f"share_{uid}") or "0") for uid in members}
            if sum(shares.values()) != amount:
                raise ValueError(
                    f"Custom shares total {rupees(sum(shares.values()))}, "
                    f"but the expense is {rupees(amount)}.")
        else:
            raise ValueError("Choose a split type.")
    except ValueError as error:
        flash(str(error))
        return redirect(url_for("index"))

    with db():  # one transaction: expense and its splits are saved together
        cur = db().execute(
            "INSERT INTO expenses (description, amount, paid_by, split_type) "
            "VALUES (?, ?, ?, ?)", (description, amount, paid_by, split_type))
        db().executemany(
            "INSERT INTO splits VALUES (?, ?, ?)",
            [(cur.lastrowid, uid, share) for uid, share in shares.items()])
    flash("Expense added.")
    return redirect(url_for("index"))


@app.post("/settle")
def settle():
    try:
        payer = int(request.form["payer"])
        receiver = int(request.form["receiver"])
        amount = to_paise(request.form["amount"])
    except (KeyError, ValueError):
        flash("Invalid payment.")
        return redirect(url_for("index"))
    # only allow a payment that matches a current debt
    if (payer, receiver, amount) in who_owes_whom(net_balances()):
        with db():
            db().execute("INSERT INTO settlements (payer, receiver, amount) "
                         "VALUES (?, ?, ?)", (payer, receiver, amount))
        flash("Payment recorded.")
    else:
        flash("That balance has already changed.")
    return redirect(url_for("index"))


@app.route("/users/<int:user_id>")
def history(user_id):
    user = db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        return "User not found", 404
    rows = db().execute(
        """
        SELECT e.created_at, e.description, e.amount AS total,
               CASE WHEN e.paid_by = :u THEN e.amount ELSE 0 END AS paid,
               COALESCE((SELECT share FROM splits s
                         WHERE s.expense_id = e.id AND s.user_id = :u), 0) AS share
        FROM expenses e
        WHERE e.paid_by = :u OR EXISTS
              (SELECT 1 FROM splits s WHERE s.expense_id = e.id AND s.user_id = :u)
        ORDER BY e.id DESC
        """, {"u": user_id}).fetchall()
    payments = db().execute(
        """
        SELECT s.*, p.name AS payer_name, r.name AS receiver_name
        FROM settlements s
        JOIN users p ON p.id = s.payer
        JOIN users r ON r.id = s.receiver
        WHERE s.payer = ? OR s.receiver = ?
        ORDER BY s.id DESC
        """, (user_id, user_id)).fetchall()
    return render_template("history.html", user=user, rows=rows,
                           payments=payments, balance=net_balances()[user_id])


if __name__ == "__main__":
    app.run(debug=False)
