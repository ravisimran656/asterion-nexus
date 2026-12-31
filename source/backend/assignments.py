"""Specialist Coordination: eligibility, atomic reservation and re-approval."""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from .common import *
from .identity import project_ids, project_options, require_project, permitted
from .external import continuous_qualifications

def _qualification(db,professional,expertise,start,end):
    return continuous_qualifications(db,professional,expertise,start,end)

def _assignment(db,user,aid,scope='read'):
    a=fetch(db,'specialist_assignment',aid);require_project(db,user,a['project_id'],scope);return a

def _times(d):
    start=iso(required(d,'starts_at'),'Start');end=iso(required(d,'ends_at'),'End')
    check(end>start,'End must follow start')
    return start,end

def _candidate(db,user,d,pid,start,end,expertise):
    professional=ident(d,'professional_id')
    p=fetch(db,'professional',professional); check(p['identity_status']=='verified','Specialist identity is not verified',409)
    check(permitted(db,{'id':professional},pid),'Specialist lacks current project access',409)
    qualifications=_qualification(db,professional,expertise,start,end)
    check(qualifications,'Expertise or qualification is not valid throughout this assignment',409)
    # Cross-office travel feasibility and project access are conservatively assessed by
    # requiring active project membership or manager-recorded reassessment on request.
    return professional,qualifications

def _hold(db,a):
    start=iso(a['starts_at']);end=iso(a['ends_at'])
    check(a['professional_id'] and permitted(db,{'id':a['professional_id']},a['project_id']),'Specialist project access must be reassessed',409)
    check(_qualification(db,a['professional_id'],a['required_expertise'],start,end),'Certification no longer covers the assignment',409)
    for r in rows(db,"SELECT * FROM reservation WHERE professional_id=? AND status IN('held','confirmed')",(a['professional_id'],)):
        if r['assignment_id']==a['id']: continue
        if r['status']=='held' and r['hold_until'] and iso(r['hold_until'])<=datetime.now(timezone.utc):continue
        check(not (start<iso(r['ends_at']) and iso(r['starts_at'])<end), 'Booking conflict: choose another specialist or time slot',409)
    existing=one(db,"SELECT * FROM reservation WHERE assignment_id=? AND status IN('held','confirmed') ORDER BY id DESC",(a['id'],))
    if existing:
        expired=existing['status']=='held' and existing['hold_until'] and iso(existing['hold_until'])<=datetime.now(timezone.utc)
        check(expired,'A live hold/booking already exists',409)
        db.execute("UPDATE reservation SET status='expired' WHERE id=?",(existing['id'],))
    hold_until=(datetime.now(timezone.utc)+timedelta(minutes=30)).isoformat()
    rid=insert(db,'reservation',{'assignment_id':a['id'],'professional_id':a['professional_id'],'starts_at':a['starts_at'],'ends_at':a['ends_at'],'status':'held','hold_until':hold_until})
    db.execute("UPDATE specialist_assignment SET status='held' WHERE id=?",(a['id'],))
    return rid

def profile(db,user):
    pids=set(project_ids(db,user)); assignments=[r for r in rows(db,'SELECT a.id,a.project_id,p.title AS project,n.name AS specialist,a.professional_id,a.required_expertise,a.starts_at,a.ends_at,a.status,a.replaces_id FROM specialist_assignment a LEFT JOIN professional n ON n.id=a.professional_id JOIN project p ON p.id=a.project_id ORDER BY a.id DESC') if r['project_id'] in pids];aids={r['id'] for r in assignments}
    qualifications=rows(db,'SELECT q.id,n.name AS specialist,q.professional_id,q.kind,q.valid_from,q.expires_on,q.status FROM qualification q JOIN professional n ON n.id=q.professional_id ORDER BY q.id')
    holds=[r for r in rows(db,'SELECT id,assignment_id,professional_id,starts_at,ends_at,status,hold_until FROM reservation ORDER BY id DESC') if r['assignment_id'] in aids]
    acceptance=[r for r in rows(db,'SELECT id,assignment_id,professional_id,organisation_id,decision,decided_at,accepted_by FROM client_acceptance ORDER BY id DESC') if r['assignment_id'] in aids]
    sections=[section('assignments','Specialist assignments',assignments),section('reservations','Reservation schedule',holds),section('qualifications','Certification registry',qualifications),section('acceptances','Client acceptance history',acceptance)]
    candidates=options((r['professional_id'],f"{r['specialist']} — {r['kind']}") for r in qualifications)
    opt_ass=options((a['id'],f"#{a['id']} · {a['specialist'] or 'Unallocated'} · {a['status']}") for a in assignments)
    actions=[]
    common_fields=[field('professional_id','Specialist','select',options=candidates),field('required_expertise','Required expertise'),field('starts_at','Start','datetime-local'),field('ends_at','End','datetime-local')]
    if user['role'] in ('manager','planner','admin'):
        actions.extend([
            action('request','Request assignment','Validate expertise and certification for the full planned interval.',field('project_id','Project','select',options=project_options(db,user)),*common_fields),
            action('hold','Reserve specialist slot','Create a time-limited atomic reservation and reject overlaps.',field('assignment_id','Assignment','select',options=opt_ass)),
            action('confirm','Confirm assignment','Require active hold, continuous certification and client approval.',field('assignment_id','Assignment','select',options=opt_ass)),
            action('replace','Arrange specialist replacement','Reassess eligibility and travel/access; obtain fresh acceptance before confirmation.',field('assignment_id','Assignment to replace','select',options=opt_ass),*common_fields,field('reassessment','Travel/access reassessment','textarea')),
        ])
    if user['role'] in ('client','admin'):
        actions.append(action('accept','Client acceptance','Record acceptance for this exact assignment, including replacement candidates.',field('assignment_id','Assignment','select',options=opt_ass),field('decision','Decision','select',options=options([('approved','Approve'),('rejected','Reject')]))))
    return {'title':'Specialist coordination','sections':sections,'actions':actions}

def mutate(db,user,key,d):
    if key in ('request','replace'):
        roles(user,'manager','planner')
        old=None
        if key=='replace':
            old=_assignment(db,user,ident(d,'assignment_id'),'manage')
            check(old['status']=='confirmed','Only confirmed assignments may be replaced',409)
            pid=old['project_id']
            note=required(d,'reassessment',2000)
        else:
            pid=ident(d,'project_id')
        require_project(db,user,pid,'manage')
        check(fetch(db,'project',pid)['status']=='active','Project is not active',409)
        start,end=_times(d)
        expertise=required(d,'required_expertise',200)
        professional,qualifications=_candidate(db,user,d,pid,start,end,expertise)
        if old:
            check(professional!=old['professional_id'],'Replacement must be a different specialist',409)
        aid=insert(db,'specialist_assignment',{'project_id':pid,'professional_id':professional,'replaces_id':old['id'] if old else None,'status':'pending','starts_at':start.isoformat(),'ends_at':end.isoformat(),'required_expertise':expertise})
        for q in qualifications:
            db.execute('INSERT OR IGNORE INTO assignment_qualification(assignment_id,qualification_id) VALUES (?,?)',(aid,q['id']))
        if old:
            insert(db,'project_decision',{'project_id':pid,'professional_id':user['id'],'assignment_id':aid,'decision_type':'replacement_reassessment','justification':note,'recorded_at':now(),'status':'active'})
        return response('Replacement pending fresh client approval' if old else 'Eligible specialist assignment requested',id=aid)
    if key=='hold':
        roles(user,'manager','planner');a=_assignment(db,user,ident(d,'assignment_id'),'manage')
        check(a['status'] in ('pending','held','accepted'),'Assignment cannot be held in its current state',409)
        rid=_hold(db,a)
        return response('Atomic specialist hold created for 30 minutes',id=rid)
    if key=='accept':
        roles(user,'client');a=_assignment(db,user,ident(d,'assignment_id'),'accept')
        check(a['status'] in ('pending','held','accepted'),'Only a pending or held assignment may be accepted',409)
        decision=required(d,'decision',30);check(decision in ('approved','rejected'),'Invalid acceptance')
        person=fetch(db,'professional',user['id'])
        aid=insert(db,'client_acceptance',{'assignment_id':a['id'],'organisation_id':person['organisation_id'],'decision':decision,'decided_at':now(),'accepted_by':user['id'],'professional_id':a['professional_id']})
        db.execute('UPDATE specialist_assignment SET status=? WHERE id=?',('accepted' if decision=='approved' else 'rejected',a['id']))
        if decision=='rejected':db.execute("UPDATE reservation SET status='released' WHERE assignment_id=? AND status='held'",(a['id'],))
        return response('Client decision recorded',id=aid)
    if key=='confirm':
        roles(user,'manager','planner');a=_assignment(db,user,ident(d,'assignment_id'),'manage')
        check(a['status'] in ('accepted','held'),'Assignment is not ready for confirmation',409)
        accepted=one(db,"SELECT decision FROM client_acceptance WHERE assignment_id=? AND professional_id=? ORDER BY id DESC LIMIT 1",(a['id'],a['professional_id']))
        check(accepted and accepted['decision']=='approved','Fresh client acceptance is required for this assignment',409)
        hold=one(db,"SELECT * FROM reservation WHERE assignment_id=? AND status='held' ORDER BY id DESC LIMIT 1",(a['id'],))
        check(hold and hold['hold_until'] and iso(hold['hold_until'])>datetime.now(timezone.utc),'An active reservation hold is required',409)
        check(_qualification(db,a['professional_id'],a['required_expertise'],iso(a['starts_at']),iso(a['ends_at'])),'Certification has expired or been revoked',409)
        check(permitted(db,{'id':a['professional_id']},a['project_id']),'Specialist identity or project access not verified',409)
        db.execute("UPDATE reservation SET status='confirmed' WHERE id=?",(hold['id'],))
        db.execute("UPDATE specialist_assignment SET status='confirmed' WHERE id=?",(a['id'],))
        if a['replaces_id']:
            db.execute("UPDATE specialist_assignment SET status='replaced' WHERE id=?",(a['replaces_id'],))
            db.execute("UPDATE reservation SET status='released' WHERE assignment_id=? AND status IN ('held','confirmed')",(a['replaces_id'],))
        return response('Assignment confirmed atomically with current acceptance and certification',id=a['id'])
    raise APIError(404,'Unknown specialist action')
