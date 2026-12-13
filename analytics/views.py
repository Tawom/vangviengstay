from datetime import timedelta

from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count, Sum
from django.shortcuts import render
from django.utils import timezone

from .models import DailyVisit, PageVisit, VisitLog

ONLINE_WINDOW_MINUTES = 5


def get_online_visitors_queryset(minutes=ONLINE_WINDOW_MINUTES):
    """Return VisitLog entries active within the recent window."""
    cutoff = timezone.now() - timedelta(minutes=minutes)
    return VisitLog.objects.filter(timestamp__gte=cutoff).order_by('-timestamp')


def get_online_visitor_count(minutes=ONLINE_WINDOW_MINUTES):
    """Count distinct active visitors (by IP, or fallback to log ID if IP is missing)."""
    qs = get_online_visitors_queryset(minutes=minutes)
    with_ip = qs.exclude(ip_address__isnull=True).exclude(ip_address='')
    distinct_ips = with_ip.values('ip_address').distinct().count()
    without_ip_count = qs.filter(ip_address__isnull=True).count() + qs.filter(ip_address='').count()
    return distinct_ips + without_ip_count


@staff_member_required
def analytics_dashboard(request):
    """Admin-only analytics dashboard."""
    now = timezone.now()
    today = now.date()
    online_cutoff = now - timedelta(minutes=ONLINE_WINDOW_MINUTES)

    # Online visitors (active within ONLINE_WINDOW_MINUTES)
    online_visitors = get_online_visitor_count(ONLINE_WINDOW_MINUTES)

    # Today's stats
    today_stats = DailyVisit.objects.filter(date=today).first()

    # Last 7 days
    last_7_days = []
    for i in range(6, -1, -1):
        date = today - timedelta(days=i)
        stats = DailyVisit.objects.filter(date=date).first()
        last_7_days.append({
            'date': date.strftime('%a'),
            'visits': stats.total_visits if stats else 0,
            'unique': stats.unique_visitors if stats else 0,
        })

    # Last 30 days total
    thirty_days_ago = today - timedelta(days=30)
    monthly_stats = DailyVisit.objects.filter(
        date__gte=thirty_days_ago
    ).aggregate(
        total_visits=Sum('total_visits'),
        total_unique=Sum('unique_visitors')
    )

    # Top pages (last 7 days)
    seven_days_ago = today - timedelta(days=7)
    top_pages = PageVisit.objects.filter(
        date__gte=seven_days_ago
    ).values('path').annotate(
        total_visits=Sum('visit_count')
    ).order_by('-total_visits')[:10]

    # Device breakdown & unique IPs (last 7 days)
    seven_days_ago_visits = VisitLog.objects.filter(timestamp__date__gte=seven_days_ago)

    def get_device_type(ua):
        ua = ua or ''
        if 'iPhone' in ua or 'iPad' in ua:
            return 'iOS'
        elif 'Android' in ua:
            return 'Android'
        elif 'Windows' in ua:
            return 'Windows'
        elif 'Macintosh' in ua or 'Mac OS' in ua:
            return 'Mac'
        elif 'bot' in ua.lower() or 'crawler' in ua.lower() or 'spider' in ua.lower():
            return 'Bot'
        return 'Other'

    device_counts = {'iOS': 0, 'Android': 0, 'Windows': 0, 'Mac': 0, 'Bot': 0, 'Other': 0}
    for visit in seven_days_ago_visits.values_list('user_agent', flat=True):
        device_type = get_device_type(visit)
        device_counts[device_type] = device_counts.get(device_type, 0) + 1

    unique_ips_7d = seven_days_ago_visits.values('ip_address').distinct().count()
    recent_visits = VisitLog.objects.order_by('-timestamp')[:20]

    context = {
        'title': 'Site Analytics',
        'online_visitors': online_visitors,
        'online_window_minutes': ONLINE_WINDOW_MINUTES,
        'online_cutoff': online_cutoff,
        'today_stats': today_stats,
        'last_7_days': last_7_days,
        'monthly_stats': monthly_stats,
        'top_pages': top_pages,
        'device_counts': device_counts,
        'unique_ips_7d': unique_ips_7d,
        'recent_visits': recent_visits,
    }

    return render(request, 'admin/analytics_dashboard.html', context)