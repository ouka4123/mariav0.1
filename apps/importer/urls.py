from django.urls import path

from . import views

app_name = "importer"

urlpatterns = [
    path("", views.product_list, name="list"),
    path("settings/", views.settings_view, name="settings"),
    path("settings/recalculate/", views.recalculate_all, name="recalculate_all"),
    path("media/<int:pk>/lens/", views.lens_asset, name="lens_asset"),
    path("<int:pk>/", views.product_detail, name="detail"),
]
