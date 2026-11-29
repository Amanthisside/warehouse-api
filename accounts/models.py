import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = 'admin', 'Administrator'
        AUDITOR = 'auditor', 'Auditor'
        TECHNICIAN = 'technician', 'Technician'

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.TECHNICIAN)

    REQUIRED_FIELDS = []

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)


def hash_key(raw_key):
    return hashlib.sha256(raw_key.encode()).hexdigest()


class AuthToken(models.Model):
    key_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='auth_tokens')
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()

    @classmethod
    def issue(cls, user):
        cls.objects.filter(user=user, expires_at__lte=timezone.now()).delete()
        raw_key = secrets.token_hex(32)
        token = cls.objects.create(
            user=user,
            key_hash=hash_key(raw_key),
            expires_at=timezone.now() + timedelta(hours=settings.TOKEN_LIFETIME_HOURS),
        )
        return raw_key, token
