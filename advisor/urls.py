"""
URL configuration for advisor project.
"""
from django.contrib import admin
from django.urls import path, include
from django.contrib.auth import views as auth_views
from django.contrib.sitemaps.views import sitemap
from django.conf import settings
from django.conf.urls.static import static
from django.conf.urls.i18n import i18n_patterns
from django.views.generic import TemplateView
from guesthouse import views as guesthouse_views
from tours.views import weather_forecast_api

from .sitemaps import (
    StaticSitemap,
    TourSitemap,
    GuesthouseSitemap,
    MotorbikeSitemap,
    BuggySitemap,
    GuideSitemap,
)

# Combine all sitemaps into one dictionary
sitemaps = {
    'static': StaticSitemap,
    'tours': TourSitemap,
    'guesthouses': GuesthouseSitemap,
    'motorbikes': MotorbikeSitemap,
    'buggies': BuggySitemap,
    'guides': GuideSitemap,
}

# ==========================================
# 1. NON-LANGUAGED URLS (No /en/ or /lo/ prefix)
# These remain outside i18n_patterns
# ==========================================
urlpatterns = [
    # Admin
    path('admin/', admin.site.urls),

    # ✅ Built-in Auth URLs (provides 'login', 'logout', etc.)
    path('accounts/', include('django.contrib.auth.urls')),

    # ✅ Custom Signup Flow (no language prefix, matches /accounts/login/)
    path('accounts/signup/', guesthouse_views.signup_choice, name='signup_choice'),
    path('accounts/signup/email/', guesthouse_views.signup_email, name='signup_email'),
    path('accounts/signup/phone/', guesthouse_views.signup_phone, name='signup_phone'),
    path('accounts/verify-email/<str:token>/', guesthouse_views.verify_email, name='verify_email'),
    path('accounts/resend-verification/', guesthouse_views.resend_verification, name='resend_verification'),
    path("api/weather-24h/", weather_forecast_api, name="weather_forecast_api"),
    # Analytics (no language prefix)
    path('analytics/', include('analytics.urls')),

    # SEO & Sitemap
    path('sitemap.xml', sitemap, {'sitemaps': sitemaps},
         name='django.contrib.sitemaps.views.sitemap'),

    # ✅ CRITICAL: Language switcher endpoint MUST be outside i18n_patterns
    path('i18n/', include('django.conf.urls.i18n')),

    # ✅ API endpoints (no language prefix)
    path('api/', include('advisor.api_urls')),
]

# ==========================================
# 2. LANGUAGED URLS (Will get /en/ or /lo/ prefix)
# ==========================================
urlpatterns += i18n_patterns(
    # --- Authentication (Password Reset) ---
    path('accounts/password-reset/',
         auth_views.PasswordResetView.as_view(
             template_name='registration/password_reset_form.html',
             email_template_name='registration/password_reset_email.html',
             subject_template_name='registration/password_reset_subject.txt',
             success_url='/accounts/password-reset/done/',
         ),
         name='password_reset'),

    path('accounts/password-reset/done/',
         auth_views.PasswordResetDoneView.as_view(
             template_name='registration/password_reset_done.html',
         ),
         name='password_reset_done'),

    path('accounts/reset/<uidb64>/<token>/',
         auth_views.PasswordResetConfirmView.as_view(
             template_name='registration/password_reset_confirm.html',
             success_url='/accounts/reset/done/',
         ),
         name='password_reset_confirm'),

    path('accounts/reset/done/',
         auth_views.PasswordResetCompleteView.as_view(
             template_name='registration/password_reset_complete.html',
         ),
         name='password_reset_complete'),

    # --- Specific App URLs (placed before root '' catch-all routes) ---
    path('contact/', include('inquiry.urls')),
    # path('guesthouses/', include('guesthouse.urls')), # ❌ COMMENTED OUT
    path('motorbike/', include('motorbike.urls')),
    path('buggy/', include('buggy.urls')),
    path('guides/', include('guides.urls')),
    path('owner-dashboard/', include('dashboard.urls')),
    path('ai-assistant/', include('ai_assistant.urls')),
    path('plan-my-trip/', include('trip_planner.urls')),
    path('terms-of-service/', TemplateView.as_view(template_name='pages/terms_of_service.html'), name='terms_of_service'),
    path('about/', include('about.urls')),

    # --- Root Homepage / Catch-All App URLs (keep last) ---
    path('', include('tours.urls')),                # ✅ TOURS IS NOW THE HOMEPAGE

    # ✅ Keyword arguments must come LAST
    prefix_default_language=True,
)

# ==========================================
# 3. SERVE MEDIA & STATIC FILES (Development Only)
# ==========================================
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)




