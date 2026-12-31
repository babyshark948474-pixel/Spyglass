from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify
from flask_login import login_required, current_user
from sqlalchemy.exc import IntegrityError
from .models import Interest
from . import db, limiter
from urllib.parse import urlsplit
from .models import Opportunities, Submissions, SavedOpportunities
from datetime import date, timedelta, datetime
from sqlalchemy import or_
from .constants import COUNTRIES, EDUCATION_LEVELS, INTERESTS, OPPORTUNITY_TYPES

views = Blueprint('views', __name__)

TOTAL_CRITERIA = 2
MIN_SCORE = 1

@views.route('/', methods=['GET', 'POST'])
def home():
    if request.method == 'POST':
        age = request.form.get('age', type=int)
        country = request.form.get('country')
        education = request.form.get('education')
        interests =[i for i in  request.form.getlist('interests') if i in INTERESTS] 

        if age is None or not 5 <= age <= 100:
            flash('Please enter a valid age.', category='error')
            return redirect(url_for('views.home'))
        if country not in COUNTRIES: 
            flash('Please choose a country from the list', category='error')
            return redirect(url_for('views.home'))
        if education not in EDUCATION_LEVELS:
            flash('Please choose an education level from the list provided', category='error')
            return redirect(url_for('views.home'))

        today = date.today()
        all_opportunities = Opportunities.query.filter(or_(Opportunities.deadline == None, Opportunities.deadline >= today)).all()

        scored_opportunities = []

        for opp in all_opportunities:
            if opp.country not in (country, 'Caribbean'):
                continue
            if opp.min_age is not None and age < opp.min_age:
                continue
            if opp.max_age is not None and age > opp.max_age:
                continue
            if opp.education_level is not None and opp.education_level != education:
                continue
            score = 0
            matched_criteria = []

            if opp.country == country:
                score += 1
                matched_criteria.append('Country')
            elif opp.country == 'Caribbean':
                score += 1
                matched_criteria.append('Caribbean-wide')

            if opp.category in interests:
                score += 1
                matched_criteria.append('Interest')


            if score >= MIN_SCORE:  
                scored_opportunities.append({
                    'opportunity': opp,
                    'score': score,
                    'matched_criteria': matched_criteria,
                    'total': TOTAL_CRITERIA,
                })

        scored_opportunities.sort(key=lambda x: (-x['score'], x['opportunity'].deadline or date.max ))
        return render_template('results.html', results=scored_opportunities)

    return render_template('home.html', countries = COUNTRIES, education_levels=EDUCATION_LEVELS, interests_list = INTERESTS)

@views.route('/browse')
def browse():
    q = request.args.get('q', '').strip()
    opp_type = request.args.get('type', '')
    category = request.args.get('category', '')
    country = request.args.get('country', '')
    deadline = request.args.get('deadline', '')

    today = date.today()
    query = Opportunities.query.filter(
        or_(Opportunities.deadline.is_(None), Opportunities.deadline >= today)
    )

    if q:
        like = f'%{q}%'
        query = query.filter(or_(
            Opportunities.title.ilike(like),
            Opportunities.opportunity_description.ilike(like),
        ))

    if opp_type:
        query = query.filter(Opportunities.opportunity_type == opp_type)

    if category:
        query = query.filter(Opportunities.category == category)

    if country:
        query = query.filter(or_(
            Opportunities.country == country,
            Opportunities.country == 'Caribbean',
        ))

    if deadline in ('7', '30', '90'):
        cutoff = today + timedelta(days=int(deadline))
        query = query.filter(Opportunities.deadline <= cutoff)

    results = query.order_by(
        Opportunities.deadline.is_(None), Opportunities.deadline
    ).all()
   
    types = [r[0] for r in db.session.query(Opportunities.opportunity_type)
             .distinct().order_by(Opportunities.opportunity_type)]
    categories = [r[0] for r in db.session.query(Opportunities.category)
                  .distinct().order_by(Opportunities.category)]
    countries = [r[0] for r in db.session.query(Opportunities.country)
                 .distinct().order_by(Opportunities.country) if r[0] != 'Caribbean']

    return render_template(
        'browse.html', results=results,
        types=types, categories=categories, countries=countries,
        q=q, opp_type=opp_type, category=category,
        country=country, deadline=deadline,
    )

@views.route('/submit', methods=['GET', 'POST'])
@limiter.limit('8 per minute; 40 per day', methods=['POST'])
def submit():
    if request.method == 'POST':
        f = request.form
        org = f.get('organization_name', '').strip()
        title = f.get('title', '').strip()
        opp_type = f.get('opportunity_type')
        category = f.get('category')
        country = f.get('country')
        education = f.get('education_level') or None   
        description = f.get('description', '').strip()
        link = f.get('application_link', '').strip()
        min_age = f.get('min_age', type=int)
        max_age = f.get('max_age', type=int)

        deadline = None
        if f.get('deadline'):
            try:
                deadline = datetime.strptime(f['deadline'], '%Y-%m-%d').date()
            except ValueError:
                flash('That deadline is not a valid date.', category='error')
                return render_template('submit.html', **form_options(), form=f)

        error = None
        if not org or not title:
            error = 'Organization name and title are required.'
        elif len(org) > 255 or len(title) > 255:
            error = 'Organization name and title must be at most 255 characters each.'
        elif len(description) > 5000:
            error = 'Description must be at most 5,000 characters.'
        elif education is not None and education not in EDUCATION_LEVELS:
            error = 'Please choose an education level from the list.'
        elif ((f.get('min_age', '').strip() and min_age is None) or
              (f.get('max_age', '').strip() and max_age is None) or
              (min_age is not None and not 1 <= min_age <= 100) or
              (max_age is not None and not 1 <= max_age <= 100)):
            error = 'Enter valid age limits between 1 and 100, or leave them blank.' 
        elif opp_type not in OPPORTUNITY_TYPES or category not in INTERESTS \
                or (country not in COUNTRIES and country != 'Caribbean'):
            error = 'Please choose a type, category and country from the lists.'
        elif min_age is not None and max_age is not None and min_age > max_age:
            error = 'Minimum age cannot be greater than maximum age.'
        elif deadline and deadline < date.today():
            error = 'The deadline has already passed.'
        elif not valid_application_link(link):
            error = 'Please enter a valid HTTP or HTTPS application link (up to 500 characters).' 

        if error:
            flash(error, category='error')
            return render_template('submit.html', **form_options(), form=f)

        db.session.add(Submissions(
            organization_name=org, title=title, opportunity_type=opp_type,
            category=category, country=country, min_age=min_age, max_age=max_age,
            education_level=education, description=description,
            application_link=link, deadline=deadline,
        ))
        db.session.commit()
        flash('Thank you! Your opportunity was submitted and will appear once it is reviewed.',
              category='success')
        return redirect(url_for('views.submit'))

    return render_template('submit.html', **form_options(), form={})


def valid_application_link(link):
    if not link or len(link) > 500 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c == chr(92) for c in link):
        return False
    try:
        parsed = urlsplit(link)
        _ = parsed.port  # Invalid ports raise ValueError.
        return (parsed.scheme in ('http', 'https') and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None)
    except ValueError:
        return False


def form_options():
    return dict(countries=COUNTRIES, education_levels=EDUCATION_LEVELS,
                categories=INTERESTS, types=OPPORTUNITY_TYPES)

SOON_DAYS = 7


@views.app_context_processor
def inject_globals():
    today = date.today()
    saved_ids, closing_soon = set(), 0
    if current_user.is_authenticated:
        rows = (db.session.query(SavedOpportunities.opportunity_id, Opportunities.deadline)
                .join(Opportunities,
                      Opportunities.opportunity_id == SavedOpportunities.opportunity_id)
                .filter(SavedOpportunities.user_id == current_user.user_id)
                .all())
        saved_ids = {opp_id for opp_id, _ in rows}
        limit = today + timedelta(days=SOON_DAYS)
        closing_soon = sum(1 for _, d in rows if d is not None and today <= d <= limit)
    return {'saved_ids': saved_ids, 'today': today, 'closing_soon_count': closing_soon}


@views.route('/toggle-save/<int:opportunity_id>', methods=['POST'])
@login_required
def toggle_save(opportunity_id):
    opp = db.get_or_404(Opportunities, opportunity_id)
    existing = db.session.get(SavedOpportunities, (current_user.user_id, opp.opportunity_id))
    if existing:
        db.session.delete(existing)
        saved = False
    else:
        db.session.add(SavedOpportunities(user_id=current_user.user_id,
                                          opportunity_id=opp.opportunity_id))
        saved = True
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(error='Could not update saved opportunities. Please try again.'), 409
    return jsonify(saved=saved)


@views.route('/saved')
@login_required
def saved():
    today = date.today()
    items = (Opportunities.query
             .join(SavedOpportunities,
                   SavedOpportunities.opportunity_id == Opportunities.opportunity_id)
             .filter(SavedOpportunities.user_id == current_user.user_id)
             .order_by(Opportunities.deadline.is_(None), Opportunities.deadline)
             .all())
    upcoming = [o for o in items if o.deadline is None or o.deadline >= today]
    closed = [o for o in items if o.deadline is not None and o.deadline < today]
    return render_template('saved_opportunities.html', items=upcoming + closed, today=today)

@views.route('/reminders', methods=['POST'])
@login_required
def set_reminders():
    current_user.email_reminders = request.form.get('email_reminders') == 'on'
    db.session.commit()
    flash('Email reminders turned on.' if current_user.email_reminders
          else 'Email reminders turned off.', category='success')
    return redirect(url_for('views.saved'))    



@views.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():

    user = current_user

    if request.method == 'POST':

        first_name = request.form.get('firstName', '').strip()
        last_name = request.form.get('lastName', '').strip()
        age = request.form.get('age', type=int)
        country = request.form.get('country')
        education = request.form.get('education')

        interests = list(dict.fromkeys(
            i for i in request.form.getlist('interests')
            if i in INTERESTS
        ))

        email_reminders = (
            request.form.get('email_reminders') == 'on'
        )

        form = {
            'firstName': first_name,
            'lastName': last_name,
            'age': request.form.get('age', ''),
            'country': country,
            'education': education,
            'email_reminders': email_reminders
        }

        error = None

        

        if not first_name or not last_name:

            error = 'Please enter your first and last name.'

        elif len(first_name) > 100 or len(last_name) > 100:

            error = 'Names must be at most 100 characters each.'

        elif age is None or not 5 <= age <= 100:

            error = 'Please enter a valid age.'

        elif country not in COUNTRIES:

            error = 'Please select a valid country.'

        elif education not in EDUCATION_LEVELS:

            error = 'Please select a valid education level.'

        elif not interests:

            error = 'Please select at least one interest.'

        if error:

            flash(error, category='error')

            return render_template(
                'profile.html',
                form=form,
                selected_interests=interests,
                countries=COUNTRIES,
                education_levels=EDUCATION_LEVELS,
                interests_list=INTERESTS
            )

    

        user.first_name = first_name
        user.last_name = last_name
        user.age = age
        user.country = country
        user.education_level = education
        user.email_reminders = email_reminders

        # Update the user's interests

        try:

            updated_interests = []

            with db.session.no_autoflush:

                for name in interests:

                    interest = Interest.query.filter_by(
                        interests=name
                    ).first()

                    if not interest:

                        interest = Interest(interests=name)

                        db.session.add(interest)

                    updated_interests.append(interest)

                user.interest = updated_interests

            db.session.commit()

        except IntegrityError:

            db.session.rollback()

            flash(
                'Your profile could not be updated. Please try again.',
                category='error'
            )

            return render_template(
                'profile.html',
                form=form,
                selected_interests=interests,
                countries=COUNTRIES,
                education_levels=EDUCATION_LEVELS,
                interests_list=INTERESTS
            )

        flash(
            'Your profile has been updated successfully!',
            category='success'
        )

        return redirect(url_for('views.profile'))

   

    form = {
        'firstName': user.first_name,
        'lastName': user.last_name,
        'age': user.age,
        'country': user.country,
        'education': user.education_level,
        'email_reminders': user.email_reminders
    }

    selected_interests = [
        i.interests for i in user.interest
    ]

    return render_template(
        'profile.html',
        form=form,
        selected_interests=selected_interests,
        countries=COUNTRIES,
        education_levels=EDUCATION_LEVELS,
        interests_list=INTERESTS
    )     
       
        


