import os
import smtplib
import sys
from collections import defaultdict
from datetime import date, timedelta
from email.message import EmailMessage

from Website import create_app, db
from Website.models import Users, Opportunities, SavedOpportunities

MILESTONES = (7, 1)         
SMTP_HOST, SMTP_PORT = 'smtp.gmail.com', 587


def when(days):
    return 'tomorrow' if days == 1 else f'in {days} days'


def build_message(user, items, sender, site_url):

    items = sorted(items, key=lambda x: x[0].deadline)
    n = len(items)
    msg = EmailMessage()
    msg['From'] = f'SPYGLASS <{sender}>'
    msg['To'] = user.email
    msg['Subject'] = ('SPYGLASS: 1 saved opportunity closes soon' if n == 1
                      else f'SPYGLASS: {n} saved opportunities close soon')

    lines = [f'Ahoy {user.first_name or "there"},', '',
             'These opportunities you saved are about to close:', '']
    for opp, days in items:
        lines.append(f'  * {opp.title}')
        lines.append(f'    Closes {when(days)} ({opp.deadline.strftime("%B %d, %Y")})')
        if opp.application_link:
            lines.append(f'    Apply: {opp.application_link}')
        lines.append('')
    if site_url:
        lines.append(f'See everything you saved: {site_url}/saved')
        lines.append('')
    lines.append('You are getting this because you turned on deadline reminders.')
    lines.append('You can turn them off any time on your Saved page.')
    msg.set_content('\n'.join(lines))
    return msg


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    dry_run = '--dry-run' in argv

    sender = os.environ.get('MAIL_USER')
    password = os.environ.get('MAIL_APP_PASSWORD')
    site_url = os.environ.get('SITE_URL', 'https://babysharky0919.pythonanywhere.com').rstrip('/')

    app = create_app()          
    sender = sender or os.environ.get('MAIL_USER')
    password = password or os.environ.get('MAIL_APP_PASSWORD')
    site_url = site_url or os.environ.get('SITE_URL', '').rstrip('/')

    if not dry_run and not (sender and password):
        print('MAIL_USER and MAIL_APP_PASSWORD must be set (or use --dry-run).')
        return 1

    today = date.today()
    targets = {today + timedelta(days=n): n for n in MILESTONES}

    with app.app_context():
        rows = (db.session.query(Users, Opportunities)
                .select_from(Users)
                .join(SavedOpportunities, SavedOpportunities.user_id == Users.user_id)
                .join(Opportunities,
                      Opportunities.opportunity_id == SavedOpportunities.opportunity_id)
                .filter(Users.email_reminders.is_(True),
                        Opportunities.deadline.in_(list(targets)))
                .all())

        per_user = defaultdict(lambda: [None, []])
        for user, opp in rows:
            per_user[user.user_id][0] = user
            per_user[user.user_id][1].append((opp, targets[opp.deadline]))

        messages = [build_message(u, items, sender or 'noreply@example.com', site_url)
                    for u, items in per_user.values() if u.email]

        if not messages:
            print('No reminders due today.')
            return 0

        if dry_run:
            for m in messages:
                print(f'--- would send to {m["To"]} ---\nSubject: {m["Subject"]}\n')
                print(m.get_content())
            print(f'{len(messages)} email(s) would be sent.')
            return 0

        sent = failed = 0
        try:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as server:
                server.starttls()
                server.login(sender, password)
                for m in messages:
                    try:
                        server.send_message(m)
                        sent += 1
                    except Exception as exc:     
                        failed += 1
                        print(f'Failed to send to {m["To"]}: {exc}')
        except Exception as exc:
            print(f'Could not connect or log in to Gmail: {exc}')
            return 1
        print(f'Sent {sent}, failed {failed}.')
        return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())