from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.db.models import Exists, OuterRef
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from apps.marketplace.models import Notification

from .activity import ACTIVITY_LABELS, activity_label, record_platform_activity
from .models import (
    PlatformActivity,
    ProfessionalVerification,
    User,
    VerificationDecision,
    VerificationDocument,
)
from .services import approve_mechanic_account, sync_professional_verification_badges


class DocumentsDeadlineFilter(admin.SimpleListFilter):
    title = "délai des justificatifs"
    parameter_name = "documents_deadline"

    def lookups(self, request, model_admin):
        return (("overdue", "Échéance dépassée"),)

    def queryset(self, request, queryset):
        if self.value() != "overdue":
            return queryset
        has_documents = VerificationDocument.objects.filter(
            verification__user=OuterRef("pk")
        )
        return queryset.annotate(
            has_documents=Exists(has_documents)
        ).filter(
            mechanic_approved=True,
            mechanic_documents_due_at__lt=timezone.now(),
            has_documents=False,
        )


class ActivityActionFilter(admin.SimpleListFilter):
    title = "type d’action"
    parameter_name = "action"

    def lookups(self, request, model_admin):
        return tuple(ACTIVITY_LABELS.items())

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(action=self.value())
        return queryset


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = (
        (None, {"fields": ("username", "email")}),
        (
            "Profil mécanicien",
            {
                "fields": (
                    "first_name",
                    "last_name",
                    "phone",
                    "role",
                    "vehicle_scope",
                    "profile_photo",
                )
            },
        ),
        (
            "Validation du compte",
            {
                "fields": (
                    "mechanic_approved",
                    "mechanic_approved_at",
                    "mechanic_documents_due_at",
                    "mechanic_approved_by",
                )
            },
        ),
    )
    list_display = (
        "username",
        "email",
        "approval_status",
        "mechanic_documents_due_at",
        "account_status",
    )
    list_filter = ("mechanic_approved", "is_active", DocumentsDeadlineFilter)
    search_fields = ("username", "first_name", "last_name", "email", "phone")
    readonly_fields = (
        "username",
        "email",
        "first_name",
        "last_name",
        "phone",
        "role",
        "vehicle_scope",
        "profile_photo",
        "mechanic_approved",
        "mechanic_approved_at",
        "mechanic_documents_due_at",
        "mechanic_approved_by",
    )
    actions = ("approve_selected_mechanics",)

    def get_queryset(self, request):
        return super().get_queryset(request).filter(role=User.Role.MECHANIC)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Validation")
    def approval_status(self, user):
        return "Compte validé" if user.mechanic_approved else "À valider"

    @admin.display(description="État du compte")
    def account_status(self, user):
        return "Actif" if user.is_active else "Désactivé"

    @admin.action(description="Valider les comptes mécaniciens sélectionnés")
    def approve_selected_mechanics(self, request, queryset):
        approved_count = 0
        published_count = 0
        for user in queryset.order_by("pk"):
            approved, published = approve_mechanic_account(user, request.user)
            approved_count += int(approved)
            published_count += published
        self.message_user(
            request,
            (
                f"{approved_count} compte(s) validé(s) et "
                f"{published_count} atelier(s) publié(s)."
            ),
            messages.SUCCESS,
        )

    def save_model(self, request, obj, form, change):
        was_active = (
            User.objects.filter(pk=obj.pk).values_list("is_active", flat=True).first()
            if change
            else obj.is_active
        )
        super().save_model(request, obj, form, change)
        if not change:
            record_platform_activity(
                request.user,
                "account_created_by_admin",
                f"Le compte « {obj.username} » a été créé depuis l’administration.",
                "Compte",
                obj.pk,
            )
        if was_active != obj.is_active:
            sync_professional_verification_badges(obj)
            record_platform_activity(
                request.user,
                "mechanic_account_activation_changed",
                (
                    f"Le compte « {obj.username} » a été "
                    f"{'activé' if obj.is_active else 'désactivé'}."
                ),
                "Compte mécanicien",
                obj.pk,
            )


class VerificationAdminForm(forms.ModelForm):
    status = forms.ChoiceField(
        choices=(
            (ProfessionalVerification.Status.PENDING, "En attente"),
            (ProfessionalVerification.Status.IN_REVIEW, "En cours de vérification"),
            (ProfessionalVerification.Status.VERIFIED, "Vérifié"),
            (ProfessionalVerification.Status.REJECTED, "Refusé"),
        )
    )

    class Meta:
        model = ProfessionalVerification
        fields = ("status", "rejection_reason")
        widgets = {"rejection_reason": forms.Textarea(attrs={"rows": 4})}

    def clean(self):
        cleaned_data = super().clean()
        if (
            cleaned_data.get("status") == ProfessionalVerification.Status.REJECTED
            and not cleaned_data.get("rejection_reason", "").strip()
        ):
            self.add_error("rejection_reason", "Un motif est obligatoire pour un refus.")
        return cleaned_data


class VerificationDocumentInline(admin.TabularInline):
    model = VerificationDocument
    fields = ("document_type", "original_filename", "uploaded_at", "secure_download")
    readonly_fields = fields
    extra = 0
    can_delete = False

    @admin.display(description="Accès sécurisé")
    def secure_download(self, document):
        url = reverse(
            "verification-document-download",
            kwargs={"document_id": document.pk},
        )
        return format_html('<a href="{}">Télécharger le justificatif</a>', url)

    def has_add_permission(self, request, obj=None):
        return False


class VerificationDecisionInline(admin.TabularInline):
    model = VerificationDecision
    fields = ("previous_status", "new_status", "reason", "actor", "created_at")
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(ProfessionalVerification)
class ProfessionalVerificationAdmin(admin.ModelAdmin):
    form = VerificationAdminForm
    list_display = ("user", "status", "submitted_at", "reviewed_at", "reviewed_by")
    list_filter = ("status", "submitted_at")
    search_fields = ("user__username", "user__first_name", "user__last_name", "user__email")
    readonly_fields = ("user", "submitted_at", "reviewed_at", "reviewed_by")
    fields = ("user", "status", "rejection_reason", "submitted_at", "reviewed_at", "reviewed_by")
    inlines = (VerificationDocumentInline, VerificationDecisionInline)

    def save_model(self, request, obj, form, change):
        previous = ProfessionalVerification.objects.get(pk=obj.pk) if change else None
        previous_status = previous.status if previous else None
        previous_reason = previous.rejection_reason if previous else ""
        status_changed = change and previous_status != obj.status
        reason_changed = change and previous_reason != obj.rejection_reason
        if obj.status != ProfessionalVerification.Status.REJECTED:
            obj.rejection_reason = ""
        if status_changed or reason_changed:
            obj.reviewed_by = request.user
            obj.reviewed_at = timezone.now()
        super().save_model(request, obj, form, change)
        if status_changed or reason_changed:
            VerificationDecision.objects.create(
                verification=obj,
                previous_status=previous_status,
                new_status=obj.status,
                reason=obj.rejection_reason,
                actor=request.user,
            )
            sync_professional_verification_badges(obj.user)
            record_platform_activity(
                request.user,
                "professional_verification_decided",
                f"Le dossier professionnel de « {obj.user.username} » a été "
                f"{obj.get_status_display().lower()}.",
                "Dossier professionnel",
                obj.pk,
            )
            latest_verification_id = (
                ProfessionalVerification.objects.filter(user=obj.user)
                .values_list("pk", flat=True)
                .first()
            )
            if latest_verification_id == obj.pk:
                status_message = {
                    ProfessionalVerification.Status.PENDING: (
                        "Votre demande de vérification est en attente."
                    ),
                    ProfessionalVerification.Status.IN_REVIEW: (
                        "Votre demande de vérification est en cours d’examen."
                    ),
                    ProfessionalVerification.Status.VERIFIED: (
                        "Votre profil professionnel est maintenant vérifié."
                    ),
                    ProfessionalVerification.Status.REJECTED: (
                        "Votre demande de vérification a été refusée."
                    ),
                }.get(obj.status, "Le statut de votre vérification a été mis à jour.")
                if (
                    obj.status == ProfessionalVerification.Status.REJECTED
                    and obj.rejection_reason
                ):
                    status_message += f" Motif : {obj.rejection_reason}"
                Notification.objects.create(
                    recipient=obj.user,
                    event=f"professional_verification_{obj.status}",
                    message=status_message,
                )
            self.message_user(
                request,
                "La décision de vérification a été enregistrée.",
                messages.SUCCESS,
            )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PlatformActivity)
class PlatformActivityAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "actor_display",
        "action_display",
        "summary",
        "target_type",
        "target_id",
    )
    list_filter = (ActivityActionFilter, "created_at")
    search_fields = ("actor__username", "actor__email", "summary", "target_type", "target_id")
    date_hierarchy = "created_at"
    readonly_fields = (
        "actor",
        "action",
        "summary",
        "target_type",
        "target_id",
        "created_at",
    )

    @admin.display(description="Utilisateur")
    def actor_display(self, activity):
        return activity.get_actor_display()

    @admin.display(description="Action")
    def action_display(self, activity):
        return activity_label(activity.action)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
