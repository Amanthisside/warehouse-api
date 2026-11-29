from django.contrib import admin

from .models import Location, Movement, Pallet, Shuttle

admin.site.register(Location)
admin.site.register(Pallet)
admin.site.register(Movement)
admin.site.register(Shuttle)
