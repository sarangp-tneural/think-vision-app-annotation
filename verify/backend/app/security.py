"""Tokens issued by ThinkVision (backend/server.py create_token / create_media_token): HS256, `sub` = the ThinkVision
user id (uuid string). A normal login token has no `aud`; a media token has aud="media" and is meant for <video>/<img>
URLs only, so each kind is accepted only where it belongs."""
import jwt

from .config import settings

MEDIA_AUDIENCE = "media"


def _sub(token: str, **kw) -> str | None:
    if not settings.thinkvision_jwt_secret:
        return None
    try:
        sub = jwt.decode(token, settings.thinkvision_jwt_secret, algorithms=["HS256"], **kw).get("sub")
    except Exception:
        return None
    return sub if isinstance(sub, str) and sub else None


def decode_login_token(token: str) -> str | None:
    """The ThinkVision user id of a normal login token. A media token fails here (PyJWT rejects an unexpected aud)."""
    return _sub(token)


def decode_media_token(token: str) -> str | None:
    """The ThinkVision user id of a media token (?mt=), which is only valid on the file endpoints."""
    return _sub(token, audience=MEDIA_AUDIENCE)
