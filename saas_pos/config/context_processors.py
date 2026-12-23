from django.conf import settings


def branding(request):
    return {"BRAND_NAME": settings.BRAND_NAME, "DEMO_MODE": settings.DEMO_MODE,
            "DEMO_ADMIN_LOGIN": settings.DEMO_ADMIN_LOGIN}
