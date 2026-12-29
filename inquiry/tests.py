from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase

from .models import Inquiry


class InquirySpamProtectionTests(TestCase):
    def setUp(self):
        cache.clear()

    def inquiry_data(self, **overrides):
        return {
            'name': 'Taylor Guest',
            'email': 'taylor@example.com',
            'phone': '',
            'subject': 'general',
            'message': 'I have a question about staying with you.',
            **overrides,
        }

    @patch('inquiry.views.send_inquiry_notification_email')
    @patch('inquiry.views.send_inquiry_confirmation_email')
    def test_honeypot_submission_is_ignored(self, send_confirmation, send_notification):
        response = self.client.post(
            '/en/contact/',
            self.inquiry_data(website='https://scam.example'),
            REMOTE_ADDR='192.0.2.10',
        )

        self.assertRedirects(response, '/en/contact/success/')
        self.assertFalse(Inquiry.objects.exists())
        send_confirmation.assert_not_called()
        send_notification.assert_not_called()

    @patch('inquiry.views.send_inquiry_notification_email')
    @patch('inquiry.views.send_inquiry_confirmation_email')
    def test_rate_limit_blocks_sixth_inquiry_from_same_ip(
        self, send_confirmation, send_notification
    ):
        for _ in range(5):
            response = self.client.post(
                '/en/contact/',
                self.inquiry_data(),
                REMOTE_ADDR='192.0.2.11',
            )
            self.assertRedirects(response, '/en/contact/success/')

        response = self.client.post(
            '/en/contact/',
            self.inquiry_data(),
            REMOTE_ADDR='192.0.2.11',
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'You have sent several inquiries recently. Please try again in an hour.',
        )
        self.assertEqual(Inquiry.objects.count(), 5)
        self.assertEqual(send_confirmation.call_count, 5)
        self.assertEqual(send_notification.call_count, 5)
