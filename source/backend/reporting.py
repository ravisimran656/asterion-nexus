"""Reuse & Reporting: controlled discovery, fact classification and release assessment."""
from __future__ import annotations
from .common import *
from .identity import project_ids, project_options, require_project, permitted
from .knowledge import allowed_resources, resource
from .auth import audit

MIN_CELL=3
METRICS={'reuse_events':'Knowledge reuse events','confirmed_assignments':'Confirmed specialist assignments','inspection_records':'Inspection records'}

def search(db,user,term):
    check(isinstance(term,str) and len(term)<=150,'Search query is too long')
    q=term.strip().lower()
    resources=[{'id':r['id'],'title':r['title'],'description':r['description'],'visibility':r['visibility']} for r in allowed_resources(db,user) if q in (r['title']+' '+r['description']).lower()]
    experts=[]
    for r in rows(db,"SELECT DISTINCT n.id,n.name,q.kind,q.expires_on FROM professional n JOIN qualification q ON q.professional_id=n.id WHERE n.identity_status='verified' AND q.status IN ('active','verified','valid') ORDER BY n.name"):
        if q in (r['name']+' '+r['kind']).lower() and active(None,r['expires_on']): experts.append(r)
    audit(db,user,'search','knowledge and experts')
    return {'resources':resources,'experts':experts}

def _visible_snapshots(db,user):
    pids=set(project_ids(db,user))
    return [{**r,'metric_value':r['metric_value'] if r['disclosure_status']=='released' else None} for r in rows(db,'SELECT * FROM metric_snapshot ORDER BY id DESC') if (r['project_id'] in pids or r['project_id'] is None) and (r['audience'] in (user['role'],'internal') or user['role'] in ('admin','auditor'))]

def profile(db,user):
    pids=set(project_ids(db,user))
    events=[r for r in rows(db,'SELECT e.id,e.project_id,p.title AS project,k.title AS resource,e.resource_id,e.professional_id,e.classification,e.occurred_at,e.classification_reason FROM reuse_event e JOIN knowledge_resource k ON k.id=e.resource_id JOIN project p ON p.id=e.project_id ORDER BY e.id DESC') if r['project_id'] in pids and (user['role'] in ('admin','auditor','manager') or r['professional_id']==user['id'])]
    snapshots=_visible_snapshots(db,user)
    sections=[section('snapshots','Immutable dashboard releases',snapshots),section('events','Authorised reuse events',events)]
    res=allowed_resources(db,user)
    actions=[action('open','Open shared resource','Access a resource with permission and record the access audit.',field('resource_id','Resource','select',options=options((r['id'],r['title']) for r in res))),
             action('reuse','Record knowledge reuse','Enforce current visibility and no-reuse restrictions.',field('project_id','Project','select',options=project_options(db,user)),field('resource_id','Resource','select',options=options((r['id'],r['title']) for r in res)),field('classification','Classification','select',options=options([('direct','Direct reuse'),('adapted','Adapted reuse')])),field('classification_reason','Reason','textarea'))]
    if user['role'] in ('director','admin'):
        actions.append(action('release','Assess and release dashboard','Compute comparable metrics and withhold small or inferable counts.',field('project_id','Project','select',options=project_options(db,user)),field('metric_name','Metric','select',options=options(METRICS.items())),field('period_start','Period start','date'),field('period_end','Period end (exclusive)','date'),field('audience','Audience','select',options=options([('director','Director'),('manager','Project manager'),('auditor','Auditor')]))))
    return {'title':'Reuse & reporting','sections':sections,'actions':actions}

def _facts(db,pid,metric,start,end):
    if metric=='reuse_events':
        return rows(db,'SELECT id FROM reuse_event WHERE project_id=? AND julianday(occurred_at)>=julianday(?) AND julianday(occurred_at)<julianday(?)',(pid,start,end))
    if metric=='confirmed_assignments':
        return rows(db,"SELECT id FROM specialist_assignment WHERE project_id=? AND status='confirmed' AND julianday(starts_at)>=julianday(?) AND julianday(starts_at)<julianday(?)",(pid,start,end))
    return rows(db,'SELECT DISTINCT i.id FROM inspection_record i JOIN inspection_revision r ON r.record_id=i.id WHERE i.project_id=? AND julianday(r.recorded_at)>=julianday(?) AND julianday(r.recorded_at)<julianday(?)',(pid,start,end))

def mutate(db,user,key,d):
    if key=='open':
        r=resource(db,user,ident(d,'resource_id'))
        ed=one(db,"SELECT id,edition,content,content_digest FROM procedure_edition WHERE resource_id=? AND status IN ('approved','published') ORDER BY id DESC LIMIT 1",(r['id'],))
        check(ed,'No published edition available',404)
        audit(db,user,'open-resource',r['id'])
        return response('Authorised resource opened',resource=r['title'],edition=ed)
    if key=='reuse':
        pid=ident(d,'project_id');require_project(db,user,pid,'reuse')
        r=resource(db,user,ident(d,'resource_id'),True)
        withdrawn=one(db,"SELECT c.id FROM contribution c JOIN content_section s ON s.id=c.section_id JOIN procedure_edition e ON e.id=s.edition_id WHERE e.resource_id=? AND c.status='withdrawn' LIMIT 1",(r['id'],))
        check(not withdrawn,'A withdrawal limits future reuse of this resource until remediated',409)
        check(r['lifecycle_status']=='active','Resource is inactive',409)
        classification=required(d,'classification',50);check(classification in ('direct','adapted'),'Unsupported reuse classification')
        eid=insert(db,'reuse_event',{'project_id':pid,'resource_id':r['id'],'professional_id':user['id'],'classification':classification,'occurred_at':now(),'classification_reason':required(d,'classification_reason',1000)})
        return response('Authorised, classified reuse event recorded',id=eid)
    if key=='release':
        roles(user,'director')
        pid=ident(d,'project_id');require_project(db,user,pid,'reporting')
        metric=required(d,'metric_name',100);check(metric in METRICS,'Unknown metric')
        audience=required(d,'audience',60);check(audience in ('director','manager','auditor'),'Invalid audience')
        start=iso(required(d,'period_start'),'Period start');end=iso(required(d,'period_end'),'Period end');check(end>start,'Period end must follow period start')
        # Audience authorisation is evaluated independently from the releasing identity.
        principals=rows(db,'SELECT professional_id AS id,role FROM auth_account WHERE role=? AND enabled=1',(audience,))
        authorised=bool(principals) and all(permitted(db,p,pid) for p in principals)
        facts=_facts(db,pid,metric,start.isoformat(),end.isoformat())
        count=len(facts)
        previous=rows(db,"SELECT * FROM metric_snapshot WHERE project_id=? AND metric_name=? AND disclosure_status='released'",(pid,metric))
        risky=False
        for p in previous:
            ps,pe=iso(p['period_start']),iso(p['period_end'])
            if start==ps and end==pe and p['metric_value']!=count:
                # Releasing changed count for an unchanged interval permits differencing.
                risky=True
            elif start<pe and ps<end and (start!=ps or end!=pe):
                # Conservative policy: overlapping period totals are withheld.
                risky=True
        status='released' if authorised and count>=MIN_CELL and not risky else 'withheld'
        # Do not persist withheld raw values or expose the reason that reveals their size.
        sid=insert(db,'metric_snapshot',{'project_id':pid,'period_start':start.isoformat(),'period_end':end.isoformat(),'metric_name':metric,'metric_value':count if status=='released' else None,'disclosure_status':status,'released_at':now(),'audience':audience,'created_by':user['id']})
        db.execute('INSERT OR IGNORE INTO metric_snapshot_project(snapshot_id,project_id) VALUES (?,?)',(sid,pid))
        if metric=='reuse_events' and status=='released':
            for f in facts:db.execute('INSERT OR IGNORE INTO metric_snapshot_reuse_event(snapshot_id,reuse_event_id) VALUES (?,?)',(sid,f['id']))
        return response('Dashboard release approved' if status=='released' else 'Dashboard result withheld by disclosure policy',id=sid,status=status,value=count if status=='released' else None)
    raise APIError(404,'Unknown reporting action')

def dashboard(db,user):
    pids=set(project_ids(db,user))
    if user['role']=='director':
        snapshots=_visible_snapshots(db,user)
        metrics=[]
        for key,label in METRICS.items():
            snap=next((s for s in snapshots if s['metric_name']==key),None)
            metrics.append({'label':label,'value':snap['metric_value'] if snap and snap['disclosure_status']=='released' else 'Withheld','masked':not snap or snap['disclosure_status']!='released'})
        acts=[{'title':'Dashboard '+r['disclosure_status'],'detail':r['metric_name'],'date':r['released_at']} for r in snapshots[:5]]
    else:
        resources=allowed_resources(db,user)
        assignment=[r for r in rows(db,'SELECT id,project_id,status,required_expertise,starts_at FROM specialist_assignment ORDER BY id DESC') if r['project_id'] in pids]
        ins=[r for r in rows(db,'SELECT id,project_id,status,reference FROM inspection_record ORDER BY id DESC') if r['project_id'] in pids]
        metrics=[{'label':'Accessible projects','value':len(pids),'masked':False},{'label':'Knowledge resources','value':len(resources),'masked':False},{'label':'Specialist assignments','value':len(assignment),'masked':False},{'label':'Inspections','value':len(ins),'masked':False}]
        acts=[{'title':'Specialist assignment: '+r['status'],'detail':r['required_expertise'],'date':r['starts_at']} for r in assignment[:3]]
        acts += [{'title':'Inspection '+r['status'],'detail':r['reference'],'date':''} for r in ins[:3]]
    return {'metrics':metrics,'activities':acts,'user':user}
