import json
from unittest.mock import AsyncMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from ai_engine.schemas.discovery import (
    DiscoveryMeta,
    DiscoveryOutput,
    NormalizedOpportunity,
)
from dashboard.models import (
    CandidateProfile,
    JobApplication,
    JobMatch,
    JobPosting,
    SavedJob,
)

User = get_user_model()


class CareerPilotViewsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="candidate",
            password="test-password-123",
            email="candidate@example.com",
            first_name="Casey",
        )
        self.profile = CandidateProfile.objects.create(user=self.user)
        self.job = JobPosting.objects.create(
            source=JobPosting.Source.DEMO,
            external_id="sample-backend-role",
            fingerprint="sample-backend-role",
            company_name="Example Co",
            role_title="Backend Engineer",
            location="Remote · India",
            apply_url="https://example.com/role",
            sample_match_score=91,
        )
        self.client.force_login(self.user)

    def test_dashboard_and_profile_pages_render(self):
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("profile")).status_code, 200)

    def test_job_search_filters_by_title_and_location(self):
        response = self.client.get(
            reverse("jobs"),
            {"q": "backend", "arrangement": "remote"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Backend Engineer")

        response = self.client.get(reverse("jobs"), {"q": "designer"})
        self.assertNotContains(response, "Backend Engineer")

    def test_tracking_is_explicit_and_idempotent(self):
        url = reverse("track_job", args=(self.job.pk,))
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(
            JobApplication.objects.filter(user=self.user, job=self.job).count(),
            1,
        )
        self.assertEqual(
            JobApplication.objects.get(user=self.user, job=self.job).status,
            JobApplication.Status.INTERESTED,
        )
        self.assertContains(self.client.get(reverse("dashboard")), "In your tracker")

    def test_tracking_rejects_external_redirect_target(self):
        response = self.client.post(
            reverse("track_job", args=(self.job.pk,)),
            {"next": "https://attacker.example/"},
        )
        self.assertEqual(response["Location"], reverse("jobs"))

    def test_saved_roles_are_private_and_can_be_filtered(self):
        self.client.post(reverse("toggle_saved_job", args=(self.job.pk,)))
        self.assertTrue(SavedJob.objects.filter(user=self.user, job=self.job).exists())
        self.assertContains(
            self.client.get(reverse("jobs"), {"saved": "1"}),
            "Backend Engineer",
        )

        another_user = User.objects.create_user(
            username="other",
            password="other-password-123",
        )
        self.client.force_login(another_user)
        self.assertNotContains(
            self.client.get(reverse("jobs"), {"saved": "1"}),
            "Backend Engineer",
        )

    def test_status_update_accepts_only_known_values(self):
        application = JobApplication.objects.create(user=self.user, job=self.job)
        url = reverse("update_application_status", args=(application.pk,))

        self.client.post(url, {"status": "interviewing"})
        application.refresh_from_db()
        self.assertEqual(application.status, JobApplication.Status.INTERVIEWING)

        self.client.post(url, {"status": "submitted-automatically"})
        application.refresh_from_db()
        self.assertEqual(application.status, JobApplication.Status.INTERVIEWING)

    def test_user_cannot_update_another_users_application(self):
        application = JobApplication.objects.create(user=self.user, job=self.job)
        another_user = User.objects.create_user(
            username="other",
            password="other-password-123",
        )
        self.client.force_login(another_user)

        response = self.client.post(
            reverse("update_application_status", args=(application.pk,)),
            {"status": "closed"},
        )

        self.assertEqual(response.status_code, 404)
        application.refresh_from_db()
        self.assertEqual(application.status, JobApplication.Status.INTERESTED)

    def test_profile_changes_are_saved_to_authenticated_user(self):
        response = self.client.post(
            reverse("profile"),
            {
                "display_name": "Casey Candidate",
                "email": "casey@example.com",
                "headline": "Python developer",
                "location": "Bengaluru",
                "preferred_roles": "Backend Engineer",
                "skills": "Python, Django",
                "education": "",
                "projects": "",
                "experience": "",
                "remote_ok": "on",
            },
        )
        self.assertRedirects(response, reverse("profile"))
        self.user.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.user.get_full_name(), "Casey Candidate")
        self.assertEqual(self.profile.skills, "Python, Django")

    @patch("dashboard.views.run_discovery", new_callable=AsyncMock)
    def test_live_discovery_persists_results_for_explicit_tracking(self, run_discovery_mock):
        run_discovery_mock.return_value = DiscoveryOutput(
            status="success",
            meta=DiscoveryMeta(
                queries_executed=["Backend Engineer"],
                sources_used=["greenhouse"],
                raw_count=1,
                deduped_count=1,
                filtered_count=1,
            ),
            opportunities=[
                NormalizedOpportunity(
                    source="greenhouse",
                    external_id="gh_example_42",
                    company_name="Example Co",
                    role_title="Python Backend Engineer",
                    location="Remote · India",
                    description="Build Python services.",
                    apply_url="https://boards.greenhouse.io/example/jobs/42",
                    ats_platform="greenhouse",
                    pre_filter_score=0.9,
                )
            ],
        )
        response = self.client.post(
            reverse("discover"),
            {
                "preferred_roles": "Backend Engineer",
                "location": "India",
                "skills": "Python, Django",
                "remote_ok": "on",
                "max_results": 10,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Python Backend Engineer")
        discovered_job = JobPosting.objects.get(external_id="gh_example_42")
        self.assertEqual(
            JobMatch.objects.get(user=self.user, job=discovered_job).score,
            90,
        )
        self.assertFalse(JobApplication.objects.filter(user=self.user, job=discovered_job).exists())

        self.client.post(reverse("track_job", args=(discovered_job.pk,)))
        self.assertTrue(
            JobApplication.objects.filter(user=self.user, job=discovered_job).exists()
        )
        another_user = User.objects.create_user(
            username="other",
            password="other-password-123",
        )
        self.client.force_login(another_user)
        other_user_job = self.client.get(reverse("jobs")).context["jobs"].get(
            pk=discovered_job.pk
        )
        self.assertEqual(other_user_job.personalized_match_score, 0)

    def test_registration_creates_an_account_and_private_profile(self):
        self.client.logout()
        response = self.client.post(
            reverse("register"),
            {
                "username": "new-candidate",
                "email": "new@example.com",
                "password1": "CareerPilot-Safe-2026!",
                "password2": "CareerPilot-Safe-2026!",
            },
        )

        self.assertRedirects(response, reverse("profile"))
        user = User.objects.get(username="new-candidate")
        self.assertTrue(CandidateProfile.objects.filter(user=user).exists())
        self.assertTrue(
            self.client.session.get("_auth_user_id"),
        )

    def test_authenticated_pages_redirect_anonymous_visitors(self):
        self.client.logout()
        response = self.client.get(reverse("applications"))
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('applications')}",
        )

    def test_discovery_api_requires_authentication_and_json(self):
        self.client.logout()
        url = reverse("search_opportunities_api")
        response = self.client.post(url, data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 401)

        self.client.force_login(self.user)
        response = self.client.post(url, {"preferred_roles": "Backend Engineer"})
        self.assertEqual(response.status_code, 415)

    @patch("dashboard.views.run_discovery", new_callable=AsyncMock)
    def test_discovery_api_validates_input_and_returns_contract(self, run_discovery_mock):
        run_discovery_mock.return_value = DiscoveryOutput(
            status="success",
            meta=DiscoveryMeta(
                queries_executed=["Backend Engineer"],
                sources_used=["greenhouse"],
            ),
        )
        response = self.client.post(
            reverse("search_opportunities_api"),
            data=json.dumps(
                {
                    "candidate_profile": {"name": "Casey", "skills": ["Python"]},
                    "preferred_roles": ["Backend Engineer"],
                    "location": "India",
                    "remote_ok": True,
                    "max_results": 10,
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["agent_name"], "opportunity_discovery")
        self.assertEqual(response.json()["status"], "success")

        invalid_response = self.client.post(
            reverse("search_opportunities_api"),
            data=json.dumps(
                {
                    "candidate_profile": {"name": "Casey"},
                    "max_results": 101,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(invalid_response.status_code, 400)
