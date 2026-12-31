"""Identity & Authority component (IA03 etc.): authorises all project access."""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from .common import *
from .auth import audit
from .external import getEmployment, getMembership, getAuthorisation

def permitted(db,user,project_id,scope='read'):
    """Fail closed on unresolved identity conflict or expired/withdrawn grants."""
    professional, affiliations = getEmployment(db,user['id'])
    if not professional or professional.identity_status.lower()!='verified': return False
    if not any(x['status']=='active' and active(x['valid_from'],x['valid_until']) for x in affiliations): return False
    # Conflicting source evidence fails closed. HR governs affiliation; project
    # records govern membership; client restrictions may narrow, never expand, access.
    sources=getAuthorisation(db,user['id'],project_id)
    if any(x['resolution_status']!='resolved' for x in sources): return False
    if any(x['source']=='Client Authorisation List' and x['source_status']!='active' for x in sources): return False
    member=[x for x in getMembership(db,user['id'],project_id) if x['status']=='active' and active(x['valid_from'],x['valid_until'])]
    if not member: return False
    grants=rows(db,'SELECT * FROM authority_grant WHERE professional_id=? AND project_id=? AND status=?',(user['id'],project_id,'active'))
    valid_ids={x['id'] for x in member}
    return any(g['project_membership_id'] in valid_ids and active(g['issued_at'],g['expires_at']) and
               (g['scope'] in ('*',scope)) for g in grants)

def require_project(db,user,project_id,scope='read'):
    check(permitted(db,user,project_id,scope),'Project access is denied or has expired',403)

def project_ids(db,user,scope='read'):
    return [p['id'] for p in rows(db,'SELECT id FROM project') if permitted(db,user,p['id'],scope)]

def project_options(db,user,scope='read'):
    return options((r['id'],r['title']) for r in rows(db,'SELECT id,title FROM project ORDER BY id') if permitted(db,user,r['id'],scope))

def visible_resource(db,user,r,for_reuse=False):
    """A resource is visible only if its active restrictions permit access/reuse."""
    project_id=r.get('project_id')
    if project_id and not permitted(db,user,project_id): return False
    restrict=rows(db,'SELECT * FROM access_restriction WHERE resource_id=? OR (project_id IS NOT NULL AND project_id=? AND resource_id IS NULL)',(r['id'],project_id))
    pro=fetch(db,'professional',user['id'])
    for a in restrict:
        if not active(a['valid_from'],a['valid_until']): continue
        if for_reuse and not a['reuse_allowed']: return False
        visibility=a['visibility'].lower()
        if a['organisation_id'] and a['organisation_id']!=pro['organisation_id'] and visibility not in ('public','shared'): return False
        if a['project_id'] and visibility not in ('public','shared') and not permitted(db,user,a['project_id']): return False
        if visibility in ('private','confidential','restricted') and not a['organisation_id'] and not a['project_id']: return False
    return True

def profile(db,user):
    ids=set(project_ids(db,user))
    own=fetch(db,'professional',user['id'])
    professionals=rows(db,'SELECT id,name,identity_status FROM professional ORDER BY id')
    if user['role'] not in ('admin','auditor'): professionals=[p for p in professionals if p['id']==user['id']]
    memberships=rows(db,'SELECT m.id,p.title AS project,n.name AS professional,m.role,m.status,m.valid_from,m.valid_until,m.project_id,m.professional_id FROM project_membership m JOIN project p ON p.id=m.project_id JOIN professional n ON n.id=m.professional_id ORDER BY m.id')
    grants=rows(db,'SELECT g.id,p.title AS project,n.name AS professional,g.scope,g.status,g.issued_at,g.expires_at,g.project_id,g.professional_id FROM authority_grant g JOIN project p ON p.id=g.project_id JOIN professional n ON n.id=g.professional_id ORDER BY g.id')
    restrictions=rows(db,'SELECT id,project_id,resource_id,visibility,reuse_allowed,reason FROM access_restriction ORDER BY id')
    global_priv=user['role'] in ('admin','auditor')
    if not global_priv:
        memberships=[r for r in memberships if r['professional_id']==user['id'] and r['project_id'] in ids]
        grants=[r for r in grants if r['professional_id']==user['id'] and r['project_id'] in ids]
        restrictions=[r for r in restrictions if r['project_id'] in ids]
    data=[section('identity','Verified identities',professionals),section('memberships','Project memberships',memberships),section('grants','Authority grants',grants),section('restrictions','Access restrictions',restrictions)]
    actions=[action('check','Check permission','Evaluate current membership and active authority.',field('project_id','Project','select',options=project_options(db,user)),field('scope','Scope',value='read'))]
    if user['role'] in ('admin','auditor'):
        trail=rows(db,'SELECT a.id,p.name AS professional,a.action,a.target,a.at,a.outcome FROM security_audit a LEFT JOIN professional p ON p.id=a.professional_id ORDER BY a.id DESC LIMIT 100')
        data.append(section('audit','Access audit trail',trail))
        conflicts=rows(db,'SELECT id,professional_id,source,source_status,resolution_status,reported_at FROM source_record ORDER BY id DESC')
        data.append(section('sources','Source reconciliation',conflicts))
    if user['role']=='admin':
        actions+= [
            action('grant','Grant temporary access','Grant bounded authority to an existing member.',field('membership_id','Membership','select',options=choices(db,"SELECT m.id,n.name||' — '||p.title FROM project_membership m JOIN professional n ON n.id=m.professional_id JOIN project p ON p.id=m.project_id WHERE m.status='active'")),field('scope','Scope',value='read'),field('expires_at','Expiry','datetime-local')),
            action('revoke','Revoke authority','Immediately disable a grant.',field('grant_id','Authority grant','select',options=options((r['id'],f"{r['professional']} — {r['project']} ({r['scope']})") for r in grants if r['status']=='active'))),
            action('resolve-source','Resolve identity conflict','Reconcile an authoritative source record before restoring access.',field('source_id','Source record','select',options=choices(db,"SELECT id,source||' — '||source_identifier FROM source_record")),field('resolution','Resolution','select',options=options([('verified','Verified'),('conflict','Conflict remains')]))),
        ]
    if user['role'] in ('admin','client'):
        actions.append(action('restrict','Record client restriction','Apply a bounded visibility or no-reuse condition.',field('project_id','Project','select',options=project_options(db,user)),field('resource_id','Resource ID (optional)','number',False),field('visibility','Visibility','select',options=options([('restricted','Restricted project'),('shared','Shared project')])) ,field('reuse_allowed','Allow reuse','select',options=options([('0','No'),('1','Yes')])),field('reason','Reason','textarea'),field('valid_until','Expiry (optional)','datetime-local',False)))
    return {'title':'Identity & authority','sections':data,'actions':actions}

def mutate(db,user,key,d):
    if key=='check':
        pid=ident(d,'project_id'); scope=required(d,'scope',60)
        ok=permitted(db,user,pid,scope)
        audit(db,user,'permission-check',f'project:{pid}:{scope}','allowed' if ok else 'denied')
        return response('Access allowed' if ok else 'Access denied', allowed=ok)
    if key=='grant':
        roles(user,'admin')
        membership=fetch(db,'project_membership',ident(d,'membership_id'))
        require_project(db,user,membership['project_id'],'authority')
        check(membership['status']=='active' and active(membership['valid_from'],membership['valid_until']),'Membership is not active',409)
        end=iso(required(d,'expires_at'),'Expiry')
        current=datetime.now(timezone.utc)
        check(current<end<=current+timedelta(days=30),'Temporary access must expire within 30 days')
        check(not membership['valid_until'] or end<=iso(membership['valid_until']),'Grant cannot outlast membership')
        grant=insert(db,'authority_grant',{'professional_id':membership['professional_id'],'project_id':membership['project_id'],'project_membership_id':membership['id'],'scope':required(d,'scope',60),'issued_at':now(),'expires_at':end.isoformat(),'status':'active','temporary':1})
        return response('Temporary access granted',id=grant)
    if key=='revoke':
        roles(user,'admin')
        grant=fetch(db,'authority_grant',ident(d,'grant_id'))
        require_project(db,user,grant['project_id'],'authority')
        db.execute("UPDATE authority_grant SET status='revoked' WHERE id=?",(grant['id'],))
        return response('Authority revoked',id=grant['id'])
    if key=='resolve-source':
        roles(user,'admin')
        record=fetch(db,'source_record',ident(d,'source_id'))
        status=required(d,'resolution',30)
        check(status in ('verified','conflict'),'Unsupported resolution')
        db.execute('UPDATE source_record SET resolution_status=? WHERE id=?',('resolved' if status=='verified' else 'unresolved',record['id']))
        others=one(db,"SELECT COUNT(*) AS n FROM source_record WHERE professional_id=? AND resolution_status='unresolved'",(record['professional_id'],))['n']
        db.execute('UPDATE professional SET identity_status=? WHERE id=?',('verified' if status=='verified' and not others else 'conflict',record['professional_id']))
        return response('Source reconciliation recorded')
    if key=='restrict':
        roles(user,'client')
        pid=ident(d,'project_id'); require_project(db,user,pid,'restrict')
        rid=ident(d,'resource_id') if d.get('resource_id') else None
        if rid:
            res=fetch(db,'knowledge_resource',rid)
            check(res.get('project_id')==pid,'Resource does not belong to this project',409)
        vis=required(d,'visibility',30);check(vis in ('shared','restricted'),'Invalid visibility')
        reuse=str(d.get('reuse_allowed','0'));check(reuse in ('0','1'),'Invalid reuse choice')
        end=optional(d,'valid_until');check(not end or iso(end)>datetime.now(timezone.utc),'Expiry must be in the future')
        ident_=insert(db,'access_restriction',{'project_id':pid,'resource_id':rid,'visibility':vis,'reuse_allowed':int(reuse),'valid_from':now(),'valid_until':end or None,'reason':required(d,'reason',500)})
        return response('Client restriction recorded',id=ident_)
    raise APIError(404,'Unknown identity action')
