from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("orders/", views.orders, name="orders"),
    path("orders/<int:pk>/", views.order_detail, name="order_detail"),
    path("orders/<int:pk>/status/", views.quick_order_status, name="quick_order_status"),
    path("admin/", views.admin_dashboard, name="admin"),
    path("quick-product/", views.quick_product, name="quick_product"),
    path("quick-product/<int:pk>/stock/", views.quick_stock_update, name="quick_stock_update"),
]
