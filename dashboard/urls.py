from django.urls import path

from dashboard import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("register/", views.register, name="register"),
    path("jobs/", views.jobs, name="jobs"),
    path("jobs/<int:job_id>/save/", views.toggle_saved_job, name="toggle_saved_job"),
    path("jobs/<int:job_id>/track/", views.track_job, name="track_job"),
    path("applications/", views.applications, name="applications"),
    path(
        "applications/<int:application_id>/status/",
        views.update_application_status,
        name="update_application_status",
    ),
    path("profile/", views.profile, name="profile"),
    path("discover/", views.discover, name="discover"),
    path(
        "api/opportunities/search/",
        views.search_opportunities_api,
        name="search_opportunities_api",
    ),
]
