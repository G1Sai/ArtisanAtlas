from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.urls import reverse
from .models import Entity, Kind, Category, Passport, Relationship, AuditLog
from .services import transition

@override_settings(SECURE_SSL_REDIRECT=False)
class PassportTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_superuser("owner","owner@example.invalid","test-only-password-123")
        self.product=Entity.objects.create(kind=Kind.PRODUCT,name="Example product",category=Category.WOOD)
        self.person=Entity.objects.create(kind=Kind.ARTISAN,name="Example maker",consent=True)
        self.p=Passport.objects.create(entity=self.product)
        self.a=Passport.objects.create(entity=self.person)
    def url(self,p): return reverse("passport",args=[p.public_id])
    def test_lifecycle_and_reverse(self):
        self.assertEqual(self.client.get(self.url(self.p)).status_code,404)
        transition(self.p.pk,self.admin,True)
        transition(self.a.pk,self.admin,True)
        Relationship.objects.create(source=self.product,target=self.person,kind="produced_by",published=True)
        self.assertContains(self.client.get(self.url(self.p)),"Example maker")
        self.assertContains(self.client.get(self.url(self.a)),"Example product")
        transition(self.p.pk,self.admin,True)
        self.assertEqual(AuditLog.objects.filter(passport=self.p).count(),1)
        transition(self.p.pk,self.admin,False)
        self.assertEqual(self.client.get(self.url(self.p)).status_code,410)
        self.assertNotContains(self.client.get(self.url(self.a)),"Example product")
    def test_consent(self):
        self.person.consent=False
        self.person.save()
        with self.assertRaises(ValidationError): transition(self.a.pk,self.admin,True)
        self.person.consent=True
        self.person.save()
        transition(self.a.pk,self.admin,True)
        self.person.consent=False
        self.person.save()
        self.assertEqual(self.client.get(self.url(self.a)).status_code,404)
    def test_qr_permissions(self):
        transition(self.p.pk,self.admin,True)
        url=reverse("qr",args=[self.p.public_id])
        self.assertEqual(self.client.get(url).status_code,302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url)["Content-Type"],"image/svg+xml")
    def test_invalid_link(self):
        with self.assertRaises(ValidationError):
            Relationship(source=self.person,target=self.product,kind="contains").full_clean()
    def test_immutable_identifier(self):
        self.p.public_id="replacement"
        with self.assertRaises(ValidationError): self.p.save()
