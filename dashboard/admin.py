from django.contrib import admin

# Register your models here.
from django.contrib import admin

from dashboard.models import (
    CandidateProfile,
    JobApplication,
    JobMatch,
    JobPosting,
    SavedJob,
)

admin.site.register(CandidateProfile)
admin.site.register(JobPosting)
admin.site.register(SavedJob)
admin.site.register(JobApplication)
admin.site.register(JobMatch)
