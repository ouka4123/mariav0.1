from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    path("checkout/", views.checkout, name="checkout"),
    path("quick-buy/<int:product_id>/", views.quick_buy, name="quick_buy"),
    path("confirmation/<int:pk>/", views.confirmation, name="confirmation"),
]
