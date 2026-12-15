from django.urls import path
from . import views, controls, users, players, recovery

urlpatterns = [
    path("", views.home),
    path("players/", players.players),
    path("users/", users.users),
    path("controls/", controls.controls),
    path("recovery/", recovery.dashboard),
    path("api/recovery/", recovery.status),
    path("api/recovery/change/", recovery.change),
    path("api/controls/", controls.status),
    path("api/controls/change/", controls.change),
    path("account/password/", controls.password),
    path("login/", views.signin),
    path("setup/", views.setup),
    path("account/", views.account),
    path("logout/", views.signout),
    path("api/snapshot/", views.snapshot),
    path("assets/<str:name>", views.asset),
]
