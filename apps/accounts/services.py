from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.marketplace.models import Notification, RepairShop

from .activity import record_platform_activity
from .models import ProfessionalVerification, User


def sync_professional_verification_badges(user):
    latest = ProfessionalVerification.objects.filter(user=user).first()
    is_verified = (
        user.is_active
        and latest is not None
        and latest.status == ProfessionalVerification.Status.VERIFIED
    )
    RepairShop.objects.filter(owner=user).update(is_verified=is_verified)


@transaction.atomic
def approve_mechanic_account(user, actor):
    user = User.objects.select_for_update().get(pk=user.pk)
    if user.role != User.Role.MECHANIC or user.mechanic_approved:
        return False, 0

    approved_at = timezone.now()
    documents_due_at = approved_at + timedelta(days=90)
    user.mechanic_approved = True
    user.mechanic_approved_at = approved_at
    user.mechanic_documents_due_at = documents_due_at
    user.mechanic_approved_by = actor
    user.save(
        update_fields=(
            "mechanic_approved",
            "mechanic_approved_at",
            "mechanic_documents_due_at",
            "mechanic_approved_by",
        )
    )
    pending_shops = list(
        RepairShop.objects.filter(
            owner=user,
            publication_status=RepairShop.PublicationStatus.PENDING,
        )
    )
    for shop in pending_shops:
        shop.publication_status = RepairShop.PublicationStatus.APPROVED
        shop.publication_review_note = ""
        shop.publication_reviewed_at = approved_at
        shop.publication_reviewed_by = actor
        shop.save(
            update_fields=(
                "publication_status",
                "publication_review_note",
                "publication_reviewed_at",
                "publication_reviewed_by",
                "updated_at",
            )
        )
        record_platform_activity(
            actor,
            "repair_shop_auto_published",
            f"L’atelier « {shop.name} » a été publié après validation du compte mécanicien.",
            "Atelier",
            shop.pk,
        )

    due_date = timezone.localtime(documents_due_at).strftime("%d/%m/%Y")
    shop_notice = (
        f" {len(pending_shops)} atelier(s) soumis ont également été publiés."
        if pending_shops
        else ""
    )
    Notification.objects.create(
        recipient=user,
        event="mechanic_account_approved",
        message=(
            "Votre compte mécanicien a été validé."
            f"{shop_notice} Vous pouvez transmettre vos justificatifs "
            f"jusqu’au {due_date}; l’absence de diplôme d’État n’est pas bloquante."
        ),
    )
    record_platform_activity(
        actor,
        "mechanic_account_approved",
        f"Le compte mécanicien « {user.username} » a été validé.",
        "Compte mécanicien",
        user.pk,
    )
    return True, len(pending_shops)
