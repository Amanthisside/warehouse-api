import os
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from warehouse.models import Location, Movement, Pallet, Shuttle

DEMO_ACCOUNTS = [
    ('ADMIN', User.Role.ADMIN),
    ('AUDITOR', User.Role.AUDITOR),
    ('TECHNICIAN', User.Role.TECHNICIAN),
]

# (pallet number, barcode, product, quantity, location, days ago loaded, days ago unloaded or None)
DEMO_PALLETS = [
    ('PLT-1001', '4006381333931', 'Steel bolts M8', 480, 'B2', 6, None),
    ('PLT-1002', '4006381333948', 'Copper wire 2mm', 120, 'C3', 6, 4),
    ('PLT-1003', '4006381333955', 'LED panels 60x60', 64, 'E2', 6, None),
    ('PLT-1004', '4006381333962', 'Packing tape 48mm', 900, 'D4', 6, 5),
    ('PLT-1005', '4006381333979', 'Safety gloves L', 300, 'A3', 5, None),
    ('PLT-1006', '4006381333986', 'Pallet wrap film', 150, 'E5', 5, 3),
    ('PLT-1007', '4006381333993', 'Cable ties 300mm', 2000, 'B5', 5, 3),
    ('PLT-1008', '4006381334006', 'Hex nuts M8', 1200, 'C1', 4, 3),
    ('PLT-1009', '4006381334013', 'Machine oil 5L', 80, 'D2', 4, 2),
    ('PLT-1010', '4006381334020', 'Hydraulic hose 1m', 45, 'A5', 4, 1),
    ('PLT-1011', '4006381334037', 'Ceramic tiles 30x30', 210, 'E4', 4, 0),
    ('PLT-1012', '4006381334044', 'Paint white 10L', 96, 'B3', 3, None),
    ('PLT-1013', '4006381334051', 'Work boots 42', 72, 'D5', 3, None),
    ('PLT-1014', '4006381334068', 'Fuses 10A', 5000, 'C5', 2, 1),
    ('PLT-1015', '4006381334075', 'Bearings 6204', 640, 'A2', 2, 0),
    ('PLT-1016', '4006381334082', 'Drill bits set', 180, 'E3', 2, None),
    ('PLT-1017', '4006381334099', 'Extension leads 5m', 110, 'C2', 2, None),
    ('PLT-1018', '4006381334105', 'Warning signs', 260, 'B4', 2, None),
    ('PLT-1019', '4006381334112', 'Aluminium profile 2m', 340, 'D3', 1, None),
    ('PLT-1020', '4006381334129', 'Thermal paper rolls', 520, 'A4', 0, None),
]


def planned_time(days_ago, slot, now, latest_first):
    day = timezone.localdate(now) - timedelta(days=days_ago)
    hour = 8 + (slot * 7) % 9
    minute = (slot * 13) % 60
    moment = datetime.combine(day, time(hour, minute), tzinfo=timezone.get_current_timezone())
    if days_ago == 0:
        day_start = datetime.combine(day, time.min, tzinfo=timezone.get_current_timezone())
        moment = max(min(moment, now - timedelta(minutes=5 * latest_first)), day_start)
    return moment


class Command(BaseCommand):
    help = 'Create demo accounts, the shuttle and sample pallet history. Safe to run repeatedly.'

    @transaction.atomic
    def handle(self, *args, **options):
        users = self.ensure_accounts()
        self.ensure_locations_exist()
        self.ensure_shuttle()
        self.ensure_pallets(users)
        self.stdout.write(self.style.SUCCESS('Demo data is ready.'))

    def ensure_accounts(self):
        users = {}
        for prefix, role in DEMO_ACCOUNTS:
            username = os.environ.get(f'EVAL_{prefix}_USERNAME')
            password = os.environ.get(f'EVAL_{prefix}_PASSWORD')
            if not username or not password:
                self.stdout.write(
                    self.style.WARNING(
                        f'Skipping the {role} account: set EVAL_{prefix}_USERNAME and EVAL_{prefix}_PASSWORD.'
                    )
                )
                continue
            user, created = User.objects.get_or_create(username=username, defaults={'role': role})
            user.role = role
            user.is_active = True
            user.set_password(password)
            user.save()
            users[role] = user
            self.stdout.write(f'{"Created" if created else "Updated"} {role} account {username}.')
        return users

    def ensure_locations_exist(self):
        if Location.objects.count() != 25:
            raise SystemExit('Locations are missing. Run python manage.py migrate first.')

    def ensure_shuttle(self):
        Shuttle.objects.get_or_create(
            identifier='SHT-01', defaults={'status': Shuttle.Status.IDLE, 'battery_percent': 87}
        )

    def ensure_pallets(self, users):
        technician = users.get(User.Role.TECHNICIAN)
        admin = users.get(User.Role.ADMIN)
        now = timezone.now()
        created = skipped = 0

        for slot, (number, barcode, product, quantity, label, loaded_days, unloaded_days) in enumerate(
            DEMO_PALLETS
        ):
            if Pallet.objects.filter(pallet_number=number).exists():
                skipped += 1
                continue

            location = Location.objects.get(label=label)
            is_stored = unloaded_days is None
            if is_stored and Pallet.objects.filter(location=location, status=Pallet.Status.STORED).exists():
                self.stdout.write(self.style.WARNING(f'Skipping {number}: {label} is already in use.'))
                skipped += 1
                continue
            if Pallet.objects.filter(status=Pallet.Status.STORED).filter(barcode=barcode).exists():
                skipped += 1
                continue

            operator = admin if slot % 5 == 4 and admin else technician
            loaded_at = planned_time(loaded_days, slot, now, len(DEMO_PALLETS) - slot)
            unloaded_at = (
                planned_time(unloaded_days, slot + 3, now, len(DEMO_PALLETS) - slot)
                if unloaded_days is not None
                else None
            )
            if unloaded_at is not None and unloaded_at <= loaded_at:
                unloaded_at = loaded_at + timedelta(hours=2)

            pallet = Pallet.objects.create(
                pallet_number=number,
                barcode=barcode,
                product=product,
                quantity=quantity,
                location=location,
                status=Pallet.Status.UNLOADED if unloaded_at else Pallet.Status.STORED,
                loaded_at=loaded_at,
                loaded_by=operator,
                unloaded_at=unloaded_at,
                unloaded_by=operator if unloaded_at else None,
            )
            Movement.objects.create(
                pallet=pallet,
                action=Movement.Action.LOAD,
                location=location,
                performed_by=operator,
                created_at=loaded_at,
            )
            if unloaded_at:
                Movement.objects.create(
                    pallet=pallet,
                    action=Movement.Action.UNLOAD,
                    location=location,
                    performed_by=operator,
                    created_at=unloaded_at,
                )
            created += 1

        self.stdout.write(f'Pallets created: {created}, already present: {skipped}.')
