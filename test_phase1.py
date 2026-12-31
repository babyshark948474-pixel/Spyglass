import re
import unittest
from Website import create_app, db
from Website.models import Users, Opportunities, Submissions
from Website.constants import COUNTRIES, EDUCATION_LEVELS, INTERESTS, OPPORTUNITY_TYPES


def get_token(client, path):
    response = client.get(path)
    assert response.status_code == 200, response.status_code
    token = re.search(r'<meta name="csrf-token" content="([^"]+)"', response.get_data(as_text=True))
    assert token, 'Missing CSRF meta tag'
    return token.group(1)


def test_app(rate_limit=False):
    return create_app({
        'TESTING': True,
        'SECRET_KEY': 'local-only-test-key-not-for-deployment',
        'SQLALCHEMY_DATABASE_URI': 'sqlite://',
        'SESSION_COOKIE_SECURE': False,
        'REMEMBER_COOKIE_SECURE': False,
        'RATELIMIT_ENABLED': rate_limit,
        'RATELIMIT_STORAGE_URI': 'memory://',
    })


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.app = test_app()
        self.client = self.app.test_client()

    def register(self):
        return self.client.post('/sign-up', data={
            'csrf_token': get_token(self.client, '/sign-up'),
            'firstName': 'Synthetic', 'lastName': 'Tester', 'age': '17',
            'country': COUNTRIES[0], 'education': EDUCATION_LEVELS[1],
            'interests': INTERESTS[0], 'email': 'spyglass-test@example.com',
            'password1': 'test-only-long-passphrase',
            'password2': 'test-only-long-passphrase',
        })

    def test_missing_csrf(self):
        self.assertEqual(self.client.post('/login', data={}).status_code, 400)
        self.assertEqual(self.client.post('/submit', data={}).status_code, 400)
        self.assertEqual(self.client.get('/logout').status_code, 405)

    def test_signup_and_save_and_logout(self):
        self.assertEqual(self.register().status_code, 302)
        with self.app.app_context():
            user = Users.query.filter_by(email='spyglass-test@example.com').one()
            self.assertTrue(user.check_password('test-only-long-passphrase'))
            opportunity = Opportunities(title='Synthetic opportunity', opportunity_type=OPPORTUNITY_TYPES[0],
                                        category=INTERESTS[0], country=COUNTRIES[0])
            db.session.add(opportunity)
            db.session.commit()
            opp_id = opportunity.opportunity_id
        self.assertEqual(self.client.get('/admin/').status_code, 403)
        token = get_token(self.client, '/')
        self.assertEqual(self.client.post(f'/toggle-save/{opp_id}').status_code, 400)
        response = self.client.post(f'/toggle-save/{opp_id}', headers={'X-CSRFToken': token})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['saved'])
        response = self.client.post(f'/toggle-save/{opp_id}', headers={'X-CSRFToken': token})
        self.assertFalse(response.json['saved'])
        self.assertEqual(self.client.post('/logout', data={'csrf_token': token}).status_code, 302)

    def test_invalid_submission(self):
        form = {
            'csrf_token': get_token(self.client, '/submit'),
            'organization_name': 'Synthetic organization', 'title': 'Synthetic opportunity',
            'opportunity_type': OPPORTUNITY_TYPES[0], 'category': INTERESTS[0],
            'country': COUNTRIES[0], 'education_level': 'NOT-A-LEVEL',
            'application_link': 'https://example.com/apply',
        }
        self.assertIn('Please choose an education level', self.client.post('/submit', data=form).get_data(as_text=True))
        form['education_level'] = EDUCATION_LEVELS[0]
        form['min_age'] = '-5'
        self.assertIn('Enter valid age limits', self.client.post('/submit', data=form).get_data(as_text=True))
        form['min_age'] = '15'
        form['application_link'] = 'javascript:alert(1)'
        self.assertIn('Please enter a valid HTTP or HTTPS application link', self.client.post('/submit', data=form).get_data(as_text=True))
        form['application_link'] = 'https://example.com/apply'
        self.assertEqual(self.client.post('/submit', data=form).status_code, 302)
        with self.app.app_context():
            self.assertEqual(Submissions.query.count(), 1)

    def test_browse_huge_deadline(self):
        self.assertEqual(self.client.get('/browse?deadline=9999999999999999999').status_code, 200)


class RateLimitTests(unittest.TestCase):
    def test_repeated_login_attempts(self):
        app = test_app(rate_limit=True)
        client = app.test_client()
        token = get_token(client, '/login')
        for _ in range(10):
            response = client.post('/login', data={'csrf_token': token, 'email': 'absent@example.com', 'password': 'wrong'})
            self.assertEqual(response.status_code, 200)
        response = client.post('/login', data={'csrf_token': token, 'email': 'absent@example.com', 'password': 'wrong'})
        self.assertEqual(response.status_code, 429)


if __name__ == '__main__':
    unittest.main(verbosity=2)
