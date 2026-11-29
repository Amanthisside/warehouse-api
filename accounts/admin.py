from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import AuthToken, User


@admin.register(User)
class WarehouseUserAdmin(UserAdmin):
    list_display = ('username', 'role', 'is_active', 'last_login')
    fieldsets = UserAdmin.fieldsets + (('Warehouse', {'fields': ('role',)}),)
    add_fieldsets = UserAdmin.add_fieldsets + (('Warehouse', {'fields': ('role',)}),)


@admin.register(AuthToken)
class AuthTokenAdmin(admin.ModelAdmin):
    list_display = ('user', 'created_at', 'expires_at')
