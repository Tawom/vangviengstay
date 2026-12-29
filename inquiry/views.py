import hashlib

from django.contrib import messages
from django.core.cache import cache
from django.shortcuts import render, redirect

from .forms import InquiryForm
from advisor.email_utils import send_inquiry_confirmation_email, send_inquiry_notification_email


INQUIRY_RATE_LIMIT = 5
INQUIRY_RATE_LIMIT_WINDOW = 60 * 60


def _is_rate_limited(request):
    ip_address = request.META.get('REMOTE_ADDR', 'unknown')
    ip_hash = hashlib.sha256(ip_address.encode()).hexdigest()
    cache_key = f'inquiry-submissions:{ip_hash}'

    if cache.add(cache_key, 1, timeout=INQUIRY_RATE_LIMIT_WINDOW):
        return False

    try:
        submission_count = cache.incr(cache_key)
    except ValueError:
        cache.add(cache_key, 1, timeout=INQUIRY_RATE_LIMIT_WINDOW)
        submission_count = 1

    return submission_count > INQUIRY_RATE_LIMIT


def inquiry_view(request):
    """Handle customer inquiry form submission."""
    if request.method == 'POST':
        form = InquiryForm(request.POST)
        if form['website'].value():
            return redirect('inquiry_success')

        if form.is_valid():
            if _is_rate_limited(request):
                messages.error(
                    request,
                    'You have sent several inquiries recently. Please try again in an hour.',
                )
                return render(request, 'inquiry/inquiry.html', {'form': form})

            inquiry = form.save()
            
            # Send both emails
            send_inquiry_confirmation_email(inquiry)
            send_inquiry_notification_email(inquiry)
            
            messages.success(
                request, 
                'Thank you! Your inquiry has been received. We will email you back within 24 hours.'
            )
            return redirect('inquiry_success')
    else:
        form = InquiryForm()
    
    return render(request, 'inquiry/inquiry.html', {'form': form})


def inquiry_success(request):
    """Display success page after inquiry submission."""
    return render(request, 'inquiry/inquiry_success.html')