from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from .models import AuthToken, hash_key


class TokenAuthentication(BaseAuthentication):
    keyword = b'token'

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != self.keyword:
            return None
        if len(parts) != 2:
            raise AuthenticationFailed('Invalid authorization header.')

        try:
            raw_key = parts[1].decode()
        except UnicodeError:
            raise AuthenticationFailed('Invalid authorization header.')

        token = AuthToken.objects.select_related('user').filter(key_hash=hash_key(raw_key)).first()
        if token is None:
            raise AuthenticationFailed('Your session is no longer valid. Please sign in again.')
        if token.expires_at <= timezone.now():
            token.delete()
            raise AuthenticationFailed('Your session has expired. Please sign in again.')
        if not token.user.is_active:
            raise AuthenticationFailed('This account has been deactivated.')
        return token.user, token

    def authenticate_header(self, request):
        return 'Token'
