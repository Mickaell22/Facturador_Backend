import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Cookie, HTTPException, Security
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

router = APIRouter(prefix="/auth", tags=["auth"])

from utils.config import FRONTEND_URL, requerida

GOOGLE_CLIENT_ID = requerida("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = requerida("GOOGLE_CLIENT_SECRET")
GOOGLE_REDIRECT_URI = requerida("GOOGLE_REDIRECT_URI")
ALLOWED_EMAIL = requerida("ALLOWED_EMAIL").lower()
JWT_SECRET = requerida("JWT_SECRET")
# Cookie del parametro `state` de OAuth (anti login-CSRF). Solo viaja en HTTPS
# fuera de localhost.
_STATE_COOKIE = "oauth_state"
_COOKIE_SEGURA = GOOGLE_REDIRECT_URI.startswith("https://")

JWT_ALGORITHM = "HS256"
JWT_EXPIRE_DAYS = 1

_bearer = HTTPBearer()


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Security(_bearer),
) -> str:
    try:
        payload = jwt.decode(
            credentials.credentials, JWT_SECRET, algorithms=[JWT_ALGORITHM]
        )
        email: str = payload.get("sub")
        if not email:
            raise HTTPException(status_code=401, detail="Token invalido")
        return email
    except JWTError:
        raise HTTPException(status_code=401, detail="Token invalido o expirado")


@router.get("/google/login")
def google_login():
    state = secrets.token_urlsafe(32)
    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
    }
    url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
    res = RedirectResponse(url)
    res.set_cookie(
        _STATE_COOKIE, state, max_age=600, httponly=True,
        secure=_COOKIE_SEGURA, samesite="lax", path="/auth",
    )
    return res


@router.get("/google/callback")
async def google_callback(
    code: str = None,
    error: str = None,
    state: str = None,
    oauth_state: str = Cookie(None),
):
    if error or not code:
        return RedirectResponse(f"{FRONTEND_URL}/login?error=cancelado")
    if not state or not oauth_state or not secrets.compare_digest(state, oauth_state):
        return RedirectResponse(f"{FRONTEND_URL}/login?error=oauth_failed")

    async with httpx.AsyncClient() as client:
        token_res = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": GOOGLE_CLIENT_ID,
                "client_secret": GOOGLE_CLIENT_SECRET,
                "redirect_uri": GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code",
                "code": code,
            },
        )
        tokens = token_res.json()

        if "access_token" not in tokens:
            return RedirectResponse(f"{FRONTEND_URL}/login?error=oauth_failed")

        user_res = await client.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        user_info = user_res.json()

    email = user_info.get("email", "").lower()
    if email != ALLOWED_EMAIL or not user_info.get("email_verified"):
        return RedirectResponse(f"{FRONTEND_URL}/login?error=no_autorizado")

    expires = datetime.now(timezone.utc) + timedelta(days=JWT_EXPIRE_DAYS)
    token = jwt.encode(
        {"sub": email, "exp": expires}, JWT_SECRET, algorithm=JWT_ALGORITHM
    )

    # El token va en el fragmento (#): no llega a logs de servidores ni al
    # header Referer, a diferencia de la query string.
    res = RedirectResponse(f"{FRONTEND_URL}/login#token={token}")
    res.delete_cookie(_STATE_COOKIE, path="/auth")
    return res
