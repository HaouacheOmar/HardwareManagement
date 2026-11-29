from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.authentication import CSRFCheck
from rest_framework.exceptions import PermissionDenied
import hashlib
from rest_framework_simplejwt.tokens import RefreshToken
from .models import RefreshSession as rs
from .authentication import hash_token
from config.settings.base import SIMPLE_JWT
from django.utils.timezone import now
from django.contrib.auth import authenticate
from .exceptions import AuthErr , InvalidRefresh
from rest_framework_simplejwt.exceptions import TokenError , InvalidToken
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.utils import get_md5_hash_password

class CustomJWTAuthentication(JWTAuthentication):
    def authenticate(self, req):
        access_token = req.COOKIES.get("access_token")
        if not access_token:
            raise AuthenticationFailed("Access token is missing.")
        val_token = self.get_validated_token(access_token)
        try : 
            user = self.get_user(val_token)
        except Exception as e:
            raise AuthenticationFailed("User not found.")
        return (user, val_token)

def _csrf_enforce(req): 
    check= CSRFCheck(lambda req : None)
    check.process_request(req)
    why = check.process_view(req, None , (), {})
    if why : 
        raise PermissionDenied(f"echech de verfication csrf {why}")

def hash_token(token) : 
    return hashlib.sha256(token.encode()).hexdigest()



SESSION_LIFETIME= SIMPLE_JWT['REFRESH_TOKEN_LIFETIME']

def issue_token(user) : 
    refresh= RefreshToken.for_user(user)
    rs.objects.update_or_create(
        user=user,
        defaults={
            'token_hash' :hash_token(str(refresh)),
            'expires_at' : now + SESSION_LIFETIME,
            'is_revoked' : False,
            'created_at' : now()
        },
    )

    return str(refresh.access_token) , str(refresh)

def authenticate_user(email , password):
    user= authenticate(username=email, password=password)
    if not user : 
        raise AuthErr()
    if not user.is_active  :
        return f"user not active" 
    return user

def password_unchanged(refresh_token , user) :
    try : 
        claim = RefreshToken(refresh_token).get(jwt_settings.REVOKE_TOKEN_CLAIM)

    except TokenError : 
        return False
    return claim == get_md5_hash_password(user.password)

def rotate_tokens(refresh_token) : 
    session = rs.objects.filter(hash_token= hash_token(refresh_token) , is_revoked=False).first()
    if session is None or not password_unchanged(refresh_token, session.user) : 
        raise InvalidRefresh('refresh token has revoked or unknown')
    serializer = TokenRefreshSerializer(data={'refresh' : refresh_token})
    try : 
        serializer.is_valid(raise_exception=True)
    except (TokenError, InvalidToken) as e: 
        raise InvalidRefresh('Token is blacklisted or invalid') from e

    access , refresh = serializer.validated_data['access'] , serializer.validated_data['refresh']
    session.token_hash = hash_token(refresh)
    session.expires_at = now() + SESSION_LIFETIME
    session.save(update_fields=['token_hash' , 'expires_at'])
    return access , refresh


def revoke(refresh_token) :
    rs.objects.filter(
        token_hash=hash_token(refresh_token)).update(is_revoked=True)

    try : 
        RefreshToken(refresh_token).blacklist()
    except TokenError  : 
        pass
    

    

