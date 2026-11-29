from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

COLUMNS = 'ABCDE'
ROWS = range(1, 6)
TRANSFER_LABEL = 'A1'
MAX_QUANTITY = 1_000_000


class Location(models.Model):
    class Kind(models.TextChoices):
        TRANSFER = 'transfer', 'Transfer point'
        STORAGE = 'storage', 'Storage'

    label = models.CharField(max_length=3, unique=True)
    column = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=10, choices=Kind.choices)

    class Meta:
        ordering = ['row', 'column']

    def __str__(self):
        return self.label


class Pallet(models.Model):
    class Status(models.TextChoices):
        STORED = 'stored', 'Stored'
        UNLOADED = 'unloaded', 'Unloaded'

    pallet_number = models.CharField(max_length=40)
    barcode = models.CharField(max_length=64)
    product = models.CharField(max_length=120)
    quantity = models.IntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_QUANTITY)])
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='pallets')
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.STORED)
    loaded_at = models.DateTimeField(default=timezone.now)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+'
    )
    unloaded_at = models.DateTimeField(null=True, blank=True)
    unloaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )

    class Meta:
        ordering = ['-loaded_at', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['pallet_number'],
                condition=Q(status='stored'),
                name='unique_stored_pallet_number',
            ),
            models.UniqueConstraint(
                fields=['barcode'],
                condition=Q(status='stored'),
                name='unique_stored_barcode',
            ),
            models.UniqueConstraint(
                fields=['location'],
                condition=Q(status='stored'),
                name='one_stored_pallet_per_location',
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=1) & Q(quantity__lte=MAX_QUANTITY),
                name='pallet_quantity_in_range',
            ),
        ]
        indexes = [
            models.Index(fields=['loaded_at']),
            models.Index(fields=['unloaded_at']),
        ]

    def __str__(self):
        return f'{self.pallet_number} at {self.location_id}'


class Shuttle(models.Model):
    class Status(models.TextChoices):
        IDLE = 'idle', 'Idle'
        MOVING = 'moving', 'Moving'
        CHARGING = 'charging', 'Charging'
        MAINTENANCE = 'maintenance', 'Maintenance'

    identifier = models.CharField(max_length=20, unique=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IDLE)
    battery_percent = models.SmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(battery_percent__gte=0) & Q(battery_percent__lte=100),
                name='shuttle_battery_between_0_and_100',
            )
        ]

    def __str__(self):
        return self.identifier
