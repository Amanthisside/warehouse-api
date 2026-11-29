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
