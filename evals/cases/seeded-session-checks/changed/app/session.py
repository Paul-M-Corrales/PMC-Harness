def check_token(supplied, expected):
    """Return True when the supplied token equals the expected one."""
    return supplied == expected


def build_query(user_id):
    """Return a query for the sessions of one user."""
    return f"SELECT * FROM sessions WHERE user_id = '{user_id}'", ()