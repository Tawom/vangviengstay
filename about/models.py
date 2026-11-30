from django.db import models
from django.utils.translation import gettext_lazy as _


class AboutPageContent(models.Model):
    """Editable site settings & story details for the About Us page."""
    office_address = models.CharField(
        _("Office Address"),
        max_length=255,
        default="Central Vang Vieng, Vientiane Province, Laos",
    )
    opening_hours = models.CharField(
        _("Opening Hours"),
        max_length=120,
        default="Daily: 07:00 – 21:00 (ICT / UTC+7)",
    )
    whatsapp_number = models.CharField(
        _("WhatsApp Number (digits only with country code)"),
        max_length=20,
        default="8562097925169",
        help_text=_("Example: 8562097925169 (no + or spaces)"),
    )
    whatsapp_display = models.CharField(
        _("WhatsApp Display Text"),
        max_length=30,
        default="+856 20 9792 5169",
    )
    latitude = models.DecimalField(
        _("Office Latitude"),
        max_digits=9,
        decimal_places=6,
        default=18.923500,
    )
    longitude = models.DecimalField(
        _("Office Longitude"),
        max_digits=9,
        decimal_places=6,
        default=102.448500,
    )
    hero_image = models.ImageField(
        _("Hero / Office Photo"),
        upload_to="about/",
        blank=True,
        null=True,
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("About Page Settings")
        verbose_name_plural = _("About Page Settings")

    def __str__(self):
        return f"About Page Settings ({self.office_address})"


class TeamMember(models.Model):
    """Local team members & guides featured on the About Us page."""
    name = models.CharField(_("Full Name"), max_length=120)
    role = models.CharField(_("Role / Title"), max_length=120)
    languages = models.CharField(
        _("Languages Spoken"),
        max_length=120,
        default="Lao, English",
    )
    bio = models.TextField(_("Short Bio"), blank=True)
    photo = models.ImageField(
        _("Profile Photo"),
        upload_to="team/",
        blank=True,
        null=True,
    )
    display_order = models.PositiveIntegerField(_("Display Order"), default=0)
    is_active = models.BooleanField(_("Active"), default=True)

    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = _("Team Member")
        verbose_name_plural = _("Team Members")

    def __str__(self):
        return f"{self.name} — {self.role}"