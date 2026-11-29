import re

from rest_framework import serializers

from .models import MAX_QUANTITY, Pallet, Shuttle

PALLET_NUMBER_PATTERN = re.compile(r'^[A-Z0-9][A-Z0-9._/-]{0,39}$')
BARCODE_PATTERN = re.compile(r'^[A-Za-z0-9-]{4,64}$')
LOCATION_PATTERN = re.compile(r'^[A-E][1-5]$')
CONTROL_CHARACTERS = re.compile(r'[\x00-\x1f\x7f]')


class LoadPalletSerializer(serializers.Serializer):
    pallet_number = serializers.CharField(max_length=40)
    barcode = serializers.CharField(max_length=64)
    product = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY)
    location = serializers.CharField(max_length=3)

    def validate_pallet_number(self, value):
        value = value.strip().upper()
        if not PALLET_NUMBER_PATTERN.match(value):
            raise serializers.ValidationError(
                'Use letters, numbers and . _ / - only, up to 40 characters.'
            )
        return value

    def validate_barcode(self, value):
        value = value.strip()
        if not BARCODE_PATTERN.match(value):
            raise serializers.ValidationError(
                'Use 4 to 64 letters, numbers or dashes with no spaces.'
            )
        return value

    def validate_product(self, value):
        value = ' '.join(value.split())
        if not value:
            raise serializers.ValidationError('Enter the product name.')
        if CONTROL_CHARACTERS.search(value):
            raise serializers.ValidationError('The product name contains invalid characters.')
        return value

    def validate_location(self, value):
        value = value.strip().upper()
        if not LOCATION_PATTERN.match(value):
            raise serializers.ValidationError('Use a location between A1 and E5, such as B2.')
        return value


class PalletSerializer(serializers.ModelSerializer):
    location = serializers.SlugRelatedField(slug_field='label', read_only=True)
    loaded_by = serializers.StringRelatedField()
    unloaded_by = serializers.StringRelatedField()

    class Meta:
        model = Pallet
        fields = [
            'id',
            'pallet_number',
            'barcode',
            'product',
            'quantity',
            'location',
            'status',
            'loaded_at',
            'loaded_by',
            'unloaded_at',
            'unloaded_by',
        ]


class PalletDetailSerializer(PalletSerializer):
    history = serializers.SerializerMethodField()

    class Meta(PalletSerializer.Meta):
        fields = PalletSerializer.Meta.fields + ['history']

    def get_history(self, pallet):
        events = [
            {
                'action': 'load',
                'location': pallet.location.label,
                'performed_by': pallet.loaded_by.username if pallet.loaded_by else None,
                'occurred_at': pallet.loaded_at,
            }
        ]
        if pallet.unloaded_at:
            events.insert(
                0,
                {
                    'action': 'unload',
                    'location': pallet.location.label,
                    'performed_by': pallet.unloaded_by.username if pallet.unloaded_by else None,
                    'occurred_at': pallet.unloaded_at,
                },
            )
        return events


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = ['identifier', 'status', 'battery_percent', 'updated_at']


class OccupancySummarySerializer(serializers.Serializer):
    occupied = serializers.IntegerField()
    free = serializers.IntegerField()
    total_storage = serializers.IntegerField(help_text='Number of storage locations, A1 excluded.')


class MapCellSerializer(serializers.Serializer):
    label = serializers.CharField(help_text='For example B2.')
    column = serializers.CharField()
    row = serializers.IntegerField()
    kind = serializers.ChoiceField(choices=['transfer', 'storage'])
    pallet = PalletSerializer(allow_null=True, help_text='The stored pallet, or null when the location is free.')


class WarehouseMapSerializer(serializers.Serializer):
    cells = MapCellSerializer(many=True)
    summary = OccupancySummarySerializer()
    server_time = serializers.DateTimeField()


class StockChangeSerializer(serializers.Serializer):
    detail = serializers.CharField(help_text='A sentence suitable for showing to the operator.')
    pallet = PalletSerializer()
    summary = OccupancySummarySerializer()


class ActivityEventSerializer(serializers.Serializer):
    id = serializers.CharField(help_text='For example load-12 or unload-12.')
    action = serializers.ChoiceField(choices=['load', 'unload'])
    pallet_id = serializers.IntegerField()
    pallet_number = serializers.CharField()
    product = serializers.CharField()
    quantity = serializers.IntegerField()
    location = serializers.CharField()
    performed_by = serializers.CharField(allow_null=True)
    occurred_at = serializers.DateTimeField()


class PaginatedActivitySerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = ActivityEventSerializer(many=True)


class OldestPalletSerializer(serializers.Serializer):
    pallet_number = serializers.CharField()
    location = serializers.CharField()
    loaded_at = serializers.DateTimeField()


class DashboardCurrentSerializer(OccupancySummarySerializer):
    utilisation_percent = serializers.FloatField()
    total_units = serializers.IntegerField()
    distinct_products = serializers.IntegerField()
    loaded_today = serializers.IntegerField()
    unloaded_today = serializers.IntegerField()
    oldest_pallet = OldestPalletSerializer(allow_null=True)


class HistoryPointSerializer(serializers.Serializer):
    date = serializers.DateField()
    occupied = serializers.IntegerField(help_text='Occupied storage locations at the end of that day.')
    free = serializers.IntegerField()


class DashboardSerializer(serializers.Serializer):
    current = DashboardCurrentSerializer()
    history = HistoryPointSerializer(many=True, help_text='The last 7 days, oldest first. The last point is live.')
    recent_activity = ActivityEventSerializer(many=True)
