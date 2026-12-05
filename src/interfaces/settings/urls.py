from django.urls import include, path
from django.views.generic import RedirectView

from src.interfaces.camera import views as camera_views
from src.interfaces.library.urls import urlpatterns as library_urlpatterns
from src.interfaces.settings import views as settings_views

urlpatterns = [
    # The settings landing has no page of its own yet, so it opens on the first tab.
    path("settings/", RedirectView.as_view(pattern_name="library-list"), name="settings"),
    # Mounted without a namespace so the library URL names stay flat and every
    # existing {% url %} / reverse() reference keeps resolving unchanged.
    path("settings/library/", include(library_urlpatterns)),
    # The diagnostics page is a settings tab; the rest of the camera routes are
    # not settings pages and stay under /camera/ and /recipes/.
    path("settings/camera-diagnostics/", camera_views.CameraDiagnostics.as_view(), name="camera-diagnostics"),
    path("settings/preferences/", settings_views.Preferences.as_view(), name="app-settings"),
    path("settings/thumbnails/generate/", settings_views.GenerateThumbnails.as_view(), name="settings-thumbnails-generate"),
    path("settings/logging/", settings_views.Logging.as_view(), name="logging"),
    path("settings/logging/events/stream/", settings_views.EventLogStream.as_view(), name="logging-events-stream"),
    path("settings/logging/errors/stream/", settings_views.ErrorLogStream.as_view(), name="logging-errors-stream"),
]
