from django.conf import settings
from django.db import models


class CandidateProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="career_profile",
    )
    headline = models.CharField(max_length=180, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    location = models.CharField(max_length=120, default="India")
    preferred_roles = models.TextField(blank=True)
    skills = models.TextField(blank=True)
    education = models.TextField(blank=True)
    projects = models.TextField(blank=True)
    experience = models.TextField(blank=True)
    remote_ok = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.get_full_name() or self.user.username}'s profile"


class JobPosting(models.Model):
    class Source(models.TextChoices):
        DEMO = "demo", "Sample"
        GREENHOUSE = "greenhouse", "Greenhouse"
        LEVER = "lever", "Lever"
        ADZUNA = "adzuna", "Adzuna"
        JOOBLE = "jooble", "Jooble"

    source = models.CharField(max_length=20, choices=Source.choices)
    external_id = models.CharField(max_length=160)
    fingerprint = models.CharField(max_length=64, blank=True, db_index=True)
    company_name = models.CharField(max_length=180)
    company_website = models.URLField(blank=True)
    role_title = models.CharField(max_length=180)
    location = models.CharField(max_length=180, blank=True)
    salary_range = models.CharField(max_length=80, blank=True)
    job_type = models.CharField(max_length=40, default="unknown")
    description = models.TextField(blank=True)
    requirements = models.JSONField(default=list, blank=True)
    apply_url = models.URLField(max_length=700)
    ats_platform = models.CharField(max_length=30, default="external")
    posted_at = models.DateTimeField(null=True, blank=True)
    sample_match_score = models.FloatField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("source", "external_id"),
                name="unique_source_job_id",
            ),
        ]
        ordering = ("-sample_match_score", "-posted_at", "role_title")

    def __str__(self):
        return f"{self.role_title} at {self.company_name}"


class SavedJob(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    job = models.ForeignKey(JobPosting, on_delete=models.CASCADE, related_name="saves")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("user", "job"),
                name="unique_saved_job_per_user",
            ),
        ]
        ordering = ("-created_at",)


class JobMatch(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    job = models.ForeignKey(JobPosting, on_delete=models.CASCADE, related_name="matches")
    score = models.FloatField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("user", "job"),
                name="unique_match_per_user",
            ),
        ]


class JobApplication(models.Model):
    class Status(models.TextChoices):
        INTERESTED = "interested", "Interested"
        APPLIED = "applied", "Applied"
        INTERVIEWING = "interviewing", "Interviewing"
        OFFER = "offer", "Offer"
        CLOSED = "closed", "Closed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    job = models.ForeignKey(JobPosting, on_delete=models.CASCADE, related_name="applications")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.INTERESTED,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("user", "job"),
                name="unique_application_per_user",
            ),
        ]
        ordering = ("-updated_at",)

    def __str__(self):
        return f"{self.job} ({self.get_status_display()})"


class Resume(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="resumes",
    )
    file = models.FileField(upload_to="resumes/%Y/%m/")
    original_filename = models.CharField(max_length=255)
    extracted_text = models.TextField(blank=True)
    parsed_data = models.JSONField(default=dict, blank=True)
    extraction_method = models.CharField(max_length=20, default="heuristic")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.original_filename} ({self.user.username})"
