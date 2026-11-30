from django.shortcuts import render
from .models import AboutPageContent, TeamMember


def about_view(request):
    about_settings = AboutPageContent.objects.first()
    team_members = TeamMember.objects.filter(is_active=True)

    # Default coordinates centered on Vang Vieng town if no DB record exists yet
    lat = float(about_settings.latitude) if about_settings else 18.9235
    lon = float(about_settings.longitude) if about_settings else 102.4485

    context = {
        "about": about_settings,
        "team_members": team_members,
        "map_bbox": f"{lon - 0.0135:.4f},{lat - 0.0115:.4f},{lon + 0.0135:.4f},{lat + 0.0115:.4f}",
        "map_marker": f"{lat:.6f},{lon:.6f}",
    }
    return render(request, "about.html", context)