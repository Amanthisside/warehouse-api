from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.db.models import CharField, Count, F, Q, Sum, Value
from django.utils import timezone

from .models import Location, Pallet

HISTORY_DAYS = 7
RECENT_ACTIVITY_LIMIT = 10


def total_storage():
    return Location.objects.filter(kind=Location.Kind.STORAGE).count()


def _start_of_day(day):
    return datetime.combine(day, time.min, tzinfo=timezone.get_current_timezone())


def occupancy_history(days=HISTORY_DAYS):
    """Occupied storage locations at the end of each of the last `days` days.

    A pallet counts for a day when it was loaded before the day ended and had not
    been unloaded by then. Today is evaluated at the current moment, so the last
    point always equals the live count.
    """
    now = timezone.now()
    today = timezone.localdate(now)
    first_day = today - timedelta(days=days - 1)
    window_start = _start_of_day(first_day)

    spans = list(
        Pallet.objects.filter(loaded_at__lt=now)
        .filter(Q(unloaded_at__isnull=True) | Q(unloaded_at__gte=window_start))
        .values_list('loaded_at', 'unloaded_at')
    )
    capacity = total_storage()

    series = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        boundary = now if day == today else _start_of_day(day + timedelta(days=1))
        occupied = sum(
            1
            for loaded_at, unloaded_at in spans
            if loaded_at <= boundary and (unloaded_at is None or unloaded_at > boundary)
        )
        series.append({'date': day.isoformat(), 'occupied': occupied, 'free': capacity - occupied})
    return series


def activity_queryset():
    """Every load and unload as one time-ordered stream, built from pallet records."""
    loads = (
        Pallet.objects.order_by()
        .annotate(
            action=Value('load', output_field=CharField()),
            occurred_at=F('loaded_at'),
            actor_id=F('loaded_by_id'),
        )
        .values('id', 'action', 'occurred_at', 'actor_id')
    )
    unloads = (
        Pallet.objects.order_by()
        .filter(unloaded_at__isnull=False)
        .annotate(
            action=Value('unload', output_field=CharField()),
            occurred_at=F('unloaded_at'),
            actor_id=F('unloaded_by_id'),
        )
        .values('id', 'action', 'occurred_at', 'actor_id')
    )
    return loads.union(unloads, all=True).order_by('-occurred_at', '-id')


def describe_activity(rows):
    rows = list(rows)
    pallets = Pallet.objects.select_related('location').in_bulk({row['id'] for row in rows})
    users = get_user_model().objects.in_bulk({row['actor_id'] for row in rows if row['actor_id']})
    events = []
    for row in rows:
        pallet = pallets[row['id']]
        actor = users.get(row['actor_id'])
        events.append(
            {
                'id': f"{row['action']}-{pallet.id}",
                'action': row['action'],
                'pallet_id': pallet.id,
                'pallet_number': pallet.pallet_number,
                'product': pallet.product,
                'quantity': pallet.quantity,
                'location': pallet.location.label,
                'performed_by': actor.username if actor else None,
                'occurred_at': row['occurred_at'],
            }
        )
    return events


def recent_activity(limit=RECENT_ACTIVITY_LIMIT):
    return describe_activity(activity_queryset()[:limit])


def current_summary():
    stored = Pallet.objects.filter(status=Pallet.Status.STORED)
    capacity = total_storage()
    occupied = stored.count()
    totals = stored.aggregate(units=Sum('quantity'), products=Count('product', distinct=True))
    oldest = stored.select_related('location').order_by('loaded_at').first()
    today_start = _start_of_day(timezone.localdate())

    return {
        'occupied': occupied,
        'free': capacity - occupied,
        'total_storage': capacity,
        'utilisation_percent': round(occupied / capacity * 100, 1) if capacity else 0,
        'total_units': totals['units'] or 0,
        'distinct_products': totals['products'],
        'loaded_today': Pallet.objects.filter(loaded_at__gte=today_start).count(),
        'unloaded_today': Pallet.objects.filter(unloaded_at__gte=today_start).count(),
        'oldest_pallet': (
            {
                'pallet_number': oldest.pallet_number,
                'location': oldest.location.label,
                'loaded_at': oldest.loaded_at,
            }
            if oldest
            else None
        ),
    }
