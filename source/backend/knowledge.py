"""Knowledge Governance component: immutable editions, ownership and adoption."""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from .common import *
from .identity import require_project, project_options, project_ids, visible_resource
from .auth import audit

def allowed_resources(db,user,reuse=False):
    result=[]
    for item in rows(db,'SELECT * FROM knowledge_resource ORDER BY id'):
        if item['visibility'].lower() in ('private','restricted','confidential') and not item.get('project_id') and item.get('owner_id')!=user['id']: continue
        if visible_resource(db,user,item,reuse):result.append(item)
    return result

def resource(db,user,rid,reuse=False,scope=None):
    obj=fetch(db,'knowledge_resource',rid)
    check(any(r['id']==rid for r in allowed_resources(db,user,reuse)),'Resource is not available to this identity',403)
    if scope and obj.get('project_id'):require_project(db,user,obj['project_id'],scope)
    return obj

def edition(db,user,eid,reuse=False,scope=None):
    ed=fetch(db,'procedure_edition',eid); resource(db,user,ed['resource_id'],reuse,scope);return ed

def section_access(db,user,sid,scope=None):
    s=fetch(db,'content_section',sid);edition(db,user,s['edition_id'],scope=scope); return s

def contribute_options(db,user):
    result=[]
    for r in rows(db,'SELECT s.id,s.heading,e.resource_id,e.status FROM content_section s JOIN procedure_edition e ON e.id=s.edition_id ORDER BY s.id'):
        if r['resource_id'] in {x['id'] for x in allowed_resources(db,user)}:result.append(r)
    return options((s['id'],f"{s['heading']} (section {s['id']}, {s['status']})") for s in result)

def profile(db,user):
    resources=allowed_resources(db,user); ids={r['id'] for r in resources}; pids=set(project_ids(db,user))
    editions=[e for e in rows(db,'SELECT id,resource_id,edition,status,published_at,content FROM procedure_edition ORDER BY id') if e['resource_id'] in ids]
    eids={e['id'] for e in editions}
    contributions=[c for c in rows(db,'SELECT c.id,c.section_id,c.professional_id,p.name AS contributor,c.kind,c.status,c.ownership_status,c.content,c.withdrawn_at,e.id AS edition_id FROM contribution c JOIN content_section s ON s.id=c.section_id JOIN procedure_edition e ON e.id=s.edition_id JOIN professional p ON p.id=c.professional_id ORDER BY c.id DESC') if c['edition_id'] in eids and (c['status']!='withdrawn' or user['role'] in ('auditor','manager','steward','admin') or c['professional_id']==user['id'])]
    variants=[v for v in rows(db,'SELECT id,resource_id,region,equipment,applicability,status FROM regional_variant ORDER BY id') if v['resource_id'] in ids]
    adoption=[r for r in rows(db,'SELECT a.id,a.project_id,p.title AS project,a.edition_id,a.effective_from,a.effective_until,a.status FROM guidance_adoption a JOIN project p ON p.id=a.project_id ORDER BY a.id DESC') if r['project_id'] in pids]
    decisions=[r for r in rows(db,'SELECT id,project_id,edition_id,decision_type,justification,recorded_at,valid_until,status FROM project_decision ORDER BY id DESC') if r['project_id'] in pids]
    reviews=[r for r in rows(db,'SELECT r.id,r.edition_id,p.name AS reviewer,r.decision,r.decided_at,r.decision_note FROM review_decision r JOIN professional p ON p.id=r.professional_id ORDER BY r.id DESC') if r['edition_id'] in eids]
    sections=[section('resources','Knowledge resources',[{k:r[k] for k in ('id','title','lifecycle_status','visibility','description')} for r in resources]),section('editions','Procedure editions',editions),section('contributions','Knowledge contributions',contributions),section('variants','Regional variants',variants),section('reviews','Review decisions',reviews),section('adoptions','Project guidance adoptions',adoption),section('decisions','Decisions and temporary exceptions',decisions)]
    actions=[]
    opt_res=options((r['id'],r['title']) for r in resources)
    opt_ed=options((r['id'],f"Edition {r['edition']} · Resource {r['resource_id']} ({r['status']})") for r in editions)
    opt_draft=options((r['id'],f"Edition {r['edition']} · Resource {r['resource_id']}") for r in editions if r['status']=='draft')
    opt_published=options((r['id'],f"Edition {r['edition']} · Resource {r['resource_id']}") for r in editions if r['status'] in ('published','approved'))
    opt_contrib=options((r['id'],f"{r['contributor']}: {r['content'][:50]}") for r in contributions if r['status']!='withdrawn')
    if user['role'] in ('partner','engineer','steward','lead','manager','admin'):
        actions.extend([
            action('contribute','Submit contribution','Submit original engineering guidance for ownership verification.',field('section_id','Section','select',options=contribute_options(db,user)),field('kind','Contribution classification','select',options=options([('original','Original'),('adapted','Adapted')])),field('content','Contribution','textarea')),
            action('correct','Submit procedure correction','Create a new draft edition without altering the published one.',field('resource_id','Knowledge resource','select',options=opt_res),field('content','Corrected procedure','textarea')),
            action('variant','Propose regional adaptation','Create a regional variant pending lead approval.',field('resource_id','Knowledge resource','select',options=opt_res),field('region'),field('equipment'),field('applicability','Applicability','textarea')),
        ])
    if user['role'] in ('partner','admin'):
        own=[r for r in contributions if r['status']!='withdrawn' and (r['professional_id']==user['id'] or user['role']=='admin')]
        actions.append(action('withdraw','Withdraw partner contribution','Stop future reuse while retaining historical evidence.',field('contribution_id','Contribution','select',options=options((r['id'],r['content'][:70]) for r in own))))
    if user['role'] in ('reviewer','steward','admin'):
        actions.append(action('review','Review document revision','Record an independent approval or rejection.',field('edition_id','Draft edition','select',options=opt_draft),field('decision','Decision','select',options=options([('approve','Approve'),('reject','Reject')])),field('decision_note','Review note','textarea')))
    if user['role'] in ('steward','admin'):
        actions.extend([
            action('ownership','Verify ownership / resolve dispute','Record ownership outcome and classification.',field('contribution_id','Contribution','select',options=opt_contrib),field('ownership_status','Ownership outcome','select',options=options([('verified','Verified'),('disputed','Disputed')])),field('kind','Classification','select',options=options([('original','Original'),('adapted','Adapted')]))),
            action('resolve-reviews','Resolve conflicting reviews','Append an independent steward resolution to a documented conflict.',field('edition_id','Draft edition','select',options=opt_draft),field('decision','Resolution','select',options=options([('approve','Approve'),('reject','Reject')])),field('decision_note','Resolution rationale','textarea')),
            action('publish','Approve and publish','Release an independently approved draft.',field('edition_id','Edition','select',options=opt_draft)),
        ])
    if user['role'] in ('lead','admin'):
        actions.append(action('approve-variant','Approve regional variant','Record applicability approval.',field('variant_id','Pending variant','select',options=options((r['id'],r['region']+' — '+r['equipment']) for r in variants if r['status']=='pending'))))
    if user['role'] in ('manager','admin'):
        actions.extend([
            action('adopt','Adopt project guidance','Select the approved edition; supersede prior guidance explicitly.',field('project_id','Project','select',options=project_options(db,user)),field('edition_id','Published edition','select',options=opt_published)),
            action('impact','Assess revised guidance','Record the project-specific impact assessment.',field('project_id','Project','select',options=project_options(db,user)),field('edition_id','Edition','select',options=opt_ed),field('justification','Assessment','textarea')),
            action('exception','Record temporary exception','Record a time-limited deviation with justification.',field('project_id','Project','select',options=project_options(db,user)),field('edition_id','Guidance edition','select',options=opt_published),field('justification','Exception reason','textarea'),field('valid_until','Valid until','datetime-local')),
        ])
    if user['role'] in ('auditor','manager','admin'):
        actions.append(action('history','Reconstruct historical guidance','Retrieve the edition in effect and recorded project decisions at a point in time.',field('project_id','Project','select',options=project_options(db,user)),field('effective_at','As at','datetime-local')))
    return {'title':'Knowledge governance','sections':sections,'actions':actions}

def mutate(db,user,key,d):
    if key=='contribute':
        roles(user,'manager','engineer','steward','partner','lead')
        s=section_access(db,user,ident(d,'section_id'),'contribute')
        pro=fetch(db,'professional',user['id']); kind=required(d,'kind',30);check(kind in ('original','adapted'),'Invalid classification')
        id_=insert(db,'contribution',{'section_id':s['id'],'organisation_id':pro['organisation_id'],'professional_id':user['id'],'kind':kind,'submitted_at':now(),'status':'submitted','ownership_status':'pending','content':required(d,'content')})
        return response('Contribution submitted for ownership verification',id=id_)
    if key=='ownership':
        roles(user,'steward')
        con=fetch(db,'contribution',ident(d,'contribution_id'));section_access(db,user,con['section_id'],key)
        check(con['status']!='withdrawn','Withdrawn historical evidence cannot be modified',409)
        outcome=required(d,'ownership_status',30);kind=required(d,'kind',30)
        check(outcome in ('verified','disputed') and kind in ('original','adapted'),'Invalid classification')
        check(con['professional_id']!=user['id'],'A contribution requires independent ownership verification',409)
        db.execute('UPDATE contribution SET ownership_status=?,kind=?,status=? WHERE id=?',(outcome,kind,'active' if outcome=='verified' else 'contested',con['id']))
        return response('Ownership and classification recorded',id=con['id'])
    if key=='withdraw':
        roles(user,'partner')
        con=fetch(db,'contribution',ident(d,'contribution_id'));section_access(db,user,con['section_id'],key)
        check(con['professional_id']==user['id'] or user['role']=='admin','Only the submitting partner may withdraw this contribution',403)
        check(con['status']!='withdrawn','Contribution already withdrawn',409)
        db.execute("UPDATE contribution SET status='withdrawn',withdrawn_at=? WHERE id=?",(now(),con['id']))
        return response('Contribution withdrawn; historical evidence preserved',id=con['id'])
    if key=='correct':
        roles(user,'partner','engineer','steward','lead','manager')
        rid=ident(d,'resource_id');resource(db,user,rid,scope=key)
        content=required(d,'content',12000)
        next_edition=one(db,'SELECT COUNT(*)+1 AS n FROM procedure_edition WHERE resource_id=?',(rid,))['n']
        id_=insert(db,'procedure_edition',{'resource_id':rid,'edition':str(next_edition),'status':'draft','content':content,'content_digest':fingerprint(content),'author_id':user['id']})
        insert(db,'content_section',{'edition_id':id_,'heading':'Revised instructions','content':content,'content_digest':fingerprint(content)})
        return response('New draft created; published procedures unchanged',id=id_)
    if key in ('review','resolve-reviews'):
        roles(user,'steward' if key=='resolve-reviews' else 'reviewer','steward')
        ed=edition(db,user,ident(d,'edition_id'),scope=key);check(ed['status']=='draft','Only a draft may be reviewed',409)
        check(ed['author_id']!=user['id'],'An author cannot approve their own edition',409)
        decision=required(d,'decision',30);check(decision in ('approve','reject'),'Invalid review decision')
        note=required(d,'decision_note',2000)
        if key=='resolve-reviews':
            decisions=rows(db,'SELECT decision FROM review_decision WHERE edition_id=?',(ed['id'],))
            check({r['decision'] for r in decisions}=={'approve','reject'},'No conflicting reviews to resolve',409)
            note='Conflict resolution: '+note
        id_=insert(db,'review_decision',{'edition_id':ed['id'],'professional_id':user['id'],'decision':decision,'decided_at':now(),'decision_note':note})
        return response('Review decision recorded',id=id_)
    if key=='publish':
        roles(user,'steward')
        ed=edition(db,user,ident(d,'edition_id'),scope=key);check(ed['status']=='draft','Only a draft may be published',409)
        check(ed['author_id']!=user['id'],'An author cannot publish their own edition',409)
        decisions=rows(db,'SELECT * FROM review_decision WHERE edition_id=? ORDER BY id DESC',(ed['id'],))
        check(decisions and any(r['decision']=='approve' and r['professional_id']!=ed['author_id'] for r in decisions),'An independent approving review is required',409)
        last={}
        for r in decisions: last.setdefault(r['professional_id'],r)
        if any(r['decision']=='reject' for r in last.values()):
            check(decisions[0]['decision']=='approve' and decisions[0]['decision_note'].startswith('Conflict resolution:'),'Conflicting/rejected reviews require resolution',409)
        unverified=one(db,"SELECT COUNT(*) AS n FROM contribution c JOIN content_section s ON s.id=c.section_id WHERE s.edition_id=? AND c.status!='withdrawn' AND c.ownership_status!='verified'",(ed['id'],))['n']
        check(not unverified,'Contributions must have verified ownership before publication',409)
        db.execute("UPDATE procedure_edition SET status='published',published_at=? WHERE id=?",(now(),ed['id']))
        return response('Edition independently approved and published',id=ed['id'])
    if key=='variant':
        roles(user,'lead','partner','engineer','steward','manager')
        rid=ident(d,'resource_id');resource(db,user,rid,scope=key)
        id_=insert(db,'regional_variant',{'resource_id':rid,'region':required(d,'region',100),'equipment':required(d,'equipment',200),'applicability':required(d,'applicability',2000),'status':'pending'})
        return response('Regional variant proposed',id=id_)
    if key=='approve-variant':
        roles(user,'lead')
        variant=fetch(db,'regional_variant',ident(d,'variant_id'));resource(db,user,variant['resource_id'],scope=key)
        check(variant['status']=='pending','Only pending variants may be approved',409)
        db.execute("UPDATE regional_variant SET status='approved',approved_by=? WHERE id=?",(user['id'],variant['id']))
        return response('Regional variant approved',id=variant['id'])
    if key in ('adopt','impact','exception'):
        roles(user,'manager');pid=ident(d,'project_id');require_project(db,user,pid,'adopt')
        ed=edition(db,user,ident(d,'edition_id'),key=='adopt')
        check(fetch(db,'project',pid)['status']=='active','Project must be active',409)
        if key=='adopt':
            check(ed['status'] in ('approved','published'),'Only approved guidance may be adopted',409)
            already=one(db,"SELECT id FROM guidance_adoption WHERE project_id=? AND edition_id=? AND status='active'",(pid,ed['id']))
            check(not already,'Guidance is already adopted',409)
            t=now()
            db.execute("UPDATE guidance_adoption SET effective_until=?,status='superseded' WHERE project_id=? AND status='active' AND edition_id IN(SELECT id FROM procedure_edition WHERE resource_id=?)",(t,pid,ed['resource_id']))
            id_=insert(db,'guidance_adoption',{'edition_id':ed['id'],'project_id':pid,'professional_id':user['id'],'effective_from':t,'status':'active'})
            return response('Guidance adopted explicitly; historical interval retained',id=id_)
        end=None
        if key=='exception':
            check(ed['status'] in ('approved','published'),'Exception must reference approved guidance',409)
            end=iso(required(d,'valid_until'),'Expiry')
            current=datetime.now(timezone.utc)
            check(current<end<=current+timedelta(days=30),'Temporary exception must end within 30 days')
            end=end.isoformat()
        id_=insert(db,'project_decision',{'project_id':pid,'professional_id':user['id'],'edition_id':ed['id'],'decision_type':'exception' if key=='exception' else 'impact_assessment','justification':required(d,'justification',2000),'recorded_at':now(),'valid_until':end,'status':'active'})
        return response('Project decision recorded with guidance traceability',id=id_)
    if key=='history':
        roles(user,'auditor','manager');pid=ident(d,'project_id');require_project(db,user,pid);at=iso(required(d,'effective_at'))
        adoption=[r for r in rows(db,'SELECT a.*,e.edition,r.title FROM guidance_adoption a JOIN procedure_edition e ON e.id=a.edition_id JOIN knowledge_resource r ON r.id=e.resource_id WHERE a.project_id=?',(pid,)) if active(r['effective_from'],r['effective_until'],at)]
        decisions=[r for r in rows(db,'SELECT * FROM project_decision WHERE project_id=?',(pid,)) if iso(r['recorded_at'])<=at]
        return response('Historical point-in-time record reconstructed',adoptions=adoption,decisions=decisions)
    raise APIError(404,'Unknown knowledge action')
