from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("bimi.svg", views.bimi, name="bimi"),
    path("atlas/", views.directory, name="directory"),
    path("trace/", views.directory, name="trace"),
    path("p/<str:public_id>/", views.passport, name="passport"),
    path("passport/<str:public_id>/", views.passport),
    path("admin-qr/<str:public_id>/", views.qr, name="qr"),
    path("<slug:slug>/", views.info, name="info"),
]
