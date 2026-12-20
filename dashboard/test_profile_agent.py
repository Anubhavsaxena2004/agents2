import asyncio
import json
import tempfile

import httpx
import pymupdf
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from ai_engine.agents.profile_agent import profile_node, run_profile_extraction
from ai_engine.schemas.profile import ProfileInput
from ai_engine.services.profile.heuristic_parser import heuristic_extract_profile
from ai_engine.services.profile.llm_parser import (
    GeminiProfileExtractor,
    OpenAIProfileExtractor,
)
from ai_engine.services.profile.pdf_extractor import (
    PDFExtractionError,
    extract_text_from_pdf,
)
from dashboard.models import CandidateProfile, Resume

User = get_user_model()


def build_pdf_bytes(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontsize=11)
        y += 18
    data = doc.tobytes()
    doc.close()
    return data


SAMPLE_RESUME_LINES = [
    "Hardik Sharma",
    "hardik@example.com | +91 9876543210",
    "Education",
    "BBA in Computer Applications, 2026",
    "Skills",
    "Python, Django, React, PostgreSQL",
    "Projects",
    "DoctorQueue - Clinic appointment scheduling platform",
    "CareerPilot - AI career execution workspace",
    "Experience",
    "Software Engineering Intern at Acme Labs",
]


class ProfileAgentUnitTests(SimpleTestCase):
    def test_pymupdf_extracts_text_and_page_count(self):
        pdf_bytes = build_pdf_bytes(SAMPLE_RESUME_LINES)
        text, page_count = extract_text_from_pdf(pdf_bytes=pdf_bytes)

        self.assertEqual(page_count, 1)
        self.assertIn("Hardik Sharma", text)
        self.assertIn("DoctorQueue", text)

    def test_non_pdf_bytes_are_rejected(self):
        with self.assertRaises(PDFExtractionError):
            extract_text_from_pdf(pdf_bytes=b"not a pdf")

    def test_heuristic_parser_extracts_structured_fields(self):
        extracted = heuristic_extract_profile("\n".join(SAMPLE_RESUME_LINES))

        self.assertEqual(extracted.name, "Hardik Sharma")
        self.assertEqual(extracted.email, "hardik@example.com")
        self.assertIn("9876543210", extracted.phone)
        self.assertIn("Python", extracted.skills)
        self.assertIn("Django", extracted.skills)
        self.assertIn("BBA", extracted.education)
        self.assertEqual(len(extracted.projects), 2)
        self.assertEqual(extracted.experience, ["Software Engineering Intern at Acme Labs"])

    def test_gemini_extractor_parses_structured_json(self):
        def handler(request):
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "name": "Hardik Sharma",
                                                "email": "hardik@example.com",
                                                "phone": "+91 9876543210",
                                                "headline": "Full-stack Python & React student",
                                                "location": "India",
                                                "preferred_roles": ["Backend Engineer"],
                                                "skills": ["Python", "Django", "React"],
                                                "education": "BBA",
                                                "projects": ["DoctorQueue", "CareerPilot"],
                                                "experience": [],
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )

        pdf_bytes = build_pdf_bytes(SAMPLE_RESUME_LINES)
        result = asyncio.run(
            run_profile_extraction(
                ProfileInput(pdf_bytes=pdf_bytes),
                extractors=[GeminiProfileExtractor(api_key="test-key")],
                transport=httpx.MockTransport(handler),
            )
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.meta.extraction_method, "gemini")
        self.assertEqual(result.profile.name, "Hardik Sharma")
        self.assertEqual(result.profile.projects, ["DoctorQueue", "CareerPilot"])

    def test_llm_failure_falls_back_gracefully_to_heuristic_parser(self):
        pdf_bytes = build_pdf_bytes(SAMPLE_RESUME_LINES)
        result = asyncio.run(
            run_profile_extraction(
                ProfileInput(pdf_bytes=pdf_bytes),
                extractors=[OpenAIProfileExtractor(api_key="test-key")],
                transport=httpx.MockTransport(lambda req: httpx.Response(503, request=req)),
            )
        )

        self.assertEqual(result.status, "partial_success")
        self.assertEqual(result.meta.extraction_method, "heuristic")
        self.assertEqual(result.profile.email, "hardik@example.com")
        self.assertTrue(result.meta.warnings)

    def test_profile_node_returns_langgraph_state(self):
        state = asyncio.run(profile_node({"raw_text": "\n".join(SAMPLE_RESUME_LINES)}))

        self.assertEqual(state["profile_status"], "success")
        self.assertEqual(state["candidate_profile"]["name"], "Hardik Sharma")
        self.assertIn("Python", state["candidate_profile"]["skills"])


class ProfileAgentDjangoTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="student",
            password="test-password-123",
            email="initial@example.com",
        )
        self.profile = CandidateProfile.objects.create(user=self.user)
        self.client.force_login(self.user)

    def test_resume_upload_view_parses_pdf_and_updates_editable_profile(self):
        with tempfile.TemporaryDirectory() as media_dir:
            with override_settings(MEDIA_ROOT=media_dir):
                pdf_file = SimpleUploadedFile(
                    "hardik_resume.pdf",
                    build_pdf_bytes(SAMPLE_RESUME_LINES),
                    content_type="application/pdf",
                )
                response = self.client.post(
                    reverse("upload_resume"),
                    {"resume_file": pdf_file, "overwrite_existing": "on"},
                )

                self.assertRedirects(response, reverse("profile"))
                self.user.refresh_from_db()
                self.profile.refresh_from_db()
                self.assertEqual(self.user.get_full_name(), "Hardik Sharma")
                self.assertEqual(self.user.email, "hardik@example.com")
                self.assertIn("Django", self.profile.skills)
                self.assertIn("DoctorQueue", self.profile.projects)
                self.assertEqual(Resume.objects.filter(user=self.user).count(), 1)
                self.assertContains(self.client.get(reverse("profile")), "hardik_resume.pdf")

    def test_resume_upload_rejects_non_pdf_file(self):
        bad_file = SimpleUploadedFile("notes.txt", b"hello world", content_type="text/plain")
        response = self.client.post(reverse("upload_resume"), {"resume_file": bad_file})

        self.assertRedirects(response, reverse("profile"))
        self.assertEqual(Resume.objects.filter(user=self.user).count(), 0)

    def test_profile_and_resume_apis_enforce_auth_and_update_profile(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("profile_detail_api")).status_code, 401)
        self.assertEqual(self.client.post(reverse("resume_upload_api")).status_code, 401)

        self.client.force_login(self.user)
        with tempfile.TemporaryDirectory() as media_dir:
            with override_settings(MEDIA_ROOT=media_dir):
                pdf_file = SimpleUploadedFile(
                    "api_resume.pdf",
                    build_pdf_bytes(SAMPLE_RESUME_LINES),
                    content_type="application/pdf",
                )
                upload_resp = self.client.post(
                    reverse("resume_upload_api"),
                    {"file": pdf_file},
                )
                self.assertEqual(upload_resp.status_code, 200)
                upload_data = upload_resp.json()
                self.assertEqual(upload_data["agent_name"], "candidate_profile")
                self.assertEqual(upload_data["profile"]["name"], "Hardik Sharma")

        update_resp = self.client.put(
            reverse("profile_update_api"),
            data=json.dumps(
                {
                    "name": "Hardik S.",
                    "skills": ["Python", "Django", "FastAPI"],
                    "location": "Bengaluru",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(update_resp.status_code, 200)
        self.assertEqual(update_resp.json()["profile"]["location"], "Bengaluru")

        detail_resp = self.client.get(reverse("profile_detail_api"))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertEqual(detail_resp.json()["profile"]["skills"], ["Python", "Django", "FastAPI"])
        self.assertEqual(len(detail_resp.json()["resumes"]), 1)
