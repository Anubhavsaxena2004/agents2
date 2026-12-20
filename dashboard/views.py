import asyncio
import json

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db.models import F, FloatField, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from pydantic import ValidationError

from ai_engine.agents.discovery_agent import run_discovery
from ai_engine.agents.profile_agent import run_profile_extraction
from ai_engine.schemas.discovery import CandidateProfile as DiscoveryProfile
from ai_engine.schemas.discovery import DiscoveryInput
from ai_engine.schemas.profile import ExtractedCandidateProfile, ProfileInput
from dashboard.forms import (
    DiscoveryForm,
    ProfileForm,
    RegistrationForm,
    ResumeUploadForm,
    split_entries,
)
from dashboard.models import (
    CandidateProfile,
    JobApplication,
    JobMatch,
    JobPosting,
    Resume,
    SavedJob,
)


def _candidate_profile(user):
    profile, _ = CandidateProfile.objects.get_or_create(
        user=user,
        defaults={"location": "India"},
    )
    return profile


def _common_context(request, active_page):
    applications = JobApplication.objects.filter(user=request.user)
    return {
        "active_page": active_page,
        "profile": _candidate_profile(request.user),
        "application_count": applications.count(),
        "saved_ids": set(
            SavedJob.objects.filter(user=request.user).values_list("job_id", flat=True)
        ),
        "tracked_ids": set(applications.values_list("job_id", flat=True)),
    }


def _safe_return_to(request, fallback):
    destination = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(
        destination,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(destination)
    return redirect(fallback)


def _ranked_jobs(user, queryset=None):
    user_score = JobMatch.objects.filter(
        user=user,
        job_id=OuterRef("pk"),
    ).values("score")[:1]
    return (
        (queryset if queryset is not None else JobPosting.objects.all())
        .annotate(
            personalized_match_score=Coalesce(
                Subquery(user_score, output_field=FloatField()),
                F("sample_match_score"),
                output_field=FloatField(),
            )
        )
        .order_by("-personalized_match_score", "-posted_at", "role_title")
    )


@login_required
def dashboard(request):
    context = _common_context(request, "overview")
    profile = context["profile"]
    context.update(
        {
            "job_count": JobPosting.objects.count(),
            "saved_count": SavedJob.objects.filter(user=request.user).count(),
            "interview_count": JobApplication.objects.filter(
                user=request.user,
                status=JobApplication.Status.INTERVIEWING,
            ).count(),
            "profile_strength": _profile_strength(profile, request.user),
            "recommended_jobs": _ranked_jobs(request.user)[:3],
            "recent_applications": JobApplication.objects.filter(
                user=request.user
            ).select_related("job")[:4],
        }
    )
    return render(request, "dashboard/home.html", context)


@login_required
def jobs(request):
    context = _common_context(request, "jobs")
    query = request.GET.get("q", "").strip()
    arrangement = request.GET.get("arrangement", "all")
    saved_only = request.GET.get("saved") == "1"
    job_list = _ranked_jobs(request.user)

    if query:
        job_list = job_list.filter(
            Q(role_title__icontains=query)
            | Q(company_name__icontains=query)
            | Q(location__icontains=query)
            | Q(description__icontains=query)
        )
    if arrangement == "remote":
        job_list = job_list.filter(location__icontains="remote")
    elif arrangement == "onsite":
        job_list = job_list.exclude(location__icontains="remote")
    if saved_only:
        job_list = job_list.filter(saves__user=request.user)

    context.update(
        {
            "jobs": job_list.distinct(),
            "query": query,
            "arrangement": arrangement,
            "saved_only": saved_only,
        }
    )
    return render(request, "dashboard/jobs.html", context)


@login_required
@require_POST
def toggle_saved_job(request, job_id):
    job = get_object_or_404(JobPosting, pk=job_id)
    saved_job, created = SavedJob.objects.get_or_create(user=request.user, job=job)
    if not created:
        saved_job.delete()
        messages.success(request, "Role removed from your saved list.")
    else:
        messages.success(request, "Role saved for later.")
    return _safe_return_to(request, "jobs")


@login_required
@require_POST
def track_job(request, job_id):
    job = get_object_or_404(JobPosting, pk=job_id)
    _, created = JobApplication.objects.get_or_create(user=request.user, job=job)
    if created:
        messages.success(request, "Role added to your tracker. Nothing was submitted.")
    else:
        messages.info(request, "This role is already in your tracker.")
    return _safe_return_to(request, "jobs")


@login_required
def applications(request):
    context = _common_context(request, "applications")
    context["applications"] = JobApplication.objects.filter(
        user=request.user
    ).select_related("job")
    context["status_choices"] = JobApplication.Status.choices
    return render(request, "dashboard/applications.html", context)


@login_required
@require_POST
def update_application_status(request, application_id):
    application = get_object_or_404(
        JobApplication,
        pk=application_id,
        user=request.user,
    )
    new_status = request.POST.get("status", "")
    valid_statuses = {value for value, _ in JobApplication.Status.choices}
    if new_status not in valid_statuses:
        messages.error(request, "Choose a valid application status.")
    else:
        application.status = new_status
        application.save(update_fields=("status", "updated_at"))
        messages.success(request, "Application status updated.")
    return redirect("applications")


@login_required
def profile(request):
    current_profile = _candidate_profile(request.user)
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=current_profile, user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Your profile has been saved.")
            return redirect("profile")
    else:
        form = ProfileForm(instance=current_profile, user=request.user)

    context = _common_context(request, "profile")
    context.update(
        {
            "form": form,
            "resume_form": ResumeUploadForm(),
            "resumes": Resume.objects.filter(user=request.user)[:5],
            "profile_strength": _profile_strength(current_profile, request.user),
        }
    )
    return render(request, "dashboard/profile.html", context)


def _apply_extracted_profile(user, current_profile, extracted: ExtractedCandidateProfile, overwrite=True):
    user_fields = []
    if extracted.name and (overwrite or not user.get_full_name().strip()):
        first_name, _, last_name = extracted.name.strip().partition(" ")
        user.first_name = first_name[:150]
        user.last_name = last_name[:150]
        user_fields.extend(["first_name", "last_name"])
    if extracted.email and (overwrite or not user.email.strip()):
        user.email = extracted.email.strip()
        user_fields.append("email")
    if user_fields:
        user.save(update_fields=tuple(dict.fromkeys(user_fields)))

    field_updates = {
        "phone": extracted.phone[:40],
        "headline": extracted.headline[:180],
        "location": extracted.location[:120],
        "preferred_roles": ", ".join(extracted.preferred_roles),
        "skills": ", ".join(extracted.skills),
        "education": extracted.education,
        "projects": "\n".join(extracted.projects),
        "experience": "\n".join(extracted.experience),
    }
    changed = False
    for attr, value in field_updates.items():
        if value and (overwrite or not getattr(current_profile, attr, "").strip()):
            setattr(current_profile, attr, value)
            changed = True
    if changed:
        current_profile.save()


def _serialize_profile(user, current_profile):
    return {
        "name": user.get_full_name() or user.username,
        "username": user.username,
        "email": user.email,
        "phone": current_profile.phone,
        "headline": current_profile.headline,
        "location": current_profile.location,
        "preferred_roles": split_entries(current_profile.preferred_roles),
        "skills": split_entries(current_profile.skills),
        "education": current_profile.education,
        "projects": split_entries(current_profile.projects),
        "experience": split_entries(current_profile.experience),
        "remote_ok": current_profile.remote_ok,
        "profile_strength": _profile_strength(current_profile, user),
    }


def _process_resume_upload(user, uploaded_file, apply_to_profile=True, overwrite=True):
    pdf_bytes = uploaded_file.read()
    uploaded_file.seek(0)
    result = asyncio.run(
        run_profile_extraction(ProfileInput(pdf_bytes=pdf_bytes, filename=uploaded_file.name))
    )
    if result.status == "failed":
        return None, result

    resume = Resume.objects.create(
        user=user,
        file=uploaded_file,
        original_filename=uploaded_file.name[:255],
        extracted_text=result.extracted_text,
        parsed_data=result.profile.model_dump(mode="json"),
        extraction_method=result.meta.extraction_method,
    )
    if apply_to_profile:
        current_profile = _candidate_profile(user)
        _apply_extracted_profile(user, current_profile, result.profile, overwrite=overwrite)
    return resume, result


@login_required
@require_POST
def upload_resume(request):
    form = ResumeUploadForm(request.POST, request.FILES)
    if not form.is_valid():
        error_text = " ".join(
            err for errors in form.errors.values() for err in errors
        )
        messages.error(request, error_text or "Please choose a valid PDF resume.")
        return redirect("profile")

    uploaded = form.cleaned_data["resume_file"]
    overwrite = form.cleaned_data.get("overwrite_existing", True)
    resume, result = _process_resume_upload(
        request.user,
        uploaded,
        apply_to_profile=True,
        overwrite=overwrite,
    )
    if resume is None:
        warning = result.meta.warnings[0] if result.meta.warnings else "Could not extract text from PDF."
        messages.error(request, warning)
        return redirect("profile")

    if result.status == "partial_success" and result.meta.warnings:
        messages.warning(
            request,
            f"Resume parsed with built-in extractor ({result.meta.warnings[0]}). Review and save any edits below.",
        )
    else:
        messages.success(
            request,
            f"Resume parsed via {result.meta.extraction_method}. Review and save any edits below.",
        )
    return redirect("profile")


@require_POST
def resume_upload_api(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication required."}, status=401)
    uploaded = request.FILES.get("file") or request.FILES.get("resume_file")
    if uploaded is None:
        return JsonResponse({"error": "Upload a PDF file using form field 'file'."}, status=400)

    form = ResumeUploadForm(
        data={"overwrite_existing": request.POST.get("overwrite", "true")},
        files={"resume_file": uploaded},
    )
    if not form.is_valid():
        return JsonResponse(
            {"error": "Invalid resume file.", "details": form.errors},
            status=400,
        )

    apply_flag = request.POST.get("apply", "true").lower() != "false"
    overwrite_flag = request.POST.get("overwrite", "true").lower() != "false"
    resume, result = _process_resume_upload(
        request.user,
        form.cleaned_data["resume_file"],
        apply_to_profile=apply_flag,
        overwrite=overwrite_flag,
    )
    if resume is None:
        return JsonResponse(
            {
                "agent_name": result.agent_name,
                "status": result.status,
                "error": result.meta.warnings[0] if result.meta.warnings else "PDF extraction failed.",
                "meta": result.meta.model_dump(mode="json"),
            },
            status=422,
        )
    return JsonResponse(
        {
            "agent_name": result.agent_name,
            "status": result.status,
            "resume_id": resume.pk,
            "filename": resume.original_filename,
            "profile": result.profile.model_dump(mode="json"),
            "meta": result.meta.model_dump(mode="json"),
        },
        status=200,
    )


@require_GET
def profile_detail_api(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication required."}, status=401)
    current_profile = _candidate_profile(request.user)
    resumes = [
        {
            "id": r.pk,
            "filename": r.original_filename,
            "extraction_method": r.extraction_method,
            "created_at": r.created_at.isoformat(),
        }
        for r in Resume.objects.filter(user=request.user)[:10]
    ]
    return JsonResponse(
        {
            "profile": _serialize_profile(request.user, current_profile),
            "resumes": resumes,
        }
    )


@require_http_methods(["PUT"])
def profile_update_api(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication required."}, status=401)
    if request.content_type != "application/json":
        return JsonResponse({"error": "Content-Type must be application/json."}, status=415)
    if len(request.body) > 65536:
        return JsonResponse({"error": "Request body is too large."}, status=413)
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "JSON body must be an object."}, status=400)

    current_profile = _candidate_profile(request.user)
    try:
        extracted = ExtractedCandidateProfile.model_validate(payload)
    except ValidationError as exc:
        details = [
            {
                "field": ".".join(str(part) for part in err["loc"]),
                "message": err["msg"],
                "type": err["type"],
            }
            for err in exc.errors(include_input=False)
        ]
        return JsonResponse({"error": "Invalid profile payload.", "details": details}, status=400)

    _apply_extracted_profile(request.user, current_profile, extracted, overwrite=True)
    if "remote_ok" in payload and isinstance(payload["remote_ok"], bool):
        current_profile.remote_ok = payload["remote_ok"]
        current_profile.save(update_fields=("remote_ok", "updated_at"))
    current_profile.refresh_from_db()
    return JsonResponse({"profile": _serialize_profile(request.user, current_profile)})


@login_required
def discover(request):
    profile = _candidate_profile(request.user)
    defaults = {
        "preferred_roles": profile.preferred_roles,
        "location": profile.location,
        "skills": profile.skills,
        "remote_ok": profile.remote_ok,
        "max_results": 10,
    }
    form = DiscoveryForm(request.POST or None, initial=defaults)
    opportunities = []
    meta = None

    if request.method == "POST" and form.is_valid():
        cleaned = form.cleaned_data
        discovery_request = DiscoveryInput(
            candidate_profile=DiscoveryProfile(
                name=request.user.get_full_name() or request.user.username,
                skills=split_entries(cleaned["skills"]),
                education=profile.education,
                projects=split_entries(profile.projects),
                experience=split_entries(profile.experience),
            ),
            preferred_roles=split_entries(cleaned["preferred_roles"]),
            location=cleaned["location"],
            remote_ok=cleaned["remote_ok"],
            max_results=cleaned["max_results"],
        )
        result = asyncio.run(run_discovery(discovery_request))
        meta = result.meta
        for opportunity in result.opportunities:
            job, _ = JobPosting.objects.update_or_create(
                source=opportunity.source,
                external_id=opportunity.external_id,
                defaults={
                    "fingerprint": opportunity.fingerprint,
                    "company_name": opportunity.company_name,
                    "company_website": opportunity.company_website or "",
                    "role_title": opportunity.role_title,
                    "location": opportunity.location,
                    "job_type": opportunity.job_type,
                    "description": opportunity.description,
                    "requirements": opportunity.requirements,
                    "apply_url": opportunity.apply_url,
                    "ats_platform": opportunity.ats_platform,
                    "posted_at": opportunity.posted_at,
                },
            )
            JobMatch.objects.update_or_create(
                user=request.user,
                job=job,
                defaults={"score": opportunity.pre_filter_score * 100},
            )
            job.personalized_match_score = opportunity.pre_filter_score * 100
            opportunities.append(job)

        if result.status == "failed":
            messages.error(request, "Job providers could not be reached. Please try again.")
        elif result.status == "partial_success":
            messages.warning(
                request,
                "Some job providers were unavailable; showing the results that were found.",
            )
        elif not opportunities:
            messages.info(
                request,
                "No matching live roles found. Try broader job titles or another location.",
            )
        else:
            messages.success(request, f"Found {len(opportunities)} opportunities.")

    context = _common_context(request, "discover")
    context.update({"form": form, "opportunities": opportunities, "meta": meta})
    return render(request, "dashboard/discover.html", context)


@require_POST
def search_opportunities_api(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication required."}, status=401)
    if request.content_type != "application/json":
        return JsonResponse(
            {"error": "Content-Type must be application/json."},
            status=415,
        )
    if len(request.body) > 65536:
        return JsonResponse({"error": "Request body is too large."}, status=413)

    try:
        discovery_request = DiscoveryInput.model_validate_json(request.body)
    except ValidationError as exc:
        details = [
            {
                "field": ".".join(str(part) for part in error["loc"]),
                "message": error["msg"],
                "type": error["type"],
            }
            for error in exc.errors(include_input=False)
        ]
        return JsonResponse(
            {"error": "Invalid discovery request.", "details": details},
            status=400,
        )

    result = asyncio.run(run_discovery(discovery_request))
    status_code = 502 if result.status == "failed" else 200
    return JsonResponse(result.model_dump(mode="json"), status=status_code)


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        CandidateProfile.objects.create(user=user)
        login(request, user)
        messages.success(request, "Welcome to CareerPilot. Tell us what you’re looking for.")
        return redirect("profile")
    return render(request, "registration/register.html", {"form": form})


def _profile_strength(profile, user):
    fields = (
        user.get_full_name(),
        user.email,
        profile.headline,
        profile.location,
        profile.preferred_roles,
        profile.skills,
    )
    completed = sum(bool(value.strip()) for value in fields)
    return round(completed / len(fields) * 100)
