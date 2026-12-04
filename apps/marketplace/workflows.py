from apps.accounts.activity import record_platform_activity

from .models import Notification, QuoteEvent


def record_quote_event(quote, actor, action, details, recipient=None):
    QuoteEvent.objects.create(
        quote=quote,
        actor=actor,
        action=action,
        details=details,
    )
    record_platform_activity(
        actor,
        f"quote_{action}",
        f"Action « {action.replace('_', ' ')} » sur la demande #{quote.pk}.",
        "Demande d’intervention",
        quote.pk,
    )
    if recipient is not None and recipient.pk != getattr(actor, "pk", None):
        Notification.objects.create(
            recipient=recipient,
            quote=quote,
            event=action,
            message=details,
        )
