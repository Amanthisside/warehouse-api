from django.contrib.auth import authenticate
from django.contrib.auth.models import update_last_login
from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view

from config.docs import ErrorSerializer
from config.exceptions import Conflict

from .models import AuthToken, User
from .permissions import IsAdmin
from .serializers import (
    LoginResponseSerializer,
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

    @extend_schema(
        tags=['Auth'],
        summary='Sign in',
        description='Exchange a username and password for a session token. Several sessions per user are allowed.',
        request=LoginSerializer,
        responses={
            200: LoginResponseSerializer,
            400: OpenApiResponse(ErrorSerializer, description='Wrong username or password, or missing fields.'),
            429: OpenApiResponse(ErrorSerializer, description='Too many attempts.'),
        },
        auth=[],
    )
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
    @extend_schema(
        tags=['Auth'],
        summary='Current user',
        responses={200: UserSerializer, 401: OpenApiResponse(ErrorSerializer, description='Not signed in or session ended.')},
    )
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class LogoutView(APIView):
    @extend_schema(
        tags=['Auth'],
        summary='Sign out',
        description='Ends this session only. Other sessions of the same user stay signed in.',
        request=None,
        responses={204: None, 401: OpenApiResponse(ErrorSerializer, description='Not signed in.')},
    )
    def post(self, request):
        request.auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema_view(
    list=extend_schema(tags=['Users'], summary='List users'),
    retrieve=extend_schema(tags=['Users'], summary='Get a user'),
    create=extend_schema(
        tags=['Users'],
        summary='Create a user',
        description='Password must be 12 to 128 characters with no spaces.',
        responses={201: ManagedUserSerializer, 400: OpenApiResponse(description='Validation errors per field.')},
    ),
    partial_update=extend_schema(
        tags=['Users'],
        summary='Change role or access',
        description='Change `role` or `is_active`. Passwords are changed through the reset-password action. '
        'You cannot change your own role or deactivate yourself, and the last active administrator is protected.',
        responses={200: ManagedUserSerializer, 409: OpenApiResponse(ErrorSerializer, description='Guarded change.')},
    ),
    destroy=extend_schema(
        tags=['Users'],
        summary='Remove access',
        description='Deactivates the user and ends all their sessions. Records they created are kept. '
        'Restore access with a PATCH setting `is_active` to true.',
        responses={204: None, 409: OpenApiResponse(ErrorSerializer, description='Guarded change.')},
    ),
)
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

    @extend_schema(
        tags=['Users'],
        summary='Reset a password',
        description='Sets a new password and signs the user out everywhere.',
        request=ResetPasswordSerializer,
        responses={204: None, 400: OpenApiResponse(description='Password does not meet the policy.')},
    )
    @action(detail=True, methods=['post'], url_path='reset-password')
    def reset_password(self, request, pk=None):
        user = self.get_object()
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data['password'])
        user.save(update_fields=['password'])
        user.auth_tokens.all().delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
