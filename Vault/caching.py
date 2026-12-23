"""Response caching for photo endpoints, cleared whenever a photo changes."""
from django.core.cache import caches
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.views.decorators.cache import cache_control, cache_page
from django.views.decorators.vary import vary_on_headers

from .models import PhotoVault

CACHE_ALIAS = 'photos'


def cache_photos(timeout):
    """Cache a view per user on the server, and make browsers always recheck."""
    def decorator(view):
        view = vary_on_headers('Authorization')(view)
        view = cache_page(timeout, cache=CACHE_ALIAS)(view)
        return cache_control(no_cache=True, max_age=0)(view)
    return decorator


@receiver([post_save, post_delete], sender=PhotoVault)
def clear_photo_cache(**kwargs):
    caches[CACHE_ALIAS].clear()
