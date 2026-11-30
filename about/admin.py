from django.contrib import admin
from .models import AboutPageContent, TeamMember


@admin.register(AboutPageContent)
class AboutPageContentAdmin(admin.ModelAdmin):
    list_display = ("office_address", "whatsapp_display", "opening_hours", "updated_at")

    def has_add_permission(self, request):
        # Keep a single configuration record in admin
        if AboutPageContent.objects.exists():
            return False
        return super().has_add_permission(request)


@admin.register(TeamMember)
class TeamMemberAdmin(admin.ModelAdmin):
    list_display = ("name", "role", "languages", "display_order", "is_active")
    list_editable = ("display_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "role", "languages")