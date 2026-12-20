import re

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from dashboard.models import CandidateProfile

User = get_user_model()


class RegistrationForm(UserCreationForm):
    email = forms.EmailField()

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")


class ProfileForm(forms.ModelForm):
    display_name = forms.CharField(max_length=150, label="Full name")
    email = forms.EmailField()

    class Meta:
        model = CandidateProfile
        fields = (
            "headline",
            "location",
            "preferred_roles",
            "skills",
            "education",
            "projects",
            "experience",
            "remote_ok",
        )
        widgets = {
            "headline": forms.Textarea(attrs={"rows": 3}),
            "preferred_roles": forms.Textarea(attrs={"rows": 2}),
            "skills": forms.Textarea(attrs={"rows": 3}),
            "education": forms.Textarea(attrs={"rows": 2}),
            "projects": forms.Textarea(attrs={"rows": 3}),
            "experience": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["display_name"].initial = user.get_full_name()
        self.fields["email"].initial = user.email

    def save(self, commit=True):
        profile = super().save(commit=False)
        full_name = self.cleaned_data["display_name"].strip()
        first_name, _, last_name = full_name.partition(" ")
        self.user.first_name = first_name
        self.user.last_name = last_name
        self.user.email = self.cleaned_data["email"].strip()
        if commit:
            self.user.save(update_fields=("first_name", "last_name", "email"))
            profile.save()
        return profile


class DiscoveryForm(forms.Form):
    preferred_roles = forms.CharField(
        label="Roles you want",
        help_text="Separate roles with commas.",
        max_length=400,
    )
    location = forms.CharField(max_length=120, initial="India")
    skills = forms.CharField(
        label="Your skills",
        help_text="Separate skills with commas.",
        max_length=1000,
    )
    remote_ok = forms.BooleanField(required=False, initial=True, label="Include remote roles")
    max_results = forms.IntegerField(min_value=1, max_value=50, initial=10)


def split_entries(value):
    return [
        item.strip()
        for item in re.split(r"[,;\n]+", value)
        if item.strip()
    ]
