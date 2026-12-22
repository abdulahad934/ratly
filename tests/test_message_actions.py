"""Messages: Bangla, English and mixed text; editing and deleting your own messages; live updates and unread numbers.
Run with: python manage.py test tests.test_message_actions"""
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.dashboard.models import AuditLog
from apps.dashboard.views.messages import waiting_count
from apps.marketplace.models import Conversation, Message
from apps.marketplace.trade import unread_count

from .test_marketplace import photo
from .test_messaging import MessagingCase

FETCH = {"HTTP_X_REQUESTED_WITH": "fetch"}
MIXED = "আসসালামু আলাইকুম, size 42 কি stock-এ আছে?\n\nক্ষমা করবেন,  দাম ৳2,500 হলে order করব 🙂 <b>ধন্যবাদ</b>"


class ActionCase(MessagingCase):
    def setUp(self):
        super().setUp()
        self.chat(MIXED)
        self.conversation = Conversation.objects.get()
        self.first = self.conversation.messages.get()
        self.staff = self.staff_client()
        self.page = self.conversation.get_absolute_url()
        self.inbox = reverse("dashboard:messages")

    def url(self, what, message):
        return reverse(f"marketplace:message_{what}", args=[message.conversation_id, message.pk])

    def edit(self, client, message, body, **data):
        return client.post(self.url("edit", message), {"body": body, **data}, **FETCH)

    def delete(self, client, message, **data):
        return client.post(self.url("delete", message), data, **FETCH)

    def poll(self, client, after, since, side=""):
        return client.get(reverse("marketplace:thread_updates", args=[self.conversation.pk]),
                          {"after": after, "since": since or 0, "side": side}).json()

    def reply(self, body):
        data = self.staff.post(reverse("dashboard:message_reply", args=[self.conversation.pk]), {"body": body}, **FETCH).json()
        self.assertTrue(data["ok"])
        return self.conversation.messages.last()


class TextTests(ActionCase):
    def test_mixed_text_is_kept_and_shown_as_typed(self):
        self.assertEqual(self.first.body, MIXED)  # letters, spaces, blank line, emoji
        for client, url in ((self.client, self.page), (self.staff, f"{self.inbox}?c={self.conversation.pk}")):
            page = client.get(url)
            self.assertContains(page, "আসসালামু আলাইকুম, size 42 কি stock-এ আছে?")
            self.assertContains(page, "দাম ৳2,500 হলে order করব 🙂 &lt;b&gt;ধন্যবাদ&lt;/b&gt;")  # never run as HTML
            self.assertContains(page, 'dir="auto"')
        self.assertContains(self.staff.get(self.inbox), "আসসালামু আলাইকুম")

    def test_line_breaks_count_once_towards_the_limit(self):
        text = "ক\r\n" * 998 + "শেষ"
        self.assertTrue(self.client.post(self.page, {"body": text}, **FETCH).json()["ok"])
        self.assertEqual(self.conversation.messages.last().body, text.replace("\r\n", "\n"))
        self.assertEqual(self.client.post(self.page, {"body": "ক" * 2001}, **FETCH).status_code, 400)

    def test_sending_without_leaving_the_page(self):
        data = self.client.post(self.page, {"body": "আরেকটি question", "after": self.first.pk, "since": self.first.revision},
                                **FETCH).json()
        self.assertIn("আরেকটি question", data["html"])
        self.assertNotIn("আসসালামু", data["html"])
        empty = self.client.post(self.page, {"body": "  "}, **FETCH)
        self.assertEqual((empty.status_code, empty.json()["ok"]), (400, False))


class EditDeleteTests(ActionCase):
    def test_edit_shows_the_label_to_both_and_syncs(self):
        before = self.poll(self.staff, 0, None, "staff")
        self.assertNotContains(self.client.get(self.page), "Edited")
        changed = "দুঃখিত, size 43 লাগবে please"
        self.assertTrue(self.edit(self.client, self.first, changed).json()["ok"])
        self.first.refresh_from_db()
        self.assertEqual((self.first.body, self.first.edited_at is None), (changed, False))
        data = self.poll(self.staff, before["last"], before["revision"], "staff")
        self.assertEqual((data["html"].strip(), [c["id"] for c in data["changed"]]), ("", [self.first.pk]))
        self.assertIn(changed, data["changed"][0]["html"])
        self.assertIn("Edited", data["changed"][0]["html"])
        self.assertEqual(self.poll(self.staff, data["last"], data["revision"], "staff")["changed"], [])  # once
        for client, url in ((self.client, self.page), (self.staff, f"{self.inbox}?c={self.conversation.pk}")):
            self.assertContains(client.get(url), "Edited")

    def test_saving_the_same_text_or_nothing(self):
        self.edit(self.client, self.first, MIXED)
        self.first.refresh_from_db()
        self.assertIsNone(self.first.edited_at)
        self.assertEqual(self.edit(self.client, self.first, "   ").status_code, 400)
        self.assertEqual(self.edit(self.client, self.first, "x" * 2001).status_code, 400)
        self.first.refresh_from_db()
        self.assertEqual(self.first.body, MIXED)

    def test_delete_is_soft_and_hides_the_text_everywhere(self):
        before = self.poll(self.staff, 0, None, "staff")
        self.assertTrue(self.delete(self.client, self.first).json()["ok"])
        self.first.refresh_from_db()
        self.assertEqual((self.first.body, self.first.deleted_at is None), (MIXED, False))  # the row stays
        data = self.poll(self.staff, before["last"], before["revision"], "staff")
        self.assertIn("Message deleted", data["changed"][0]["html"])
        self.assertNotIn("আসসালামু", str(data))
        for client, url in ((self.client, self.page), (self.staff, f"{self.inbox}?c={self.conversation.pk}"),
                            (self.client, reverse("marketplace:inbox"))):
            page = client.get(url)
            self.assertContains(page, "Message deleted")
            self.assertNotContains(page, "আসসালামু")
        self.assertTrue(self.delete(self.client, self.first).json()["ok"])  # pressed twice
        gone = self.edit(self.client, self.first, "again")
        self.assertEqual((gone.status_code, gone.json()["gone"]), (409, True))

    def test_only_the_sender_may_edit_or_delete(self):
        theirs = self.reply("জি, available আছে")
        other = Client()
        other.force_login(User.objects.create_user("someone@example.com", "x"))
        colleague = self.staff_client(User.objects.create_superuser("colleague@example.com", "x"))
        for client, message, status in ((self.client, theirs, 404), (self.staff, self.first, 403), (other, self.first, 404),
                                        (other, theirs, 404), (colleague, theirs, 403), (Client(), self.first, 302)):
            self.assertEqual(self.edit(client, message, "hacked").status_code, status)
            self.assertEqual(self.delete(client, message).status_code, status)
        wrong = reverse("marketplace:message_edit", args=[self.conversation.pk + 1, self.first.pk])
        self.assertEqual(self.client.post(wrong, {"body": "x"}).status_code, 404)
        self.assertEqual(self.client.get(self.url("delete", self.first)).status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.buyer)
        self.assertEqual(self.delete(strict, self.first).status_code, 403)
        self.assertFalse(Message.objects.exclude(edited_at=None, deleted_at=None).exists())
        # The page offers Edit and Delete for one's own messages only.
        page = self.client.get(self.page)
        self.assertContains(page, self.url("edit", self.first))
        self.assertNotContains(page, self.url("edit", theirs))
        self.assertNotContains(colleague.get(f"{self.inbox}?c={self.conversation.pk}"), self.url("delete", theirs))
        self.assertTrue(self.edit(self.staff, theirs, "জি, size 42 available").json()["ok"])
        self.assertTrue(AuditLog.objects.filter(action="message_edit").exists())

    def test_staff_who_lost_the_permission_can_no_longer_change_messages(self):
        theirs = self.reply("Yes")
        User.objects.filter(pk=self.admin.pk).update(is_superuser=False)
        self.assertIn(self.edit(self.staff, theirs, "No").status_code, (403, 404))

    def test_attachments(self):
        self.client.post(self.page, {"body": "", "attachment": photo("shoe.png")}, **FETCH)
        message = self.conversation.messages.last()
        self.assertTrue(self.edit(self.client, message, "ছবি দেখুন").json()["ok"])
        self.assertTrue(self.edit(self.client, message, "").json()["ok"])  # the photo is still there
        url = reverse("marketplace:attachment", args=[message.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.delete(self.client, message)
        for client in (self.client, self.staff):
            self.assertEqual(client.get(url).status_code, 404)
        bad = SimpleUploadedFile("a.pdf", b"nope", "application/pdf")
        self.assertIn("not a valid PDF", self.client.post(self.page, {"attachment": bad}, **FETCH).json()["message"])


class CountTests(ActionCase):
    def test_unread_numbers_follow_deletes_and_reading(self):
        theirs = self.reply("প্রথম reply")
        self.assertEqual(unread_count(self.buyer), 1)
        self.edit(self.staff, theirs, "প্রথম reply (updated)")
        self.assertEqual(unread_count(self.buyer), 1)  # an edit is not a new message
        self.delete(self.staff, theirs)
        self.assertEqual(unread_count(self.buyer), 0)
        self.assertEqual(self.client.get(reverse("marketplace:counts")).json()["unread"], 0)
        self.assertEqual(waiting_count(self.admin), 1)  # the customer waits again
        self.delete(self.client, self.first)
        self.assertEqual(waiting_count(self.admin), 0)

    def test_lists_refresh_themselves(self):
        self.client.post(self.page, {"body": "নতুন message"}, **FETCH)
        part = self.staff.get(self.inbox, {"list": ""}).content.decode()
        self.assertNotIn("<html", part)
        for text in ('data-live="stats"', 'data-live="waiting"', "নতুন message", 'aria-label="2 unread"'):
            self.assertIn(text, part)
        self.reply("উত্তর")
        mine = self.client.get(reverse("marketplace:inbox"), {"list": ""})
        self.assertContains(mine, "1 new")
        self.assertNotContains(mine, "<html")
        self.assertEqual(self.poll(self.client, 0, 0)["unread"], 0)  # reading it clears the number
        self.assertNotContains(self.client.get(reverse("marketplace:inbox"), {"list": ""}), "1 new")

    def test_the_newest_conversation_comes_first(self):
        Conversation.objects.create(buyer=self.buyer, subject="Other one", buyer_name="Rafi",
                                    updated_at=timezone.now() - timedelta(minutes=1))
        self.client.post(self.page, {"body": "latest"})
        page = self.client.get(reverse("marketplace:inbox")).context["page"]
        self.assertEqual(page.object_list[0], self.conversation)

    def test_staff_member_who_also_wrote_as_a_customer(self):
        mine = Conversation.objects.create(buyer=self.admin, subject="Own question", buyer_name="Boss")
        mine.add_message(self.admin, "নিজের প্রশ্ন", from_buyer=True)
        url = reverse("marketplace:thread_updates", args=[mine.pk])
        self.assertNotIn("is-mine", self.staff.get(url, {"side": "staff"}).json()["html"])
        self.assertIn("is-mine", self.staff.get(url).json()["html"])
        self.assertEqual(self.client.get(url, {"side": "staff"}).status_code, 404)  # a customer cannot ask as staff
