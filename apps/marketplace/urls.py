from django.urls import path

from . import trade, views

app_name = "marketplace"
urlpatterns = [
    path("just-for-you/", views.grid, name="grid"),
    path("product/<slug:slug>/contact/", trade.contact, name="contact"),
    path("product/<slug:slug>/sample/", trade.sample_new, name="sample_new"),
    path("messages/", trade.inbox, name="inbox"),
    path("messages/<int:pk>/", trade.thread, name="thread"),
    path("messages/<int:pk>/updates/", trade.thread_updates, name="thread_updates"),
    path("messages/<int:pk>/message/<int:message_pk>/edit/", trade.message_edit, name="message_edit"),
    path("messages/<int:pk>/message/<int:message_pk>/delete/", trade.message_delete, name="message_delete"),
    path("messages/counts/", trade.counts, name="counts"),
    path("messages/notifications/", trade.notifications, name="notifications"),
    path("messages/file/<int:pk>/", trade.attachment, name="attachment"),
    path("quotations/", trade.rfqs, name="rfqs"),
    path("quotations/new/", trade.rfq_new, name="rfq_new"),
    path("quotations/<int:pk>/", trade.rfq, name="rfq"),
    path("quotations/<int:pk>/close/", trade.rfq_close, name="rfq_close"),
    path("quotes/<int:pk>/accept/", trade.quote_accept, name="quote_accept"),
    path("samples/", trade.samples, name="samples"),
    path("samples/<int:pk>/", trade.sample, name="sample"),
]
