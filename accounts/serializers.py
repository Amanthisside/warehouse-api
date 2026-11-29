import re

from rest_framework import serializers

from .models import User

USERNAME_PATTERN = re.compile(r'^[A-Za-z0-9_.-]{3,30}$')
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128


def validate_password_policy(value):
    if len(value) < PASSWORD_MIN_LENGTH or len(value) > PASSWORD_MAX_LENGTH:
        raise serializers.ValidationError(
            f'Use between {PASSWORD_MIN_LENGTH} and {PASSWORD_MAX_LENGTH} characters.'
        )
    if re.search(r'\s', value):
        raise serializers.ValidationError('The password cannot contain spaces.')
    return value


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=PASSWORD_MAX_LENGTH, trim_whitespace=False)


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'role']


class LoginResponseSerializer(serializers.Serializer):
    token = serializers.CharField(help_text='Send as Authorization: Token <token>. Shown once, stored hashed.')
    expires_at = serializers.DateTimeField()
    user = UserSerializer()


class ManagedUserSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, trim_whitespace=False)

    class Meta:
        model = User
        fields = ['id', 'username', 'role', 'is_active', 'last_login', 'date_joined', 'password']
        read_only_fields = ['last_login', 'date_joined']

    def validate_username(self, value):
        value = value.strip()
        if not USERNAME_PATTERN.match(value):
            raise serializers.ValidationError(
                'Use 3 to 30 letters, numbers, dots, dashes or underscores.'
            )
        existing = User.objects.filter(username__iexact=value)
        if self.instance:
            existing = existing.exclude(pk=self.instance.pk)
        if existing.exists():
            raise serializers.ValidationError('That username is already taken.')
        return value

    def validate_password(self, value):
        return validate_password_policy(value)

    def validate(self, attrs):
        if self.instance is None and 'password' not in attrs:
            raise serializers.ValidationError({'password': 'A password is required.'})
        if self.instance is not None and 'password' in attrs:
            raise serializers.ValidationError(
                {'password': 'Use the reset password action to change a password.'}
            )
        return attrs

    def create(self, validated_data):
        password = validated_data.pop('password')
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user


class ResetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(trim_whitespace=False)

    def validate_password(self, value):
        return validate_password_policy(value)
