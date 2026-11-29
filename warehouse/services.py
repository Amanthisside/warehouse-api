from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from config.exceptions import Conflict

from .models import TRANSFER_LABEL, Location, Movement, Pallet


def _lock_storage_location(label):
    if label == TRANSFER_LABEL:
        raise ValidationError(
            {'location': 'A1 is the transfer point. Choose a storage location instead.'}
        )
    try:
        return Location.objects.select_for_update().get(label=label, kind=Location.Kind.STORAGE)
    except Location.DoesNotExist:
        raise ValidationError({'location': f'Location {label} does not exist.'})


@transaction.atomic
def load_pallet(*, user, pallet_number, barcode, product, quantity, location_label):
    location = _lock_storage_location(location_label)

    occupant = Pallet.objects.filter(location=location, status=Pallet.Status.STORED).first()
    if occupant:
        raise Conflict(
            f'Location {location.label} is already occupied by pallet {occupant.pallet_number}.'
        )

    stored = Pallet.objects.filter(status=Pallet.Status.STORED)
    errors = {}
    clash = stored.filter(pallet_number=pallet_number).first()
    if clash:
        errors['pallet_number'] = f'Pallet {pallet_number} is already in the warehouse at {clash.location.label}.'
    clash = stored.filter(barcode=barcode).first()
    if clash:
        errors['barcode'] = f'This barcode is already on pallet {clash.pallet_number} at {clash.location.label}.'
    if errors:
        raise ValidationError(errors)

    now = timezone.now()
    try:
        with transaction.atomic():
            pallet = Pallet.objects.create(
                pallet_number=pallet_number,
                barcode=barcode,
                product=product,
                quantity=quantity,
                location=location,
                loaded_at=now,
                loaded_by=user,
            )
    except IntegrityError:
        raise Conflict('Another operator just used that location or pallet. Refresh and try again.')

    Movement.objects.create(
        pallet=pallet,
        action=Movement.Action.LOAD,
        location=location,
        performed_by=user,
        created_at=now,
    )
    return pallet


@transaction.atomic
def unload_pallet(*, user, location_label):
    location = _lock_storage_location(location_label)

    pallet = (
        Pallet.objects.select_for_update()
        .filter(location=location, status=Pallet.Status.STORED)
        .first()
    )
    if pallet is None:
        raise NotFound(f'There is no pallet at {location.label} to unload.')

    now = timezone.now()
    pallet.status = Pallet.Status.UNLOADED
    pallet.unloaded_at = now
    pallet.unloaded_by = user
    pallet.save(update_fields=['status', 'unloaded_at', 'unloaded_by'])

    Movement.objects.create(
        pallet=pallet,
        action=Movement.Action.UNLOAD,
        location=location,
        performed_by=user,
        created_at=now,
    )
    return pallet
