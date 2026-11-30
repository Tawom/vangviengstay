from datetime import date, timedelta, datetime

import requests
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import Q, Min, Max
from django.http import JsonResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import get_language

from advisor.utils import get_booking_confirmation_message
from .forms import TourBookingForm, TourReviewForm, TourManagementForm
from .models import Tour, TourBooking, TourReview
from advisor.email_utils import (
    send_booking_confirmation_email, 
    send_booking_request_email, 
    send_booking_declined_email
)

VANG_VIENG_LAT = 18.9235
VANG_VIENG_LON = 102.4478


# ==========================================
# 1. TOUR LISTING & DETAIL VIEWS
# ==========================================

def tour_list(request):
    """Home page: Lists all active tours with advanced search and filtering."""
    tours = Tour.objects.filter(is_active=True)
    
    # Get search parameters
    search_query = request.GET.get('search', '').strip()
    tour_date = request.GET.get('tour_date')
    duration_filter = request.GET.get('duration', '')
    min_price = request.GET.get('min_price')
    max_price = request.GET.get('max_price')
    max_guests = request.GET.get('max_guests')
    
    # ✅ Apply text search filter (Updated to search both English and Lao descriptions)
    if search_query:
        tours = tours.filter(
            Q(name__icontains=search_query) | 
            Q(description_en__icontains=search_query) |
            Q(description_lo__icontains=search_query) |
            Q(operator_name__icontains=search_query)
        )
    
    # Apply duration filter
    if duration_filter:
        try:
            duration_value = float(duration_filter)
            if duration_value == 4:
                tours = tours.filter(duration_hours__lt=4)
            elif duration_value == 8:
                tours = tours.filter(duration_hours__gte=4, duration_hours__lte=8)
            elif duration_value == 12:
                tours = tours.filter(duration_hours__gt=8)
        except ValueError:
            pass
    
    # Apply price range filter
    if min_price:
        try:
            tours = tours.filter(price_per_person__gte=float(min_price))
        except ValueError:
            pass
    
    if max_price:
        try:
            tours = tours.filter(price_per_person__lte=float(max_price))
        except ValueError:
            pass
    
    # Apply max guests filter
    if max_guests:
        try:
            tours = tours.filter(max_capacity__gte=int(max_guests))
        except ValueError:
            pass
    
    # Apply date availability filter
    if tour_date:
        try:
            selected_date = datetime.strptime(tour_date, '%Y-%m-%d').date()
            
            bookings_on_date = TourBooking.objects.filter(
                booking_date=selected_date,
                status__in=['pending', 'confirmed']
            )
            
            available_tour_ids = []
            for tour in tours:
                total_booked = sum(
                    booking.number_of_people 
                    for booking in bookings_on_date 
                    if booking.tour_id == tour.pk
                )
                available_spots = tour.max_capacity - total_booked
                if available_spots > 0:
                    available_tour_ids.append(tour.pk)
            
            tours = tours.filter(pk__in=available_tour_ids)
        except ValueError:
            pass
    
    # Get price range for the slider
    price_stats = Tour.objects.filter(is_active=True).aggregate(
        min_price=Min('price_per_person'),
        max_price=Max('price_per_person')
    )
    
    context = {
        'tours': tours,
        'search_query': search_query,
        'tour_date': tour_date,
        'duration_filter': duration_filter,
        'min_price': min_price or price_stats['min_price'],
        'max_price': max_price or price_stats['max_price'],
        'max_guests': max_guests,
        'price_range': {
            'min': int(price_stats['min_price'] or 0),
            'max': int(price_stats['max_price'] or 100)
        }
    }
    
    return render(request, 'tours/tour_list.html', context)


def tour_detail(request, tour_id):
    """Detail page: Shows tour info and availability for next 30 days."""
    tour = get_object_or_404(Tour, pk=tour_id, is_active=True)
    
    today = date.today()
    availability_schedule = []
    
    upcoming_bookings = TourBooking.objects.filter(
        tour=tour,
        status__in=['pending', 'confirmed'],
        booking_date__gte=today
    )
    
    for i in range(30):
        current_day = today + timedelta(days=i)
        
        total_booked = sum(
            booking.number_of_people 
            for booking in upcoming_bookings 
            if booking.booking_date == current_day
        )
        
        available_spots = tour.max_capacity - total_booked
        
        availability_schedule.append({
            'date': current_day,
            'available_spots': available_spots,
            'is_available': available_spots > 0,
            'day_name': current_day.strftime('%a'),
            'day_num': current_day.day
        })
    
    # ✅ Generate a safe description snippet for meta tags using the correct language
    current_lang = getattr(request, 'LANGUAGE_CODE', 'en')
    desc_text = tour.get_description(current_lang)
    desc_snippet = desc_text[:150] + "..." if desc_text else f"Book {tour.name} in Vang Vieng."
    
    context = {
        'tour': tour,
        'availability': availability_schedule,
        # ✅ ADD DYNAMIC META TAGS FOR WHATSAPP/FACEBOOK PREVIEWS
        'meta_title': f"{tour.name} - Vang Vieng Stay",
        'meta_description': desc_snippet,
        'meta_image': tour.main_image_url if tour.main_image_url else 'https://vangviengstay.com/static/images/og-default.jpg',
        'meta_url': request.build_absolute_uri(),
        'meta_type': 'article',
    }
    
    return render(request, 'tours/tour_detail.html', context)


# ==========================================
# 2. TOUR BOOKING VIEWS (REQUEST & VERIFY)
# ==========================================

@login_required
def create_tour_booking(request, tour_id):
    """Handles the tour booking form submission - saves as PENDING for owner verification."""
    tour = get_object_or_404(Tour, pk=tour_id, is_active=True)
    
    if request.method == 'POST':
        form = TourBookingForm(request.POST)
        if form.is_valid():
            booking = form.save(commit=False)
            booking.tour = tour
            booking.guest = request.user
            booking.status = 'pending'
            
            # ✅ UX Improvement: Pre-fill email from user profile if left blank
            if request.user.email and not booking.contact_email:
                booking.contact_email = request.user.email
            
            try:
                booking.full_clean()
                booking.save()
                
                booking_reference = f"TV-{booking.pk:04d}"
                send_booking_request_email(booking, booking_reference, 'tour')
                
                # ✅ IMPROVED UX: Use centralized utility for smart success message
                messages.success(request, get_booking_confirmation_message(booking, "Tour booking"))
                
                return redirect('tour_booking_request_received', booking_id=booking.pk)
            
            except ValidationError as e:
                form.add_error(None, e.messages[0])
    else:
        form = TourBookingForm()
        # ✅ UX Improvement: Pre-fill email field if user is logged in
        if request.user.is_authenticated and request.user.email:
            form.fields['contact_email'].initial = request.user.email
    
    return render(request, 'tours/book_tour.html', {'form': form, 'tour': tour})


@login_required
def tour_booking_request_received(request, booking_id):
    """Displays a reassuring message that the tour request is being verified."""
    booking = get_object_or_404(TourBooking, pk=booking_id, guest=request.user)
    return render(request, 'tours/tour_booking_request_received.html', {'booking': booking})


@login_required
def tour_booking_confirmation(request, booking_id):
    """Displays the tour booking voucher."""
    booking = get_object_or_404(TourBooking, pk=booking_id, guest=request.user)
    booking_reference = f"TV-{booking.pk:04d}"
    
    return render(request, 'tours/tour_booking_confirmation.html', {
        'booking': booking,
        'booking_reference': booking_reference
    })


@login_required
def cancel_tour_booking(request, booking_id):
    """Allows a user to cancel a pending or confirmed tour booking."""
    booking = get_object_or_404(TourBooking, pk=booking_id, guest=request.user)
    
    if request.method == 'POST':
        if booking.status in ['pending', 'confirmed']:
            booking.status = 'cancelled'
            booking.save()
            messages.success(request, 'Tour booking cancelled. Your spot has been released.')
        else:
            messages.info(request, 'This booking cannot be cancelled.')
        
        return redirect('tour_booking_confirmation', booking_id=booking.pk)
    
    return render(request, 'tours/cancel_tour_booking.html', {'booking': booking})


# ==========================================
# 3. DASHBOARD & REVIEW VIEWS
# ==========================================

@login_required
def tour_bookings_dashboard(request):
    """Displays all tour bookings for the logged-in user, organized by upcoming, cancelled, and past."""
    today = timezone.now().date()
    
    all_bookings = TourBooking.objects.filter(guest=request.user).select_related('tour')
    
    upcoming_bookings = all_bookings.filter(
        booking_date__gte=today,
        status__in=['pending', 'confirmed']
    ).order_by('booking_date', 'tour__departure_time')
    
    cancelled_bookings = all_bookings.filter(
        status__in=['cancelled', 'refunded']
    ).order_by('-created_at')
    
    past_bookings = all_bookings.filter(
        booking_date__lt=today,
        status__in=['pending', 'confirmed', 'completed']
    ).order_by('-booking_date')
    
    context = {
        'upcoming_bookings': upcoming_bookings,
        'cancelled_bookings': cancelled_bookings,
        'past_bookings': past_bookings,
        'total_bookings': all_bookings.count(),
    }
    
    return render(request, 'tours/tour_bookings_dashboard.html', context)


@login_required
def submit_tour_review(request, booking_id):
    """Handles the submission of a tour review."""
    booking = get_object_or_404(TourBooking, pk=booking_id, guest=request.user)
    
    if booking.status != 'confirmed':
        messages.error(request, 'You can only review confirmed bookings.')
        return redirect('tour_bookings_dashboard')
        
    if booking.booking_date >= timezone.now().date():
        messages.error(request, 'You can only leave a review after the tour has taken place.')
        return redirect('tour_bookings_dashboard')
        
    if hasattr(booking, 'tour_review'):
        messages.info(request, 'You have already reviewed this tour.')
        return redirect('tour_bookings_dashboard')

    if request.method == 'POST':
        form = TourReviewForm(request.POST)
        if form.is_valid():
            review = form.save(commit=False)
            review.booking = booking
            review.tour = booking.tour
            review.guest = request.user
            review.save()
            messages.success(request, 'Thank you for your review!')
            return redirect('tour_detail', tour_id=booking.tour.pk)
    else:
        form = TourReviewForm()

    return render(request, 'tours/submit_review.html', {
        'form': form,
        'booking': booking
    })


@login_required
def edit_tour_review(request, booking_id):
    """Allows a user to edit their existing tour review."""
    booking = get_object_or_404(TourBooking, pk=booking_id, guest=request.user)
    
    if not hasattr(booking, 'tour_review'):
        messages.error(request, 'No review found for this booking.')
        return redirect('tour_bookings_dashboard')
    
    review = booking.tour_review

    if request.method == 'POST':
        form = TourReviewForm(request.POST, instance=review)
        if form.is_valid():
            form.save()
            messages.success(request, 'Your review has been updated!')
            return redirect('tour_detail', tour_id=booking.tour.pk)
    else:
        form = TourReviewForm(instance=review)

    return render(request, 'tours/edit_review.html', {
        'form': form,
        'booking': booking,
        'review': review
    })


@login_required
def delete_tour_review(request, booking_id):
    """Allows a user to delete their tour review."""
    booking = get_object_or_404(TourBooking, pk=booking_id, guest=request.user)
    
    if not hasattr(booking, 'tour_review'):
        messages.error(request, 'No review found for this booking.')
        return redirect('tour_bookings_dashboard')
    
    review = booking.tour_review

    if request.method == 'POST':
        review.delete()
        messages.success(request, 'Your review has been deleted.')
        return redirect('tour_bookings_dashboard')
    
    return render(request, 'tours/confirm_delete_review.html', {
        'booking': booking,
        'review': review
    })


# ==========================================
# 4. OWNER DASHBOARD ACTIONS (TOURS)
# ==========================================

@login_required
def approve_tour_booking(request, booking_id):
    """Owner approves a pending tour booking."""
    booking = get_object_or_404(TourBooking, pk=booking_id, tour__owner=request.user)
    
    if booking.status == 'pending':
        booking.status = 'confirmed'
        booking.save()
        
        booking_reference = f"TV-{booking.pk:04d}"
        
        # ✅ BULLETPROOF: Safely get guest name (handles guest checkout where guest is None)
        guest_name = booking.guest.username if booking.guest else "Guest"
        
        try:
            send_booking_confirmation_email(booking, booking_reference, 'tour')
            messages.success(request, f'Tour booking for {guest_name} has been confirmed and they have been notified!')
        except Exception as e:
            # Fallback in case email utils crash on None guest attributes
            messages.warning(request, f'Booking confirmed, but email failed to send: {e}')
    else:
        messages.info(request, 'This booking cannot be approved.')
        
    return redirect('owner_dashboard')


@login_required
def decline_tour_booking(request, booking_id):
    """Owner declines a pending tour booking with a reason."""
    booking = get_object_or_404(TourBooking, pk=booking_id, tour__owner=request.user)
    
    if request.method == 'POST':
        if booking.status == 'pending':
            reason = request.POST.get('reason', '').strip()
            if not reason:
                reason = "The requested date is no longer available."
            
            booking.status = 'cancelled'
            booking.save()
            
            booking_reference = f"TV-{booking.pk:04d}"
            
            # ✅ BULLETPROOF: Safely get guest name
            guest_name = booking.guest.username if booking.guest else "Guest"
            
            try:
                send_booking_declined_email(booking, booking_reference, 'tour', reason)
                messages.success(request, f'Tour booking for {guest_name} has been declined and they have been notified.')
            except Exception as e:
                messages.warning(request, f'Booking declined, but email failed to send: {e}')
                
            return redirect('owner_dashboard')
        else:
            messages.info(request, 'This booking cannot be declined.')
        
        return redirect('owner_dashboard')
    
    return redirect('owner_dashboard')


@login_required
def owner_tour_add(request):
    """Allows an owner to add a new tour."""
    if request.method == 'POST':
        form = TourManagementForm(request.POST)
        if form.is_valid():
            tour = form.save(commit=False)
            tour.owner = request.user
            tour.save()
            messages.success(request, f'"{tour.name}" by {tour.operator_name} has been successfully added!')
            return redirect('owner_dashboard')
    else:
        form = TourManagementForm()
        
    return render(request, 'dashboard/owner_tour_form.html', {
        'form': form,
        'title': 'Add New Tour'
    })


@login_required
def owner_tour_edit(request, tour_id):
    """Allows an owner to edit their existing tour."""
    tour = get_object_or_404(Tour, pk=tour_id, owner=request.user)
    
    if request.method == 'POST':
        form = TourManagementForm(request.POST, instance=tour)
        if form.is_valid():
            form.save()
            messages.success(request, f'"{tour.name}" by {tour.operator_name} has been updated successfully!')
            return redirect('owner_dashboard')
    else:
        form = TourManagementForm(instance=tour)
        
    return render(request, 'dashboard/owner_tour_form.html', {
        'form': form,
        'title': f'Edit: {tour.name}'
    })


# ==========================================
# 5. 24-HOUR WEATHER & TOUR RECOMMENDATION API
# ==========================================

def get_tour_recommendation(max_rain_prob, total_rain_mm, max_wind, max_temp):
    if total_rain_mm >= 3.0 or max_rain_prob >= 60:
        return {
            "badge": "Rain-Friendly Picks",
            "title": "Best Fit: Cave Exploration & Riverside Chill",
            "reason": "Showers expected in the next 24h—limestone caves stay sheltered while muddy trails are best skipped.",
            "link": f"{reverse('tour_list')}?search=Cave",
            "cta": "Filter Cave Tours",
        }
    if max_wind <= 12 and max_rain_prob < 25:
        return {
            "badge": "Prime All-Round Weather",
            "title": "Best Fit: Hot Air Balloon, Kayaking & Zipline",
            "reason": "Light winds and dry skies make the next 24 hours ideal for sunrise balloons and calm river paddling.",
            "link": f"{reverse('tour_list')}?search=Kayaking",
            "cta": "See Kayaking & Air Tours",
        }
    if max_temp >= 29 and max_rain_prob < 40:
        return {
            "badge": "Warm & Sunny",
            "title": "Best Fit: Nam Song Kayaking, Tubing & Blue Lagoons",
            "reason": "Warm temperatures ahead—perfect weather to cool off on the river or at the Blue Lagoons.",
            "link": f"{reverse('tour_list')}?search=Kayaking",
            "cta": "Browse Water Tours",
        }
    return {
        "badge": "Great Trail Conditions",
        "title": "Best Fit: Buggy Cars & Viewpoint Adventures",
        "reason": "Comfortable breeze and manageable cloud cover—great for off-road buggy trails and karst viewpoints.",
        "link": reverse("buggy_list"),
        "cta": "View Buggy Cars",
    }


SLOT_LABELS = {
    6: "Sunrise",
    10: "Morning",
    14: "Afternoon",
    17: "Sunset",
}


def weather_forecast_api(request):
    lang = get_language() or getattr(request, "LANGUAGE_CODE", "en")
    cache_key = f"vv_weather_24h_v3_{lang}"
    cached = cache.get(cache_key)
    if cached:
        return JsonResponse(cached)

    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": VANG_VIENG_LAT,
        "longitude": VANG_VIENG_LON,
        "hourly": "temperature_2m,precipitation_probability,precipitation,wind_speed_10m,weather_code",
        "forecast_hours": 24,
        "timezone": "Asia/Vientiane",
    }

    try:
        res = requests.get(url, params=params, timeout=5)
        res.raise_for_status()
        data = res.json()["hourly"]

        times = data.get("time") or []
        parsed_times = [datetime.fromisoformat(t) for t in times]

        window_label = ""
        base_date = None
        if parsed_times:
            start_dt = parsed_times[0]
            end_dt = parsed_times[-1]
            base_date = start_dt.date()
            window_label = (
                f"{start_dt.strftime('%d %b %Y')} · "
                f"Until {end_dt.strftime('%d %b, %H:%M')}"
            )

        # Include early sunrise flights (05:00) through sunset flights (18:00)
        day_indices = [
            i for i, dt in enumerate(parsed_times)
            if 5 <= dt.hour <= 18
        ] or list(range(len(parsed_times)))

        max_rain_prob = max(data["precipitation_probability"][i] for i in day_indices)
        total_rain_mm = round(sum(data["precipitation"][i] for i in day_indices), 1)
        max_wind = round(max(data["wind_speed_10m"][i] for i in day_indices), 1)
        min_temp = round(min(data["temperature_2m"][i] for i in day_indices))
        max_temp = round(max(data["temperature_2m"][i] for i in day_indices))

        # Check wind specifically during Sunrise (05:00-08:00) & Sunset (16:00-18:00) flight windows
        flight_indices = [
            i for i, dt in enumerate(parsed_times)
            if dt.hour in (5, 6, 7, 8, 16, 17, 18)
        ] or day_indices
        flight_max_wind = round(max(data["wind_speed_10m"][i] for i in flight_indices), 1)
        flight_max_rain = max(data["precipitation_probability"][i] for i in flight_indices)

        # Pick the 4 upcoming key tour windows (Sunrise 06:00, Morning 10:00, Afternoon 14:00, Sunset 17:00)
        target_indices = [
            i for i, dt in enumerate(parsed_times)
            if dt.hour in SLOT_LABELS
        ][:4]

        # Fallback to 6-hour intervals if fewer than 4 slots match
        if len(target_indices) < 4:
            target_indices = list(range(0, min(24, len(parsed_times)), 6))

        snapshots = []
        for i in target_indices:
            dt = parsed_times[i]
            day_prefix = (
                dt.strftime("%d %b")
                if base_date and dt.date() > base_date
                else ""
            )
            slot_name = SLOT_LABELS.get(dt.hour, "")
            day_label = " · ".join(part for part in (day_prefix, slot_name) if part)

            snapshots.append({
                "day_label": day_label,
                "time": dt.strftime("%H:%M"),
                "temp": round(data["temperature_2m"][i]),
                "rain_prob": data["precipitation_probability"][i],
                "wind": round(data["wind_speed_10m"][i]),
            })

        payload = {
            "summary": {
                "window_label": window_label,
                "temp_range": f"{min_temp}°–{max_temp}°C",
                "max_rain_prob": max_rain_prob,
                "total_rain_mm": total_rain_mm,
                "max_wind": max_wind,
            },
            "snapshots": snapshots,
            "recommendation": get_tour_recommendation(
                flight_max_rain if flight_max_wind <= 12 and flight_max_rain < 25 else max_rain_prob,
                total_rain_mm,
                flight_max_wind if flight_max_wind <= 12 else max_wind,
                max_temp,
            ),
        }
        cache.set(cache_key, payload, 1800)  # Cache 30 mins
        return JsonResponse(payload)
    except Exception:
        return JsonResponse({"error": "Weather unavailable"}, status=503)