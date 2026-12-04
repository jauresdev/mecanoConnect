from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.db.models import Exists, OuterRef
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from apps.accounts.activity import activity_label
from apps.accounts.models import PlatformActivity, User, VerificationDocument


@staff_member_required
def admin_dashboard(request):
    user_model = get_user_model()
    can_view_mechanics = request.user.has_perm("accounts.view_user")
    can_view_activity = request.user.has_perm("accounts.view_platformactivity")
    mechanics_pending = 0
    documents_overdue = 0
    mechanic_items = []
    overdue_items = []
    activity_items = []
    metrics = []

    account_list_url = reverse("admin:accounts_user_changelist")
    if can_view_mechanics:
        mechanics_pending_queryset = user_model.objects.filter(
            role=User.Role.MECHANIC,
            mechanic_approved=False,
        )
        mechanics_pending = mechanics_pending_queryset.count()
        document_exists = VerificationDocument.objects.filter(
            verification__user=OuterRef("pk")
        )
        overdue_queryset = (
            user_model.objects.filter(
                role=User.Role.MECHANIC,
                mechanic_approved=True,
                mechanic_documents_due_at__lt=timezone.now(),
            )
            .annotate(has_documents=Exists(document_exists))
            .filter(has_documents=False)
        )
        documents_overdue = overdue_queryset.count()

        mechanic_items = [
            {
                "title": mechanic.get_full_name() or mechanic.username,
                "detail": mechanic.email,
                "date": mechanic.date_joined,
                "url": reverse(
                    "admin:accounts_user_change",
                    args=(mechanic.pk,),
                ),
            }
            for mechanic in mechanics_pending_queryset.order_by("date_joined")[:6]
        ]
        overdue_items = [
            {
                "title": mechanic.get_full_name() or mechanic.username,
                "detail": mechanic.email,
                "date": mechanic.mechanic_documents_due_at,
                "url": reverse(
                    "admin:accounts_user_change",
                    args=(mechanic.pk,),
                ),
            }
            for mechanic in overdue_queryset.order_by("mechanic_documents_due_at")[:6]
        ]
        metrics.extend(
            (
                {
                    "label": "Comptes mécaniciens à valider",
                    "value": mechanics_pending,
                    "detail": "Validation manuelle requise",
                    "icon": "✓",
                    "url": f"{account_list_url}?mechanic_approved__exact=0",
                    "tone": "gold",
                },
                {
                    "label": "Justificatifs en retard",
                    "value": documents_overdue,
                    "detail": "À examiner au cas par cas",
                    "icon": "◷",
                    "url": f"{account_list_url}?documents_deadline=overdue",
                    "tone": "red",
                },
            )
        )
    if can_view_activity:
        activity_list_url = reverse("admin:accounts_platformactivity_changelist")
        for activity in PlatformActivity.objects.select_related("actor")[:8]:
            activity_items.append(
                {
                    "actor": activity.get_actor_display(),
                    "action": activity_label(activity.action),
                    "summary": activity.summary,
                    "date": activity.created_at,
                    "url": activity_list_url,
                }
            )
    context = {
        **admin.site.each_context(request),
        "admin_metrics": metrics,
        "can_view_mechanics": can_view_mechanics,
        "can_view_activity": can_view_activity,
        "mechanics_pending": mechanics_pending,
        "documents_overdue": documents_overdue,
        "mechanic_items": mechanic_items,
        "overdue_items": overdue_items,
        "activity_items": activity_items,
    }
    return render(request, "admin/mecanoconnect_dashboard.html", context)
