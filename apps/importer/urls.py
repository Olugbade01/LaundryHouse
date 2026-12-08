from django.urls import path

from . import views

app_name = "importer"

urlpatterns = [
    path("", views.start, name="start"),
    path("paper/", views.from_paper, name="from_paper"),
    path("pdf/<int:doc_id>/", views.from_document, name="from_document"),
    path("pdf/<int:doc_id>/file/", views.document_file, name="document_file"),
]
