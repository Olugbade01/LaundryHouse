from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("orders/", views.order_list, name="order_list"),
    path("balances/", views.balances, name="balances"),
    path("undelivered/", views.undelivered, name="undelivered"),
    path("links/", views.link_queue, name="link_queue"),
    path("links/<int:request_id>/", views.link_decide, name="link_decide"),
    path("orders/new/", views.order_new, name="order_new"),
    path("orders/<str:number>/", views.order_detail, name="order_detail"),
    path("orders/<str:number>/items/add/", views.item_add, name="item_add"),
    path("orders/<str:number>/items/<int:item_id>/edit/", views.item_edit, name="item_edit"),
    path("orders/<str:number>/items/<int:item_id>/remove/", views.item_remove, name="item_remove"),
    path("orders/<str:number>/status/", views.status_change, name="status_change"),
    path("orders/<str:number>/cancel/", views.order_cancel, name="order_cancel"),
    path("orders/<str:number>/close/", views.order_close, name="order_close"),
    path("orders/<str:number>/messages/<int:note_id>/whatsapp-sent/", views.whatsapp_sent, name="whatsapp_sent"),
    path("orders/<str:number>/ticket/", views.order_ticket, name="order_ticket"),
    path("orders/<str:number>/collect/", views.collect, name="collect"),
    path("orders/<str:number>/collect/approve/", views.collection_approve, name="collection_approve"),
    path("orders/<str:number>/payments/add/", views.payment_add, name="payment_add"),
    path("orders/<str:number>/refund/", views.refund_add, name="refund_add"),
    path("orders/<str:number>/transactions/<int:txn_id>/reverse/", views.transaction_reverse,
         name="transaction_reverse"),
    path("receipts/<str:receipt_number>/", views.receipt, name="receipt"),
    path("website/", views.website_edit, name="website_edit"),
    path("diagnostics/", views.diagnostics, name="diagnostics"),
    path("services/", views.service_list, name="service_list"),
    path("services/new/", views.service_new, name="service_new"),
    path("services/<int:service_id>/", views.service_edit, name="service_edit"),
]
