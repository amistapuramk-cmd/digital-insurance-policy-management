# Digital Insurance Policy Management

Stack: Python, Flask, SQLite, HTML/CSS.

## Run
1. Install Python 3.9 or newer.
2. `pip install -r requirements.txt`
3. `python app.py`
4. Open http://127.0.0.1:5000

The database (`insurance.db`) and sample policies are created on first run.

**Admin login:** admin@example.com / admin123 (demo only; change before real use)

## Features
- Customer: register, log in, buy policies, view validity, file claims, track status
- Admin: add, enable and disable policies; approve or reject claims

## Tables
users, policies, purchases, claims

## Limits
This is a learning project: no real payments, email or document upload.
