from datetime import datetime, time, timedelta

from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import Location, Movement, Pallet

HISTORY_DAYS = 7


def total_storage():
    return Location.objects.filter(kind=Location.Kind.STORAGE).count()


def _end_of_day(day):
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=timezone.get_current_timezone())


def occupancy_history(days=HISTORY_DAYS):
    """Occupied storage locations at the end of each of the last `days` days.

    A pallet counts for a day when it was loaded before the day ended and had not
    been unloaded by then. Today is evaluated at the current moment, so the last
    point always equals the live count.
    """
    now = timezone.now()
    today = timezone.localdate(now)
    first_day = today - timedelta(days=days - 1)
    window_start = _end_of_day(first_day - timedelta(days=1))

    spans = list(
        Pallet.objects.filter(loaded_at__lt=now)
        .filter(Q(unloaded_at__isnull=True) | Q(unloaded_at__gte=window_start))
        .values_list('loaded_at', 'unloaded_at')
    )
    capacity = total_storage()

    series = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        boundary = now if day == today else _end_of_day(day)
        occupied = sum(
            1
            for loaded_at, unloaded_at in spans
            if loaded_at <= boundary and (unloaded_at is None or unloaded_at > boundary)
        )
        series.append({'date': day.isoformat(), 'occupied': occupied, 'free': capacity - occupied})
    return series


def current_summary():
    stored = Pallet.objects.filter(status=Pallet.Status.STORED)
    capacity = total_storage()
    occupied = stored.count()
    totals = stored.aggregate(units=Sum('quantity'), products=Count('product', distinct=True))
    oldest = stored.select_related('location').order_by('loaded_at').first()

    today_start = datetime.combine(timezone.localdate(), time.min, tzinfo=timezone.get_current_timezone())
    movement_counts = Movement.objects.filter(created_at__gte=today_start).aggregate(
        loaded=Count('id', filter=Q(action=Movement.Action.LOAD)),
        unloaded=Count('id', filter=Q(action=Movement.Action.UNLOAD)),
    )

    return {
        'occupied': occupied,
        'free': capacity - occupied,
        'total_storage': capacity,
        'utilisation_percent': round(occupied / capacity * 100, 1) if capacity else 0,
        'total_units': totals['units'] or 0,
        'distinct_products': totals['products'],
        'loaded_today': movement_counts['loaded'],
        'unloaded_today': movement_counts['unloaded'],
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
