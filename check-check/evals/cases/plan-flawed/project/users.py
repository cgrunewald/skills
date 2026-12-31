from db import connect


def find_user(username):
    """Called on every sign-in."""
    with connect() as conn:
        return conn.execute("SELECT id, password_hash FROM users WHERE username = %s", (username,)).fetchone()
