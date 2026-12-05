import datetime
import json
from collections.abc import Mapping
from urllib.parse import urlencode

import attrs

from django import http, shortcuts, urls
from django.conf import settings as django_settings
from django.forms.boundfield import BoundField
from django.utils import timezone
from django.views import generic

from src.application.usecases.images import trigger_thumbnail_generation as trigger_thumbnail_generation_uc
from src.application.usecases.logs import read_error_log as read_error_log_uc
from src.application.usecases.logs import read_event_log as read_event_log_uc
from src.application.usecases.settings import get_app_settings as get_app_settings_uc
from src.application.usecases.settings import update_app_settings as update_app_settings_uc
from src.domain.logs.dataclasses import ErrorLogEntry, EventLogEntry
from src.interfaces import forms

_TEMPLATE = "settings/preferences.html"
_LOGGING_TEMPLATE = "settings/logging.html"
_EVENT_ROWS_TEMPLATE = "settings/partials/_event_rows.html"
_ERROR_CARDS_TEMPLATE = "settings/partials/_error_cards.html"


class Preferences(generic.View):
    """
    Show and edit the user-adjustable application settings.

    On GET the form is seeded with the current values, which are the env
    defaults until something is saved and the database values thereafter. A
    valid POST saves every value and takes effect immediately, without a restart.
    """

    def get(self, request: http.HttpRequest) -> http.HttpResponse:
        form = forms.Preferences(initial=self._current_initial())
        return self._render(request, form, thumbnail_banner=_thumbnail_banner(request))

    def post(self, request: http.HttpRequest) -> http.HttpResponse:
        form = forms.Preferences(request.POST)
        if not form.is_valid():
            return self._render(request, form)

        update_app_settings_uc.update_app_settings(values=form.to_app_settings())

        # Re-read so the reloaded form reflects exactly what was persisted.
        saved_form = forms.Preferences(initial=self._current_initial())
        return self._render(request, saved_form, saved=True)

    @staticmethod
    def _current_initial() -> dict[str, object]:
        return forms.Preferences.initial_from(get_app_settings_uc.get_app_settings())

    def _render(
        self,
        request: http.HttpRequest,
        form: forms.Preferences,
        *,
        saved: bool = False,
        thumbnail_banner: "_ThumbnailBanner | None" = None,
    ) -> http.HttpResponse:
        return shortcuts.render(
            request,
            _TEMPLATE,
            {
                "form": form,
                "fieldsets": self._fieldsets(form),
                "show_advanced": bool(form["show_advanced_settings"].value()),
                "saved": saved,
                "thumbnail_banner": thumbnail_banner,
                "active_tab": "preferences",
            },
        )

    @staticmethod
    def _fieldsets(form: forms.Preferences) -> "list[_Fieldset]":
        """
        Group the form's bound fields into the app sections declared in
        ``settings.CONSTANCE_CONFIG_FIELDSETS`` so the page mirrors the rest of
        Filmcase.

        Each field is tagged with whether it is an advanced setting (per
        ``settings.CONSTANCE_ADVANCED_SETTINGS``) so the template can hide the
        advanced ones until the viewer opts in. A section whose fields are all
        advanced is tagged too, so its heading hides along with its fields.

        The section that holds ``THUMBNAIL_WIDTHS`` also carries the thumbnail
        action, so the "Generate thumbnails" button renders at the end of that
        section rather than the template hard-coding a section name.
        """
        advanced_keys = django_settings.CONSTANCE_ADVANCED_SETTINGS
        toggle_key = django_settings.CONSTANCE_ADVANCED_TOGGLE_KEY
        sections: list[_Fieldset] = []
        for title, keys in django_settings.CONSTANCE_CONFIG_FIELDSETS.items():
            # The page-wide advanced toggle is rendered as a standalone control, so
            # it is dropped from the grouped sections even though its fieldset exists
            # to satisfy constance's config/fieldset consistency check.
            rendered_keys = tuple(key for key in keys if key != toggle_key)
            if not rendered_keys:
                continue
            fields = [_Field(bound=form[key.lower()], is_advanced=key in advanced_keys) for key in rendered_keys]
            sections.append(
                _Fieldset(
                    title=title,
                    fields=fields,
                    show_thumbnail_action="THUMBNAIL_WIDTHS" in rendered_keys,
                    is_fully_advanced=all(field.is_advanced for field in fields),
                )
            )
        return sections


class GenerateThumbnails(generic.View):
    """
    Pre-generate cached thumbnails for the whole collection from the web app,
    then redirect back to Preferences with a banner describing the outcome.
    """

    def post(self, request: http.HttpRequest) -> http.HttpResponse:
        try:
            summary = trigger_thumbnail_generation_uc.trigger_thumbnail_generation()
        except trigger_thumbnail_generation_uc.CeleryWorkerUnavailable:
            return self._redirect({"thumbnails": "no-worker"})

        if summary.ran_in_background:
            return self._redirect({"thumbnails": "started"})
        return self._redirect(
            {"thumbnails": "queued", "enqueued": summary.enqueued, "cached": summary.already_cached}
        )

    @staticmethod
    def _redirect(params: Mapping[str, object]) -> http.HttpResponse:
        return shortcuts.redirect(f"{urls.reverse('app-settings')}?{urlencode(params)}")


class Logging(generic.View):
    """
    Show the log files on disk: a tab of published events and a tab of errors
    with their tracebacks, newest first, each a bounded most-recent window that
    then live-updates by polling for lines appended since.
    """

    def get(self, request: http.HttpRequest) -> http.HttpResponse:
        events = read_event_log_uc.read_event_log()
        errors = read_error_log_uc.read_error_log()
        event_rows = [_EventRow.from_entry(entry) for entry in events.entries]
        error_rows = [_ErrorRow.from_entry(entry) for entry in errors.entries]
        requested_tab = request.GET.get("tab")
        return shortcuts.render(
            request,
            _LOGGING_TEMPLATE,
            {
                "event_rows": event_rows,
                "error_rows": error_rows,
                "event_types": sorted({row.event_type for row in event_rows}),
                "events_cursor": events.cursor,
                "errors_cursor": errors.cursor,
                "event_count": len(event_rows),
                "error_count": len(error_rows),
                "errors_active": requested_tab == "errors",
                "active_tab": "logging",
            },
        )


class EventLogStream(generic.View):
    """
    Return the event rows appended since the ``after`` byte offset, newest
    first, for the Events tab's live updates.
    """

    def get(self, request: http.HttpRequest) -> http.HttpResponse:
        page = read_event_log_uc.read_event_log(after_offset=_offset_param(request))
        return shortcuts.render(
            request,
            _EVENT_ROWS_TEMPLATE,
            {
                "event_rows": [_EventRow.from_entry(entry) for entry in page.entries],
                "events_cursor": page.cursor,
                "with_cursor": True,
            },
        )


class ErrorLogStream(generic.View):
    """
    Return the error cards appended since the ``after`` byte offset, newest
    first, for the Errors tab's live updates.
    """

    def get(self, request: http.HttpRequest) -> http.HttpResponse:
        page = read_error_log_uc.read_error_log(after_offset=_offset_param(request))
        return shortcuts.render(
            request,
            _ERROR_CARDS_TEMPLATE,
            {
                "error_rows": [_ErrorRow.from_entry(entry) for entry in page.entries],
                "errors_cursor": page.cursor,
                "with_cursor": True,
            },
        )


@attrs.frozen
class _EventRow:
    """A single event serialized for the template, with a lowercased
    ``search_text`` the client filters against."""

    timestamp: str
    event_type: str
    domain: str
    data_items: tuple[tuple[str, str], ...]
    search_text: str

    @classmethod
    def from_entry(cls, entry: EventLogEntry) -> "_EventRow":
        items = tuple((key, _stringify(value)) for key, value in entry.data.items())
        pairs = " ".join(f"{key} {value}" for key, value in items)
        return cls(
            timestamp=_format_timestamp(entry.timestamp),
            event_type=entry.event_type,
            domain=entry.event_type.split(".", 1)[0],
            data_items=items,
            search_text=f"{entry.event_type} {pairs}".lower(),
        )


@attrs.frozen
class _ErrorRow:
    """A single error serialized for the template, with a lowercased
    ``search_text`` the client filters against."""

    timestamp: str
    exception_type: str
    message: str
    logger: str
    traceback: str
    search_text: str

    @classmethod
    def from_entry(cls, entry: ErrorLogEntry) -> "_ErrorRow":
        return cls(
            timestamp=_format_timestamp(entry.timestamp),
            exception_type=entry.exception_type or "Error",
            message=entry.message,
            logger=entry.logger,
            traceback=entry.traceback,
            search_text=f"{entry.exception_type} {entry.message} {entry.logger}".lower(),
        )


@attrs.frozen
class _Field:
    bound: BoundField
    is_advanced: bool


@attrs.frozen
class _Fieldset:
    title: str
    fields: list[_Field]
    show_thumbnail_action: bool
    is_fully_advanced: bool


@attrs.frozen
class _ThumbnailBanner:
    message: str
    is_error: bool


def _int_param(request: http.HttpRequest, name: str) -> int:
    try:
        return max(0, int(request.GET.get(name, "0")))
    except (TypeError, ValueError):
        return 0


def _thumbnail_banner(request: http.HttpRequest) -> "_ThumbnailBanner | None":
    """
    Build the banner for a thumbnail run's outcome from the redirect's query
    flags, or None when there is no thumbnail flag on the request.
    """
    status = request.GET.get("thumbnails")
    if status == "no-worker":
        return _ThumbnailBanner(
            message="No image worker is running to generate thumbnails. Start one with 'make worker'.",
            is_error=True,
        )
    if status == "started":
        return _ThumbnailBanner(message="Generating thumbnails in the background.", is_error=False)
    if status == "queued":
        enqueued = _int_param(request, "enqueued")
        cached = _int_param(request, "cached")
        if enqueued == 0:
            message = "Thumbnails are already up to date."
        elif cached:
            message = f"Queued {enqueued} thumbnails for generation ({cached} already cached)."
        else:
            message = f"Queued {enqueued} thumbnails for generation."
        return _ThumbnailBanner(message=message, is_error=False)
    return None


def _format_timestamp(moment: "datetime.datetime") -> str:
    """Render a log timestamp in the configured timezone for display."""
    return timezone.localtime(moment).strftime("%Y-%m-%d %H:%M:%S")


def _stringify(value: object) -> str:
    """
    Render an event payload value for display. Strings are shown as-is;
    everything else (numbers, booleans, lists) is rendered as compact JSON so
    it reads the way it does in the log file.
    """
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _offset_param(request: http.HttpRequest) -> "int | None":
    """Read the ``after`` byte-offset cursor from a poll request, or None."""
    raw = request.GET.get("after")
    if raw is None:
        return None
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return None
