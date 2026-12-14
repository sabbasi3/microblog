from config import Config
from contextlib import closing
from html import unescape
import re
import sqlite3
import tempfile
from datetime import datetime, timezone, timedelta
import unittest
from unittest.mock import Mock, patch
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from langdetect import LangDetectException
from flask import g
from flask_babel import force_locale
from babel.support import Translations
from app import create_app, db
from app.models import User, Post

class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = 'sqlite://'
    ELASTICSEARCH_URL = None


def require_in_memory_database(engine):
    url = engine.url
    if url.get_backend_name() != 'sqlite' or url.database not in (
            None, '', ':memory:'):
        raise RuntimeError('Refusing schema operations outside in-memory SQLite')


class DatabaseTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        self.addCleanup(self.app_context.pop)
        self.addCleanup(db.engine.dispose)
        self.addCleanup(db.session.remove)
        require_in_memory_database(db.engine)
        db.create_all()

    def tearDown(self):
        db.session.remove()
        require_in_memory_database(db.engine)
        db.drop_all()


class UserModelCase(DatabaseTestCase):
    def test_password_hashing(self):
        u = User(username='susan', email='susan@example.com')
        u.set_password('cat')
        self.assertFalse(u.check_password('dog'))
        self.assertTrue(u.check_password('cat'))

    def test_avatar(self):
        u = User(username='john', email='john@example.com')
        self.assertEqual(u.avatar(128), ('https://www.gravatar.com/avatar/'
                                         'd4c74594d841139328695756648b6bd6'
                                         '?d=identicon&s=128'))

    def test_follow(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        db.session.add(u1)
        db.session.add(u2)
        db.session.commit()
        following = db.session.scalars(u1.following.select()).all()
        followers = db.session.scalars(u2.followers.select()).all()
        self.assertEqual(following, [])
        self.assertEqual(followers, [])

        u1.follow(u2)
        db.session.commit()
        self.assertTrue(u1.is_following(u2))
        self.assertEqual(u1.following_count(), 1)
        self.assertEqual(u2.followers_count(), 1)
        u1_following = db.session.scalars(u1.following.select()).all()
        u2_followers = db.session.scalars(u2.followers.select()).all()
        self.assertEqual(u1_following[0].username, 'susan')
        self.assertEqual(u2_followers[0].username, 'john')

        u1.unfollow(u2)
        db.session.commit()
        self.assertFalse(u1.is_following(u2))
        self.assertEqual(u1.following_count(), 0)
        self.assertEqual(u2.followers_count(), 0)

    def test_follow_posts(self):
        # create four users
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        u3 = User(username='mary', email='mary@example.com')
        u4 = User(username='david', email='david@example.com')
        db.session.add_all([u1, u2, u3, u4])

        # create four posts
        now = datetime.now(timezone.utc)
        p1 = Post(body="post from john", author=u1,
                  timestamp=now + timedelta(seconds=1))
        p2 = Post(body="post from susan", author=u2,
                  timestamp=now + timedelta(seconds=4))
        p3 = Post(body="post from mary", author=u3,
                  timestamp=now + timedelta(seconds=3))
        p4 = Post(body="post from david", author=u4,
                  timestamp=now + timedelta(seconds=2))
        db.session.add_all([p1, p2, p3, p4])
        db.session.commit()

        # setup the followers
        u1.follow(u2)  # john follows susan
        u1.follow(u4)  # john follows david
        u2.follow(u3)  # susan follows mary
        u3.follow(u4)  # mary follows david
        db.session.commit()

        # check the following posts of each user
        f1 = db.session.scalars(u1.following_posts()).all()
        f2 = db.session.scalars(u2.following_posts()).all()
        f3 = db.session.scalars(u3.following_posts()).all()
        f4 = db.session.scalars(u4.following_posts()).all()
        self.assertEqual(f1, [p2, p4, p1])
        self.assertEqual(f2, [p2, p3])
        self.assertEqual(f3, [p3, p4])
        self.assertEqual(f4, [p4])


class PostManagementCase(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.owner = User(username='owner', email='owner@example.com')
        self.other = User(username='other', email='other@example.com')
        self.post = Post(body='Original post', author=self.owner, language='en',
                         timestamp=datetime(2026, 1, 1))
        self.other_post = Post(body='Another post', author=self.other,
                               language='en')
        db.session.add_all([self.owner, self.other, self.post, self.other_post])
        db.session.commit()
        self.post_id = self.post.id
        self.edit_url = f'/post/{self.post_id}/edit'
        self.delete_url = f'/post/{self.post_id}/delete'
        self.client = self.app.test_client()
        self.login(self.owner)

    def login(self, user):
        self.logout()
        with self.client.session_transaction() as session:
            session['_user_id'] = str(user.id)
            session['_fresh'] = True

    def logout(self):
        with self.client.session_transaction() as session:
            session.clear()
        g.pop('_login_user', None)

    def csrf_token(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                          response.get_data(as_text=True))
        self.assertIsNotNone(match)
        return unescape(match.group(1))

    def test_owner_edit_and_cancel(self):
        response = self.client.get(self.edit_url)
        self.assertIn(b'Original post</textarea>', response.data)
        self.assertIn(b'value="Save"', response.data)
        self.assertIn(b'href="/user/owner">Cancel</a>', response.data)
        self.client.get('/explore')
        self.assertEqual(db.session.get(Post, self.post_id).body, 'Original post')
        original = (self.post.id, self.post.user_id, self.post.timestamp)
        for body in ('x', 'x' * 140):
            with self.subTest(length=len(body)):
                token = self.csrf_token(self.edit_url)
                with patch('app.main.routes.detect', return_value='es'):
                    response = self.client.post(self.edit_url, data={
                        'post': body, 'csrf_token': token,
                        'user_id': self.other.id, 'timestamp': '2099-01-01',
                        'id': self.other_post.id})
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.location, '/user/owner')
                db.session.expire_all()
                post = db.session.get(Post, self.post_id)
                self.assertEqual((post.body, post.language), (body, 'es'))
                self.assertEqual((post.id, post.user_id, post.timestamp),
                                 original)

    def test_invalid_edit_preserves_submitted_text_and_saved_post(self):
        for body in ('', '   ', 'x' * 141):
            with self.subTest(body=body):
                token = self.csrf_token(self.edit_url)
                response = self.client.post(self.edit_url, data={
                    'post': body, 'csrf_token': token})
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'is-invalid', response.data)
                self.assertIn(body + '</textarea>',
                              response.get_data(as_text=True))
                db.session.expire_all()
                self.assertEqual(self.post.body, 'Original post')

    def test_edit_csrf_errors_are_visible_and_do_not_mutate(self):
        for token in (None, 'tampered'):
            with self.subTest(token=token):
                self.csrf_token(self.edit_url)
                data = {'post': 'Changed post'}
                if token is not None:
                    data['csrf_token'] = token
                response = self.client.post(self.edit_url, data=data)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'alert alert-danger', response.data)
                self.assertIn(b'CSRF', response.data)
                db.session.expire_all()
                self.assertEqual(self.post.body, 'Original post')

    def test_edit_language_detection_failure(self):
        token = self.csrf_token(self.edit_url)
        with patch('app.main.routes.detect',
                   side_effect=LangDetectException(0, 'No features')):
            response = self.client.post(self.edit_url, data={
                'post': '123', 'csrf_token': token})
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        self.assertEqual((self.post.body, self.post.language), ('123', ''))

    def test_management_authorization_missing_posts_and_methods(self):
        for action in ('edit', 'delete'):
            url = f'/post/{self.post_id}/{action}'
            with self.subTest(action=action):
                self.login(self.other)
                for method in ('get', 'post'):
                    response = getattr(self.client, method)(
                        url, data={'post': 'Changed'})
                    self.assertEqual(response.status_code, 403)
                    self.assertNotIn(b'Original post', response.data)
                    self.assertEqual(getattr(self.client, method)(
                        f'/post/999999/{action}').status_code, 404)
                self.logout()
                for method in ('get', 'post'):
                    response = getattr(self.client, method)(
                        url, data={'post': 'Changed'})
                    self.assertEqual(response.status_code, 302)
                    self.assertIn('/auth/login', response.location)
                self.login(self.owner)
                for method in ('put', 'patch', 'delete'):
                    self.assertEqual(
                        getattr(self.client, method)(url).status_code, 405)
        db.session.expire_all()
        self.assertEqual(self.post.body, 'Original post')

    def test_delete_confirmation_cancel_and_success(self):
        response = self.client.get(self.delete_url)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Original post', response.data)
        self.assertIn(b'permanently delete', response.data)
        self.assertIn(b'href="/user/owner">Cancel</a>', response.data)
        self.client.get('/explore')
        self.assertIsNotNone(db.session.get(Post, self.post_id))
        token = self.csrf_token(self.delete_url)
        response = self.client.post(self.delete_url, data={
            'csrf_token': token, 'post_id': self.other_post.id})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, '/user/owner')
        db.session.expire_all()
        self.assertIsNone(db.session.get(Post, self.post_id))
        self.assertIsNotNone(db.session.get(Post, self.other_post.id))
        self.assertEqual(self.owner.posts_count(), 0)
        self.assertEqual(self.other.posts_count(), 1)
        for method in ('get', 'post'):
            self.assertEqual(
                getattr(self.client, method)(self.delete_url).status_code, 404)

    def test_delete_csrf_errors_do_not_remove_post(self):
        for token in (None, 'tampered'):
            with self.subTest(token=token):
                self.csrf_token(self.delete_url)
                data = {} if token is None else {'csrf_token': token}
                response = self.client.post(self.delete_url, data=data)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'alert alert-danger', response.data)
                self.assertIn(b'CSRF', response.data)
                self.assertNotIn(b'Your post has been deleted.', response.data)
                self.assertIsNotNone(db.session.get(Post, self.post_id))

    def test_owner_controls_and_fresh_content_on_all_post_surfaces(self):
        self.owner.follow(self.other)
        db.session.commit()
        other_id = self.other_post.id
        surfaces = (
            ('/index', [self.post_id, other_id]),
            ('/explore', [self.post_id, other_id]),
            ('/user/owner', [self.post_id]),
            ('/user/other', [other_id]),
            ('/search?q=post', [self.post_id, other_id]),
        )
        with patch.object(User, 'get_task_in_progress', return_value=None), \
                patch('app.models.query_index',
                      return_value=([self.post_id, other_id], 2)):
            for url, ids in surfaces:
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    for post_id in ids:
                        self.assertIn(f'id="post{post_id}"'.encode(),
                                      response.data)
                    for action in ('edit', 'delete'):
                        link = f'href="/post/{self.post_id}/{action}"'.encode()
                        if self.post_id in ids:
                            self.assertIn(link, response.data)
                        else:
                            self.assertNotIn(link, response.data)
                        self.assertNotIn(
                            f'href="/post/{other_id}/{action}"'.encode(),
                            response.data)

            token = self.csrf_token(self.edit_url)
            with patch('app.main.routes.detect', return_value='es'):
                self.client.post(self.edit_url, data={
                    'post': 'Updated content', 'csrf_token': token})
            for url, ids in surfaces:
                if self.post_id in ids:
                    response = self.client.get(url)
                    self.assertIn(b'Updated content', response.data)
                    self.assertNotIn(b'Original post', response.data)
                    self.assertIn(
                        f'id="translation{self.post_id}"'.encode(),
                        response.data)

            token = self.csrf_token(self.edit_url)
            with patch('app.main.routes.detect', return_value='en'):
                self.client.post(self.edit_url, data={
                    'post': 'Updated English', 'csrf_token': token})
            response = self.client.get('/explore')
            self.assertNotIn(f'id="translation{self.post_id}"'.encode(),
                             response.data)
            token = self.csrf_token(self.delete_url)
            self.client.post(self.delete_url, data={'csrf_token': token})
            for url, _ in surfaces:
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(f'id="post{self.post_id}"'.encode(),
                                 response.data)
                self.assertNotIn(b'Updated English', response.data)

    def test_management_pages_escape_post_html(self):
        self.post.body = '<script>alert("post")</script>'
        db.session.commit()
        for url in (self.edit_url, self.delete_url):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertNotIn(b'<script>alert("post")</script>', response.data)
                self.assertIn(b'&lt;script&gt;', response.data)

    def test_search_hooks_update_and_remove_the_same_post(self):
        token = self.csrf_token(self.edit_url)
        updates = []
        with patch('app.models.add_to_index', side_effect=lambda index, post:
                   updates.append((index, post.id, post.body))) as add, \
                patch('app.models.remove_from_index') as remove, \
                patch('app.main.routes.detect', return_value='en'):
            response = self.client.post(self.edit_url, data={
                'post': 'Indexed replacement', 'csrf_token': token})
            self.assertEqual(response.status_code, 302)
            self.assertEqual(updates,
                             [('post', self.post_id, 'Indexed replacement')])
            add.assert_called_once()
            remove.assert_not_called()
            add.reset_mock()
            token = self.csrf_token(self.delete_url)
            response = self.client.post(self.delete_url,
                                        data={'csrf_token': token})
            self.assertEqual(response.status_code, 302)
            add.assert_not_called()
            remove.assert_called_once()
            index, deleted = remove.call_args.args
            self.assertEqual((index, deleted.id), ('post', self.post_id))

    def test_rejected_mutations_do_not_touch_post_index(self):
        with patch('app.models.add_to_index') as add, \
                patch('app.models.remove_from_index') as remove:
            for url in (self.edit_url, self.delete_url):
                token = self.csrf_token(url)
                if url == self.edit_url:
                    self.client.post(url, data={'post': '', 'csrf_token': token})
                self.client.post(url, data={'post': 'No token'})
                self.login(self.other)
                for method in ('get', 'post'):
                    getattr(self.client, method)(url, data={'post': 'Forbidden'})
                self.login(self.owner)
            add.assert_not_called()
            remove.assert_not_called()

    def test_edit_index_failure_leaves_committed_change_without_success_flash(self):
        token = self.csrf_token(self.edit_url)
        with patch('app.models.add_to_index',
                   side_effect=RuntimeError('index unavailable')), \
                patch('app.main.routes.detect', return_value='en'), \
                self.assertRaisesRegex(RuntimeError, 'index unavailable'):
            self.client.post(self.edit_url, data={
                'post': 'Committed before failure', 'csrf_token': token})
        db.session.remove()
        self.assertEqual(db.session.get(Post, self.post_id).body,
                         'Committed before failure')
        with self.client.session_transaction() as session:
            self.assertNotIn('Your post has been updated.',
                             str(session.get('_flashes', [])))

    def test_delete_index_failure_leaves_committed_deletion_without_success_flash(self):
        token = self.csrf_token(self.delete_url)
        with patch('app.models.remove_from_index',
                   side_effect=RuntimeError('index unavailable')), \
                self.assertRaisesRegex(RuntimeError, 'index unavailable'):
            self.client.post(self.delete_url, data={'csrf_token': token})
        db.session.remove()
        self.assertIsNone(db.session.get(Post, self.post_id))
        with self.client.session_transaction() as session:
            self.assertNotIn('Your post has been deleted.',
                             str(session.get('_flashes', [])))

    def test_edit_and_delete_preserve_following_order_and_counts(self):
        self.owner.follow(self.other)
        db.session.commit()
        self.assertEqual(
            [post.id for post in db.session.scalars(self.owner.following_posts())],
            [self.other_post.id, self.post_id])
        token = self.csrf_token(self.edit_url)
        with patch('app.main.routes.detect', return_value='en'):
            self.client.post(self.edit_url, data={
                'post': 'Still the older post', 'csrf_token': token})
        db.session.expire_all()
        self.assertEqual(self.owner.posts_count(), 1)
        self.assertEqual(
            [post.id for post in db.session.scalars(self.owner.following_posts())],
            [self.other_post.id, self.post_id])
        token = self.csrf_token(self.delete_url)
        self.client.post(self.delete_url, data={'csrf_token': token})
        self.assertEqual(self.owner.posts_count(), 0)
        self.assertEqual(
            [post.id for post in db.session.scalars(self.owner.following_posts())],
            [self.other_post.id])

    def test_concurrent_edit_keeps_last_writers_body_and_language_together(self):
        for body in ('Original post', 'English replacement'):
            with self.subTest(body=body):
                self.post.body = 'Original post'
                self.post.language = 'en'
                db.session.commit()
                token = self.csrf_token(self.edit_url)

                def concurrent_edit(text):
                    with Session(db.engine) as session:
                        post = session.get(Post, self.post_id)
                        post.body = 'Una publicacion'
                        post.language = 'es'
                        session.commit()
                    return 'en'

                with patch('app.main.routes.detect',
                           side_effect=concurrent_edit):
                    response = self.client.post(self.edit_url, data={
                        'post': body, 'csrf_token': token})
                self.assertEqual(response.status_code, 302)
                db.session.expire_all()
                post = db.session.get(Post, self.post_id)
                self.assertEqual((post.body, post.language), (body, 'en'))

    def test_creation_keeps_validation_and_language_rules(self):
        for body in ('', ' ', 'x' * 141):
            with self.subTest(body=body):
                token = self.csrf_token('/index')
                response = self.client.post('/index', data={
                    'post': body, 'csrf_token': token})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.owner.posts_count(), 1)
        for body, language, failure in (
                ('x', 'es', None), ('x' * 140, 'en', None),
                ('123', '', LangDetectException(0, 'No features'))):
            with self.subTest(length=len(body), failure=bool(failure)):
                token = self.csrf_token('/index')
                with patch('app.main.routes.detect', return_value=language,
                           side_effect=failure):
                    response = self.client.post('/index', data={
                        'post': body, 'csrf_token': token})
                self.assertEqual(response.status_code, 302)
                newest = db.session.scalar(
                    db.select(Post).order_by(Post.id.desc()))
                self.assertEqual((newest.body, newest.language),
                                 (body, language))

    def test_post_management_copy_is_localized(self):
        for locale in ('es', 'ur_PK'):
            with self.subTest(locale=locale), force_locale(locale):
                catalog = Translations.load('app/translations',
                                            locales=[locale])
                for url, messages in (
                    (self.edit_url, ('Edit Post', 'Save', 'Cancel')),
                    (self.delete_url, (
                        'Delete Post', 'Delete', 'Cancel',
                        'This will permanently delete your post. '
                        'This cannot be undone.')),
                    ('/explore', ('Edit', 'Delete')),
                ):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    text = unescape(response.get_data(as_text=True))
                    for message in messages:
                        translated = catalog.gettext(message)
                        self.assertNotEqual(translated, message)
                        self.assertIn(translated, text)
                token = self.csrf_token(self.edit_url)
                with patch('app.main.routes.detect', return_value='en'):
                    self.client.post(self.edit_url, data={
                        'post': 'Localized edit', 'csrf_token': token})
                response = self.client.get('/explore')
                self.assertIn(catalog.gettext('Your post has been updated.'),
                              response.get_data(as_text=True))


class DatabaseIsolationCase(unittest.TestCase):
    def test_isolated_engine_preserves_inherited_application_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = directory + '/application.db'
            with closing(sqlite3.connect(path)) as connection, connection:
                connection.execute('CREATE TABLE sentinel (value TEXT)')
                connection.execute("INSERT INTO sentinel VALUES ('keep me')")
            try:
                with patch.object(Config, 'SQLALCHEMY_DATABASE_URI',
                                  'sqlite:///' + path):
                    app = create_app(TestConfig)
                with app.app_context():
                    self.assertIsNone(app.elasticsearch)
                    require_in_memory_database(db.engine)
                    self.assertIn(db.engine.url.database, (None, '', ':memory:'))
                    with patch('app.Elasticsearch') as elasticsearch:
                        db.create_all()
                        user = User(username='isolated',
                                    email='isolated@example.com')
                        db.session.add(user)
                        db.session.add(Post(body='isolated post', author=user))
                        db.session.commit()
                        db.session.remove()
                        db.drop_all()
                        elasticsearch.assert_not_called()
                    db.engine.dispose()
                with closing(sqlite3.connect(path)) as connection:
                    self.assertEqual(
                        connection.execute('SELECT * FROM sentinel').fetchall(),
                        [('keep me',)])
                    self.assertEqual(connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall(), [('sentinel',)])
            finally:
                connection.close()

    def test_guard_rejects_file_and_remote_databases(self):
        for uri in ('sqlite:///application.db', 'postgresql://localhost/app'):
            with self.subTest(uri=uri), self.assertRaises(RuntimeError):
                require_in_memory_database(Mock(url=make_url(uri)))

    def test_rejected_fixture_never_creates_or_drops_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            class UnsafeConfig(TestConfig):
                SQLALCHEMY_DATABASE_URI = 'sqlite:///' + directory + '/unsafe.db'

            app = create_app(UnsafeConfig)
            with app.app_context():
                engine = db.engine
            try:
                with patch(__name__ + '.create_app', return_value=app), \
                        patch.object(db, 'create_all') as create, \
                        patch.object(db, 'drop_all') as drop:
                    result = unittest.TestResult()
                    UserModelCase('test_avatar').run(result)
                    self.assertEqual(len(result.errors), 1)
                    self.assertIn('Refusing schema operations',
                                  result.errors[0][1])
                    create.assert_not_called()
                    drop.assert_not_called()
                    with app.app_context(), self.assertRaises(RuntimeError):
                        UserModelCase('test_avatar').tearDown()
                    drop.assert_not_called()
            finally:
                engine.dispose()


if __name__ == '__main__':
    unittest.main(verbosity=2)