from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.order_list, name="order_list"),
    path("orders/new/", views.order_new, name="order_new"),
    path("orders/<str:number>/", views.order_detail, name="order_detail"),
    path("orders/<str:number>/items/add/", views.item_add, name="item_add"),
    path("orders/<str:number>/items/<int:item_id>/edit/", views.item_edit, name="item_edit"),
    path("orders/<str:number>/items/<int:item_id>/remove/", views.item_remove, name="item_remove"),
    path("orders/<str:number>/status/", views.status_change, name="status_change"),
    path("orders/<str:number>/cancel/", views.order_cancel, name="order_cancel"),
    path("orders/<str:number>/ticket/", views.order_ticket, name="order_ticket"),
    path("services/", views.service_list, name="service_list"),
    path("services/new/", views.service_new, name="service_new"),
    path("services/<int:service_id>/", views.service_edit, name="service_edit"),
]
