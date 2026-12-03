from pathlib import Path

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView

from config.file_validation import validate_verification_document

from .activity import record_platform_activity
from .models import (
    ProfessionalVerification,
    VerificationDecision,
    VerificationDocument,
    User,
)
from .serializers import (
    ProfessionalVerificationSerializer,
    RegistrationSerializer,
    UserSerializer,
)


class RegisterView(generics.CreateAPIView):
    serializer_class = RegistrationSerializer
    permission_classes = [permissions.AllowAny]


class LoginView(TokenObtainPairView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"


class CurrentUserView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer

    def get_object(self):
        return self.request.user


class ProfessionalVerificationView(APIView):
    parser_classes = (MultiPartParser, FormParser)
    permission_classes = (permissions.IsAuthenticated,)

    def get_mechanic(self, request):
        if request.user.role != User.Role.MECHANIC:
            raise PermissionDenied("La vérification est réservée aux réparateurs.")
        return request.user

    def get(self, request):
        mechanic = self.get_mechanic(request)
        verification = (
            ProfessionalVerification.objects.filter(user=mechanic)
            .prefetch_related("documents")
            .first()
        )
        if verification is None:
            data = {"status": ProfessionalVerification.Status.NOT_SUBMITTED}
        else:
            data = dict(ProfessionalVerificationSerializer(verification).data)
        data["mechanic_approved"] = mechanic.mechanic_approved
        data["mechanic_documents_due_at"] = mechanic.mechanic_documents_due_at
        return Response(data)

    @transaction.atomic
    def post(self, request):
        mechanic = self.get_mechanic(request)
        # Lock the user row so two simultaneous submissions cannot both pass the check.
        User.objects.select_for_update().get(pk=mechanic.pk)
        latest = ProfessionalVerification.objects.filter(user=mechanic).first()
        uploads = []
        for document_type, field_name in (
            (VerificationDocument.DocumentType.IDENTITY, "identity_document"),
            (VerificationDocument.DocumentType.BUSINESS, "business_document"),
            (VerificationDocument.DocumentType.TRAINING, "training_document"),
        ):
            upload = request.FILES.get(field_name)
            if upload is not None:
                uploads.append((document_type, upload))

        other_documents = request.FILES.getlist("other_documents")
        if len(other_documents) > 5:
            raise ValidationError(
                {"other_documents": "Vous pouvez joindre au maximum cinq documents annexes."}
            )
        uploads.extend((VerificationDocument.DocumentType.OTHER, upload) for upload in other_documents)

        if latest and latest.status == ProfessionalVerification.Status.VERIFIED:
            raise ValidationError(
                {"status": "Votre demande de vérification est déjà validée."}
            )

        can_append_documents = latest and latest.status in {
            ProfessionalVerification.Status.PENDING,
            ProfessionalVerification.Status.IN_REVIEW,
        }
        existing_documents = (
            list(latest.documents.all()) if can_append_documents else []
        )
        existing_types = {
            document.document_type
            for document in existing_documents
            if document.document_type != VerificationDocument.DocumentType.OTHER
        }
        incoming_types = {
            document_type
            for document_type, _ in uploads
            if document_type != VerificationDocument.DocumentType.OTHER
        }
        if existing_types.intersection(incoming_types):
            raise ValidationError(
                {"documents": "Ce type de justificatif a déjà été transmis."}
            )
        existing_other_count = sum(
            document.document_type == VerificationDocument.DocumentType.OTHER
            for document in existing_documents
        )
        incoming_other_count = sum(
            document_type == VerificationDocument.DocumentType.OTHER
            for document_type, _ in uploads
        )
        if existing_other_count + incoming_other_count > 5:
            raise ValidationError(
                {"other_documents": "Vous pouvez joindre au maximum cinq documents annexes."}
            )
        if len(existing_documents) + len(uploads) > 8:
            raise ValidationError(
                {"documents": "Vous pouvez joindre au maximum huit justificatifs."}
            )
        existing_size = sum(document.file.size for document in existing_documents)
        if existing_size + sum(upload.size for _, upload in uploads) > 30 * 1024 * 1024:
            raise ValidationError(
                {"documents": "La taille totale des documents ne peut pas dépasser 30 Mo."}
            )

        for _, upload in uploads:
            validate_verification_document(upload)

        if can_append_documents:
            verification = latest
            response_status = 200
        else:
            verification = ProfessionalVerification.objects.create(
                user=mechanic,
                status=ProfessionalVerification.Status.PENDING,
            )
            response_status = 201
            VerificationDecision.objects.create(
                verification=verification,
                previous_status=(
                    latest.status
                    if latest
                    else ProfessionalVerification.Status.NOT_SUBMITTED
                ),
                new_status=ProfessionalVerification.Status.PENDING,
                actor=mechanic,
            )
        for document_type, upload in uploads:
            original_filename = Path(upload.name.replace("\\", "/")).name[:255]
            VerificationDocument.objects.create(
                verification=verification,
                document_type=document_type,
                file=upload,
                original_filename=original_filename,
            )
        if uploads or response_status == 201:
            record_platform_activity(
                mechanic,
                "documents_submitted" if uploads else "verification_requested",
                (
                    "Un mécanicien a transmis des justificatifs professionnels."
                    if uploads
                    else "Un mécanicien a soumis une demande de vérification."
                ),
                "Dossier professionnel",
                verification.pk,
            )
        data = dict(ProfessionalVerificationSerializer(verification).data)
        data["mechanic_approved"] = mechanic.mechanic_approved
        data["mechanic_documents_due_at"] = mechanic.mechanic_documents_due_at
        return Response(
            data,
            status=response_status,
        )


@login_required
def download_verification_document(request, document_id):
    if not (
        request.user.is_staff
        and request.user.has_perm("accounts.view_professionalverification")
        and request.user.has_perm("accounts.view_verificationdocument")
    ):
        return HttpResponseForbidden()
    document = get_object_or_404(
        VerificationDocument.objects.select_related("verification"),
        pk=document_id,
    )
    response = FileResponse(
        document.file.open("rb"),
        as_attachment=True,
        filename=document.original_filename,
        content_type="application/octet-stream",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
