from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from dashboard.models import JobPosting

SAMPLE_JOBS = [
    {
        "external_id": "sample-product-designer-northstar",
        "company_name": "Northstar",
        "role_title": "Product Designer",
        "location": "San Francisco, CA · Hybrid",
        "salary_range": "$120k–$155k",
        "description": "Shape thoughtful product experiences from early concept through launch. Partner closely with product and engineering.",
        "requirements": ["Product design", "Figma", "Prototyping"],
        "sample_match_score": 96,
    },
    {
        "external_id": "sample-ux-designer-figment",
        "company_name": "Figment",
        "role_title": "UX Designer",
        "location": "Remote · United States",
        "salary_range": "$105k–$140k",
        "description": "Help make complex workflows feel effortless. Collaborate with a small, curious team and own the design process.",
        "requirements": ["UX research", "Figma", "Design systems"],
        "sample_match_score": 92,
    },
    {
        "external_id": "sample-product-designer-orbit",
        "company_name": "Orbit",
        "role_title": "Product Designer",
        "location": "New York, NY · Hybrid",
        "salary_range": "$115k–$150k",
        "description": "Create inclusive financial experiences. Bring strong product craft and a collaborative spirit to a growing team.",
        "requirements": ["Product design", "Accessibility", "Figma"],
        "sample_match_score": 89,
    },
    {
        "external_id": "sample-visual-designer-common-ground",
        "company_name": "Common Ground",
        "role_title": "Visual Designer",
        "location": "Remote · United States",
        "salary_range": "$95k–$125k",
        "description": "Build a visual language that helps people understand and act on climate data across brand and product.",
        "requirements": ["Visual design", "Figma", "Illustration"],
        "sample_match_score": 86,
    },
    {
        "external_id": "sample-product-designer-morrow",
        "company_name": "Morrow",
        "role_title": "Product Designer",
        "location": "Austin, TX · Hybrid",
        "salary_range": "$115k–$150k",
        "description": "Design human-centered digital health experiences with a multidisciplinary product and care team.",
        "requirements": ["Product design", "Prototyping", "UX research"],
        "sample_match_score": 83,
    },
    {
        "external_id": "sample-ux-researcher-paperplane",
        "company_name": "Paperplane",
        "role_title": "UX Researcher",
        "location": "Remote · United States",
        "salary_range": "$110k–$145k",
        "description": "Bring student and educator perspectives into product decisions and help make learning more accessible.",
        "requirements": ["UX research", "Interviews", "Usability testing"],
        "sample_match_score": 78,
    },
]


class Command(BaseCommand):
    help = "Create or refresh the illustrative CareerPilot sample roles."

    def handle(self, *args, **options):
        now = timezone.now()
        for days_ago, job in enumerate(SAMPLE_JOBS, start=1):
            JobPosting.objects.update_or_create(
                source=JobPosting.Source.DEMO,
                external_id=job["external_id"],
                defaults={
                    **job,
                    "fingerprint": job["external_id"],
                    "job_type": "full-time",
                    "apply_url": "https://example.com/sample-role",
                    "ats_platform": "external",
                    "posted_at": now - timedelta(days=days_ago),
                },
            )
        self.stdout.write(
            self.style.SUCCESS(f"Seeded {len(SAMPLE_JOBS)} illustrative sample roles.")
        )
