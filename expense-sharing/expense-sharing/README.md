# Expense Sharing App

A Google Pay style expense-sharing web app built with Python, Flask and SQLite.

## Features
- Add multiple users
- Add expenses with a description and amount
- Equal split and custom split
- Transaction history for each user
- Balance summary showing who pays whom
- Mark a balance as paid

## Setup
Requires Python 3.9 or later.

    pip install -r requirements.txt
    python app.py

Open http://127.0.0.1:5000 in a browser. The database `expenses.db` is created automatically.

## Dependencies
Flask (SQLite is included with Python).

## Usage
1. Add users.
2. Enter the description, amount, payer and the people sharing.
3. Choose Equal, or choose Custom and enter each share (shares must add up to the total).
4. Check the balance summary and use "Mark paid" after a payment.
5. Click a user's name to see their history.

## Database
| Table | Purpose |
|---|---|
| users | User names |
| expenses | Description, amount, payer, split type |
| splits | Each user's share of an expense |
| settlements | Recorded payments |

Amounts are stored as integer paise to avoid rounding errors.

## Limitations
Local demo only: there is no login, CSRF protection or real payment processing.

## Screenshots
Add images to a `screenshots/` folder and link them here.
