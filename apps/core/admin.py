from django.contrib import admin

from .models import Banner, ContactMessage, GalleryImage, NewsletterSubscriber

admin.site.register([Banner, ContactMessage, GalleryImage, NewsletterSubscriber])
