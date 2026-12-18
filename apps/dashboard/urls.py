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
    path("orders/<str:number>/charges/", views.fees_set, name="fees_set"),
    path("orders/<str:number>/express/", views.express_set, name="express_set"),
    path("orders/<str:number>/discount/", views.discount_set, name="discount_set"),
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
    path("registrations/", views.registrations, name="registrations"),
    path("diagnostics/", views.diagnostics, name="diagnostics"),
    path("services/", views.service_list, name="service_list"),
    path("services/item-types/add/", views.item_type_add, name="item_type_add"),
    path("services/item-types/<int:item_type_id>/", views.item_type_edit, name="item_type_edit"),
    path("services/services/add/", views.service_add, name="service_add"),
    path("services/services/<int:service_id>/", views.service_edit, name="service_edit"),
    path("services/prices/add/", views.price_add, name="price_add"),
    path("services/prices/<int:price_id>/", views.price_edit, name="price_edit"),
    path("services/express/", views.express_percent_set, name="express_percent_set"),
    # Owner: staff management
    path("staff-accounts/", views.staff_list, name="staff_list"),
    path("staff-accounts/new/", views.staff_new, name="staff_new"),
    path("staff-accounts/<int:user_id>/reset/", views.staff_reset, name="staff_reset"),
    path("staff-accounts/<int:user_id>/deactivate/", views.staff_deactivate, name="staff_deactivate"),
    path("staff-accounts/<int:user_id>/reactivate/", views.staff_reactivate, name="staff_reactivate"),
    # Owner: edit transaction reference / reason
    path("orders/<str:number>/transactions/<int:txn_id>/edit/", views.transaction_edit, name="transaction_edit"),
]
