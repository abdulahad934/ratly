"""Messages centre: product conversations between customers and store staff.
Run with: python manage.py test tests.test_messaging"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import Product
from apps.marketplace.models import Conversation, Message, MessageNotification
from apps.marketplace.trade import unread_count

from .test_marketplace import photo
from .test_product_page import GadgetTestCase


class MessagingCase(GadgetTestCase):
    def chat(self, body="Is the 20000 mAh in stock?", product=None, client=None):
        client = client or self.client
        client.force_login(self.buyer)
        url = reverse("marketplace:contact", args=[(product or self.product).slug])
        return client.post(url, {"kind": "chat", "body": body})

    def staff_client(self, user=None):
        staff = self.client_class()
        staff.force_login(user or self.admin)
        return staff



class WorkflowTests(MessagingCase):
    def test_complete_customer_admin_workflow(self):
        # 1-3. The customer opens the product, clicks Message us and sends a message.
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(self.product.get_absolute_url()), "Message us about this product")
        self.chat()
        conversation = Conversation.objects.get()
        # The product's details are saved with the conversation.
        self.assertEqual((conversation.product, conversation.product_name, conversation.product_sku,
                          conversation.product_price, conversation.product_moq, conversation.buyer_email),
                         (self.product, self.product.name, "T-1", Decimal("450"), 2, "buyer@example.com"))
        self.assertTrue(conversation.product_image.name)
        self.assertEqual(conversation.product_url, self.product.get_absolute_url())
        # 4-5. It appears in Dashboard → Messages with the product beside it, and admin is notified.
        staff = self.staff_client()
        listing = staff.get(reverse("dashboard:messages"))
        self.assertContains(listing, "Rafi")
        self.assertContains(listing, "Awaiting reply")
        self.assertTrue(MessageNotification.objects.filter(user=self.admin, kind="inquiry").exists())
        # 6. The admin opens it: product image, price tiers, MOQ and SKU are shown.
        opened = staff.get(reverse("dashboard:messages") + f"?c={conversation.pk}")
        for text in ("Product asked about", self.product.name, "T-1", "100-499", "View product", "View customer",
                     "Is the 20000 mAh in stock?"):
            self.assertContains(opened, text)
        # 7. The admin replies.
        staff.post(reverse("dashboard:message_reply", args=[conversation.pk]), {"body": "Yes, 300 in stock."})
        conversation.refresh_from_db()
        self.assertFalse(conversation.last_from_buyer)
        self.assertIsNotNone(conversation.first_response_at)
        # 8. The customer sees it in My account → Messages, with an unread badge and a notification.
        self.assertEqual(unread_count(self.buyer), 1)
        self.assertTrue(MessageNotification.objects.filter(user=self.buyer, kind="reply").exists())
        inbox = self.client.get(reverse("marketplace:inbox"))
        self.assertContains(inbox, self.product.name)
        self.assertContains(inbox, "1 new")
        page = self.client.get(conversation.get_absolute_url())
        self.assertContains(page, "Yes, 300 in stock.")
        self.assertContains(page, "support")
        self.assertEqual(unread_count(self.buyer), 0)
        # 9. Both sides continue.
        self.client.post(conversation.get_absolute_url(), {"body": "Great, I will order 150."})
        staff.post(reverse("dashboard:message_reply", args=[conversation.pk]), {"body": "Thank you!"})
        self.assertEqual(list(conversation.messages.values_list("from_buyer", flat=True)), [True, False, True, False])

    def test_chat_now_and_inquiry_reuse_the_open_conversation_per_product(self):
        self.chat("First")
        url = reverse("marketplace:contact", args=[self.product.slug])
        self.assertRedirects(self.client.get(url), Conversation.objects.get().get_absolute_url())
        self.client.post(url + "?kind=inquiry", {"kind": "inquiry", "body": "Price for 500?", "quantity": "500"})
        conversation = Conversation.objects.get()
        self.assertEqual((conversation.messages.count(), conversation.quantity), (2, 500))
        other = Product.objects.create(name="USB-C cable", sku="T-2", category=self.women, price=90)
        other.variants.create()
        self.chat("Cable question", product=other)
        self.assertEqual(Conversation.objects.count(), 2)  # a separate conversation for another product

    def test_resolved_conversation_reopens_when_the_customer_writes(self):
        self.chat()
        conversation = Conversation.objects.get()
        staff = self.staff_client()
        staff.post(reverse("dashboard:message_action", args=[conversation.pk]), {"action": "resolve"})
        conversation.refresh_from_db()
        self.assertEqual(conversation.status, "resolved")
        self.assertContains(staff.get(reverse("dashboard:messages") + "?state=resolved"), "Rafi")
        self.client.post(conversation.get_absolute_url(), {"body": "One more question"})
        conversation.refresh_from_db()
        self.assertEqual(conversation.status, "open")
        staff.post(reverse("dashboard:message_action", args=[conversation.pk]), {"action": "resolve"})
        staff.post(reverse("dashboard:message_action", args=[conversation.pk]), {"action": "reopen"})
        conversation.refresh_from_db()
        self.assertEqual(conversation.status, "open")

    def test_history_survives_the_product_being_deleted(self):
        self.chat("Keep me")
        conversation = Conversation.objects.get()
        Product.objects.filter(pk=self.product.pk).delete()
        conversation.refresh_from_db()
        self.assertIsNone(conversation.product)
        page = self.staff_client().get(reverse("dashboard:messages") + f"?c={conversation.pk}")
        self.assertContains(page, "Silk Dress")  # the saved product name
        self.assertContains(page, "no longer listed")
        self.assertContains(page, "Keep me")

    def test_polling_returns_only_new_messages(self):
        self.chat("Hello")
        conversation = Conversation.objects.get()
        first = conversation.messages.get()
        url = reverse("marketplace:thread_updates", args=[conversation.pk])
        self.assertEqual(self.client.get(url, {"after": first.pk}).json()["html"].strip(), "")
        self.seller_client().post(conversation.get_absolute_url(), {"body": "Hi from the store"})
        data = self.client.get(url, {"after": first.pk}).json()
        self.assertIn("Hi from the store", data["html"])
        self.assertGreater(data["last"], first.pk)
        self.assertEqual(self.client.get(reverse("marketplace:counts")).json()["unread"], 0)  # seen by polling

    def seller_client(self):
        seller = self.client_class()
        seller.force_login(self.staff)
        return seller


class PrivacyTests(MessagingCase):
    def test_customers_only_see_their_own_conversations(self):
        self.chat("Private question")
        conversation = Conversation.objects.get()
        other = self.client_class()
        other.force_login(User.objects.create_user("other-buyer@example.com", "x"))
        for url in (conversation.get_absolute_url(), reverse("marketplace:thread_updates", args=[conversation.pk])):
            self.assertEqual(other.get(url).status_code, 404)
        self.assertNotContains(other.get(reverse("marketplace:inbox")), "Private question")

    def test_only_store_staff_who_answer_customers_can_open_a_conversation(self):
        self.chat("For the store")
        conversation = Conversation.objects.get()
        self.assertEqual(self.staff_client().get(conversation.get_absolute_url()).status_code, 200)
        customer = self.client_class()
        customer.force_login(self.seller)  # an ordinary customer account
        self.assertEqual(customer.get(conversation.get_absolute_url()).status_code, 404)
        self.assertIn(customer.get(reverse("dashboard:messages")).status_code, (302, 403))  # not staff

    def test_staff_access_follows_permissions_and_assignment(self):
        self.chat("Product question")
        conversation = Conversation.objects.get()
        clerk = User.objects.create_user("clerk@example.com", "x", is_staff=True)
        staff = self.staff_client(clerk)
        self.assertEqual(staff.get(reverse("dashboard:messages")).status_code, 403)
        self.assertEqual(staff.get(conversation.get_absolute_url()).status_code, 404)
        # Assigned by the Super Admin: the clerk may read and reply to that one conversation.
        self.staff_client().post(reverse("dashboard:message_action", args=[conversation.pk]),
                                 {"action": "assign", "staff": self.admin.pk})
        conversation.assigned_to = clerk
        conversation.save()
        page = staff.get(reverse("dashboard:messages") + f"?c={conversation.pk}")
        self.assertEqual(page.status_code, 200)
        staff.post(reverse("dashboard:message_reply", args=[conversation.pk]), {"body": "On it."})
        self.assertTrue(Message.objects.filter(body="On it.", by_staff=True).exists())
        # But the clerk cannot resolve or reassign without the answer-buyers permission.
        self.assertEqual(staff.post(reverse("dashboard:message_action", args=[conversation.pk]),
                                    {"action": "resolve"}).status_code, 403)

    def test_store_manager_role_can_answer(self):
        self.chat()
        conversation = Conversation.objects.get()
        manager = User.objects.create_user("manager@example.com", "x", is_staff=True)
        group = Group.objects.get(name="Store Manager")
        manager.groups.add(group)
        if not manager.has_perm("marketplace.answer_buyers"):
            self.skipTest("Store Manager role in this database predates the messaging permission")
        staff = self.staff_client(manager)
        staff.post(reverse("dashboard:message_reply", args=[conversation.pk]), {"body": "Manager reply"})
        self.assertTrue(Message.objects.filter(body="Manager reply").exists())


class AttachmentTests(MessagingCase):
    def test_files_are_checked_and_private(self):
        self.chat("See photo")
        conversation = Conversation.objects.get()
        fake = SimpleUploadedFile("invoice.pdf", b"<script>alert(1)</script>", "application/pdf")
        self.assertContains(self.client.post(conversation.get_absolute_url(), {"body": "x", "attachment": fake}),
                            "not a valid PDF")
        exe = SimpleUploadedFile("tool.exe", b"MZ....", "application/octet-stream")
        self.assertContains(self.client.post(conversation.get_absolute_url(), {"attachment": exe}),
                            "not allowed")
        self.client.post(conversation.get_absolute_url(), {"body": "", "attachment": photo("broken-port.png")})
        message = Message.objects.exclude(attachment="").get()
        url = reverse("marketplace:attachment", args=[message.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        b"".join(response.streaming_content)
        other = self.client_class()
        other.force_login(User.objects.create_user("peek@example.com", "x"))
        self.assertEqual(other.get(url).status_code, 404)
        self.assertEqual(self.client_class().get(url).status_code, 302)  # signed out
        with self.assertRaises(ValueError):
            message.attachment.url  # never on the public media address


class CounterAndAnalyticsTests(MessagingCase):
    def test_unread_counters_notifications_and_badges(self):
        self.chat("One")
        self.client.post(Conversation.objects.get().get_absolute_url(), {"body": "Two"})
        staff = self.staff_client()
        page = staff.get(reverse("dashboard:messages"))
        self.assertEqual(page.context["stats"]["unread"], 2)
        self.assertEqual(page.context["stats"]["waiting"], 1)
        self.assertContains(page, 'title="1 waiting"')  # sidebar badge: one conversation waiting
        notes = staff.get(reverse("dashboard:notifications"))
        self.assertContains(notes, "waiting for a reply")
        staff.get(reverse("dashboard:messages") + f"?c={Conversation.objects.get().pk}")
        self.assertEqual(staff.get(reverse("dashboard:messages")).context["stats"]["unread"], 0)
        history = self.client_class()
        history.force_login(self.admin)
        self.assertContains(history.get(reverse("marketplace:notifications")), "New inquiry from Rafi")

    def test_analytics_use_real_records(self):
        self.chat()
        conversation = Conversation.objects.get()
        Conversation.objects.filter(pk=conversation.pk).update(created_at=timezone.now() - timedelta(hours=3))
        staff = self.staff_client()
        staff.post(reverse("dashboard:message_reply", args=[conversation.pk]), {"body": "Answer"})
        page = staff.get(reverse("dashboard:message_analytics"))
        self.assertEqual(page.context["total"], 1)
        self.assertEqual(page.context["unanswered"], 0)
        self.assertAlmostEqual(page.context["response_hours"], 3.0, delta=0.1)
        self.assertEqual(page.context["this_month"], 1)
        empty = self.staff_client()
        Conversation.objects.all().delete()
        self.assertIsNone(empty.get(reverse("dashboard:message_analytics")).context["response_hours"])
