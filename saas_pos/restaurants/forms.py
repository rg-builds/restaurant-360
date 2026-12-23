from django import forms
from django.contrib.auth.forms import UserCreationForm

from accounts.models import User

from .models import AddOnGroup, AddOnOption, Category, MenuItem, Restaurant, Table


class StyledFormMixin:
    """Applies the design-system classes to every widget."""

    def apply_styles(self):
        for name, field in self.fields.items():
            w = field.widget
            if isinstance(w, (forms.CheckboxSelectMultiple, forms.RadioSelect)):
                continue
            if isinstance(w, forms.CheckboxInput):
                css = "checkbox"
            elif isinstance(w, forms.ClearableFileInput) or isinstance(w, forms.FileInput):
                css = "input-file"
            elif isinstance(w, forms.Select):
                css = "select"
            elif isinstance(w, forms.Textarea):
                css = "textarea"
            else:
                css = "input"
            w.attrs["class"] = css
            if field.required and not isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("required", True)


# --- 1. RESTAURANT SETTINGS FORM ---
class RestaurantForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Restaurant
        fields = [
            "name", "address", "phone", "logo",
            "upi_id", "payment_qr", "razorpay_key_id", "razorpay_key_secret",
            "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Spice Route Kitchen", "autocomplete": "organization"}),
            "address": forms.Textarea(attrs={"rows": 2, "placeholder": "Street, area, city"}),
            "phone": forms.TextInput(attrs={"placeholder": "Contact number", "inputmode": "tel"}),
            "upi_id": forms.TextInput(attrs={"placeholder": "yourname@upi", "autocapitalize": "off"}),
            "razorpay_key_id": forms.TextInput(attrs={"placeholder": "rzp_live_...", "autocomplete": "off"}),
            "razorpay_key_secret": forms.PasswordInput(render_value=True, attrs={"autocomplete": "new-password"}),
        }
        labels = {
            "upi_id": "UPI ID",
            "payment_qr": "Static payment QR (optional)",
            "razorpay_key_id": "Razorpay key ID",
            "razorpay_key_secret": "Razorpay key secret",
            "is_active": "Accepting orders",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.apply_styles()


class PlatformRestaurantForm(StyledFormMixin, forms.Form):
    """Super admin onboarding: creates the restaurant and its owner login in one step."""

    name = forms.CharField(max_length=100, label="Restaurant name")
    address = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))
    phone = forms.CharField(required=False, max_length=15)
    owner_first_name = forms.CharField(max_length=30, label="Owner first name")
    owner_last_name = forms.CharField(max_length=30, required=False, label="Owner last name")
    owner_email = forms.EmailField(required=False, label="Owner email")
    owner_username = forms.CharField(max_length=150, label="Owner login username")
    owner_password = forms.CharField(
        min_length=8, label="Temporary password", widget=forms.PasswordInput(render_value=True)
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.apply_styles()

    def clean_owner_username(self):
        u = self.cleaned_data["owner_username"].strip()
        if User.objects.filter(username__iexact=u).exists():
            raise forms.ValidationError("That username is taken.")
        return u


# --- 2. CATEGORY FORM ---
class CategoryForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "image"]
        widgets = {"name": forms.TextInput(attrs={"placeholder": "New category, e.g. Starters"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.apply_styles()


# --- 3. ADD-ON GROUPS & OPTIONS ---
class AddOnGroupForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = AddOnGroup
        fields = ["name", "is_required", "is_multiple"]
        widgets = {"name": forms.TextInput(attrs={"placeholder": "e.g. Spice level, Size, Extras"})}
        labels = {"is_required": "Guest must choose", "is_multiple": "Allow several choices"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.apply_styles()


class AddOnOptionForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = AddOnOption
        fields = ["name", "price"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.apply_styles()


# --- 4. MENU ITEM FORM (With Addons) ---
class MenuItemForm(StyledFormMixin, forms.ModelForm):
    addon_groups = forms.ModelMultipleChoiceField(
        queryset=AddOnGroup.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="Customizations",
    )

    class Meta:
        model = MenuItem
        fields = ["category", "name", "description", "price", "image", "is_veg", "is_available", "preparation_time", "addon_groups"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Paneer Tikka"}),
            "description": forms.Textarea(attrs={"rows": 2, "placeholder": "One or two lines guests will read"}),
            "price": forms.NumberInput(attrs={"inputmode": "decimal", "min": "0", "step": "1"}),
            "preparation_time": forms.NumberInput(attrs={"inputmode": "numeric", "min": "1"}),
            "image": forms.ClearableFileInput(attrs={"accept": "image/*", "data-preview": "item-preview"}),
        }
        labels = {
            "price": "Price (₹)",
            "preparation_time": "Prep time (min)",
            "is_veg": "Vegetarian",
            "is_available": "Available today",
            "image": "Photo",
        }

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        restaurant = None
        if hasattr(user, "owned_restaurant"):
            restaurant = user.owned_restaurant
        elif user.restaurant:
            restaurant = user.restaurant
        if restaurant:
            self.fields["category"].queryset = Category.objects.filter(restaurant=restaurant)
            self.fields["addon_groups"].queryset = AddOnGroup.objects.filter(restaurant=restaurant)
        else:
            self.fields["category"].queryset = Category.objects.none()
            self.fields["addon_groups"].queryset = AddOnGroup.objects.none()
        self.fields["category"].empty_label = "Choose a category"
        self.apply_styles()


# --- 5. TABLE FORM ---
class TableForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Table
        fields = ["table_number"]
        widgets = {"table_number": forms.TextInput(attrs={"placeholder": "e.g. T11 or Patio 2"})}
        labels = {"table_number": "Table name"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.apply_styles()


# --- 6. STAFF CREATION FORM ---
class StaffCreationForm(StyledFormMixin, UserCreationForm):
    STAFF_ROLES = (
        ("WAITER", "Waiter / Billing"),
        ("KITCHEN", "Kitchen"),
        ("MANAGER", "Manager"),
    )

    role = forms.ChoiceField(choices=STAFF_ROLES, widget=forms.RadioSelect(attrs={"class": "sr-only"}))
    first_name = forms.CharField(max_length=30, required=True)
    last_name = forms.CharField(max_length=30, required=False)
    phone_number = forms.CharField(max_length=15, required=False, widget=forms.TextInput(attrs={"inputmode": "tel"}))

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("first_name", "last_name", "role", "username", "phone_number")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].help_text = "They'll use this to log in."
        self.fields["username"].widget.attrs.update({"autocapitalize": "off", "autocomplete": "off"})
        self.fields["password1"].help_text = "At least 8 characters."
        self.fields["role"].initial = "WAITER"
        self.apply_styles()
