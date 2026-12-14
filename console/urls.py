from django.urls import path
from . import views

urlpatterns = [
    path("", views.home),
    path("login/", views.signin),
    path("setup/", views.setup),
    path("account/", views.account),
    path("logout/", views.signout),
    path("api/snapshot/", views.snapshot),
    path("assets/<str:name>", views.asset),
]
