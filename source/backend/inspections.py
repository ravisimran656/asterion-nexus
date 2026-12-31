"""Inspection Evidence: idempotent offline submission and non-destructive reconciliation."""
from __future__ import annotations
import re
import uuid
from datetime import datetime, timezone
from .common import *
from .identity import permitted, require_project, project_ids, project_options

def _record(db,user,rid,scope='read'):
    r=fetch(db,'inspection_record',rid);require_project(db,user,r['project_id'],scope);return r

def _guidance(db,pid,eid,at):
    ed=fetch(db,'procedure_edition',eid)
    if ed['status'] not in ('published','approved'):return False
    for adopted in rows(db,'SELECT * FROM guidance_adoption WHERE project_id=? AND edition_id=?',(pid,eid)):
        if active(adopted['effective_from'],adopted['effective_until'],at):return True
    return False

def _approved_review(db,revision_id):
    result=one(db,"SELECT d.decision_type FROM project_decision d JOIN inspection_revision_decision l ON l.decision_id=d.id WHERE l.revision_id=? AND d.decision_type LIKE 'inspection_review_%' ORDER BY d.id DESC LIMIT 1",(revision_id,))
    return bool(result and result['decision_type']=='inspection_review_approved')

def _evidence_visible(db,user,revision_id):
    rev=fetch(db,'inspection_revision',revision_id)
    if user['role'] in ('admin','manager','auditor'):return True
    if rev['professional_id']==user['id']:return True
    invalid=one(db,"SELECT id FROM submission WHERE revision_id=? AND authority_outcome='invalid'",(revision_id,))
    if invalid and not _approved_review(db,revision_id):return False
    if user['role']=='client':
        return bool(one(db,'SELECT id FROM signed_copy WHERE revision_id=?',(revision_id,)) and (rev['review_status']=='accepted' or _approved_review(db,revision_id)))
    return True

def profile(db,user):
    pids=set(project_ids(db,user))
    records=[r for r in rows(db,'SELECT i.id,i.project_id,p.title AS project,i.assignment_id,i.reference,i.status FROM inspection_record i JOIN project p ON p.id=i.project_id ORDER BY i.id DESC') if r['project_id'] in pids]
    rids={r['id'] for r in records}
    revisions=[r for r in rows(db,'SELECT r.id,r.record_id,r.revision,r.edition_id,r.parent_revision_id,p.name AS recorded_by,r.captured_at,r.findings,r.review_status FROM inspection_revision r JOIN professional p ON p.id=r.professional_id ORDER BY r.id DESC') if r['record_id'] in rids and _evidence_visible(db,user,r['id'])]
    rev_ids={r['id'] for r in revisions}
    signed=[r for r in rows(db,'SELECT id,revision_id,signer_name,signed_at,evidence_ref,content_digest FROM signed_copy ORDER BY id DESC') if r['revision_id'] in rev_ids]
    submissions=[r for r in rows(db,'SELECT id,revision_id,submission_key,status,received_at,authority_outcome,receipt_ref FROM submission ORDER BY id DESC') if r['revision_id'] in rev_ids]
    sections=[section('records','Inspection records',records),section('revisions','Immutable findings and revisions',revisions),section('signed','Signed client copies',signed),section('submissions','Synchronisation receipts',submissions)]
    opt_rec=options((r['id'],r['reference']+' · '+r['project']) for r in records)
    opt_rev=options((r['id'],f"Record {r['record_id']} · Revision {r['revision']} ({r['review_status']})") for r in revisions)
    opt_ed=options((r['id'],f"{r['title']} · edition {r['edition']}") for r in rows(db,"SELECT DISTINCT e.id,e.edition,r.title,a.project_id FROM procedure_edition e JOIN knowledge_resource r ON r.id=e.resource_id JOIN guidance_adoption a ON a.edition_id=e.id WHERE e.status IN ('published','approved')") if r['project_id'] in pids)
    actions=[]
    if user['role'] in ('engineer','manager','admin'):
        assignments=options((a['id'],f"#{a['id']} · {a['required_expertise']}") for a in rows(db,"SELECT id,project_id,required_expertise FROM specialist_assignment WHERE status='confirmed'") if a['project_id'] in pids)
        actions.extend([
            action('create','Create inspection record','Create a persistent inspection reference for a project.',field('project_id','Project','select',options=project_options(db,user)),field('assignment_id','Confirmed assignment (optional)','select',False,options=assignments),field('reference','Inspection reference')),
            action('sync','Synchronise offline inspection','Capture findings, guidance edition and a typed client signature; safe to retry with the same request ID.',field('request_id','Submission ID','hidden',False),field('record_id','Inspection record','select',options=opt_rec),field('edition_id','Guidance edition','select',options=opt_ed),field('parent_revision_id','Based on revision (optional)','select',False,options=opt_rev),field('findings','Inspection findings','textarea'),field('captured_at','Captured at','datetime-local'),field('signer_name','Client signatory (typed attestation, optional)','text',False)),
        ])
    if user['role'] in ('manager','admin'):
        actions.extend([
            action('reconcile','Consolidate concurrent revisions','Preserve originals and create a new consolidated evidence revision.',field('record_id','Inspection record','select',options=opt_rec),field('revision_a_id','First revision','select',options=opt_rev),field('revision_b_id','Second revision','select',options=opt_rev),field('findings','Consolidated findings','textarea')),
            action('review','Assess flagged submission','Record managerial review; originals and signed evidence are preserved.',field('revision_id','Revision','select',options=opt_rev),field('review_outcome','Review outcome','select',options=options([('approved','Accept for reconciliation'),('held','Keep held')])),field('findings','Review rationale','textarea')),
        ])
    actions.append(action('signed-copy','View signed client copy','Retrieve the original immutable evidence and its content digest.',field('signed_copy_id','Signed copy','select',options=options((r['id'],f"Copy {r['id']} · {r['signer_name']}") for r in signed))))
    return {'title':'Inspection evidence','sections':sections,'actions':actions}

def _new_revision(db,record_id,professional,edition_id,parent,findings,captured,status):
    rev=one(db,'SELECT COALESCE(MAX(CAST(revision AS INTEGER)),0)+1 AS n FROM inspection_revision WHERE record_id=?',(record_id,))['n']
    digest=fingerprint({'record_id':record_id,'professional_id':professional,'edition_id':edition_id,'parent':parent,'findings':findings,'captured_at':captured,'revision':rev})
    rid=insert(db,'inspection_revision',{'record_id':record_id,'professional_id':professional,'edition_id':edition_id,'parent_revision_id':parent,'revision':str(rev),'recorded_at':now(),'captured_at':captured,'findings':findings,'content_digest':digest,'review_status':status})
    db.execute('INSERT OR IGNORE INTO inspection_revision_edition(revision_id,edition_id) VALUES (?,?)',(rid,edition_id))
    if parent:db.execute('INSERT OR IGNORE INTO inspection_revision_parent(revision_id,parent_revision_id) VALUES (?,?)',(rid,parent))
    return rid,digest

def mutate(db,user,key,d):
    if key=='create':
        roles(user,'engineer','manager')
        pid=ident(d,'project_id');require_project(db,user,pid,'sync')
        ref=required(d,'reference',100)
        assignment=ident(d,'assignment_id') if d.get('assignment_id') else None
        if assignment:
            a=fetch(db,'specialist_assignment',assignment);check(a['project_id']==pid and a['status']=='confirmed','Assignment must be confirmed for this project',409)
        check(not one(db,'SELECT id FROM inspection_record WHERE reference=?',(ref,)),'Inspection reference already exists',409)
        rid=insert(db,'inspection_record',{'project_id':pid,'assignment_id':assignment,'reference':ref,'status':'active'})
        return response('Inspection record created',id=rid)
    if key=='sync':
        roles(user,'engineer','manager')
        request=required(d,'request_id',100)
        check(re.fullmatch(r'[A-Za-z0-9_.:-]{8,100}',request) is not None,'Invalid submission ID')
        rid=ident(d,'record_id');eid=ident(d,'edition_id');parent=ident(d,'parent_revision_id') if d.get('parent_revision_id') else None
        findings=required(d,'findings',10000);captured=iso(required(d,'captured_at'),'Capture time');signer=optional(d,'signer_name','',150)
        check(captured<=datetime.now(timezone.utc),'Capture time cannot be in the future')
        canonical={'record_id':rid,'edition_id':eid,'parent_revision_id':parent,'findings':findings,'captured_at':captured.isoformat(),'signer_name':signer,'professional_id':user['id']}
        payload=fingerprint(canonical)
        existing=one(db,'SELECT s.*,r.professional_id,r.record_id FROM submission s JOIN inspection_revision r ON r.id=s.revision_id WHERE s.submission_key=?',(request,))
        if existing:
            check(existing['professional_id']==user['id'] and existing['payload_digest']==payload,'Submission ID already exists with a different payload',409)
            return response('Duplicate retry — original receipt returned',receipt_ref=existing['receipt_ref'],revision_id=existing['revision_id'],status=existing['status'],duplicate=True)
        record=fetch(db,'inspection_record',rid)
        # A previously authorised participant may submit queued evidence even if access
        # expired while disconnected; it enters restricted managerial review, not acceptance.
        historical_membership=one(db,'SELECT id FROM project_membership WHERE project_id=? AND professional_id=?',(record['project_id'],user['id']))
        check(historical_membership,'No historical project membership',403)
        prior=rows(db,"SELECT g.*,m.valid_from,m.valid_until FROM authority_grant g JOIN project_membership m ON m.id=g.project_membership_id WHERE g.professional_id=? AND g.project_id=? AND g.scope IN ('*','sync')",(user['id'],record['project_id']))
        check(any(active(g['issued_at'],g['expires_at'],captured) and active(g['valid_from'],g['valid_until'],captured) for g in prior),'No historical inspection authority at the claimed capture time',403)
        ed=fetch(db,'procedure_edition',eid)
        check(ed['status'] in ('published','approved'),'Inspection requires a published guidance edition',409)
        documented=one(db,'SELECT id FROM guidance_adoption WHERE project_id=? AND edition_id=?',(record['project_id'],eid))
        check(documented,'Guidance has never been adopted on this project',409)
        if parent:
            p=fetch(db,'inspection_revision',parent);check(p['record_id']==rid,'Parent revision belongs to another inspection',409)
        authority=permitted(db,user,record['project_id'],'sync')
        valid_guidance=_guidance(db,record['project_id'],eid,captured)
        current_guidance=_guidance(db,record['project_id'],eid,datetime.now(timezone.utc))
        latest=one(db,'SELECT id FROM inspection_revision WHERE record_id=? ORDER BY id DESC LIMIT 1',(rid,))
        concurrent=latest is not None and parent!=latest['id']
        status='accepted' if authority and valid_guidance and current_guidance and not concurrent else 'review_required'
        rev,digest=_new_revision(db,rid,user['id'],eid,parent,findings,captured.isoformat(),status)
        if signer:
            client_org=one(db,"SELECT o.id FROM project_organisation po JOIN organisation o ON o.id=po.organisation_id WHERE po.project_id=? AND o.roles LIKE '%client%' ORDER BY o.id LIMIT 1",(record['project_id'],))
            check(client_org,'No client organisation is assigned to this project',409)
            org=client_org['id']
            insert(db,'signed_copy',{'revision_id':rev,'organisation_id':org,'signed_at':captured.isoformat(),'signer_name':signer,'evidence_ref':str(uuid.uuid4()),'content_digest':digest})
        receipt='RCPT-'+uuid.uuid4().hex[:14].upper()
        insert(db,'submission',{'revision_id':rev,'submission_key':request,'status':status,'received_at':now(),'payload_digest':payload,'authority_outcome':'valid' if authority else 'invalid','receipt_ref':receipt})
        db.execute('UPDATE inspection_record SET status=? WHERE id=?',(status,rid))
        reasons=[]
        if not authority:reasons.append('authority expired or invalid')
        if not valid_guidance or not current_guidance:reasons.append('stale guidance')
        if concurrent:reasons.append('concurrent revision')
        return response('Inspection synchronised' if not reasons else 'Inspection held for review: '+', '.join(reasons),receipt_ref=receipt,revision_id=rev,status=status,duplicate=False,reasons=reasons)
    if key=='reconcile':
        roles(user,'manager');rec=_record(db,user,ident(d,'record_id'),'reconcile')
        a=fetch(db,'inspection_revision',ident(d,'revision_a_id'));b=fetch(db,'inspection_revision',ident(d,'revision_b_id'))
        check(a['id']!=b['id'] and a['record_id']==rec['id']==b['record_id'],'Select two distinct revisions of the same record',409)
        check(a['review_status'] in ('accepted','review_required','reconciled','pending') and b['review_status'] in ('accepted','review_required','reconciled','pending'),'Both revisions must be eligible for reconciliation',409)
        current=datetime.now(timezone.utc)
        for source in (a,b):
            invalid=one(db,"SELECT id FROM submission WHERE revision_id=? AND authority_outcome='invalid'",(source['id'],))
            stale=not _guidance(db,rec['project_id'],source['edition_id'],iso(source['captured_at'])) or not _guidance(db,rec['project_id'],source['edition_id'],current)
            pending=source['review_status']=='pending'
            last_review=one(db,"SELECT d.decision_type FROM project_decision d JOIN inspection_revision_decision l ON l.decision_id=d.id WHERE l.revision_id=? AND d.decision_type LIKE 'inspection_review_%' ORDER BY d.id DESC LIMIT 1",(source['id'],))
            approved=last_review and last_review['decision_type']=='inspection_review_approved'
            if invalid or stale or pending:
                check(approved,'Authority, stale guidance or pending evidence requires an approved managerial review before reconciliation',409)
            if last_review and not approved:
                raise APIError(409,'Managerial review keeps this source held')
        current_editions=[r['edition_id'] for r in (a,b) if _guidance(db,rec['project_id'],r['edition_id'],current)]
        if not current_editions:
            # If both sources are stale, use the currently adopted successor of their
            # resource after documented reviews. Both original edition IDs remain linked.
            resource_ids={fetch(db,'procedure_edition',item['edition_id'])['resource_id'] for item in (a,b)}
            for item in rows(db,'SELECT a.edition_id,e.resource_id,a.effective_from,a.effective_until FROM guidance_adoption a JOIN procedure_edition e ON e.id=a.edition_id WHERE a.project_id=? ORDER BY a.id DESC',(rec['project_id'],)):
                if item['resource_id'] in resource_ids and active(item['effective_from'],item['effective_until'],current):current_editions.append(item['edition_id'])
        check(current_editions,'No current guidance edition is available; assess/adopt revised guidance before reconciliation',409)
        primary=current_editions[0]
        rev,digest=_new_revision(db,rec['id'],user['id'],primary,a['id'],required(d,'findings',10000),now(),'reconciled')
        db.execute('INSERT OR IGNORE INTO inspection_revision_parent(revision_id,parent_revision_id) VALUES (?,?)',(rev,b['id']))
        for item in (a,b):
            db.execute('INSERT OR IGNORE INTO inspection_revision_edition(revision_id,edition_id) VALUES (?,?)',(rev,item['edition_id']))
        db.execute("UPDATE inspection_record SET status='reconciled' WHERE id=?",(rec['id'],))
        return response('New consolidated evidence revision created; both originals preserved',id=rev,content_digest=digest)
    if key=='review':
        roles(user,'manager')
        r=fetch(db,'inspection_revision',ident(d,'revision_id'));rec=_record(db,user,r['record_id'],'reconcile')
        check(r['review_status'] in ('review_required','pending','accepted'),'Revision is not eligible for managerial review',409)
        note=required(d,'findings',2000)
        outcome=required(d,'review_outcome',30)
        check(outcome in ('approved','held'),'Invalid review outcome')
        decision=insert(db,'project_decision',{'project_id':rec['project_id'],'professional_id':user['id'],'edition_id':r['edition_id'],'decision_type':'inspection_review_'+outcome,'justification':note,'recorded_at':now(),'status':'active'})
        db.execute('INSERT OR IGNORE INTO inspection_revision_decision(revision_id,decision_id) VALUES (?,?)',(r['id'],decision))
        return response('Managerial review decision appended; original evidence unchanged',id=decision)
    if key=='signed-copy':
        signed=fetch(db,'signed_copy',ident(d,'signed_copy_id'))
        r=fetch(db,'inspection_revision',signed['revision_id']);_record(db,user,r['record_id'])
        check(_evidence_visible(db,user,r['id']),'Evidence is held for authorised managerial review',403)
        return response('Original signed evidence retrieved',copy=signed,findings=r['findings'],guidance_edition=r['edition_id'])
    raise APIError(404,'Unknown inspection action')
