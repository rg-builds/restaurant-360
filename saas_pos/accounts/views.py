from django.contrib import messages
from django.contrib.auth import login
from django.shortcuts import redirect, render

from restaurants.models import Restaurant

from .forms import RestaurantSignupForm


def signup_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.method == "POST":
        form = RestaurantSignupForm(request.POST, request.FILES)
        if form.is_valid():
            user = form.save()
            Restaurant.objects.create(
                owner=user,
                name=form.cleaned_data["restaurant_name"],
                phone=user.phone_number or "",
            )
            login(request, user)
            messages.success(request, "Welcome aboard! Let's get your restaurant ready.")
            return redirect("dashboard")
    else:
        form = RestaurantSignupForm()
    return render(request, "registration/signup.html", {"form": form})
