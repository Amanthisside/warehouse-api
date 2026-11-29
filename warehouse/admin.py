from django.contrib import admin

from .models import Location, Pallet, Shuttle

admin.site.register(Location)
admin.site.register(Pallet)
admin.site.register(Shuttle)
