from django.contrib.auth import authenticate
from django.contrib.auth.models import update_last_login
from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from config.exceptions import Conflict

from .models import AuthToken, User
from .permissions import IsAdmin
from .serializers import (
    LoginSerializer,
    ManagedUserSerializer,
    ResetPasswordSerializer,
    UserSerializer,
)


class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(
            request,
            username=serializer.validated_data['username'].strip(),
            password=serializer.validated_data['password'],
        )
        if user is None:
            return Response(
                {'detail': 'The username or password is incorrect.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        raw_key, token = AuthToken.issue(user)
        update_last_login(None, user)
        return Response(
            {
                'token': raw_key,
                'expires_at': token.expires_at,
                'user': UserSerializer(user).data,
            }
        )


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class LogoutView(APIView):
    def post(self, request):
        request.auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserViewSet(viewsets.ModelViewSet):
    serializer_class = ManagedUserSerializer
    permission_classes = [IsAdmin]
    queryset = User.objects.order_by('username')
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']

    def _active_admin_count(self):
        return User.objects.filter(role=User.Role.ADMIN, is_active=True).count()

    def _guard_change(self, user, role, is_active):
        removes_admin = user.role == User.Role.ADMIN and user.is_active and (
            role != User.Role.ADMIN or not is_active
        )
        if user.pk == self.request.user.pk and (role != user.role or not is_active):
            raise Conflict('You cannot change your own role or deactivate your own account.')
        if removes_admin and self._active_admin_count() <= 1:
            raise Conflict('At least one active administrator must remain.')

    @transaction.atomic
    def perform_update(self, serializer):
        user = serializer.instance
        role = serializer.validated_data.get('role', user.role)
        is_active = serializer.validated_data.get('is_active', user.is_active)
        self._guard_change(user, role, is_active)
        updated = serializer.save()
        if not updated.is_active:
            updated.auth_tokens.all().delete()

    @transaction.atomic
    def perform_destroy(self, instance):
        self._guard_change(instance, instance.role, False)
        instance.is_active = False
        instance.save(update_fields=['is_active'])
        instance.auth_tokens.all().delete()

    @action(detail=True, methods=['post'], url_path='reset-password')
    def reset_password(self, request, pk=None):
        user = self.get_object()
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data['password'])
        user.save(update_fields=['password'])
        user.auth_tokens.all().delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
