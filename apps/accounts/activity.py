from .models import PlatformActivity


ACTIVITY_LABELS = {
    "account_registered": "Inscription",
    "account_created_by_admin": "Compte créé par l’administration",
    "mechanic_account_approved": "Compte mécanicien validé",
    "mechanic_account_activation_changed": "État du compte modifié",
    "documents_submitted": "Justificatifs transmis",
    "verification_requested": "Demande de vérification",
    "professional_verification_decided": "Justificatif examiné",
    "repair_shop_created": "Atelier créé",
    "repair_shop_submitted": "Atelier soumis",
    "repair_shop_auto_published": "Atelier publié",
    "repair_shop_updated": "Atelier modifié",
    "repair_shop_admin_status_changed": "Publication modifiée",
    "request_created": "Demande de réparation",
    "request_accepted": "Demande acceptée",
    "request_declined": "Demande refusée",
    "message_received": "Message reçu",
    "quote_sent": "Devis envoyé",
    "quote_changes_requested": "Modification de devis demandée",
    "appointment_proposed": "Rendez-vous proposé",
    "appointment_confirmed": "Rendez-vous confirmé",
    "appointment_cancelled": "Rendez-vous annulé",
    "work_started": "Intervention démarrée",
    "request_cancelled": "Demande annulée",
    "reported": "Demande signalée",
    "report_resolved": "Signalement traité",
    "review_created": "Avis client",
    "review_approved": "Avis approuvé",
    "review_hidden": "Avis masqué",
}


def record_platform_activity(actor, action, summary, target_type="", target_id=""):
    return PlatformActivity.objects.create(
        actor=actor,
        action=action,
        summary=summary[:500],
        target_type=target_type[:60],
        target_id=str(target_id)[:64] if target_id else "",
    )


def activity_label(action):
    normalized_action = action.replace("quote_", "", 1)
    return ACTIVITY_LABELS.get(
        action,
        ACTIVITY_LABELS.get(
            normalized_action,
            normalized_action.replace("_", " ").capitalize(),
        ),
    )
