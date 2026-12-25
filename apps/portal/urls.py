from django.urls import path

from . import views

app_name = "portal"

urlpatterns = [
    path("track/", views.track, name="track"),
    path("my/", views.start, name="start"),
    path("my/orders/", views.orders, name="orders"),
    path("my/orders/place/", views.place_order, name="place_order"),
    path("my/orders/<str:number>/", views.order_detail, name="order_detail"),
    path("my/orders/<str:number>/dispute/", views.raise_dispute, name="raise_dispute"),
    path("my/receipts/<str:receipt_number>/", views.receipt, name="receipt"),
    path("my/add-orders/", views.link_orders, name="link_orders"),
    path("my/add-orders/<str:number>/", views.confirm_found, name="confirm_found"),
    path("my/details/", views.my_details, name="my_details"),
    path("my/logout-all/", views.logout_all_sessions, name="logout_all"),
    path("my/messages/", views.notification_list, name="notifications"),
]
