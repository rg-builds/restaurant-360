from django import forms
from django.contrib.auth.forms import UserCreationForm

from restaurants.forms import StyledFormMixin

from .models import User


class RestaurantSignupForm(StyledFormMixin, UserCreationForm):
    """Self-serve signup: creates the owner account and their restaurant."""

    restaurant_name = forms.CharField(
        max_length=100, label="Restaurant name",
        widget=forms.TextInput(attrs={"placeholder": "e.g. Spice Route Kitchen", "autocomplete": "organization"}),
    )
    role = forms.CharField(widget=forms.HiddenInput, initial="RESTAURANT_ADMIN", required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("restaurant_name", "first_name", "last_name", "email", "phone_number", "username", "role")
        labels = {"first_name": "Your first name", "last_name": "Last name", "phone_number": "Mobile number"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["email"].required = True
        self.fields["username"].help_text = "You'll log in with this."
        self.fields["password1"].help_text = "At least 8 characters, not too common."
        self.fields["phone_number"].widget.attrs.update({"inputmode": "tel", "autocomplete": "tel"})
        self.fields["email"].widget.attrs.update({"autocomplete": "email"})
        self.fields["username"].widget.attrs.update({"autocapitalize": "off", "autocomplete": "username"})
        self.apply_styles()

    def clean_role(self):
        return "RESTAURANT_ADMIN"

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = "RESTAURANT_ADMIN"
        user.is_active = True
        if commit:
            user.save()
        return user
