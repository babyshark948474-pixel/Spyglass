import sys
from Website import create_app, db
from Website.models import Users

app = create_app()
with app.app_context():
    user = Users.query.filter_by(email=sys.argv[1].strip().lower()).first()
    if not user:
        print('No user with that email.')
        raise SystemExit
    user.is_admin = True
    db.session.commit()
    print('Done:', user.email, 'is now an admin.')