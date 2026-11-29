from django.urls import path

from . import views

urlpatterns = [
    path('warehouse/map/', views.MapView.as_view()),
    path('warehouse/pallets/', views.PalletListView.as_view()),
    path('warehouse/pallets/load/', views.LoadPalletView.as_view()),
    path('warehouse/pallets/<int:pk>/', views.PalletDetailView.as_view()),
    path('warehouse/locations/<str:label>/unload/', views.UnloadPalletView.as_view()),
    path('warehouse/movements/', views.MovementListView.as_view()),
    path('shuttle/', views.ShuttleView.as_view()),
    path('dashboard/', views.DashboardView.as_view()),
]
