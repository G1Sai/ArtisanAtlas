"""Backend authorization primitives and a reviewed, fail-closed role matrix.

Use this for protected service/view operations, not as a substitute for
object-level checks (tenant/evidence scope, state, consent, etc.). OTP
verification is provided by django-otp's OTPMiddleware when configured.
"""

from django.core.exceptions import PermissionDenied

DOMAIN_MODELS = (
    "entity",
    "category",
    "attributedefinition",
    "attributevalue",
    "product",
    "productbatch",
    "producerprofile",
    "material",
    "materialbatch",
    "supplierprofile",
    "location",
    "craft",
    "giregistration",
    "organisation",
    "relationship",
    "provenanceevent",
    "eventinput",
    "eventoutput",
    "claim",
    "passport",
)
READ = frozenset(f"view_{model}" for model in DOMAIN_MODELS)
DRAFT_EDIT = frozenset(f"{verb}_{model}" for model in DOMAIN_MODELS for verb in ("add", "change"))
REVIEW = frozenset(
    {
        "view_verificationrecord",
        "add_verificationrecord",
        "view_evidencedocument",
        "view_private_evidence",
        "review_claim",
        "review_passport",
    }
)
ISSUE = frozenset(
    {
        "export_passport",
        "issue_passport",
        "suspend_passport",
        "withdraw_passport",
        "view_passportversion",
        "view_passportissuance",
    }
)
CONSENT = frozenset({"view_consentrecord", "add_consentrecord", "manage_consent"})
AUDIT = frozenset(
    {
        "view_auditlog",
        "view_passportversion",
        "view_passportissuance",
        "view_verificationrecord",
    }
)

# No role grants Django auth/user or group administration, deletion of
# provenance, direct editing of audit history, or generic add/change
# permissions for verification records. Consent/issuance/verification must run
# through guarded services. The future business role is deliberately absent
# until proven tenant isolation is implemented.
ROLE_PERMISSIONS = {
    "Atlas Administrator": READ
    | DRAFT_EDIT
    | frozenset({"view_evidencedocument", "add_evidencedocument"})
    | CONSENT
    | AUDIT,
    "Atlas Data Entry": READ
    | DRAFT_EDIT
    | frozenset({"view_evidencedocument", "add_evidencedocument"}),
    "Atlas Verification Officer": READ | REVIEW,
    "Atlas Passport Issuer": READ | ISSUE,
    "Atlas Auditor": READ | AUDIT,
}


def staff_has_permission(user, permission, *, otp_required=True):
    """Fail closed for disabled, anonymous, nonstaff or non-OTP sessions."""
    if not (
        user.is_authenticated and user.is_active and user.is_staff and user.has_perm(permission)
    ):
        return False
    # django-otp installs the callable on the authenticated request user.
    # A missing middleware/device must not silently become verified.
    verified = getattr(user, "is_verified", None)
    return not otp_required or (callable(verified) and bool(verified()))


def require_staff_permission(user, permission, *, otp_required=True):
    """Guard a privileged operation before any access to private records."""
    if not staff_has_permission(user, permission, otp_required=otp_required):
        raise PermissionDenied("Insufficient privileges or MFA verification.")
