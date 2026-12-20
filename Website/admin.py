from functools import wraps
from flask import Blueprint, render_template, flash, redirect, url_for, abort
from flask_login import login_required, current_user
from . import db
from .models import Submissions, SubmissionsStatus, Opportunities

admin = Blueprint('admin', __name__, url_prefix='/admin')


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


@admin.route('/')
@admin_required
def dashboard():
    pending = (Submissions.query
               .filter(Submissions.status == SubmissionsStatus.PENDING)
               .order_by(Submissions.submitted_at).all())
    counts = {s.value: Submissions.query.filter_by(status=s).count()
              for s in SubmissionsStatus}
    return render_template('admin.html', pending=pending, counts=counts)


@admin.route('/submissions/<int:submission_id>/approve', methods=['POST'])
@admin_required
def approve(submission_id):
    sub = db.get_or_404(Submissions, submission_id)
    if sub.status != SubmissionsStatus.PENDING:
        flash('That submission was already reviewed.', category='error')
        return redirect(url_for('admin.dashboard'))

    db.session.add(Opportunities(
        title=sub.title,
        opportunity_type=sub.opportunity_type,
        category=sub.category,
        country=sub.country,
        min_age=sub.min_age,
        max_age=sub.max_age,
        education_level=sub.education_level,
        opportunity_description=sub.description,
        application_link=sub.application_link,
        deadline=sub.deadline,
    ))
    sub.status = SubmissionsStatus.APPROVED
    db.session.commit()
    flash(f'Approved: {sub.title}', category='success')
    return redirect(url_for('admin.dashboard'))


@admin.route('/submissions/<int:submission_id>/reject', methods=['POST'])
@admin_required
def reject(submission_id):
    sub = db.get_or_404(Submissions, submission_id)
    if sub.status != SubmissionsStatus.PENDING:
        flash('That submission was already reviewed.', category='error')
        return redirect(url_for('admin.dashboard'))

    sub.status = SubmissionsStatus.REJECTED
    db.session.commit()
    flash(f'Rejected: {sub.title}', category='success')
    return redirect(url_for('admin.dashboard'))