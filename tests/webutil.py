"""Helpers for the web tests: a test client that signs in like a browser and sends the form token."""
from flask.testing import FlaskClient


def sign_in(client, code):
    """Give a test client the signed RM cookie a browser would get (a plain 'RM001' is refused)."""
    import app.server as server
    client.set_cookie("rm", server.rm_cookie(code))
    return client


class RMClient(FlaskClient):
    """Adds the RM's form token to every form POST, as the page's own forms do."""

    def open(self, *args, **kw):
        data = kw.get("data")
        if kw.get("method") == "POST" and isinstance(data, dict) and "csrf_token" not in data:
            import app.server as server
            ck = self.get_cookie("rm")
            if ck:
                kw["data"] = {**data, "csrf_token": server.csrf_token(ck.value)}
        return super().open(*args, **kw)


def khach(sme_id):
    """The customer's address for a case: the random token made at approval, or one that matches nothing."""
    from wcf import audit
    rv = audit._load().get(sme_id, {}).get("review") or {}
    return f"/khach/{rv.get('share') or 'x' * 32}"
