from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from core.models import AppearancePreference


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class AppearanceTests(TestCase):
    url = "/api/account/appearance/"

    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.alex = user_model.objects.create_user(username="alex")
        cls.blair = user_model.objects.create_user(username="blair", is_superuser=True)

    def save(self, palette, client=None):
        return (client or self.client).patch(self.url, {"palette": palette}, content_type="application/json")

    def test_default_applies_without_creating_account_state(self):
        self.client.force_login(self.alex)
        self.assertEqual(self.client.get(self.url).json(), {"palette": "original", "mode": "dark"})
        shell = self.client.get("/")
        self.assertContains(shell, 'data-mv-palette="original"')
        self.assertIn("no-store", shell.headers["Cache-Control"])
        self.assertFalse(AppearancePreference.objects.exists())

    def test_saved_palette_is_rendered_before_the_stylesheet_only_for_its_owner(self):
        self.client.force_login(self.alex)
        self.assertEqual(self.save("ocean").json(), {"palette": "ocean", "mode": "dark"})
        other_browser = Client()
        other_browser.force_login(self.alex)
        self.assertContains(other_browser.get("/"), 'data-mv-palette="ocean"')
        self.client.force_login(self.blair)
        self.assertContains(self.client.get("/"), 'data-mv-palette="original"')
        self.assertEqual(self.save("plum").status_code, 200)
        self.assertEqual(other_browser.get(self.url).json(), {"palette": "ocean", "mode": "dark"})
        self.assertEqual(self.save("original", other_browser).json(), {"palette": "original", "mode": "dark"})
        self.assertFalse(AppearancePreference.objects.filter(user=self.alex).exists())
        self.assertEqual(self.client.get(self.url).json(), {"palette": "plum", "mode": "dark"})

    def test_curated_palettes_are_supported(self):
        self.client.force_login(self.alex)
        for palette in ("original", "ocean", "plum", "forest", "ember", "graphite", "midnight"):
            with self.subTest(palette=palette):
                response = self.save(palette)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(self.client.get(self.url).json(), {"palette": palette, "mode": "dark"})

    def test_rejects_invalid_styles_and_other_account_fields(self):
        self.client.force_login(self.alex)
        for palette in ("", "light", "</style>", ["ocean"], None):
            with self.subTest(palette=palette):
                self.assertEqual(self.save(palette).status_code, 400)
        self.assertEqual(self.client.patch(
            self.url, {"palette": "plum", "user": self.blair.pk}, content_type="application/json",
        ).status_code, 400)
        self.assertFalse(AppearancePreference.objects.exists())

    def test_session_and_csrf_are_required(self):
        self.assertEqual(self.save("plum").status_code, 302)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.alex)
        self.assertEqual(self.save("plum", client).status_code, 403)
        client.get("/")
        csrf = client.cookies["csrftoken"].value
        self.assertEqual(client.patch(
            self.url, {"palette": "plum"}, content_type="application/json", headers={"X-CSRFToken": csrf},
        ).status_code, 200)

    def test_account_deletion_cascades_preference(self):
        AppearancePreference.objects.create(user=self.alex, palette="ocean")
        get_user_model().objects.filter(pk=self.alex.pk).delete()
        self.assertFalse(AppearancePreference.objects.exists())

    def test_mode_persists_on_initial_html_and_palette_only_patch_keeps_it(self):
        self.client.force_login(self.alex)
        result = self.client.patch(self.url, {"mode": "system", "palette": "ember"}, content_type="application/json")
        self.assertEqual(result.json(), {"mode": "system", "palette": "ember"})
        self.assertContains(self.client.get("/"), 'data-mv-mode="system"')
        self.assertEqual(self.save("original").json(), {"mode": "system", "palette": "original"})
        self.assertTrue(AppearancePreference.objects.filter(user=self.alex).exists())
        self.assertEqual(self.client.patch(self.url, {"mode": "dark"}, content_type="application/json").status_code, 200)
        self.assertFalse(AppearancePreference.objects.filter(user=self.alex).exists())

    def test_invalid_mode_does_not_modify_palette_or_mode(self):
        self.client.force_login(self.alex)
        self.save("forest")
        for value in ("auto", True, [], None):
            response = self.client.patch(self.url, {"mode": value, "palette": "ocean"}, content_type="application/json")
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(self.url).json(), {"mode": "dark", "palette": "forest"})
