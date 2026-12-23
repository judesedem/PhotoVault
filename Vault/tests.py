"""API tests. Uploads are faked, so nothing is sent to Cloudinary.

Run with: python manage.py test --settings=photoVault.test_settings
"""
from io import BytesIO
from unittest import mock

from cloudinary_storage.storage import MediaCloudinaryStorage
from django.core.cache import caches
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Album, PhotoVault, User

PASSWORD = "a-Strong-passw0rd"


def image_file():
    buffer = BytesIO()
    Image.new("RGB", (1, 1)).save(buffer, "PNG")
    return SimpleUploadedFile("test.png", buffer.getvalue(), "image/png")


class VaultTestCase(APITestCase):
    def setUp(self):
        for alias in ("default", "photos"):  # throttle counts and responses
            caches[alias].clear()
            self.addCleanup(caches[alias].clear)
        for method, value in (("_save", "Photos/test.png"),
                              ("url", "https://example.com/test.png")):
            patcher = mock.patch.object(
                MediaCloudinaryStorage, method, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.owner = self.make_user("owner")
        self.other = self.make_user("other")

    @staticmethod
    def make_user(name, **extra):
        return User.objects.create_user(
            name, f"{name}@example.com", PASSWORD, **extra)

    @staticmethod
    def make_photo(user, title="Photo", is_public=True):
        album, _ = Album.objects.get_or_create(album="Holiday")
        return PhotoVault.objects.create(
            user=user, title=title, photo="Photos/test.png",
            album=album, is_public=is_public)

    def log_in(self, user):
        response = self.client.post(
            "/api/login/", {"username": user.username, "password": PASSWORD})
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        return response.data


class SignupTests(VaultTestCase):
    def sign_up(self, **changes):
        data = {"username": "new", "email": "new@example.com",
                "password": PASSWORD, **changes}
        return self.client.post("/api/signup/", data)

    def test_creates_user_with_hashed_password(self):
        response = self.sign_up()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertNotIn("password", response.data)
        self.assertTrue(
            User.objects.get(username="new").check_password(PASSWORD))

    def test_cannot_sign_up_as_admin(self):
        self.sign_up(role="Admin")
        user = User.objects.get(username="new")
        self.assertEqual(user.role, "User")
        self.assertFalse(user.is_staff)

    def test_rejects_duplicate_username_and_email(self):
        for field, value in (("username", "owner"),
                             ("email", "owner@example.com")):
            with self.subTest(field=field):
                response = self.sign_up(**{field: value})
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn(field, response.data)


class LoginAndLogoutTests(VaultTestCase):
    def test_login_returns_tokens_and_user(self):
        data = self.log_in(self.owner)
        self.assertTrue(data["access"])
        self.assertTrue(data["refresh"])
        self.assertEqual(data["user"]["username"], "owner")

    def test_wrong_password_is_rejected(self):
        response = self.client.post(
            "/api/login/", {"username": "owner", "password": "wrong"})
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logout_blacklists_the_refresh_token(self):
        refresh = self.log_in(self.owner)["refresh"]
        response = self.client.post("/api/logout/", {"refresh": refresh})
        self.assertEqual(response.status_code, status.HTTP_205_RESET_CONTENT)
        response = self.client.post("/api/token/refresh", {"refresh": refresh})
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logout_needs_a_valid_refresh_token(self):
        self.log_in(self.owner)
        for data in ({}, {"refresh": "not-a-token"}):
            with self.subTest(data=data):
                response = self.client.post("/api/logout/", data)
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST)


class PhotoTests(VaultTestCase):
    def test_login_is_required(self):
        for path in ("photo", "all_public_photos", "all_private_photos"):
            with self.subTest(path=path):
                response = self.client.get(f"/api/{path}/")
                self.assertEqual(
                    response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_upload_belongs_to_the_logged_in_user(self):
        self.log_in(self.owner)
        response = self.client.post("/api/photo/", {
            "title": "Beach", "album": "Trip", "photo": image_file(),
            "is_public": False, "user": "other"})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        photo = PhotoVault.objects.get()
        self.assertEqual(photo.user, self.owner)
        self.assertEqual(photo.album.album, "Trip")
        self.assertFalse(photo.is_public)

    def test_upload_reuses_an_existing_album(self):
        Album.objects.create(album="Trip")
        self.log_in(self.owner)
        self.client.post("/api/photo/", {
            "title": "Beach", "album": "Trip", "photo": image_file()})
        self.assertEqual(Album.objects.filter(album="Trip").count(), 1)
        self.assertEqual(PhotoVault.objects.count(), 1)

    def test_upload_must_be_an_image(self):
        self.log_in(self.owner)
        response = self.client.post("/api/photo/", {
            "title": "Notes", "album": "Trip",
            "photo": SimpleUploadedFile("notes.txt", b"not an image")})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("photo", response.data)

    def test_list_shows_only_your_own_photos(self):
        self.make_photo(self.owner, "Mine")
        self.make_photo(self.other, "Theirs")
        self.log_in(self.owner)
        titles = [p["title"] for p in self.client.get("/api/photo/").data]
        self.assertEqual(titles, ["Mine"])

    def test_public_list_leaves_out_private_photos(self):
        self.make_photo(self.other, "Public")
        self.make_photo(self.other, "Private", is_public=False)
        self.log_in(self.owner)
        response = self.client.get("/api/all_public_photos/")
        self.assertEqual([p["title"] for p in response.data], ["Public"])

    def test_private_list_shows_only_your_own(self):
        self.make_photo(self.owner, "Mine", is_public=False)
        self.make_photo(self.other, "Theirs", is_public=False)
        self.log_in(self.owner)
        response = self.client.get("/api/all_private_photos/")
        self.assertEqual([p["title"] for p in response.data], ["Mine"])

    def test_owner_can_update_and_delete(self):
        photo = self.make_photo(self.owner)
        self.log_in(self.owner)
        response = self.client.put(f"/api/photo/{photo.pk}/", {"title": "New"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        photo.refresh_from_db()
        self.assertEqual(photo.title, "New")
        response = self.client.delete(f"/api/photo/{photo.pk}/")
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(PhotoVault.objects.exists())

    def test_others_cannot_view_change_or_delete_a_private_photo(self):
        photo = self.make_photo(self.owner, "Mine", is_public=False)
        self.log_in(self.other)
        for method in ("get", "put", "delete"):
            with self.subTest(method=method):
                response = getattr(self.client, method)(
                    f"/api/photo/{photo.pk}/", {"title": "Hacked"})
                self.assertEqual(
                    response.status_code, status.HTTP_404_NOT_FOUND)
        photo.refresh_from_db()
        self.assertEqual(photo.title, "Mine")

    def test_requests_are_throttled(self):
        self.log_in(self.owner)
        codes = [self.client.get("/api/photo/").status_code for _ in range(11)]
        self.assertEqual(codes[:10], [status.HTTP_200_OK] * 10)
        self.assertEqual(codes[10], status.HTTP_429_TOO_MANY_REQUESTS)


class AllUsersTests(VaultTestCase):
    def test_only_staff_can_list_users(self):
        self.log_in(self.owner)
        response = self.client.get("/api/allusers/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.log_in(self.make_user("boss", is_staff=True))
        response = self.client.get("/api/allusers/")
        self.assertEqual(len(response.data), 3)


class PhotoRegressionTests(VaultTestCase):
    """Bugs that were fixed once and should stay fixed."""

    def setUp(self):
        super().setUp()
        self.photo = self.make_photo(self.owner)
        self.path = f"/api/photo/{self.photo.pk}/"

    def test_owner_can_move_a_photo_to_another_album(self):
        self.log_in(self.owner)
        response = self.client.put(self.path, {"album": "New album"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.photo.refresh_from_db()
        self.assertEqual(self.photo.album.album, "New album")

    def test_photo_page_needs_a_login(self):
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_public_photo_is_read_only_for_other_users(self):
        self.log_in(self.other)
        self.assertEqual(
            self.client.get(self.path).status_code, status.HTTP_200_OK)
        for method in ("put", "delete"):
            with self.subTest(method=method):
                response = getattr(self.client, method)(
                    self.path, {"title": "Hacked"})
                self.assertEqual(
                    response.status_code, status.HTTP_404_NOT_FOUND)
        self.photo.refresh_from_db()
        self.assertEqual(self.photo.title, "Photo")

    def test_staff_can_view_but_not_change_a_private_photo(self):
        private = self.make_photo(self.owner, is_public=False)
        self.log_in(self.make_user("boss", is_staff=True))
        path = f"/api/photo/{private.pk}/"
        self.assertEqual(self.client.get(path).status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.delete(path).status_code, status.HTTP_404_NOT_FOUND)


class CachingTests(VaultTestCase):
    def setUp(self):
        super().setUp()
        self.photo = self.make_photo(self.owner)
        self.path = f"/api/photo/{self.photo.pk}/"

    def test_repeat_requests_are_served_from_the_cache(self):
        self.log_in(self.owner)
        self.client.get(self.path)
        # update() sends no signal, so only a cached response keeps the title
        PhotoVault.objects.update(title="Changed")
        self.assertEqual(self.client.get(self.path).data["title"], "Photo")

    def test_browsers_are_told_to_recheck(self):
        self.log_in(self.owner)
        header = self.client.get(self.path)["Cache-Control"]
        self.assertIn("no-cache", header)
        self.assertIn("max-age=0", header)

    def test_changes_show_immediately(self):
        self.log_in(self.owner)
        self.client.get(self.path)
        self.client.put(self.path, {"title": "New"})
        self.assertEqual(self.client.get(self.path).data["title"], "New")
        self.client.delete(self.path)
        self.assertEqual(
            self.client.get(self.path).status_code, status.HTTP_404_NOT_FOUND)

    def test_photo_made_private_disappears_for_others(self):
        self.log_in(self.other)
        self.client.get(self.path)
        self.photo.is_public = False
        self.photo.save()
        self.assertEqual(
            self.client.get(self.path).status_code, status.HTTP_404_NOT_FOUND)

    def test_changing_a_photo_does_not_reset_throttling(self):
        self.log_in(self.owner)
        for _ in range(10):
            self.client.put(self.path, {"title": "New"})
        response = self.client.put(self.path, {"title": "New"})
        self.assertEqual(
            response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
