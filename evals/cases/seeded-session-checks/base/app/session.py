import hmac


def check_token(supplied, expected):
    """Return True when the supplied token equals the expected one."""
    return hmac.compare_digest(supplied.encode(), expected.encode())


def build_query(user_id):
    """Return a parameterized query and its parameters."""
    return "SELECT * FROM sessions WHERE user_id = %s", (user_id,)