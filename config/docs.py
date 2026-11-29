from rest_framework import serializers


class ErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


class FieldErrorsSerializer(serializers.Serializer):
    field_name = serializers.ListField(
        child=serializers.CharField(),
        help_text='Each invalid field is a key holding a message or a list of messages.',
    )
